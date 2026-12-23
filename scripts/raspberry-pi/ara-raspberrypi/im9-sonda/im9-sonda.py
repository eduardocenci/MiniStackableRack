#!/usr/bin/env python3
"""im9-sonda — read-only probe that stamps the fixed-lens main-video stalls of the canteiro iM9
cameras from the camera's own side (RPC2), next to what the relay sees.

Per camera, ONE RPC2 login kept alive (global.keepAlive), and:
  * evento    — every camera event (eventManager.attach + /SubscribeNotify.cgi stream)
  * estado    — every 30 s: RPC2 round-trip, camera clock, logged-in clients, cloud P2P (Nat.getTurnStatus),
                SD used bytes (its growth = what the camera is writing to the card)
  * arquivo   — every 5 min: new SD recording files of both lenses (mediaFileFind), start/end/bytes/events
  * parada_*  — fixed-lens main stall as seen by the relay (mediamtx API, inbound bytes of the path
                stop growing beyond audio), with its length when it ends
  * sessao_nova — once per stall (after 20 s): a FRESH RTSP session straight to the camera's fixed
                main, video only, 8 s — frames received tell "camera encoder dead" (0) from
                "only the relay session is stuck" (> 0)

  * destrava  — ONLY when the file <saida>/DESTRAVA exists: at DESTRAVA_EM_S into a stall (as soon
                as it is declared — only while audio still arrives, i.e. the encoder hang, not a network gap — and
                once more at 60 s if it is still on), the camera's own Encode table is read and written back UNCHANGED (configManager
                setConfig on the live session, no extra login), to test whether rewriting the encode
                config un-sticks the hung fixed main (2026-12-06: a real change did, 16:02:58).
                At most DESTRAVA_MAX_H per hour per camera.

Without the DESTRAVA file it never writes to the camera. Credentials come from the relay's live mediamtx.yml (never typed).
Login policy (2026-11-28 rule, ~10 refused logins lock the camera): a refused login stops that
camera's probe for good (no retry); a re-login is only attempted when the session expired, at most
once per 10 min and 12 per day.

usage: im9-sonda.py [--saida DIR]          (systemd: im9-sonda.service)
"""
import argparse, datetime, hashlib, json, os, re, socket, subprocess, sys, threading, time, urllib.request
from urllib.parse import unquote

CFG = "/home/eduardocenci/canteiro-relay/mediamtx.yml"
API = "http://127.0.0.1:9997/v3/paths/get/"
CAMS = [  # name, ip, relay path of the fixed-lens main
    ("cam1", "192.168.1.56", "canteiro-alt"),
    ("cam2", "192.168.1.106", "canteiro2-alt"),
]
ESTADO_S, ARQ_S, BYTES_S = 30, 300, 1   # relay polled every second (was 5 s until 2026-12-06 20:45)
PARADA_KBPS = 6.0          # below this the path carries audio only (AAC 16 kHz ≈ 3 KB/s)
PARADA_MIN_S = 2           # sustained this long = stall start (10 s until 2026-12-06 20:45, 5 s until 20:51)
AUDIO_KBPS = 1.5           # the last 1 s window still carried audio: the hang, not a Wi-Fi gap
SESSAO_APOS_S, SESSAO_MAX_H = 20, 6
DESTRAVA_EM_S, DESTRAVA_MAX_H = (2, 60), 20   # rewrite at stall start, again at 60 s if still stalled
SESSOES = {}                              # nome -> live Cam (set by roda_cam)

LOCK = threading.Lock()
SAIDA = "/var/lib/im9-sonda"


def grava(cam, tipo, **kw):
    t = time.time()
    linha = {"t": round(t, 1), "hora": datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
             "cam": cam, "tipo": tipo}
    linha.update(kw)
    nome = os.path.join(SAIDA, "sonda-%s.jsonl" % time.strftime("%Y-%m"))
    with LOCK, open(nome, "a") as f:
        f.write(json.dumps(linha, ensure_ascii=False) + "\n")


def credenciais(ip):
    txt = open(CFG).read()
    m = re.search(r"rtsp://([^:/@]+):([^@]+)@" + re.escape(ip) + r"[:/]", txt)
    if not m:
        raise SystemExit("no credential for %s in %s" % (ip, CFG))
    return unquote(m.group(1)), unquote(m.group(2))


class LoginRecusado(Exception):
    pass


class SessaoExpirada(Exception):
    pass


