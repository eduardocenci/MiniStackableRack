"""canteiro-olho — registro em texto do que as câmeras do canteiro ARA veem.

Roda o modelo Mirage (Cactus, 22 MB, só CPU) sobre os quadros do SUBSTREAM que
o Frigate já decodifica e guarda cada leitura (objetos, caixas, texto lido,
cena) num SQLite com busca por texto. Serve um painel: ao vivo + busca.

SOMBRA: só lê o Frigate e só escreve no próprio volume. Nada daqui vai ao
grupo, aos registros da obra ou a outro serviço. Evidência, nunca estado.
"""
import io
import json
import os
import queue
import sqlite3
import threading
import time
import traceback
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

FRIGATE = os.environ.get("FRIGATE_API", "http://10.1.1.160:5000/api").rstrip("/")
LENTES = dict(p.split("=", 1) for p in os.environ.get(
    "LENTES", "canteiro_fixa=1 · rua,canteiro=2 · PT,canteiro2_fixa=3 · obra,canteiro2_pt=4 · acesso").split(","))
RONDA_S = float(os.environ.get("RONDA_S", "60"))            # cada lente é relida a cada RONDA_S
PARADO_MAX_S = float(os.environ.get("PARADO_MAX_S", "600"))  # quadro igual: relê mesmo assim depois disso
DIFF_MIN = float(os.environ.get("DIFF_MIN", "3.0"))          # diferença média (0-255) que conta como mudança
EVENTO_ROTULOS = os.environ.get("EVENTO_ROTULOS", "car")     # eventos do Frigate que ganham leitura + recorte
EVENTOS_ATRAS_H = float(os.environ.get("EVENTOS_ATRAS_H", "24"))  # ao iniciar, retoma os eventos destas horas
RETENCAO_DIAS = float(os.environ.get("RETENCAO_DIAS", "7"))
PORT = int(os.environ.get("PORT", "8797"))
DATA = os.environ.get("DATA_DIR", "/data")
AQUI = os.path.dirname(os.path.abspath(__file__))

# Marcas que a própria câmera queima na imagem — não são a cena.
OSD_NOMES = {"watermark", "logo", "text", "text overlay", "caption", "timestamp", "label"}

# Busca em português: o Mirage nomeia os objetos em inglês.
PT_EN = {
    "pessoa": ["person", "man", "woman", "worker", "people", "boy", "girl", "child"],
    "pessoas": ["person", "man", "woman", "worker", "people"],
    "homem": ["man", "worker"], "mulher": ["woman"], "trabalhador": ["worker", "man"],
    "carro": ["car", "suv", "sedan", "hatchback"], "veiculo": ["car", "truck", "van", "vehicle", "suv", "pickup", "bus"],
    "caminhao": ["truck", "lorry", "trailer"], "caminhonete": ["pickup", "truck"], "picape": ["pickup"],
    "van": ["van", "minivan"], "moto": ["motorcycle", "scooter", "motorbike"], "bicicleta": ["bicycle", "bike"],
    "betoneira": ["mixer", "cement"], "bomba": ["pump"], "guindaste": ["crane"], "munck": ["crane"],
    "cacamba": ["dumpster", "skip", "container", "dump"], "escavadeira": ["excavator", "digger", "bulldozer"],
    "trator": ["tractor"], "cachorro": ["dog"], "gato": ["cat"], "cavalo": ["horse"], "vaca": ["cow"],
    "andaime": ["scaffold", "scaffolding"], "madeira": ["wood", "wooden", "lumber", "plank", "pallet"],
    "placa": ["sign", "plate"], "cerca": ["fence"], "arvore": ["tree"], "carrinho": ["wheelbarrow", "cart"],
    "escada": ["ladder", "stairs"], "chuva": ["rain", "rainy", "wet"], "noite": ["night", "dark"],
    "capacete": ["helmet", "hardhat"], "guarda-chuva": ["umbrella"], "caixa": ["box", "crate"],
    "predio": ["building"], "obra": ["construction", "building", "scaffolding"],
}

