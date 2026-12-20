#!/usr/bin/env python3
"""canteiro-ptz-preset — preset GRAVADO NA CÂMERA para a PT da 2ª iM9 (Dahua RPC2).

Achado de 03/12/2026 (pedido Eduardo): a iM9 é Dahua OEM (protocolo DH-SD1). O ONVIF não tem
preset nem posição, mas o RPC2 aceita ``ptz.start SetPreset/GotoPreset`` — o preset fica na
câmera, não na nuvem do app. Sem leitura de posição (não existe getStatus).

Folga na inclinação: chegando ao preset DE BAIXO a lente para ~40 px (a 480) abaixo; chegando
de cima acerta (7 de 7, ≤ 20 px). Por isso ``casa`` sobe 3 s antes do GotoPreset.

  canteiro-ptz-preset casa [n]        sobe 3 s, GotoPreset n (padrão 1), espera a lente parar
  canteiro-ptz-preset marca-casa [n]  SetPreset n na posição atual

UM login RPC2 por execução, nunca repetido: login recusado = sai com 3 (a iM9 bloqueia a conta
depois de muitos logins seguidos — 03/12/2026). Teto local: no máximo 6 execuções em 10 min.
A recusa sai com o código e a mensagem da câmera (``codigo``, ``mensagem``): 486 "Busy Here"
NÃO é bloqueio de senha — a câmera não abre sessão RPC2 nova (14/12/2026, das 09:20 até ser
reiniciada pelo app às 20:40; o ONVIF seguia movendo). Bloqueio de senha vem com outro código.
Ela também traz em ``resposta`` o que mais a câmera mandou. A saída diz em ``logout`` se a câmera
confirmou a saída da sessão (true) ou o erro; login interrompido no meio também faz logout
(19/12/2026). O objeto do ``ptz.factory.instance`` não tem como ser solto: a câmera não tem
``ptz.destroy`` (InterfaceNotFound) e devolveu o mesmo id 2 nas três chamadas da sessão de teste.
Credenciais: CANTEIRO_PTZ_ENV (padrão /etc/canteiro-ptz2.env: CAM_HOST, CAM_USER, CAM_PASS).
"""
import hashlib
import json
import os
import sys
import time
import urllib.request

ENV = os.environ.get("CANTEIRO_PTZ_ENV", "/etc/canteiro-ptz2.env")
TETO_N, TETO_S = 6, 600
SUBIR_S = 3.0
ESPERA_S = 8.0


def env():
    d = {}
    for linha in open(ENV):
        if "=" in linha and not linha.lstrip().startswith("#"):
            k, v = linha.strip().split("=", 1)
            d[k] = v.strip().strip('"').strip("'")
    return d["CAM_HOST"], d.get("CAM_USER", "admin"), d["CAM_PASS"]


def teto():
    """Não deixa um laço do chamador virar uma enxurrada de logins na câmera."""
    f = "/tmp/canteiro-ptz-preset.%d" % os.getuid()
    agora = time.time()
    try:
        ts = [float(x) for x in open(f).read().split() if agora - float(x) < TETO_S]
    except (OSError, ValueError):
        ts = []
    if len(ts) >= TETO_N:
        sys.exit("teto: %d execuções em %d s — não loga na câmera" % (len(ts), TETO_S))
    ts.append(agora)
    with open(f, "w") as fh:
        fh.write(" ".join("%.0f" % x for x in ts))


OCUPADA = 486   # "Busy Here": a câmera não abre sessão RPC2 nova (não é a senha)


def recusa(etapa, r):
    """Login recusado: diz o que a câmera respondeu e sai com 3 (nunca tenta de novo)."""
    err = r.get("error") or {}
    codigo, msg = err.get("code"), err.get("message") or "sem mensagem"
    motivo = "câmera ocupada, não é a senha" if codigo == OCUPADA else "ver código"
    # o resto da resposta, sem a sessão nem o desafio da senha — pista para o 486
    resto = {k: v for k, v in r.items() if k not in ("session", "id")}
    if isinstance(resto.get("params"), dict):
        resto["params"] = {k: v for k, v in resto["params"].items() if k not in ("random", "realm")}
    print(json.dumps({"ok": False, "erro": "login recusado %s: %s (%s) — %s" % (etapa, msg, codigo, motivo),
                      "etapa": etapa, "codigo": codigo, "mensagem": msg, "ocupada": codigo == OCUPADA,
                      "resposta": resto}, ensure_ascii=False))
    sys.exit(3)


class Rpc:
    def __init__(self, host):
        self.host, self.id, self.sid = host, 0, None

    def call(self, method, params=None, obj=None, url="RPC2"):
        self.id += 1
        body = {"method": method, "params": params or {}, "id": self.id}
        if self.sid:
            body["session"] = self.sid
        if obj is not None:
            body["object"] = obj
        req = urllib.request.Request("http://%s/%s" % (self.host, url), json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def login(self, user, pw):
        r = self.call("global.login", {"userName": user, "password": "", "clientType": "Web3.0"},
                      url="RPC2_Login")
        p = r.get("params") or {}
        if not p.get("random"):
            recusa("antes da senha", r)         # nenhuma sessão aberta: nada a fechar
        self.sid = r.get("session")             # daqui em diante main() faz logout aconteça o que acontecer
        h1 = hashlib.md5(("%s:%s:%s" % (user, p["realm"], pw)).encode()).hexdigest().upper()
        h2 = hashlib.md5(("%s:%s:%s" % (user, p["random"], h1)).encode()).hexdigest().upper()
        r = self.call("global.login", {"userName": user, "password": h2, "clientType": "Web3.0",
                                       "authorityType": p.get("encryption", "Default"),
                                       "passwordType": p.get("encryption", "Default")}, url="RPC2_Login")
        if not r.get("result"):
            recusa("na senha", r)
        self.sid = r.get("session", self.sid)

    def logout(self):
        """True se a câmera confirmou; senão o erro, em texto. None se nenhuma sessão foi aberta."""
        if not self.sid:
            return None
        try:
            r = self.call("global.logout")
        except Exception as exc:  # noqa: BLE001
            return ("%s: %s" % (type(exc).__name__, exc))[:120]
        return True if r.get("result") else json.dumps(r.get("error") or "recusado")[:120]


def main(argv):
    if not argv or argv[0] not in ("casa", "marca-casa"):
        print(__doc__)
        return 2
    n = int(argv[1]) if len(argv) > 1 else 1
    if not 1 <= n <= 25:
        return 2
    teto()
    host, user, pw = env()
    c = Rpc(host)
    t0 = time.monotonic()
    saida = None
    try:
        c.login(user, pw)
        obj = c.call("ptz.factory.instance", {"channel": 0}).get("result")

        def ptz(code, arg2):
            return bool(c.call("ptz.start", {"code": code, "arg1": 0, "arg2": arg2, "arg3": 0}, obj).get("result"))

        if argv[0] == "marca-casa":
            ok = ptz("SetPreset", n)
            out = {"ok": ok, "acao": "marca-casa", "preset": n}
        else:
            subiu = ptz("Up", 4)
            time.sleep(SUBIR_S)
            c.call("ptz.stop", {"code": "Up", "arg1": 0, "arg2": 4, "arg3": 0}, obj)
            time.sleep(0.5)
            ok = ptz("GotoPreset", n)
            if ok:
                time.sleep(ESPERA_S)
            out = {"ok": ok, "acao": "casa", "preset": n, "subiu": subiu}
    finally:
        saida = c.logout()
    out["logout"] = saida
    out["s"] = round(time.monotonic() - t0, 1)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