class Cam:
    def __init__(self, nome, ip):
        self.nome, self.ip, self.id, self.sid = nome, ip, 0, None
        self.logins_dia, self.dia, self.ultimo_login = 0, None, 0
        self.lk = threading.Lock()

    def _post(self, url, body, timeout=10):
        req = urllib.request.Request("http://%s/%s" % (self.ip, url), json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def call(self, method, params=None, obj=None):
        with self.lk:
            self.id += 1
            body = {"method": method, "params": params or {}, "id": self.id, "session": self.sid}
        if obj is not None:
            body["object"] = obj
        r = self._post("RPC2", body)
        err = r.get("error") or {}
        if r.get("result") is False and isinstance(err, dict) and err.get("code") in (287637505, 287637504):
            raise SessaoExpirada(err)
        return r

    def login(self):
        hoje = time.strftime("%Y-%m-%d")
        if hoje != self.dia:
            self.dia, self.logins_dia = hoje, 0
        if self.logins_dia >= 12:
            raise LoginRecusado("daily login cap reached (12) - stop")
        espera = 600 - (time.time() - self.ultimo_login)
        if self.ultimo_login and espera > 0:
            time.sleep(espera)
        self.ultimo_login = time.time()
        user, pw = credenciais(self.ip)
        self.sid = None
        r = self._post("RPC2_Login", {"method": "global.login", "id": 1, "params": {
            "userName": user, "password": "", "clientType": "Web3.0"}})
        self.sid = r.get("session")
        p = r.get("params") or {}
        if "realm" not in p:
            raise LoginRecusado("no challenge: %s" % r)
        self.logins_dia += 1          # counts only attempts that reach the password step
        h1 = hashlib.md5(("%s:%s:%s" % (user, p["realm"], pw)).encode()).hexdigest().upper()
        h2 = hashlib.md5(("%s:%s:%s" % (user, p["random"], h1)).encode()).hexdigest().upper()
        r = self._post("RPC2_Login", {"method": "global.login", "id": 2, "session": self.sid, "params": {
            "userName": user, "password": h2, "clientType": "Web3.0",
            "authorityType": p.get("encryption", "Default"), "passwordType": p.get("encryption", "Default")}})
        if not r.get("result"):
            raise LoginRecusado("refused: %s" % json.dumps(r)[:300])
        self.sid = r.get("session", self.sid)
        grava(self.nome, "login", ok=True, n_dia=self.logins_dia)


def estado(cam):
    t0 = time.time()
    agora = cam.call("global.getCurrentTime")
    if not agora.get("result"):
        raise SessaoExpirada(agora)
    rtt = round((time.time() - t0) * 1000)
    cam.call("global.keepAlive", {"timeout": 300, "active": True})
    us = ((cam.call("userManager.getActiveUserInfoAll").get("params") or {}).get("users") or [])
    turn = ((cam.call("Nat.getTurnStatus").get("params") or {}).get("Status") or {})
    sd = ((cam.call("storage.getDeviceAllInfo").get("params") or {}).get("info") or [{}])
    det = ((sd[0].get("Detail") or [{}])[0]) if sd else {}
    grava(cam.nome, "estado", rtt_ms=rtt, relogio=(agora.get("params") or {}).get("time"),
          clientes=["%s/%s" % (u.get("ClientAddress"), u.get("ClientType")) for u in us],
          turn=turn.get("Detail"), turn_canal=turn.get("IsTurnChannel"),
          sd_usado=det.get("UsedBytes"), sd_total=det.get("TotalBytes"), sd_erro=det.get("IsError"))


def arquivos(cam, vistos, desde_min=20):
    agora = (cam.call("global.getCurrentTime").get("params") or {}).get("time")
    if not agora:
        raise SessaoExpirada("no time")
    t1 = datetime.datetime.strptime(agora, "%Y-%m-%d %H:%M:%S")
    t0 = (t1 - datetime.timedelta(minutes=desde_min)).strftime("%Y-%m-%d %H:%M:%S")
    for ch in (0, 1):
        obj = cam.call("mediaFileFind.factory.create").get("result")
        if not obj:
            continue
        try:
            cam.call("mediaFileFind.findFile", {"condition": {
                "Channel": ch, "StartTime": t0, "EndTime": agora, "Types": ["dav"],
                "VideoStream": "Main", "Flags": None, "Events": None}}, obj)
            infos = ((cam.call("mediaFileFind.findNextFile", {"count": 100}, obj).get("params") or {})
                     .get("infos") or [])
        finally:
            cam.call("mediaFileFind.close", None, obj)
            cam.call("mediaFileFind.destroy", None, obj)
        for i in infos:
            chave = i.get("FilePath")
            if chave in vistos:
                continue
            # a file still being written shows up again with a later end: key on path + end
            vistos.add(chave)
            grava(cam.nome, "arquivo", lente="fixa" if ch == 1 else "pt", ini=i.get("StartTime"),
                  fim=i.get("EndTime"), dur=i.get("Duration"), bytes=i.get("Length"),
                  flags=i.get("Flags"), eventos=i.get("Events"))
    if len(vistos) > 5000:
        vistos.clear()


def eventos(cam, parar):
    """Blocking: attach and read the notify stream until it closes; events go to the log."""
    r = cam.call("eventManager.attach", {"codes": ["All"]})
    if not r.get("result"):
        raise SessaoExpirada(r)
    s = socket.create_connection((cam.ip, 80), timeout=10)
    s.sendall(("GET /SubscribeNotify.cgi?sessionId=%s HTTP/1.1\r\nHost: %s\r\n"
               "Connection: keep-alive\r\n\r\n" % (cam.sid, cam.ip)).encode())
    s.settimeout(120)
    dec, buf = json.JSONDecoder(), ""
    try:
        while not parar.is_set():
            try:
                d = s.recv(65536)
            except socket.timeout:   # the stream sends nothing between events: keep listening
                continue
            if not d:
                break
            buf += d.decode("utf-8", "replace")
            while True:
                i = buf.find('{"')
                if i < 0:
                    buf = buf[-200:]
                    break
                try:
                    msg, fim = dec.raw_decode(buf, i)
                except ValueError:
                    if len(buf) - i > 200000:
                        buf = buf[i + 2:]
                        continue
                    buf = buf[i:]
                    break
                buf = buf[fim:]
                for ev in ((msg.get("params") or {}).get("eventList") or []):
                    dados = ev.get("Data")
                    grava(cam.nome, "evento", code=ev.get("Code"), action=ev.get("Action"),
                          index=ev.get("Index"), dados=json.dumps(dados, ensure_ascii=False)[:400]
                          if dados else None)
    finally:
        s.close()


def sessao_nova(nome, ip, transporte="tcp"):
    user, pw = credenciais(ip)
    from urllib.parse import quote
    url = "rtsp://%s:%s@%s:554/cam/realmonitor?channel=2&subtype=0" % (quote(user, ""), quote(pw, ""), ip)
    t0 = time.time()
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-rtsp_transport", transporte,
                            "-timeout", "8000000", "-i", url, "-map", "0:v:0", "-c", "copy", "-t", "8",
                            "-f", "framecrc", "-"], capture_output=True, text=True, timeout=30)
        quadros = sum(1 for l in p.stdout.splitlines() if l and not l.startswith("#"))
        erro = p.stderr.strip().replace(pw, "***")[-300:] or None
    except subprocess.TimeoutExpired:
        quadros, erro = 0, "timeout 30 s"
    grava(nome, "sessao_nova", transporte=transporte, quadros=quadros, s=round(time.time() - t0, 1), erro=erro)