_db_lock = threading.Lock()
_estado = {c: {"lido": 0.0, "visto": 0.0, "iguais": 0, "erro": None, "sig": None} for c in LENTES}
_stats = {"inicio": time.time(), "leituras": 0, "ms": 0, "modelo": "carregando", "eventos": 0}
_fila: "queue.PriorityQueue" = queue.PriorityQueue()
_pendentes = set()
_seq = 0


def db():
    c = sqlite3.connect(os.path.join(DATA, "olho.db"), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db():
    os.makedirs(os.path.join(DATA, "img"), exist_ok=True)
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS obs(
          id INTEGER PRIMARY KEY, ts REAL, camera TEXT, tipo TEXT, evento TEXT, rotulo TEXT,
          cena TEXT, objetos TEXT, textos TEXT, recorte TEXT, nomes TEXT, lido TEXT,
          raciocinio TEXT, ms INTEGER, img TEXT);
        CREATE INDEX IF NOT EXISTS obs_ts ON obs(ts);
        CREATE INDEX IF NOT EXISTS obs_cam ON obs(camera, ts);
        CREATE UNIQUE INDEX IF NOT EXISTS obs_evento ON obs(evento) WHERE evento IS NOT NULL;
        CREATE VIRTUAL TABLE IF NOT EXISTS busca USING fts5(
          nomes, lido, cena, raciocinio, tokenize='unicode61 remove_diacritics 2');
        """)


def http(url, timeout=20):
    return urllib.request.urlopen(url, timeout=timeout).read()


def assinatura(im):
    return im.convert("L").resize((32, 24), Image.BILINEAR).tobytes()


def diferenca(a, b):
    if a is None or b is None or len(a) != len(b):
        return 255.0
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def limpa(d):
    """Tira do resultado do Mirage as marcas que a câmera queima no quadro."""
    objs = []
    for o in d.get("objects") or []:
        nome = (o.get("name") or "").strip().lower()
        if not nome or nome in OSD_NOMES:
            continue
        objs.append({"n": nome, "b": o.get("bbox"), "s": round(float(o.get("score") or 0), 2),
                     "p": o.get("position")})
    txt = []
    for t in d.get("text") or []:
        s, b = (t.get("string") or "").strip(), t.get("bbox") or [0, 0, 0, 0]
        if not s:
            continue
        marca_dagua = b[3] < 120 and b[2] < 220          # logotipo, canto superior esquerdo
        relogio = b[1] > 900 and b[2] < 480              # data/hora, canto inferior esquerdo
        if marca_dagua or relogio or "ntelb" in s.lower():
            continue
        txt.append({"t": s, "b": b, "s": round(float(t.get("score") or 0), 2)})
    return objs, txt


def grava(cam, tipo, im, d, ms, evento=None, rotulo=None, recorte=None, ts=None):
    objs, txt = limpa(d)
    lidos = [t["t"] for t in txt] + [t["t"] for t in (recorte or {}).get("textos", [])]
    nomes = sorted({o["n"] for o in objs} | set((recorte or {}).get("nomes", [])))
    cena = d.get("scene") or {}
    cena_txt = " ".join(str(v) for v in cena.values())
    ts = ts or time.time()
    dia = time.strftime("%Y-%m-%d", time.gmtime(ts - 3 * 3600))
    os.makedirs(os.path.join(DATA, "img", dia), exist_ok=True)
    with _db_lock, db() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO obs(ts,camera,tipo,evento,rotulo,cena,objetos,textos,recorte,nomes,lido,raciocinio,ms,img)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, cam, tipo, evento, rotulo, json.dumps(cena, ensure_ascii=False),
             json.dumps(objs, ensure_ascii=False), json.dumps(txt, ensure_ascii=False),
             json.dumps({k: v for k, v in recorte.items() if k != "_im"}, ensure_ascii=False) if recorte else None,
             ", ".join(nomes), " | ".join(lidos), d.get("reasoning") or "", ms, dia))
        if not cur.rowcount:
            return None
        oid = cur.lastrowid
        c.execute("INSERT INTO busca(rowid,nomes,lido,cena,raciocinio) VALUES(?,?,?,?,?)",
                  (oid, ", ".join(nomes), " | ".join(lidos), cena_txt, d.get("reasoning") or ""))
    im.save(os.path.join(DATA, "img", dia, f"{oid}.jpg"), "JPEG", quality=72)
    if recorte and recorte.get("_im") is not None:
        recorte["_im"].save(os.path.join(DATA, "img", dia, f"{oid}r.jpg"), "JPEG", quality=80)
    return oid


def ronda(modelo, cam):
    st = _estado[cam]
    im = Image.open(io.BytesIO(http(f"{FRIGATE}/{cam}/latest.jpg?h=480"))).convert("RGB")
    sig, agora = assinatura(im), time.time()
    st["visto"] = agora
    if diferenca(sig, st["sig"]) < DIFF_MIN and agora - st["lido"] < PARADO_MAX_S:
        st["iguais"] += 1
        return
    t = time.time()
    d = modelo.describe(im, fields=["bbox", "score"])
    ms = int((time.time() - t) * 1000)
    grava(cam, "ronda", im, d, ms)
    st.update(sig=sig, lido=agora, iguais=0)
    _stats["leituras"] += 1
    _stats["ms"] = ms


def evento(modelo, ev):
    cam = ev["camera"]
    im = Image.open(io.BytesIO(http(f"{FRIGATE}/events/{ev['id']}/snapshot-clean.webp"))).convert("RGB")
    t = time.time()
    d = modelo.describe(im, fields=["bbox", "score"])
    recorte = None
    box = (ev.get("data") or {}).get("box")
    if box:
        x, y, w, h = box
        W, H, m = im.width, im.height, 0.06
        x0, y0 = max(0, int((x - m) * W)), max(0, int((y - m) * H))
        x1, y1 = min(W, int((x + w + m) * W)), min(H, int((y + h + m) * H))
        if x1 - x0 >= 24 and y1 - y0 >= 24:
            rc = im.crop((x0, y0, x1, y1))
            k = 512 / max(rc.size)
            rc = rc.resize((max(1, int(rc.width * k)), max(1, int(rc.height * k))), Image.LANCZOS)
            dr = modelo.describe(rc, sections=["objects", "text"], fields=["bbox", "score"])
            ro, rt = limpa(dr)
            recorte = {"caixa": [round(v, 4) for v in box], "nomes": sorted({o["n"] for o in ro}),
                       "objetos": ro, "textos": rt, "_im": rc}
    ms = int((time.time() - t) * 1000)
    grava(cam, "evento", im, d, ms, evento=ev["id"], rotulo=ev.get("label"),
          recorte=recorte, ts=ev.get("start_time"))
    _stats["eventos"] += 1


def trabalhador():
    import cactus
    modelo = cactus.Mirage()
    _stats["modelo"] = "pronto"
    while True:
        _, _, tipo, arg = _fila.get()
        try:
            if tipo == "ronda":
                try:
                    ronda(modelo, arg)
                    _estado[arg]["erro"] = None
                finally:
                    _pendentes.discard(arg)
            else:
                evento(modelo, arg)
        except Exception as e:  # um quadro ruim não derruba o serviço
            if tipo == "ronda":
                _estado[arg]["erro"] = repr(e)[:200]
            print("erro", tipo, repr(e)[:300], flush=True)


def poe(prio, tipo, arg):
    global _seq
    _seq += 1
    _fila.put((prio, _seq, tipo, arg))


def agenda_rondas():
    cams, i = list(LENTES), 0
    while True:
        cam = cams[i % len(cams)]
        i += 1
        if cam not in _pendentes:
            _pendentes.add(cam)
            poe(5, "ronda", cam)
        time.sleep(RONDA_S / len(cams))


def vigia_eventos():
    if not EVENTO_ROTULOS:
        return
    desde = time.time() - EVENTOS_ATRAS_H * 3600
    vistos = set()
    while True:
        try:
            q = urllib.parse.urlencode({"cameras": ",".join(LENTES), "labels": EVENTO_ROTULOS,
                                        "after": int(desde), "limit": 100, "has_snapshot": 1})
            evs = json.loads(http(f"{FRIGATE}/events?{q}"))
            with db() as c:
                ja = {r[0] for r in c.execute("SELECT evento FROM obs WHERE evento IS NOT NULL AND ts > ?",
                                              (desde - 86400,))}
            for ev in sorted(evs, key=lambda e: e["start_time"]):
                pronto = ev.get("end_time") or time.time() - ev["start_time"] > 20
                if pronto and ev["id"] not in ja and ev["id"] not in vistos:
                    vistos.add(ev["id"])
                    # evento antigo (retomada depois de uma parada) não passa à frente das rondas
                    poe(1 if time.time() - ev["start_time"] < 600 else 9, "evento", ev)
            desde = max(desde, time.time() - 6 * 3600)
        except Exception as e:
            print("erro eventos", repr(e)[:200], flush=True)
        time.sleep(20)


def faxina():
    while True:
        try:
            corte = time.time() - RETENCAO_DIAS * 86400
            with _db_lock, db() as c:
                ids = [r[0] for r in c.execute("SELECT id FROM obs WHERE ts < ?", (corte,))]
                for i in range(0, len(ids), 500):
                    lote = ids[i:i + 500]
                    m = ",".join("?" * len(lote))
                    c.execute(f"DELETE FROM busca WHERE rowid IN ({m})", lote)
                    c.execute(f"DELETE FROM obs WHERE id IN ({m})", lote)
            dia_corte = time.strftime("%Y-%m-%d", time.gmtime(corte - 3 * 3600))
            base = os.path.join(DATA, "img")
            for d in os.listdir(base):
                if d < dia_corte:
                    p = os.path.join(base, d)
                    for f in os.listdir(p):
                        os.remove(os.path.join(p, f))
                    os.rmdir(p)
        except Exception:
            traceback.print_exc()
        time.sleep(3600)


# ------------------------------------------------------------------ HTTP

def linha(r):
    d = dict(r)
    for k in ("cena", "objetos", "textos", "recorte"):
        d[k] = json.loads(d[k]) if d[k] else None
    d["lente"] = LENTES.get(d["camera"], d["camera"])
    return d


def consulta_fts(q):
    partes = []
    for termo in q.lower().replace('"', " ").split():
        sem = termo.translate(str.maketrans("áàâãéêíóôõúç", "aaaaeeiooouc"))
        # o que a pessoa digitou vale como começo de palavra; a tradução, só a palavra inteira
        alts = [f'"{a}"*' for a in sorted({termo, sem})] + [f'"{a}"' for a in sorted(PT_EN.get(sem, []))]
        partes.append("(" + " OR ".join(alts) + ")")
    return " AND ".join(partes)


def api_busca(p):
    q = (p.get("q") or "").strip()
    onde, args = [], []
    if p.get("camera"):
        onde.append("o.camera = ?"); args.append(p["camera"])
    if p.get("tipo") in ("ronda", "evento"):
        onde.append("o.tipo = ?"); args.append(p["tipo"])
    if p.get("de"):
        onde.append("o.ts >= ?"); args.append(float(p["de"]))
    if p.get("ate"):
        onde.append("o.ts <= ?"); args.append(float(p["ate"]))
    if p.get("texto") == "1":
        onde.append("o.lido <> ''")
    lim, off = min(int(p.get("limit") or 48), 200), int(p.get("offset") or 0)
    with db() as c:
        if q:
            sql = "SELECT o.* FROM busca b JOIN obs o ON o.id = b.rowid WHERE busca MATCH ?"
            args = [consulta_fts(q)] + args
            if onde:
                sql += " AND " + " AND ".join(onde)
        else:
            sql = "SELECT o.* FROM obs o" + (" WHERE " + " AND ".join(onde) if onde else "")
        tot = c.execute(f"SELECT count(*) FROM ({sql})", args).fetchone()[0]
        rows = c.execute(sql + " ORDER BY o.ts DESC LIMIT ? OFFSET ?", args + [lim, off]).fetchall()
    return {"total": tot, "itens": [linha(r) for r in rows], "consulta": consulta_fts(q) if q else None}


def api_agora():
    lentes = []
    with db() as c:
        for cam, nome in LENTES.items():
            r = c.execute("SELECT * FROM obs WHERE camera = ? AND tipo = 'ronda' ORDER BY ts DESC LIMIT 1",
                          (cam,)).fetchone()
            st = _estado[cam]
            lentes.append({"camera": cam, "lente": nome, "ultima": linha(r) if r else None,
                           "visto": st["visto"], "iguais": st["iguais"], "erro": st["erro"]})
        hoje = c.execute("SELECT count(*) FROM obs WHERE ts > ?", (time.time() - 86400,)).fetchone()[0]
        total = c.execute("SELECT count(*), min(ts) FROM obs").fetchone()
    return {"agora": time.time(), "modo": "sombra", "lentes": lentes, "fila": _fila.qsize(),
            "modelo": _stats["modelo"], "ms": _stats["ms"], "leituras_24h": hoje,
            "total": total[0], "desde": total[1], "ronda_s": RONDA_S, "retencao_dias": RETENCAO_DIAS}


def api_resumo(p):
    horas = float(p.get("horas") or 24)
    cont = {}
    with db() as c:
        for r in c.execute("SELECT nomes FROM obs WHERE ts > ? ORDER BY ts DESC LIMIT 20000",
                           (time.time() - horas * 3600,)):
            for n in {x for x in (r[0] or "").split(", ") if x}:
                cont[n] = cont.get(n, 0) + 1
    return {"horas": horas, "nomes": sorted(cont.items(), key=lambda kv: -kv[1])[:40]}


_vivo = {}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def manda(self, corpo, tipo="application/json", cod=200, cache="no-store"):
        if not isinstance(corpo, (bytes, bytearray)):
            corpo = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(cod)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self.manda(open(os.path.join(AQUI, "painel.html"), "rb").read(), "text/html; charset=utf-8")
            if u.path == "/health":
                mortos = [c for c, s in _estado.items() if time.time() - s["visto"] > 5 * RONDA_S + 120]
                ok = _stats["modelo"] == "pronto" and len(mortos) < len(LENTES)
                return self.manda({"ok": ok, "modo": "sombra", "modelo": _stats["modelo"], "sem_leitura": mortos,
                                   "fila": _fila.qsize(), "uptime_s": int(time.time() - _stats["inicio"])},
                                  cod=200 if ok or time.time() - _stats["inicio"] < 300 else 503)
            if u.path == "/api/agora":
                return self.manda(api_agora())
            if u.path == "/api/busca":
                return self.manda(api_busca(p))
            if u.path == "/api/resumo":
                return self.manda(api_resumo(p))
            if u.path.startswith("/vivo/"):
                cam = u.path[6:].removesuffix(".jpg")
                if cam not in LENTES:
                    return self.manda({"erro": "lente"}, cod=404)
                t, b = _vivo.get(cam, (0, b""))
                if time.time() - t > 2:
                    b = http(f"{FRIGATE}/{cam}/latest.jpg?h=480", timeout=10)
                    _vivo[cam] = (time.time(), b)
                return self.manda(b, "image/jpeg")
            if u.path.startswith("/img/"):
                nome = u.path[5:].removesuffix(".jpg")
                oid = nome.rstrip("r")
                if not oid.isdigit():
                    return self.manda({"erro": "id"}, cod=404)
                with db() as c:
                    r = c.execute("SELECT img FROM obs WHERE id = ?", (int(oid),)).fetchone()
                arq = os.path.join(DATA, "img", r["img"], f"{nome}.jpg") if r else ""
                if not r or not os.path.exists(arq):
                    return self.manda({"erro": "sem imagem"}, cod=404)
                return self.manda(open(arq, "rb").read(), "image/jpeg", cache="max-age=86400")
            return self.manda({"erro": "rota"}, cod=404)
        except Exception as e:
            return self.manda({"erro": repr(e)[:300]}, cod=500)


def main():
    init_db()
    for f in (trabalhador, agenda_rondas, vigia_eventos, faxina):
        threading.Thread(target=f, daemon=True, name=f.__name__).start()
    print(f"canteiro-olho (sombra) em :{PORT} — lentes {list(LENTES)}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