def destrava(nome, parada_ini):
    """Rewrite the camera's Encode table unchanged (test: does it un-stick the fixed main?)."""
    cam, t0 = SESSOES.get(nome), time.time()
    if cam is None or not cam.sid:
        grava(nome, "destrava", ok=False, erro="sem sessao", ini=round(parada_ini, 1)); return
    try:
        r = cam.call("configManager.getConfig", {"name": "Encode"})
        tab = (r.get("params") or {}).get("table") if r.get("result") else None
        if not tab:
            grava(nome, "destrava", ok=False, erro="getConfig: %s" % json.dumps(r)[:200], ini=round(parada_ini, 1)); return
        w = cam.call("configManager.setConfig", {"name": "Encode", "table": tab, "options": []})
        grava(nome, "destrava", ok=bool(w.get("result")), ini=round(parada_ini, 1),
              aos_s=round(t0 - parada_ini, 1), s=round(time.time() - t0, 2),
              resposta=None if w.get("result") else json.dumps(w)[:200])
    except Exception as e:  # noqa
        grava(nome, "destrava", ok=False, erro=repr(e)[:200], ini=round(parada_ini, 1))


def vigia_relay(nome, ip, caminho, parar):
    """Stall start/end of the fixed main as the relay sees it (inbound bytes of the path)."""
    ant, parada_ini, abaixo_desde, sessoes, transp, sessao_feita = None, None, None, [], "tcp", False
    destravas, destrava_n = [], 0
    while not parar.is_set():
        try:
            with urllib.request.urlopen(API + caminho, timeout=3) as r:
                d = json.loads(r.read())
            b, t = d.get("bytesReceived") or d.get("inboundBytes") or 0, time.time()
        except Exception as e:  # noqa
            grava(nome, "relay_erro", erro=repr(e)[:200]); parar.wait(30); continue
        if not d.get("ready"):           # no source session (on-demand path idle / reconnecting)
            if parada_ini:
                grava(nome, "parada_fim", ini=round(parada_ini, 1), dur_s=round(t - parada_ini, 1),
                      motivo="relay sem fonte")
            ant, parada_ini, abaixo_desde, sessao_feita, destrava_n = None, None, None, False, 0
            parar.wait(BYTES_S); continue
        if ant and b >= ant[0]:
            kbps = (b - ant[0]) / 1024.0 / max(t - ant[1], 0.1)
            if kbps < PARADA_KBPS:
                abaixo_desde = abaixo_desde or ant[1]
                if parada_ini is None and t - abaixo_desde >= PARADA_MIN_S:
                    parada_ini = abaixo_desde
                    grava(nome, "parada_ini", desde=round(parada_ini, 1), kbps=round(kbps, 1))
                if parada_ini and t - parada_ini >= SESSAO_APOS_S and not sessao_feita:
                    sessao_feita = True
                    sessoes = [s for s in sessoes if t - s < 3600]
                    if len(sessoes) < SESSAO_MAX_H:
                        sessoes.append(t)
                        threading.Thread(target=sessao_nova, args=(nome, ip, transp), daemon=True).start()
                        transp = "udp" if transp == "tcp" else "tcp"
                if (parada_ini and destrava_n < len(DESTRAVA_EM_S)
                        and t - parada_ini >= DESTRAVA_EM_S[destrava_n] and kbps >= AUDIO_KBPS
                        and os.path.exists(os.path.join(SAIDA, "DESTRAVA"))):
                    destrava_n += 1
                    destravas = [x for x in destravas if t - x < 3600]
                    if len(destravas) < DESTRAVA_MAX_H:
                        destravas.append(t)
                        threading.Thread(target=destrava, args=(nome, parada_ini), daemon=True).start()
            else:
                if parada_ini:
                    grava(nome, "parada_fim", ini=round(parada_ini, 1), dur_s=round(t - parada_ini, 1))
                parada_ini, abaixo_desde, sessao_feita, destrava_n = None, None, False, 0
        elif ant and b < ant[0] and parada_ini:   # relay reopened the source: counter reset
            grava(nome, "relay_reabriu", ini=round(parada_ini, 1))
        ant = (b, t)
        parar.wait(BYTES_S)


def roda_cam(nome, ip, parar):
    trava = os.path.join(SAIDA, "BLOQUEADO-%s" % nome)
    if os.path.exists(trava):    # a refused login survives restarts: a human clears it
        grava(nome, "bloqueado", arquivo=trava); return
    cam = Cam(nome, ip)
    vistos = set()
    while not parar.is_set():
        ev = threading.Event()
        try:
            try:
                cam.login()
            except LoginRecusado:
                raise
            except Exception as e:  # noqa - camera unreachable before the password step
                grava(nome, "erro_login", erro=repr(e)[:300]); parar.wait(60); continue
            SESSOES[nome] = cam
            threading.Thread(target=_eventos_loop, args=(cam, ev), daemon=True).start()
            ult_arq, primeira = 0, True
            while not parar.is_set():
                try:
                    estado(cam)
                    if time.time() - ult_arq >= ARQ_S:
                        arquivos(cam, vistos, desde_min=60 if primeira else 20)
                        ult_arq, primeira = time.time(), False
                except SessaoExpirada:
                    raise
                except Exception as e:  # noqa - transient (Wi-Fi, timeout): keep the session, no re-login
                    grava(nome, "erro", erro=repr(e)[:300])
                parar.wait(ESTADO_S)
        except LoginRecusado as e:
            grava(nome, "login_recusado", erro=str(e)[:300], acao="sonda desta camera parada - nao tentar de novo")
            open(trava, "w").write("%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), e) + chr(10))
            return
        except SessaoExpirada as e:
            grava(nome, "sessao_expirou", erro=str(e)[:200])
        finally:
            ev.set()


def _eventos_loop(cam, ev):
    while not ev.is_set():
        try:
            eventos(cam, ev)
            grava(cam.nome, "eventos_fechou")
        except Exception as e:  # noqa
            grava(cam.nome, "eventos_erro", erro=repr(e)[:200])
        ev.wait(30)


def main():
    global SAIDA
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default=SAIDA)
    a = ap.parse_args()
    SAIDA = a.saida
    os.makedirs(SAIDA, exist_ok=True)
    parar = threading.Event()
    ths = []
    for nome, ip, caminho in CAMS:
        ths.append(threading.Thread(target=roda_cam, args=(nome, ip, parar), daemon=True))
        ths.append(threading.Thread(target=vigia_relay, args=(nome, ip, caminho, parar), daemon=True))
    for t in ths:
        t.start()
    grava("-", "inicio", cams=[c[0] for c in CAMS])
    try:
        while any(t.is_alive() for t in ths):
            time.sleep(5)
    except KeyboardInterrupt:
        parar.set()


if __name__ == "__main__":
    main()
