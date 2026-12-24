#!/usr/bin/env python3
"""canteiro-painel — live data band shown UNDER the canteiro mosaic (pedido Eduardo 15/11/2026).

The mosaic [fixed lens | PT lens] is 32:9; a TV and most screens are 16:9. This service draws the
missing half: a 1920x540 PNG with five blocks, redrawn every minute —

  NA REDE AGORA       who is on the site Wi-Fi (ara netoverview /api/devices; fixed devices apart)
  PORTÃO              last gate passes by tag (condfy.db in the bnu docker LXC, via bnu-proxmox)
                      (these two share the first column, one above the other — Eduardo 15/11/2026)
  VENCIMENTOS         titles falling due in the next 7 days - 60 days for the ones with no payment
                      scheduled, which come first, item by item - + the ones overdue up to 7 days and
                      still open, each "agendado DD/MM" (a scheduling slip was filed) or "sem
                      agendamento" (sheet tab Financeiro, same spreadsheet as the plan). Under a
                      title FALLING DUE with no payment scheduled: PAGAR / NÃO PAGAR / A CONFERIR
                      and what it is about, up to 3 lines (the "[pagar: …]" mark in Observações).
                      After them, in blue, AGUARDANDO ENTREGA/NF: approved payments with no due
                      date yet (07/12/2026) - supplier, amount, expected delivery or "sem data"
  ENTREGAS            deliveries of the last Diário de Obra (Drive Diario/<date>/diario.json)
  VEÍCULOS NA OBRA    the day's unique vehicles (cars, pickups, vans, trucks), one photo every 5 s,
                      under VENCIMENTOS (30/11/2026) - see the section of the same name
  PLANO DA SEMANA     the week's planned activities (sheet PlanejadoRealizado; with the Diário's
                      status marks when the last Diário is of the same week)

and serves it on HTTP :8557 (/painel.png, /painel.json and /zonas.json - the hover texts of the
/live page - to PAINEL_ALLOW only; /painel.json and /veic.json also to the ARA cockpit,
VEIC_COCKPIT_ALLOW; /health to anyone) to
  - canteiro-mosaico (bnu Frigate LXC 105), which stacks it under the TV output `mosaico-tv`;
  - the /live page (tailscale serve /painel -> 127.0.0.1:8557), which shows it under the video.

Evidence, never state: everything here is read from the sources of record and nothing is written
back. A block whose source fails keeps its last good data and shows its age in amber.

Authoritative copy: scripts/raspberry-pi/bnu-raspberrypi/canteiro-painel/canteiro-painel.py
Live copy:          bnu-raspberrypi:~/canteiro-jobs/canteiro-painel.py (image canteiro-jobs:local,
                    container canteiro-painel — ../docker/canteiro-jobs/compose.yml)
"""
from __future__ import annotations

import base64
import datetime as dt
import http.server
import io
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

TZ = ZoneInfo("America/Sao_Paulo")


def E(k: str, d: str = "") -> str:
    return os.environ.get(k, d).strip()


PORT = int(E("PAINEL_PORT", "8557"))
ALLOW = {s.strip() for s in E("PAINEL_ALLOW", "127.0.0.1,10.1.1.160").split(",") if s.strip()}
# /veiculos/* (the cockpit's Veículos view) also answers these blocks: the globalnet container on this
# Pi reaches us from its docker bridge (03/12/2026).
COCKPIT_PATHS = ("/painel.json", "/veic.json")
VCK_ALLOW = [ipaddress.ip_network(s.strip()) for s in E("VEIC_COCKPIT_ALLOW", "172.16.0.0/12").split(",") if s.strip()]


def _permitido(ip: str, path: str) -> bool:
    if ip in ALLOW:
        return True
    # the ARA cockpit (globalnet, same Pi, docker bridge) reads /veiculos/* and, since 05/12/2026,
    # the two JSON it lays out on its Hoje page: /painel.json and /veic.json (tailnet-only page)
    if "/veiculos/" in path or path.endswith(COCKPIT_PATHS):
        try:
            return any(ipaddress.ip_address(ip) in n for n in VCK_ALLOW)
        except ValueError:
            return False
    return False
STATE_DIR = Path(E("STATE_DIR", "/var/lib/canteiro-painel"))
ARA_NTO_URL = E("ARA_NTO_URL", "http://ara-raspberrypi2:5000")
# ENERGIA E INTERNET card (28/11/2026): the canteiro's power station (ups-monitor), the antenna's
# own view (canteiro-relay-vigia :8796) and, measured HERE, whether Blumenau reaches the canteiro.
ARA_UPS_URL = E("ARA_UPS_URL", "http://ara-raspberrypi2:8795")   # "" = no card
ARA_ANT_URL = E("ARA_ANT_URL", "http://ara-raspberrypi2:8796")
PLANO_H = int(E("PLANO_H", "300"))           # tall band: PLANO DA SEMANA; under it ENERGIA, INTERNET and VEÍCULOS
EI_W = 106                                   # width of the ENERGIA and INTERNET cards
LINK_HOSTS = [h for h in E("LINK_HOSTS", "ara-raspberrypi2:8554,ara-raspberrypi2:8795").split(",") if h]
LINK_EVERY_S = int(E("LINK_EVERY_S", "15"))
LINK_DOWN_N = int(E("LINK_DOWN_N", "2"))     # failed probes in a row = the canteiro is unreachable (30 s)
FIXED = {s.strip().lower() for s in E(
    "FIXED_DEVICE_NAMES", "Roteador Starlink,Câmera do canteiro (iM9),Câmera do canteiro 2 (iM9),ara-raspberrypi,ara-raspberrypi2").split(",")}
PROXMOX_HOST = E("PROXMOX_HOST", "bnu-proxmox")
PROXMOX_USER = E("PROXMOX_USER", "root")
PROXMOX_PW = E("PROXMOX_PW")
CONDFY_LXC = E("CONDFY_LXC", "101")
SHEET_ID = E("SHEET_ID")
SHEET_TAB = E("SHEET_TAB", "PlanejadoRealizado")
GSA_KEYFILE = E("GSA_KEYFILE", "/config/gsa.json")
RCLONE_REMOTE = E("RCLONE_REMOTE", "ceuazul:").rstrip("/")
DIARIO_DIR = E("DIARIO_DIR", "Diario")
RENDER_S = int(E("RENDER_S", "60"))
TTL = {"rede": 60, "tags": int(E("TAGS_S", "60")), "diario": int(E("DIARIO_S", "1800")),
       "plano": int(E("PLANO_S", "1800")), "venc": int(E("VENC_S", "900")), "hoje": 60,
       "ups": 60, "antena": 60}
LISTENER_URL, LISTENER_TOKEN, OBRA_JID = E("LISTENER_URL").rstrip("/"), E("LISTENER_TOKEN"), E("OBRA_CHAT_JID")
# Supplier-on-the-network notice (pedido Eduardo 15/11/2026): the first time a TAG shows up on the
# site Wi-Fi in the day, one WhatsApp message. off = never send; teste = to TEST_JID (Casa
# SmokeTests); live = to the obra group (OBRA_CHAT_JID, "Cenci Céu Azul Casa-Hangar").
REDE_AVISO = E("REDE_AVISO", "off").lower()
REDE_AVISO_FORA = {t.strip().lower() for t in E("REDE_AVISO_FORA", "Eduardo,Jorge,Ênio,Ariane").split(",") if t.strip()}
WAHA_URL, WAHA_KEY, WAHA_SESSION, TEST_JID = E("WAHA_URL").rstrip("/"), E("WAHA_KEY"), E("WAHA_SESSION", "default"), E("TEST_JID")
# supplier VEHICLE notice (pedido Eduardo 03/12/2026: "da mesma maneira que mandamos quando um fornecedor
# entra no wifi"): the camera recognised a V-NNN whose company is confirmed in the cadastro -> one message
# with the photo, sharing the day's list with the Wi-Fi notice (one notice per company per day).
VEIC_AVISO = E("VEIC_AVISO", REDE_AVISO).lower()                 # off | teste | live (default: as REDE_AVISO)
VEIC_AVISO_FORA = {t.strip().lower() for t in E("VEIC_AVISO_FORA", "Ariane,Arquipolis,EBC,Condomínio").split(",") if t.strip()}
VEIC_AVISO_P = float(E("VEIC_AVISO_P", "0.7"))                   # gallery confidence, the same as the card (0.85 until 03/12 19:10 — Eduardo)
VEIC_AVISO_MAX_S = int(E("VEIC_AVISO_MAX_S", "900"))             # only a recognition of the last 15 min
# ...and every car of the card that does NOT go to the obra group goes to SmokeTests (pedido Eduardo
# 03/12/2026: "send to the smoketest group the vehicles that are not identified"): a visit without
# identification, a V-NNN without a confirmed company, a company in VEIC_AVISO_FORA. One message per
# card item per day, with its photo.
VEIC_SMOKE = E("VEIC_SMOKE", "1") == "1"
VEIC_SMOKE_MAX = int(E("VEIC_SMOKE_MAX", "5"))                   # at most this many per refresh (no flood)
AVISO_LOCK = threading.Lock()                                    # rede-hoje.json: network + vehicle threads
HOJE_DIA = E("PAINEL_HOJE")            # YYYY-MM-DD: read that day's trucks instead of today's (tests)
DIARIO_N = int(E("DIARIO_N", "3"))     # diaries read: the newest is "the" Diário, the others only list what was concluded
HOJE_CONF = int(E("HOJE_CONF", "60"))  # below this Claudinho's answer is "provável" and gives no automatic baixa
VEREDICTOS = E("VEREDICTOS", "1") == "1"  # read the group's confirmations from the listener (/veredictos)
CORRECOES = E("CORRECOES", "1") == "1"    # read what Eduardo said in the cockpit a vehicle was (/correcoes, 07/12/2026)
FIN_TAB = E("FIN_TAB", "Financeiro")
VENC_DIAS = int(E("VENC_DIAS", "7"))      # titles due from today to today + N days…
# A title with NO payment scheduled shows from further away (pedido Eduardo 28/11/2026): Jorge
# schedules the DDA boletos about three weeks before they fall due (median 22 days in the slips he
# posted 16-27/11/2026), so inside 7 days nearly every boleto was already scheduled and the
# pay-or-not guidance came too late. Scheduled titles keep the VENC_DIAS window.
# The window ahead for them is 60 days (pedido Eduardo 28/11/2026, same day: 30 days first, then no
# limit - which filled the card with the monthly parcels of the whole next year - then 60).
# VENC_DIAS_ABERTO=0 = no limit.
VENC_DIAS_ABERTO = int(E("VENC_DIAS_ABERTO", "60"))
if VENC_DIAS_ABERTO:
    VENC_DIAS_ABERTO = max(VENC_DIAS, VENC_DIAS_ABERTO)
VENC_ATRAS = int(E("VENC_ATRAS", "7"))
# Retention guias issued by the accountant (Fator) - rows whose Parcela is ISS/INSS/IRRF/... - stay
# OUT of the card (pedido Eduardo 28/11/2026): they are paid together, in single guias that gather
# several debits, with no way to tell here what each payment covered - listed one by one they only
# looked like open titles. VENC_GUIAS=1 brings them back. Public fees (e.g. the CBMSC fee) are not
# retention guias and stay.
VENC_GUIAS = E("VENC_GUIAS", "0") == "1"
# A title whose payment is already SCHEDULED stays out of the card too (pedido Eduardo 28/11/2026:
# "they deserve no attention, they were already dealt with") - falling due or overdue waiting for
# the bank statement. VENC_AGENDADOS=1 brings them back (then VENC_DIAS is their window).
VENC_AGENDADOS = E("VENC_AGENDADOS", "0") == "1"    # …plus the ones that fell due in the last N days and are still open

# 1920x720 under the three-lens mosaic since 2026-11-28 (PAINEL_H=720 in the compose file): the
# mosaic row is 1920x360 on a 16:9 screen, the band takes the rest. 540 = the two-lens layout.
W, H = 1920, int(E("PAINEL_H", "540"))
BG, CARD, LINE = (14, 17, 22), (24, 29, 37), (44, 52, 64)
FG, DIM, AMBER, GREEN, RED, BLUE = (236, 239, 244), (150, 160, 175), (236, 172, 60), (96, 200, 120), (232, 96, 96), (110, 170, 240)
GF = "/usr/share/fonts/truetype/google/"
F_HEAD = GF + "BarlowCondensed-Bold.ttf"
F_SEMI = GF + "BarlowCondensed-SemiBold.ttf"
F_BODY = GF + "SourceSans3[wght].ttf"
F_FALL = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

MONTHS_PT = {"janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
             "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
WD_PT = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(TZ):%d/%m %H:%M:%S}] {msg}", flush=True)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    for p in (path, F_FALL):
        try:
            f = ImageFont.truetype(p, size)
            if "[wght]" in p:          # variable font: default instance is too thin for a TV
                f.set_variation_by_axes([560])
            return f
        except OSError:
            continue
    return ImageFont.load_default()


# ------------------------------------------------------------------ sources
def src_rede() -> dict:
    with urllib.request.urlopen(ARA_NTO_URL + "/api/devices", timeout=15) as r:
        devs = json.loads(r.read().decode())
    if isinstance(devs, dict):
        devs = devs.get("devices", [])
    pessoas, saidas = [], []
    fixos: dict[str, bool] = {}    # fixed device (by MAC) -> online; one device may hold two IP rows
    agora = time.time()
    meia_noite = dt.datetime.combine(dt.datetime.now(TZ).date(), dt.time(), TZ).timestamp()
    novos: dict[str, dict] = {}    # people's devices seen today in THIS answer
    for d in devs:
        name = (d.get("display_name") or d.get("nickname") or d.get("hostname") or d.get("ip") or "?").strip()
        fixed = name.lower() in FIXED
        since = _utc(d.get("last_status_change_utc"))
        if fixed:
            k = (d.get("mac") or name).lower()
            fixos[k] = fixos.get(k, False) or bool(d.get("online"))
        elif d.get("online"):
            pessoas.append({"nome": name, "desde": since})
        elif since:
            saidas.append({"nome": name, "saiu": since})
        if not fixed:
            # the tag is what the nickname carries in its last parentheses: "moto-g14 (Ariane)"
            visto = agora if d.get("online") else (_utc(d.get("last_seen_utc")) or 0)
            if visto >= meia_noite:
                novos[(d.get("mac") or name).lower()] = {"nome": name, "ts": visto, "on": bool(d.get("online"))}
    fixos_on, fixos_total = sum(fixos.values()), len(fixos)
    pessoas.sort(key=lambda x: x["desde"] or 0)
    saidas.sort(key=lambda x: -x["saiu"])
    # netoverview drops an offline device from /api/devices once it is more than 30 days old
    # (most of the crew, since 2026-11), so "seen today / in the last hour" cannot come from one
    # answer: the panel sees every device while it is online (one read a minute) and keeps the
    # day's list itself.
    vistos = _rede_hoje(dt.datetime.now(TZ).date().isoformat(), novos)
    try:
        _avisar_rede(dt.datetime.now(TZ), novos)
    except Exception as ex:  # noqa: BLE001 — a notice that fails must never take the card down
        log(f"aviso rede: {ex.__class__.__name__}: {ex}")
    tags: dict[str, bool] = {}     # tag -> seen in the last hour (else: earlier today)
    sem_tag = hora = 0
    for v in vistos.values():
        na_hora = agora - v["ts"] <= 3600
        hora += na_hora
        tg = re.search(r"\(([^()]+)\)\s*$", v["nome"])
        if tg:
            tags[tg.group(1).strip()] = tags.get(tg.group(1).strip(), False) or na_hora
        else:
            sem_tag += 1
    # the day's unique devices (count shown next to "N agora"; the list itself only in /painel.json)
    unicos = sorted(({"nome": re.sub(r"\s*\([^()]+\)\s*$", "", v["nome"]) or v["nome"], "tag": _tag(v["nome"]),
                      "ts": v["ts"], "t0": v.get("t0") or v["ts"], "on": agora - v["ts"] <= 3600} for v in vistos.values()),
                    key=lambda u: (not u["tag"], u["tag"].lower(), not u["on"], u["nome"].lower()))
    return {"pessoas": pessoas, "fixos_on": fixos_on, "fixos_total": fixos_total, "saidas": saidas[:4], "hora": hora,
            "unicos": unicos,
            "serie": _rede_serie(dt.datetime.now(TZ), hora),
            "tags": [{"tag": k, "on": v} for k, v in sorted(tags.items(), key=lambda kv: (not kv[1], kv[0].lower()))],
            "sem_tag": sem_tag}


def _rede_hoje(dia: str, novos: dict[str, dict]) -> dict[str, dict]:
    """The people's devices seen on the site Wi-Fi today: {mac: {nome, ts of the last sighting}},
    kept in STATE_DIR so that a restart of the container does not forget the morning."""
    with AVISO_LOCK:
        return _rede_hoje_grava(dia, novos)


def _rede_hoje_grava(dia: str, novos: dict[str, dict]) -> dict[str, dict]:
    f = STATE_DIR / "rede-hoje.json"
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    vistos = st.get("vistos", {}) if st.get("dia") == dia else {}
    for k, v in novos.items():
        if v["ts"] >= vistos.get(k, {}).get("ts", 0):
            vistos[k] = dict(v, t0=vistos.get(k, {}).get("t0") or v["ts"])   # t0 = first sighting of the day
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"dia": dia, "vistos": vistos,
                                   "avisados": st.get("avisados", []) if st.get("dia") == dia else []},
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
    except OSError as ex:
        log(f"rede-hoje: {ex}")
    return vistos


SERIE_H = (0, 24)   # the chart's X axis: the whole day, 00:00-24:00 (pedido Eduardo 23/11/2026; was 07:00-18:00)


def _rede_serie(agora: dt.datetime, hora: int) -> list[list[int]]:
    """The day's curve of "devices in the last hour": one point per 5 minutes ([minute of the
    day, count]), kept in STATE_DIR/rede-serie.json. It starts when the container first reads
    the network that day - there is no backfill."""
    f = STATE_DIR / "rede-serie.json"
    dia = agora.date().isoformat()
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    pts = st.get("pts", {}) if st.get("dia") == dia else {}
    m = agora.hour * 60 + agora.minute
    if SERIE_H[0] * 60 <= m <= SERIE_H[1] * 60:
        pts[str(m - m % 5)] = hora
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"dia": dia, "pts": pts}), encoding="utf-8")
            tmp.replace(f)
        except OSError as ex:
            log(f"rede-serie: {ex}")
    return sorted([int(k), int(v)] for k, v in pts.items())


def _tag(nome: str) -> str:
    m = re.search(r"\(([^()]+)\)\s*$", nome)
    return m.group(1).strip() if m else ""


def aviso_texto(tag: str, hora: str, n: int) -> str:
    return (f"\U0001F4F6 *{tag} no canteiro* — {hora}\n"
            f"_Aviso automático · {'aparelho' if n == 1 else f'{n} aparelhos'} da {tag} na rede Wi-Fi da obra_")


def _avisar_rede(agora: dt.datetime, novos: dict[str, dict]) -> list[str]:
    """One message per tag per day, when one of its devices is ONLINE now and the tag was not
    announced today. Tags in REDE_AVISO_FORA (owners, manager) never announce. The list of the
    day lives next to the sightings (rede-hoje.json), so a restart does not repeat a notice;
    a notice that could not be sent is tried again on the next read."""
    if REDE_AVISO not in ("teste", "live"):
        return []
    chat = TEST_JID if REDE_AVISO == "teste" else OBRA_JID
    if not (WAHA_URL and WAHA_KEY and chat):
        raise RuntimeError("WAHA_URL / WAHA_KEY / chat not set")
    with AVISO_LOCK:
        return _avisar_rede_envia(agora, novos, chat)


def _avisar_rede_envia(agora: dt.datetime, novos: dict[str, dict], chat: str) -> list[str]:
    f = STATE_DIR / "rede-hoje.json"
    st = json.loads(f.read_text(encoding="utf-8"))
    if st.get("dia") != agora.date().isoformat():
        return []
    presentes: dict[str, int] = {}
    for v in novos.values():
        t = _tag(v["nome"])
        if t and v.get("on") and t.lower() not in REDE_AVISO_FORA:
            presentes[t] = presentes.get(t, 0) + 1
    enviados = []
    for t, n in sorted(presentes.items()):
        if t.lower() in {a.lower() for a in st.get("avisados", [])}:   # also announced by the camera
            continue
        body = json.dumps({"session": WAHA_SESSION, "chatId": chat, "text": aviso_texto(t, f"{agora:%H:%M}", n)}).encode()
        req = urllib.request.Request(f"{WAHA_URL}/api/sendText", data=body,
                                     headers={"Content-Type": "application/json", "X-Api-Key": WAHA_KEY})
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
        st.setdefault("avisados", []).append(t)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
        enviados.append(t)
        log(f"aviso rede ({REDE_AVISO}): {t} {agora:%H:%M}")
    return enviados


def _utc(s: str | None) -> float | None:
    if not s:
        return None
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.timezone.utc)
        return t.timestamp()
    except ValueError:
        return None


CONDFY_QUERY = """
import sqlite3, json
c = sqlite3.connect("file:/data/condfy.db?mode=ro", uri=True)
rows = [dict(zip(("ts_local","person","gate","method"), r)) for r in c.execute(
    "select ts_local, person, gate, method from events order by ts_utc desc limit 12")]
print("TAGS_JSON=" + json.dumps(rows, ensure_ascii=False))
"""


def src_tags() -> dict:
    """Last gate passes: bnu-proxmox -> pct exec <LXC> -> docker exec condfy-bridge (same path the Diário uses)."""
    if not PROXMOX_PW:
        raise RuntimeError("PROXMOX_PW not set")
    import paramiko  # noqa: WPS433
    b64 = base64.b64encode(CONDFY_QUERY.encode()).decode()
    cmd = (f"pct exec {CONDFY_LXC} -- docker exec condfy-bridge python3 -c "
           f"\"import base64;exec(base64.b64decode('{b64}').decode())\"")
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(PROXMOX_HOST, username=PROXMOX_USER, password=PROXMOX_PW, timeout=30,
                allow_agent=False, look_for_keys=False)
    try:
        _, out, err = cli.exec_command(cmd, timeout=60)
        txt, e = out.read().decode(), err.read().decode()
    finally:
        cli.close()
    line = next((ln for ln in txt.splitlines() if ln.startswith("TAGS_JSON=")), None)
    if line is None:
        raise RuntimeError(f"no TAGS_JSON; stderr: {e.strip()[-120:]}")
    return {"eventos": json.loads(line[len("TAGS_JSON="):])}


def src_diario() -> dict:
    """Newest Diario/<date>/diario.json on the Drive (the public copy — no `equipe`)."""
    env = dict(os.environ)
    r = subprocess.run(["rclone", "lsf", "--dirs-only", f"{RCLONE_REMOTE}/{DIARIO_DIR}/"],
                       capture_output=True, text=True, timeout=120, env=env)
    if r.returncode:
        raise RuntimeError("rclone lsf: " + r.stderr.strip()[-120:])
    days = sorted(d.strip("/") for d in r.stdout.split() if re.fullmatch(r"\d{4}-\d{2}-\d{2}/", d))
    achados: list[dict] = []
    for day in reversed(days[-8:]):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "diario.json"
            g = subprocess.run(["rclone", "copyto", f"{RCLONE_REMOTE}/{DIARIO_DIR}/{day}/diario.json", str(dest)],
                               capture_output=True, text=True, timeout=120, env=env)
            if g.returncode == 0 and dest.exists():
                j = json.loads(dest.read_text(encoding="utf-8"))
                achados.append({"date": day, "week": j.get("week"),
                                "entregas": [{k: _plain(e.get(k)) for k in ("contrato", "o_que", "previsto", "status", "status_label")}
                                             for e in (j.get("entregas") or [])],
                                "plano": [{k: _plain(p.get(k)) for k in ("item", "status", "status_label")}
                                          for p in (j.get("plano") or [])]})
        if len(achados) >= DIARIO_N:
            break
    if not achados:
        raise RuntimeError("no diario.json in the last 8 day folders")
    return dict(achados[0], anteriores=[{"date": a["date"], "entregas": a["entregas"]} for a in achados[1:]])


def _plain(v) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(v or ""))).strip()


def _grade_plano(gc, sheet_id: str, tab: str) -> list[list[dict]]:
    """The PlanejadoRealizado tab WITH its formatting: rows of cells {"v": text, "itens": [{"t", "x"}]}.
    `x` = the line is struck through. Ênio copies the plan into "Realizado" and strikes the lines that
    were NOT executed (the struck lines of week 19 are back in the plan of week 20) - a plain
    get_all_values() returns the text only and every struck line read as done (until 2026-11-15)."""
    meta = gc.open_by_key(sheet_id).fetch_sheet_metadata(params={
        "ranges": [f"'{tab}'!A1:D200"], "includeGridData": "true",
        "fields": "sheets.data.rowData.values(formattedValue,effectiveFormat.textFormat.strikethrough,"
                  "textFormatRuns(startIndex,format.strikethrough))"})
    out = []
    for r in meta["sheets"][0]["data"][0].get("rowData", []):
        cells = []
        for c in r.get("values", []):
            txt = c.get("formattedValue", "") or ""
            base = bool(c.get("effectiveFormat", {}).get("textFormat", {}).get("strikethrough"))
            runs = c.get("textFormatRuns") or []
            if runs:
                risc = [False] * len(txt)
                for i, run in enumerate(runs):
                    a = run.get("startIndex", 0)
                    b = runs[i + 1].get("startIndex", len(txt)) if i + 1 < len(runs) else len(txt)
                    if run.get("format", {}).get("strikethrough"):
                        risc[a:b] = [True] * (min(b, len(txt)) - a)
            else:
                risc = [base] * len(txt)
            itens, pos = [], 0
            for ln in txt.split("\n"):
                marcas = [risc[pos + i] for i, ch in enumerate(ln) if not ch.isspace() and ch not in "-–•*"]
                limpo = re.sub(r"^[\s\-–•*\d.)]+", "", ln).strip()
                if limpo:
                    itens.append({"t": limpo, "x": bool(marcas) and sum(marcas) * 2 > len(marcas)})
                pos += len(ln) + 1
            cells.append({"v": txt, "itens": itens})
        out.append(cells)
    return out


def src_plano() -> dict:
    """PlanejadoRealizado row whose range contains today (same parsing as canteiro-diario.collect_plan)."""
    if not SHEET_ID or not Path(GSA_KEYFILE).exists():
        raise RuntimeError("sheet not configured")
    import gspread  # noqa: WPS433
    grade = _grade_plano(gspread.service_account(filename=GSA_KEYFILE), SHEET_ID, SHEET_TAB)
    rows = [[c["v"] for c in g] for g in grade]
    today = dt.datetime.now(TZ).date().isoformat()
    year, prev_month, weeks = 2026, 0, []
    for g, r in list(zip(grade, rows))[2:]:
        if len(r) < 2 or not r[0].strip().isdigit():
            continue
        m = re.match(r"\s*(\d+)\s+(\w+)\s*-\s*(\d+)\s+(\w+)", r[1].strip(), re.I)
        if not m:
            continue
        d1, m1, d2, m2 = int(m.group(1)), MONTHS_PT.get(m.group(2).lower(), 0), int(m.group(3)), MONTHS_PT.get(m.group(4).lower(), 0)
        if not m1 or not m2:
            continue
        real = g[3]["itens"] if len(g) > 3 else []
        if m1 < prev_month:
            year += 1
        prev_month = m1
        y2 = year + 1 if m2 < m1 else year
        weeks.append({"week": int(r[0]), "range": r[1].strip(), "start": dt.date(year, m1, d1).isoformat(),
                      "end": dt.date(y2, m2, d2).isoformat(), "planned": r[2] if len(r) > 2 else "", "real": real})
    for i, w in enumerate(weeks):
        if w["start"] <= today <= w["end"]:
            nxt = weeks[i + 1] if i + 1 < len(weeks) and weeks[i + 1]["planned"].strip() else None
            return {"week": w["week"], "range": w["range"], "itens": _itens(w["planned"]), "real": w["real"],
                    "proxima": ({"week": nxt["week"], "range": nxt["range"], "itens": _itens(nxt["planned"])} if nxt else None)}
    raise RuntimeError("no week row contains today")


def _itens(txt: str) -> list[str]:
    out = []
    for ln in re.split(r"[\n;]+", txt or ""):
        ln = re.sub(r"^[\s\-–•*\d.)]+", "", ln).strip()
        if ln:
            out.append(ln)
    return out


TAX_RE = re.compile(r"^\s*(ISS|INSS|IRRF|PIS|COFINS|CSLL|CSRF)\b", re.I)
VENC_RE = re.compile(r"venc(?:imento|e|\.)?\s*(?:normal\s*|em\s*|:\s*)?(\d{2})/(\d{2})(?:/(\d{4}))?", re.I)
BR_DATE = re.compile(r"^\s*(\d{2})/(\d{2})/(\d{4})\s*$")
# Payment guidance written by the /atualiza scrutiny at the start of Observações (W), pedido Eduardo
# 24/11/2026: "[pagar: sim — até seg 30/11 · taxa dos Bombeiros …]" / "[pagar: não — motivo]" /
# "[pagar: aguardando — boleto ainda não chegou …]" (nothing to check yet, regra Eduardo 30/11/2026).
# No mark = nobody checked the title yet ("A CONFERIR"); home-ara scripts/pendencias.py lists those
# to every /atualiza round.
PAGAR_RE = re.compile(r"\[\s*pagar\s*:\s*(sim|n[ãa]o|aguardando)\b[\s—–\-:·,;]*([^\]]*)\]", re.I)


def pagar_marca(obs: str) -> tuple[str, str, str]:
    """Observações -> (pagar: "sim" | "nao" | "aguardando" | "", the mark's text, the note without the mark)."""
    m = PAGAR_RE.search(obs or "")
    if not m:
        return "", "", " ".join((obs or "").split())
    resto = (obs[:m.start()] + " " + obs[m.end():]).strip(" |\n\t")
    v = m.group(1).lower()
    return ({"sim": "sim", "aguardando": "aguardando"}.get(v, "nao"), " ".join(m.group(2).split()),
            " ".join(resto.split()))


def dia_util(d: dt.date) -> dt.date:
    """A due date on a weekend is payable on the next working day (regra Eduardo 24/11/2026).
    Holidays are not known here - the scrutiny writes the real deadline in the mark's text."""
    return d + dt.timedelta(days={5: 2, 6: 1}.get(d.weekday(), 0))
# Financeiro tab, 0-based columns (layout v7 — home-ara finance/sheets_client.py FIELD)
FC = {"id": 0, "fornecedor": 3, "descricao": 5, "parcela": 9, "data_nf": 10, "numero": 11, "valor_nf": 14,
      "pagamento": 19, "pago": 20, "obs": 22}

# An approved payment with NO due date yet (pedido Eduardo 07/12/2026, CON-092 Tupi Guarani: the
# supplier's Pix code was in T, the scrutiny said "wait for the delivery and the NF-e", and the title
# showed up nowhere because the loop below skipped every row without a due date). A row with no due
# date whose Observações carry the mark "[pagar: aguardando — …]" or "[pagar: sim — …]" is listed in
# `aguardando` - its own kind, "aguardando entrega/NF": never overdue, never "pagar", after the dated
# titles. A row without the mark stays out (contract parcels "por medição" / "na entrega" would flood
# the card); home-ara scripts/pendencias.py lists those with a payment code in T for the round to mark.
# Expected date (21/12/2026, pedido Eduardo): the first still-open delivery of the same contract in the
# last Diário WINS - the Diário is rewritten every night from the group and follows each reschedule;
# the "entrega / prevista / chega DD/MM" written in the mark (then the note) is only the fallback when
# the Diário has no open delivery for that contract. Until then the mark won: CON-092 Tupi Guarani was
# marked on 07/12 with "entrega qua 16/12", the delivery moved to 17/12 and then to 11/01/2027 (Diário
# "remarcada 11/01") and the card showed "entrega qua 16/12 · aguardando NF" right next to FORNECEDORES
# NA OBRA saying 11/01. The date is shown once, in front of the line: the mark's own date segments are
# taken out of the text drawn (`sem_data`), and when the mark disagrees with the Diário the row carries
# `previsto_marca` (+ `previsto_conflito`) in /painel.json - home-ara scripts/pendencias.py asks the
# round to rewrite such a mark.
PREVISTO_RE = re.compile(r"(?:entrega|entregue|previst[oa]|chega(?:da)?|despacho)\D{0,14}?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?",
                         re.I)
VALOR_RE = re.compile(r"R\$\s*([\d.]+,\d{2})")


def pix_valor(code: str) -> float:
    """The amount (EMV tag 54) of a Pix "copia e cola" BR Code; 0.0 when there is none."""
    code, i = (code or "").strip(), 0
    if not code.startswith("000201"):
        return 0.0
    while i + 4 <= len(code):
        tag, n = code[i:i + 2], code[i + 2:i + 4]
        if not n.isdigit():
            return 0.0
        val = code[i + 4:i + 4 + int(n)]
        if tag == "54":
            try:
                return float(val)
            except ValueError:
                return 0.0
        i += 4 + int(n)
    return 0.0


def previsto_de(textos: list[str], hoje: dt.date) -> dt.date | None:
    """The first "entrega 16/12"-like date of the texts, in the year that puts it nearest today."""
    for t in textos:
        m = PREVISTO_RE.search(t or "")
        if not m:
            continue
        d, mth = int(m.group(1)), int(m.group(2))
        try:
            if m.group(3):
                y = int(m.group(3))
                return dt.date(y + 2000 if y < 100 else y, mth, d)
            cands = [dt.date(hoje.year + k, mth, d) for k in (-1, 0, 1)]
        except ValueError:
            continue
        return min(cands, key=lambda c: abs((c - hoje).days))
    return None


def previsto_diario(cid: str, dj: dict | None, hoje: dt.date) -> tuple[bool, dt.date | None]:
    """(the last Diário has an open delivery of contract `cid`, its expected date or None when the
    Diário says "a definir" / gives no date). The first open delivery of the contract counts."""
    for e in (dj or {}).get("entregas") or []:
        m = re.search(r"CON-0*(\d+[A-Z]?)", e.get("contrato") or "")
        if not m or m.group(1).lstrip("0") != cid.lstrip("0") or e.get("status") == "ok":
            continue
        mp = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", e.get("previsto") or "")
        return True, (previsto_de([f"entrega {mp.group(0)}"], hoje) if mp else None)
    return False, None


def sem_data(txt: str) -> str:
    """The mark's text without its " · "-separated date segments ("entrega qua 16/12"): the card
    draws the expected date once, in front of the line, from the Diário when it has one."""
    partes = [p for p in (txt or "").split(" · ") if not PREVISTO_RE.search(p)]
    return " · ".join(partes)


def _money(s: str) -> float:
    """Sheet currency as displayed ("R$3,391.50" or "R$ 3.391,50") -> float; 0.0 when not a number."""
    s = re.sub(r"[^\d,.\-]", "", s or "")
    if not s or s in "-.,":
        return 0.0
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if len(s) - s.rfind(",") == 3 else s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _vendor(s: str) -> str:
    skip = {"de", "da", "do", "das", "dos", "e", "ltda", "s/a", "sa", "epp", "me", "eireli", "-", "ind", "com", "imp",
            "exp", "industria", "indústria", "comercio", "comércio", "importacao", "exportacao", "empreiteira",
            "mao", "mão", "obra", "obras", "municipio", "município", "prefeitura"}
    out = []
    for w in re.split(r"[\s\-]+", s.strip()):
        k = w.lower().strip(".,")
        if not k or k in skip:
            continue
        out.append(w.upper() if len(w) <= 4 else w.capitalize())
        if len(out) == 2:
            break
    return " ".join(out) or (s.strip()[:24] or "?")


def src_venc() -> dict:
    """Titles falling due, from the Financeiro tab (same spreadsheet as the plan). Read-only.

    A row is OPEN while Pago (U) does not start with "Sim" ("Sim" is Jorge's, "Sim (IA), date" the
    ingest's). "Agend. (IA), DD/MM/YYYY" there = a scheduling slip was filed: scheduled, not paid.
    Retention guias (Parcela = ISS/INSS/IRRF…) are left out unless VENC_GUIAS=1 - only counted, in
    "guias_fora_n" / "guias_fora_total". Due date: such a guia or a parcel without NF number carries it
    in the Data column (K); an invoiced row carries the NF date in K and its boleto's due date in
    Observações ("venc. DD/MM/AAAA") — an invoiced row with no such note is skipped rather than
    guessed. Each title also carries the payment guidance of its Observações ("pagar", "desc" -
    pagar_marca) and the rest of that note ("obs", the hover text of the /live page)."""
    if not SHEET_ID or not Path(GSA_KEYFILE).exists():
        raise RuntimeError("sheet not configured")
    import gspread  # noqa: WPS433
    rows = gspread.service_account(filename=GSA_KEYFILE).open_by_key(SHEET_ID).worksheet(FIN_TAB).get_all_values()
    hoje = dt.datetime.now(TZ).date()
    lo, hi = hoje - dt.timedelta(days=VENC_ATRAS), hoje + dt.timedelta(days=VENC_DIAS)
    hi_aberto = hoje + dt.timedelta(days=VENC_DIAS_ABERTO) if VENC_DIAS_ABERTO else dt.date.max
    cid, forn, tit, antigos_n, antigos_total = "", "", [], 0, 0.0
    antigos: list[dict] = []
    espera: list[dict] = []
    dj = (CACHE.get("diario") or {}).get("data")
    guias_n, guias_total = 0, 0.0
    agend_n, agend_total = 0, 0.0
    for r in rows[2:]:
        r = r + [""] * (FC["obs"] + 1 - len(r))
        if r[FC["id"]].strip():
            cid, forn = r[FC["id"]].strip(), r[FC["fornecedor"]].strip()
        pago, parcela, obs = r[FC["pago"]].strip(), r[FC["parcela"]].strip(), r[FC["obs"]]
        if pago.lower().startswith("sim"):
            continue
        valor = _money(r[FC["valor_nf"]])
        if valor < 0 or (r[FC["valor_nf"]].strip() and valor == 0):
            continue                      # credit notes and zeroed (cancelled) rows
        if pago.lower().startswith("agend") and not VENC_AGENDADOS:
            agend_n += 1
            agend_total += valor
            continue                      # already scheduled: not in the card (nor in the old ones), counted in the JSON
        tax = bool(TAX_RE.match(parcela))
        if tax and not VENC_GUIAS:
            guias_n += 1
            guias_total += valor
            continue                      # Fator's retention guias: not in the card, counted in the JSON
        venc = None
        mk = BR_DATE.match(r[FC["data_nf"]])
        mo = VENC_RE.search(obs)
        if tax or not r[FC["numero"]].strip():
            if mk:
                venc = dt.date(int(mk.group(3)), int(mk.group(2)), int(mk.group(1)))
        elif mo:
            year = int(mo.group(3)) if mo.group(3) else (int(mk.group(3)) if mk else hoje.year)
            venc = dt.date(year, int(mo.group(2)), int(mo.group(1)))
            if mk and not mo.group(3) and venc < dt.date(int(mk.group(3)), int(mk.group(2)), int(mk.group(1))):
                venc = venc.replace(year=year + 1)
        if venc is None:
            pagar, desc, nota = pagar_marca(obs)
            if pagar in ("sim", "aguardando"):           # an approved payment still without a due date
                v = valor or pix_valor(r[FC["pagamento"]])
                if not v:
                    mv = VALOR_RE.search(desc) or VALOR_RE.search(nota)
                    v = _money(mv.group(1)) if mv else 0.0
                marca = previsto_de([desc, nota], hoje)
                no_diario, prev = previsto_diario(cid, dj, hoje)
                if no_diario:
                    fonte = "diário" if prev else "diário (a definir)"
                else:
                    prev, fonte = marca, ("observação" if marca else "")
                num = r[FC["numero"]].strip().lstrip("0")
                espera.append({"quem": _vendor(forn), "contrato": cid,
                               "o_que": ("NF " + num if num else "parcela " + parcela if parcela else "pedido"),
                               "descricao": " ".join(r[FC["descricao"]].split())[:160], "valor": round(v, 2),
                               "previsto": prev.isoformat() if prev else None, "previsto_fonte": fonte,
                               "previsto_marca": marca.isoformat() if marca else None,
                               "previsto_conflito": bool(no_diario and marca and marca != prev),
                               "pagar": pagar, "desc": desc, "desc_card": sem_data(desc), "obs": nota,
                               "pix": r[FC["pagamento"]].strip().startswith("000201"),
                               "codigo": bool(r[FC["pagamento"]].strip())})
            continue
        if not valor:
            mv = re.search(r"R\$\s*([\d.]+,\d{2})", obs)
            valor = _money(mv.group(1)) if mv else 0.0
        if venc < lo:
            antigos_n += 1
            antigos_total += valor
            num = r[FC["numero"]].strip().lstrip("0")
            antigos.append({"venc": venc.isoformat(), "quem": _vendor(forn), "valor": round(valor, 2),
                            "o_que": parcela if tax else ("NF " + num if num else "parcela " + parcela if parcela else "parcela"),
                            "agendado": pago.lower().startswith("agend")})
            continue
        ag = ""
        if pago.lower().startswith("agend"):
            ma = re.search(r"(\d{2}/\d{2})/\d{4}", pago)
            ag = ma.group(1) if ma else "sim"
        if venc > (hi if ag else hi_aberto):
            continue                      # scheduled: VENC_DIAS ahead; not scheduled: VENC_DIAS_ABERTO (0 = no limit)
        if tax:
            o_que = parcela
        elif r[FC["numero"]].strip():
            o_que = "NF " + r[FC["numero"]].strip().lstrip("0")
        else:
            o_que = "parcela " + parcela if parcela else "parcela"
        pagar, desc, nota = pagar_marca(obs)
        tit.append({"venc": venc.isoformat(), "quem": _vendor(forn), "contrato": cid, "o_que": o_que,
                    "valor": round(valor, 2), "agendado": ag, "pagar": pagar, "desc": desc, "obs": nota})
    tit.sort(key=lambda t: (t["venc"], -t["valor"]))
    antigos.sort(key=lambda a: a["venc"], reverse=True)          # the most recent of the old ones first
    espera.sort(key=lambda t: (t["previsto"] or "9999", -t["valor"]))   # dated first, soonest first
    return {"titulos": tit, "antigos_n": antigos_n, "antigos_total": round(antigos_total, 2), "antigos": antigos,
            "aguardando": espera, "aguardando_n": len(espera),
            "aguardando_total": round(sum(t["valor"] for t in espera), 2),
            "guias_fora_n": guias_n, "guias_fora_total": round(guias_total, 2),
            "agendados_fora_n": agend_n, "agendados_fora_total": round(agend_total, 2)}


# Every truck alert canteiro-alertas sends (canteiro/alertas.py NOMES): 🚚 munck/carroceria/tipo incerto,
# 🚧 betoneira, 🚛 caçamba/poliguindaste, 🚜 prancha, 🏗️ bomba de concreto. Until 04/12/2026 only 🚚/🚧
# "Caminhão …" matched - the pump of that day's pour (07:41-09:16, Superbeton) never reached the cards.
ALERTA_RE = re.compile(r"^(?:\U0001F69A|\U0001F6A7|\U0001F69B|\U0001F69C|\U0001F3D7️?)\s*\*?(.*?)\s*no canteiro\*?"
                       r"\s*—\s*(\d{1,2}:\d{2})(.*)")


def _veic_alerta(titulo: str) -> str:
    """The truck kind of an alert title: "Caminhão de carroceria" -> "carroceria", "Caminhão" -> "",
    "Bomba de concreto" -> "bomba", "Poliguindaste com caçamba (para retirar entulho)" -> "poliguindaste"."""
    t = titulo.strip(" *")
    m = re.match(r"Caminh[ãa]o\b\s*(?:de\s+)?(.*)", t, re.I)
    if m:
        return m.group(1).strip()
    t = re.sub(r"\s*\(.*\)\s*$", "", t).strip()
    return t.split()[0].lower() if t else ""
CLAUD_RE = re.compile(r"^\U0001FAE1\s*(\d{1,3})\s*%\s*confiante\s*—\s*([^·]+?)\s*·\s*(.+?)\s*\((CON-\d+\w?)[^)]*\)\s*:\s*(.*)", re.S)
CLAUD2_RE = re.compile(r"^\U0001FAE1\s*(\d{1,3})\s*%\s*confiante\s*—\s*([^·]+?)\s*·\s*([^:(]+?)\s*[:(](.*)", re.S)
SAIU_RE = re.compile(r"^\U0001FAE1\s*Saiu às (\d{1,2}:\d{2})\s*—\s*o caminhão das (\d{1,2}:\d{2})")
# the betoneira counter at the pump (canteiro-betoneiras, rear lens PT2 - 01/12/2026):
# "🚧 *6ª betoneira na bomba* — 13:50" + "_a 5ª descarregou 13:04–13:25 (21 min)_", and at the end
# "🏗️ *Concretagem — 8 betoneiras na bomba* (09:48–16:30)" + one "Nª descarga: HH:MM–HH:MM (NN min)" line each
# (then the project's planned volumes - ignored here)
BOMBA_RE = re.compile(r"^\U0001F6A7\s*\*?(\d{1,2})ª betoneira na bomba\*?\s*—\s*(\d{1,2}:\d{2})")
BOMBA_ANT_RE = re.compile(r"a (\d{1,2})ª descarregou (\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2})")
BOMBA_FIM_RE = re.compile(r"^\U0001F3D7️?\s*\*?Concretagem\s*—\s*(\d{1,2}) betoneiras? na bomba\*?\s*"
                          r"\((\d{1,2}:\d{2}|\?)\s*[–-]\s*(\d{1,2}:\d{2}|\?)\)")
BOMBA_LINHA_RE = re.compile(r"^(\d{1,2})ª (?:descarga:\s*)?(\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2}|…)", re.M)


def _concretagem(msgs: list[dict]) -> dict | None:
    """Today's pour as the pump counter told the group: one entry per betoneira that backed onto the
    hopper ({n, ini, fim}), and the pump's end once the summary came. The counter, not the fixed
    lens, owns the betoneiras of a pour: the fixed lens misses some and mis-numbers the rest
    (01/12/2026: 5 at the pump, 3 alerts, the 4th called "3º do dia")."""
    bs: dict[int, dict] = {}
    fim = None
    for m in sorted(msgs, key=lambda x: x.get("ts", 0)):
        b = str(m.get("body") or "").strip()
        if not m.get("from_me") or not b:
            continue
        head = b.split("\n", 1)[0]
        a = BOMBA_RE.match(head)
        if a:
            bs.setdefault(int(a.group(1)), {"n": int(a.group(1)), "fim": None})["ini"] = a.group(2)
            p = BOMBA_ANT_RE.search(b)
            if p:
                bs.setdefault(int(p.group(1)), {"n": int(p.group(1))}).update(ini=p.group(2), fim=p.group(3))
            continue
        f = BOMBA_FIM_RE.match(head)
        if f:
            fim = f.group(3) if f.group(3) != "?" else None
            for x in BOMBA_LINHA_RE.finditer(b):
                bs.setdefault(int(x.group(1)), {"n": int(x.group(1))}).update(
                    ini=x.group(2), fim=None if x.group(3) == "…" else x.group(3))
    if not bs:
        return None
    lista = [bs[k] for k in sorted(bs) if bs[k].get("ini")]
    return {"betoneiras": lista, "fim": fim} if lista else None


def _com_concretagem(rows: list[dict], conc: dict | None) -> list[dict]:
    """With the pump counter on, the fixed lens' betoneira rows (some missing, none closed) become ONE
    row for the pour: the counter's count and times, the company/contract Claudinho or the group gave
    to any of those betoneiras."""
    if not conc:
        return rows
    bets = [r for r in rows if "betoneira" in _key(r.get("veiculo") or "")]
    ident = next((r for r in bets if r.get("confirmado")), None) or max(
        (r for r in bets if r.get("empresa")), key=lambda r: r.get("conf", 0), default=None)
    bs = conc["betoneiras"]
    row = {"chegou": bs[0]["ini"], "horas": [b["ini"] for b in bs], "ultima": bs[-1]["ini"], "veiculo": "betoneira",
           "saiu": conc.get("fim"), "so_saida": False, "conf": 0, "tipo": "", "empresa": "", "con": "", "o_que": "",
           "ids": [i for r in bets for i in r.get("ids") or []], "concretagem": conc}
    if ident:
        row.update({k: ident[k] for k in ("conf", "tipo", "empresa", "con", "o_que", "quem", "confirmado") if k in ident})
    out = [r for r in rows if r not in bets] + [row]
    return sorted(out, key=lambda r: r["chegou"].zfill(5))


def _linha_concretagem(t: dict, falta: list[dict]) -> dict:
    """The PRESENTE HOJE row of a pour: "Superbeton · 6 betoneiras na bomba", "6ª na bomba desde 13:50"."""
    bs = t["concretagem"]["betoneiras"]
    ult = bs[-1]
    n = max(b["n"] for b in bs)                  # the counter numbers them: a gap is a message never sent, not a missing truck
    st = (f"{t['chegou']} → {t['saiu']}" if t["saiu"] else
          f"{ult['n']}ª na bomba desde {ult['ini']}" if not ult.get("fim") else f"{ult['n']}ª saiu {ult['fim']}")
    cf = t.get("confirmado")
    ident = bool(t["empresa"]) and (bool(cf) or t["conf"] >= HOJE_CONF)
    item = None
    if ident and t["con"]:
        cands = [e for e in falta if e["contrato"].split(" ")[0] == t["con"] and _compat(t["tipo"], e["o_que"])]
        item = cands[0] if len(cands) == 1 else None
    if item:
        falta.remove(item)
    tit = item["o_que"] if item else (t["o_que"] if ident and t["o_que"] else "Concretagem")
    det = " · ".join(x for x in (t["empresa"] if ident else "", f"{n} betoneira{'s' if n != 1 else ''} na bomba",
                                 "no previsto" if item else "") if x)
    return {"box": "ok" if cf else "on", "titulo": tit[:1].upper() + tit[1:], "empresa": t["empresa"] if ident else "",
            "det": det, "st": st}


def src_hoje() -> dict:
    """Today's trucks, from the obra group itself: every 🚚/🚧 alert of canteiro-alertas and the 🫡
    answer Claudinho gives right after it ("NN % confiante — entrega · Empresa (CON-NNN …): o quê").
    One row per identified contract/company (or per unidentified truck). Evidence, never state: the
    Diário of the night is what records a delivery."""
    if not (LISTENER_URL and LISTENER_TOKEN and OBRA_JID):
        raise RuntimeError("LISTENER_URL / LISTENER_TOKEN / OBRA_CHAT_JID not set")
    dia = dt.date.fromisoformat(HOJE_DIA) if HOJE_DIA else dt.datetime.now(TZ).date()
    t0 = dt.datetime.combine(dia, dt.time(), TZ).timestamp()
    q = urllib.parse.urlencode({"chat": OBRA_JID, "since": t0, "limit": 3000})
    req = urllib.request.Request(f"{LISTENER_URL}/messages?{q}", headers={"X-Listener-Token": LISTENER_TOKEN})
    with urllib.request.urlopen(req, timeout=20) as r:
        msgs = json.loads(r.read().decode())["messages"]
    rows = _caminhoes([m for m in msgs if m.get("ts", 0) < t0 + 86400])
    vs, erro = [], None
    if VEREDICTOS:
        try:
            vs = _veredictos(dia)
        except Exception as e:                       # an older listener (404) or a hiccup: the guess stays
            erro = f"{type(e).__name__}: {e}"[:200]
    _confirmar(rows, vs)
    cs, cerro = [], None
    if CORRECOES:
        try:
            cs = _correcoes(dia)
        except Exception as e:                       # an older listener (404) or a hiccup: nothing corrected
            cerro = f"{type(e).__name__}: {e}"[:200]
    fora = _corrigir(rows, cs)
    rows = _juntar_contratos(rows)
    try:                                             # the alert's camera event: the cockpit shows its photo
        al = _alertas_do_dia(t0, t0 + 86400)
        for r in rows + fora:
            e = al.get(str(r.get("chegou") or "").zfill(5))
            r["evento"] = e["id"] if e else None
    except Exception as e:                           # noqa: BLE001 — no photo, the rest stands
        log(f"hoje: eventos dos alertas: {type(e).__name__}: {e}")
    conc = _concretagem([m for m in msgs if m.get("ts", 0) < t0 + 86400])
    return {"dia": dia.isoformat(), "caminhoes": rows, "concretagem": conc,
            "veredictos_n": len(vs), "veredictos_erro": erro,
            "fora": fora, "correcoes": [c for c in cs if c.get("status") == "confirmada"], "correcoes_erro": cerro}


def _correcoes(dia: dt.date) -> list[dict]:
    """What Eduardo said in the cockpit (globalnet /house/ara#fontes/cameras → listener /correcoes,
    adendo 0016 of 07/12/2026) about today's vehicles: the record that holds per vehicle, confirmed
    or only proposed. The proposed ones are shown in the cockpit for his click and change nothing here."""
    q = urllib.parse.urlencode({"dia": dia.isoformat()})
    req = urllib.request.Request(f"{LISTENER_URL}/correcoes?{q}", headers={"X-Listener-Token": LISTENER_TOKEN})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode()).get("correcoes") or []


MOTIVO_FORA = {"rua": "passando na rua", "vizinho": "vizinho", "deteccao": "detecção errada", "outro": "não era da obra"}


def _corrigir(rows: list[dict], cs: list[dict]) -> list[dict]:
    """Apply Eduardo's confirmed corrections (they win over Claudinho and over the group's revision):
    ``obra`` = what the truck came for (company, contract, operation) → confirmed like the group's;
    ``nada`` = it never was the site's (passing on the street, a neighbour, a wrong detection) → the row
    leaves ``rows`` (mutated) and comes back in the returned list: out of PRESENTE HOJE, out of
    VEÍCULOS NA OBRA, out of today's counts, never "no canteiro" again."""
    for c in cs:
        if c.get("status") != "confirmada" or not str(c.get("alvo", "")).startswith("c:"):
            continue
        mid = c["alvo"][2:]
        alvo = next((r for r in rows if mid in (r.get("ids") or [])), None)
        if not alvo:
            continue
        em = _hhmm_utc(c.get("em"))
        por = str(c.get("quem") or "Eduardo").split(" (")[0]
        if c.get("tipo") == "nada":
            alvo["fora"] = {"motivo": c.get("motivo"), "texto": c.get("texto") or MOTIVO_FORA.get(c.get("motivo"), ""),
                            "por": por, "em": em, "id": c.get("id")}
            alvo["confirmado"] = None
        elif c.get("tipo") == "obra":
            alvo["fora"] = None
            emp = (c.get("empresa") or "").strip()
            alvo["confirmado"] = {"por": por, "em": em, "cockpit": True}
            alvo.update(empresa=emp, con=c.get("contrato") or "", tipo=c.get("operacao") or alvo["tipo"],
                        o_que=" ".join(str(c.get("conteudo") or "").split()).rstrip("."),
                        quem=emp or alvo["veiculo"] or "caminhão")
    fora = [r for r in rows if r.get("fora")]          # said here, or by the group's revision (_confirmar)
    for r in fora:
        rows.remove(r)
    return fora


def _hhmm_utc(iso: str | None) -> str:
    try:
        return dt.datetime.strptime(str(iso), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=dt.timezone.utc).astimezone(TZ).strftime("%H:%M")
    except ValueError:
        return ""


def _veredictos(dia: dt.date) -> list[dict]:
    """What the group CONFIRMED about today's trucks (adendo 0016, fase 2, 30/11/2026): Claudinho
    reopens a case when Ênio/Leandro/Jorge/Eduardo say in the group what a truck came to do, and
    publishes the whole day here. Only confirmed cases are listed; the guess is still read from the
    group itself."""
    q = urllib.parse.urlencode({"dia": dia.isoformat()})
    req = urllib.request.Request(f"{LISTENER_URL}/veredictos?{q}", headers={"X-Listener-Token": LISTENER_TOKEN})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode()).get("veredictos") or []


def _absorver(dst: dict, src: dict) -> None:
    """``src`` is the same contract's truck again today (or the same truck leaving): fold it into
    ``dst``, the first row. An exit-only row (a "· saindo" alert the camera could not tie to its
    arrival) only closes ``dst``; another arrival reopens it ("no canteiro desde" the new one)."""
    dst["ids"] += [i for i in src["ids"] if i not in dst["ids"]]
    dst["conf"] = max(dst["conf"], src["conf"])
    if src.get("so_saida"):
        dst["saiu"] = src["saiu"]
    else:
        dst["horas"] += [h for h in src["horas"] if h not in dst["horas"]]
        dst["ultima"] = src.get("ultima") or src["chegou"]
        dst["saiu"] = src["saiu"]
        dst["so_saida"] = False
    if src.get("confirmado") and not dst.get("confirmado"):
        for k in ("confirmado", "empresa", "con", "tipo", "o_que", "quem"):
            if k in src:
                dst[k] = src[k]


def _juntar_contratos(rows: list[dict]) -> list[dict]:
    """One row per contract, also when the CON only arrived with the group's confirmation (30/11/2026:
    the Versátil carroceria came at 11:37 as "fornecedor não identificado", the group said CON-035,
    and its exit at 15:15 - which the camera could not tie to 11:37 - stayed a second row)."""
    out: list[dict] = []
    for r in rows:
        dst = next((o for o in out if r["con"] and o["con"] == r["con"]), None)
        if dst:
            _absorver(dst, r)
        else:
            out.append(r)
    return out


def _confirmar(rows: list[dict], vs: list[dict]) -> None:
    """Stamp each truck row with the group's confirmation (matched by the alert's message id, else
    by the arrival time) and let it replace the guess: company, contract, operation, what it did."""
    for v in vs:
        ids = set(v.get("alertas") or []) | {v.get("alerta_id")}
        alvo = next((r for r in rows if ids & set(r.get("ids") or [])), None) or next(
            (r for r in rows if set(v.get("horas") or [v.get("hora")]) & set(r["horas"])), None)
        if not alvo or not v.get("confirmado_em"):
            continue
        if v.get("fora"):                            # the group said it was nothing for the site (adendo 07/12/2026)
            alvo["fora"] = {"motivo": "outro", "texto": " ".join(str(v.get("conteudo") or "").split()).rstrip("."),
                            "por": v.get("confirmado_nome") or v.get("confirmado_por") or "", "em": v["confirmado_em"]}
            continue
        alvo["confirmado"] = {"por": v.get("confirmado_nome") or v.get("confirmado_por") or "", "em": v["confirmado_em"]}
        emp = (v.get("empresa") or "").strip()
        alvo.update(empresa=emp, con=v.get("contrato") or "", tipo=v.get("operacao") or alvo["tipo"],
                    o_que=" ".join(str(v.get("conteudo") or "").split()).rstrip("."),
                    quem=emp or (v.get("veiculo") or alvo["veiculo"] or "caminhão"))


def _caminhoes(msgs: list[dict]) -> list[dict]:
    rows: list[dict] = []          # one per truck / per identified contract
    aberto: dict | None = None     # last alert still waiting for Claudinho's answer
    for m in sorted(msgs, key=lambda x: x.get("ts", 0)):
        b = str(m.get("body") or "").strip()
        if not m.get("from_me") or not b:
            continue
        head = b.split("\n", 1)[0]
        a = ALERTA_RE.match(head)
        if a:
            veic, hora, resto = _veic_alerta(a.group(1)), a.group(2), a.group(3)
            if "saindo" in resto:                       # 2nd and last message of the same truck
                ch = re.search(r"chegou às (\d{1,2}:\d{2})", resto)
                alvo = next((r for r in rows if ch and ch.group(1) in r["horas"]), None)
                if alvo:
                    alvo["saiu"] = hora
                    alvo["ids"].append(m.get("id") or "")
                    aberto = None
                    continue
            so = "saindo" in resto                       # the camera only saw it leave (no "chegou às")
            aberto = {"chegou": hora, "horas": [hora], "veiculo": veic, "saiu": hora if so else None,
                      "so_saida": so, "conf": 0, "tipo": "", "empresa": "", "con": "", "o_que": "",
                      "ts": m["ts"], "ids": [m.get("id") or ""]}
            rows.append(aberto)
            continue
        sx = SAIU_RE.match(b)
        if sx:
            alvo = next((r for r in rows if sx.group(2) in r["horas"]), None)
            if alvo:
                alvo["saiu"] = sx.group(1)
            continue
        c = CLAUD_RE.match(b) or CLAUD2_RE.match(b)
        if c and aberto and m["ts"] - aberto["ts"] <= 900:
            full = c.re is CLAUD_RE
            conf, tipo, emp = int(c.group(1)), c.group(2).strip(), c.group(3).strip()
            con = c.group(4) if full else ""
            oq = re.split(r"(?<=[^\d])\.\s", (c.group(5) if full else ""), maxsplit=1)[0].strip()
            mesmo = next((r for r in rows if r is not aberto and (
                (con and r["con"] == con) or (not con and r["empresa"] and _key(r["empresa"]) == _key(emp)))), None)
            if mesmo:                                    # same contract again today: one row, first arrival
                rows.remove(aberto)
                aberto["conf"] = conf
                _absorver(mesmo, aberto)
            else:
                aberto.update(conf=conf, tipo=tipo, empresa=emp, con=con, o_que=oq)
            aberto = None
    for r in rows:
        r.pop("ts", None)
        r["ids"] = [i for i in r["ids"] if i]
    return rows


def _get_json(url: str, timeout: float = 15):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode())


def src_ups() -> dict:
    """The canteiro's power station (ups-monitor on ara-raspberrypi2, EcoFlow RIVER 3 Plus since
    24/11/2026): state now, its outages and the battery over the last 24 h."""
    st, stats = _get_json(ARA_UPS_URL + "/api/status"), _get_json(ARA_UPS_URL + "/api/stats")
    eps = _get_json(ARA_UPS_URL + "/api/events")
    eps = eps.get("events", eps.get("episodes", [])) if isinstance(eps, dict) else eps
    rd = st.get("reading") or {}
    return {"state": st.get("state"), "batt": rd.get("battery_pct"), "runtime_s": rd.get("runtime_s"),
            "episode": st.get("episode"), "desde": stats.get("monitoring_since"),
            "janelas": stats.get("windows") or {},
            "quedas": sorted(eps, key=lambda e: e["start_ts"], reverse=True)[:40]}


def src_antena() -> dict:
    """What the Starlink antenna itself said, minute by minute, in the last 24 h."""
    return _get_json(ARA_ANT_URL + "/antena?hours=24")


# Blumenau's view of the canteiro: a TCP connect every LINK_EVERY_S to services that are always up
# there (the relay and the ups-monitor). All of them failing LINK_DOWN_N times in a row opens an
# outage; the first success closes it. Kept 35 days in STATE_DIR/link.json. It measures the whole
# way (power, antenna, Wi-Fi, Pi, tailnet) - the antenna and the nobreak then say WHY.
LINK = {"desde": None, "eps": [], "falhas": 0, "ok_ts": 0.0}
LINK_LOCK = threading.Lock()


def _link_file() -> Path:
    return STATE_DIR / "link.json"


def _link_probe() -> bool:
    for hp in LINK_HOSTS:
        host, _, port = hp.partition(":")
        try:
            socket.create_connection((host, int(port)), timeout=5).close()
            return True
        except OSError:
            continue
    return False


def link_loop() -> None:
    try:
        saved = json.loads(_link_file().read_text())
        LINK["desde"], LINK["eps"] = saved.get("desde"), saved.get("eps") or []
    except (OSError, ValueError):
        pass
    if not LINK["desde"]:
        LINK["desde"] = time.time()
    first_fail = 0.0
    while True:
        t = time.time()
        ok = _link_probe()
        with LINK_LOCK:
            eps = LINK["eps"]
            aberto = bool(eps) and eps[-1][1] is None
            if eps and eps[-1][1] is None and t - eps[-1][2] > 300:
                eps[-1][1] = eps[-1][2]              # the panel itself was away: close at the last probe
                aberto = False
            mudou = False
            if ok:
                LINK["falhas"], LINK["ok_ts"] = 0, t
                if aberto:
                    eps[-1][1], mudou = t, True
            else:
                if not LINK["falhas"]:
                    first_fail = t
                LINK["falhas"] += 1
                if aberto:
                    eps[-1][2] = t
                elif LINK["falhas"] >= LINK_DOWN_N:
                    eps.append([first_fail, None, t])     # [start, end | None, last probe while open]
                    mudou = True
            eps[:] = [e for e in eps if (e[1] or t) > t - 35 * 86400]
            if mudou or int(t) % 300 < LINK_EVERY_S:
                try:
                    tmp = _link_file().with_suffix(".tmp")
                    tmp.write_text(json.dumps({"desde": LINK["desde"], "eps": eps}))
                    tmp.replace(_link_file())
                except OSError:
                    pass
        time.sleep(max(1.0, LINK_EVERY_S - (time.time() - t)))


def link_resumo(agora: float) -> dict:
    """Outages seen from Blumenau: per window their count and the availability."""
    with LINK_LOCK:
        eps = [list(e) for e in LINK["eps"]]
        desde = LINK["desde"] or agora
    out = {"eps": eps, "desde": desde, "fora": bool(eps) and eps[-1][1] is None}
    for k, span in (("24h", 86400), ("7d", 7 * 86400), ("30d", 30 * 86400)):
        t0 = max(agora - span, desde)
        fora = sum(max(0.0, min(e[1] or agora, agora) - max(e[0], t0)) for e in eps)
        n = sum(1 for e in eps if (e[1] or agora) > t0)
        out[k] = {"n": n, "disp": None if agora - t0 < 600 else 100.0 * (1 - fora / (agora - t0))}
    return out


def link_causa(e: list, ups: dict | None, ant: dict | None) -> str:
    """Why Blumenau lost the canteiro between e[0] and e[1]: power, the satellite link, the
    canteiro's own network, or only the way to Blumenau."""
    a, b = e[0] - 90, (e[1] or time.time()) + 90
    for q in (ups or {}).get("quedas") or []:
        if q["start_ts"] < b and (q.get("end_ts") or time.time()) > a:
            return "energia"
    mins = [m for m in (ant or {}).get("minutos") or [] if a <= m["ts"] <= b]
    for ev in (ant or {}).get("eventos") or []:
        if ev.get("ev") == "antena_reiniciou" and ev.get("ts") and a <= _iso_ts(ev["ts"]) <= b + 600:
            return "antena reiniciou"
        if ev.get("ev") == "antena_queda" and ev.get("inicio") and a <= ev["inicio"] <= b:
            return "sem satélite"
    if ant is None:
        return ""
    if not mins:
        return "Pi do canteiro fora"
    if any(not m["ok"] for m in mins):
        return "antena sem resposta"
    if any((m.get("s_sem_link") or 0) >= 5 or (m.get("perda") or 0) >= 0.2 for m in mins):
        return "sem satélite"
    return "só o caminho até Blumenau"


def link_json() -> dict:
    """/painel.json `link`: the canteiro seen from Blumenau - outages of 35 days; the cause (power,
    satellite...) only inside the 24 h the antenna's minutes cover, None before that."""
    agora = time.time()
    r, u, ant = link_resumo(agora), CACHE["ups"]["data"], CACHE["antena"]["data"]
    return {"desde": r["desde"], "fora": r["fora"], **{k: r[k] for k in ("24h", "7d", "30d")},
            "quedas": [{"ini": e[0], "fim": e[1], "causa": link_causa(e, u, ant) if e[0] > agora - 86400 else None}
                       for e in r["eps"]]}


def _iso_ts(s: str) -> float:
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return 0.0


# "diario" before "venc": src_venc reads the Diário's open deliveries from the cache (the date of AGUARDANDO
# ENTREGA/NF); in the other order a restart drew the sheet mark's stale date for 15 min (21/12/2026).
SOURCES = {"rede": src_rede, "tags": src_tags, "diario": src_diario, "venc": src_venc, "plano": src_plano,
           "hoje": src_hoje}
if ARA_UPS_URL:
    SOURCES["ups"] = src_ups
    SOURCES["antena"] = src_antena
CACHE: dict[str, dict] = {k: {"data": None, "ok_ts": 0.0, "try_ts": 0.0, "erro": None} for k in SOURCES}


def refresh() -> None:
    now = time.time()
    for k, fn in SOURCES.items():
        c = CACHE[k]
        if now - c["try_ts"] < TTL[k]:
            continue
        c["try_ts"] = now
        try:
            c["data"], c["ok_ts"], c["erro"] = fn(), time.time(), None
        except Exception as ex:  # noqa: BLE001 — a failing source must never stop the panel
            c["erro"] = f"{ex.__class__.__name__}: {ex}"[:160]
            log(f"{k}: {c['erro']}")


# ------------------------------------------------------------------ drawing
def fit(dr: ImageDraw.ImageDraw, txt: str, f, maxw: int) -> str:
    if dr.textlength(txt, font=f) <= maxw:
        return txt
    while txt and dr.textlength(txt + "…", font=f) > maxw:
        txt = txt[:-1]
    return txt.rstrip() + "…"


def hhmm(ts: float | None) -> str:
    if not ts:
        return "—"
    t = dt.datetime.fromtimestamp(ts, TZ)
    now = dt.datetime.now(TZ)
    if t.date() == now.date():
        return f"{t:%H:%M}"
    return f"{WD_PT[t.weekday()]} {t:%H:%M}" if (now - t).days < 6 else f"{t:%d/%m}"


def age_txt(k: str) -> tuple[str, tuple]:
    c = CACHE[k]
    if not c["ok_ts"]:
        return ("sem dados", RED)
    a = time.time() - c["ok_ts"]
    if a > 3 * TTL[k] + 120:
        return (f"dado de {hhmm(c['ok_ts'])}", AMBER)
    return ("", DIM)


def render() -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    dr = ImageDraw.Draw(im)
    zonas: list[dict] = []     # hover rectangles of this frame (/zonas.json), swapped in at the end
    f_t, f_s, f_b, f_bs, f_n = font(F_HEAD, 30), font(F_SEMI, 22), font(F_BODY, 24), font(F_BODY, 20), font(F_HEAD, 56)
    now = dt.datetime.now(TZ)
    pad, gap, top, bot = 14, 12, 10, H - 10
    w1, w2, w3 = 350, 440, 470
    x2 = pad + w1 + gap
    x3 = x2 + w2 + gap
    x4 = x3 + w3 + gap
    rede_h = 208   # room for two rows of tag pills
    boxes = {"rede": (pad, top, pad + w1, top + rede_h),
             "tags": (pad, top + rede_h + gap, pad + w1, bot),
             "venc": (x2, top, x2 + w2, bot),
             "entregas": (x3, top, x3 + w3, bot),
             "plano": (x4, top, W - pad, bot)}
    # tall band (1920x720): under the plan, at the left ENERGIA over INTERNET, at the right VEÍCULOS
    # NA OBRA (pedido Eduardo 09/12/2026: VENCIMENTOS got the whole second column). The vehicles
    # card is a picture drawn by the rotation thread (veic_card) and pasted at the end.
    ei_on = "ups" in SOURCES and H >= 700
    if ei_on or VEIC_ON:
        pe = top + PLANO_H + gap
        boxes["plano"] = (x4, top, W - pad, top + PLANO_H)
    if ei_on:
        xe, meio = (x4 + EI_W if VEIC_ON else W - pad), (pe + bot) // 2
        boxes["energia"] = (x4, pe, xe, meio - gap // 2)
        boxes["internet"] = (x4, meio + gap // 2, xe, bot)
    for b in boxes.values():
        dr.rounded_rectangle(b, radius=10, fill=CARD, outline=LINE)

    def head(name: str, title: str, sub: str = "", key: str | None = None) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = boxes[name]
        dr.text((x0 + 16, y0 + 8), title, font=f_t, fill=AMBER)
        tw = dr.textlength(title, font=f_t)
        note, col = age_txt(key) if key else ("", DIM)
        right = note or sub
        if right:
            right = fit(dr, right, f_s, int(x1 - x0 - tw - 48))
            dr.text((x1 - 16 - dr.textlength(right, font=f_s), y0 + 16), right, font=f_s, fill=col if note else DIM)
        dr.line((x0 + 16, y0 + 50, x1 - 16, y0 + 50), fill=LINE, width=2)
        return x0 + 16, y0 + 58, x1 - 16, y1 - 12

    # 1a — network (top of the first column)
    xa, y, xb, ye = head("rede", "NA REDE AGORA", f"{now:%H:%M}", "rede")
    d = CACHE["rede"]["data"]
    if d:
        # behind the text: the day's curve of "devices in the last hour" over the whole day (24 h),
        # across the whole card (pedido Eduardo 16/11/2026). Dim on purpose - the text stays on top.
        # the site's own gear (camera, Pi...) only shows up when one is down: in the title line, left
        # of the clock; when a stale-data note takes that room it goes after the day's count, and the
        # chart's "máx. N" label - which owns the end of that line - steps aside (24/11/2026: the two
        # were drawn over each other)
        fx = f"fixos {d['fixos_on']}/{d['fixos_total']}" if d["fixos_on"] != d["fixos_total"] else ""
        fx_x = xb - dr.textlength(age_txt("rede")[0] or f"{now:%H:%M}", font=f_s) - 14 - dr.textlength(fx, font=f_s)
        fx_titulo = fx_x >= xa + dr.textlength("NA REDE AGORA", font=f_t) + 12
        h0, h1x = SERIE_H
        base, topo = ye + 4, y + 28
        px = lambda mm: xa + (xb - xa) * (mm - h0 * 60) / ((h1x - h0) * 60)
        serie = [(mm, v) for mm, v in d.get("serie") or [] if h0 * 60 <= mm <= h1x * 60]
        f_ax = font(F_BODY, 15)
        if serie and max(v for _, v in serie) > 0:
            vmax = max(v for _, v in serie)   # the day's peak sits on the top line - the Y axis' only tick
            pts = [(px(mm), base - (base - topo) * v / vmax) for mm, v in serie]
            if len(pts) == 1:
                pts.append((pts[0][0] + 3, pts[0][1]))
            dr.polygon([(pts[0][0], base)] + pts + [(pts[-1][0], base)], fill=(26, 50, 40))
            dr.line(pts, fill=(52, 104, 70), width=2)
            for x in range(int(xa), int(xb), 10):          # dashed line at the peak, across the card
                dr.line((x, topo, min(x + 5, xb), topo), fill=(70, 82, 98), width=1)
            if not fx or fx_titulo:
                f_mx = font(F_SEMI, 18)
                lab = f"máx. {vmax}"
                dr.text((xb - dr.textlength(lab, font=f_mx), topo + 3), lab, font=f_mx, fill=DIM)
        for hh in range(h0, h1x + 1):
            x = px(hh * 60)
            dr.line((x, base - (4 if hh % 3 else 7), x, base), fill=LINE, width=1)
            if hh % 3 == 0:
                lab = f"{hh}h"
                tx = min(max(x - dr.textlength(lab, font=f_ax) / 2, xa), xb - dr.textlength(lab, font=f_ax))
                dr.text((tx, base - 25), lab, font=f_ax, fill=(84, 94, 110))
        dr.line((xa, base, xb, base), fill=LINE, width=1)
        # big = unique people's devices seen in the last hour; small = on the network right now
        # (pedido Eduardo 16/11/2026 - the instant count flickers with phones that sleep)
        n = len(d["pessoas"])
        h1 = d.get("hora", n)
        dr.text((xa, y - 8), str(h1), font=f_n, fill=GREEN if h1 else DIM)
        nw = dr.textlength(str(h1), font=f_n)
        dr.text((xa + nw + 12, y), "aparelho" + ("" if h1 == 1 else "s") + " na última hora", font=f_b, fill=FG)
        unicos = len(d.get("unicos") or [])   # distinct devices seen today (pedido Eduardo 18-20/11/2026)
        t1 = f"{n} agora, {unicos} único{'' if unicos == 1 else 's'} hoje"
        dr.text((xa + nw + 12, y + 28), t1, font=f_bs, fill=DIM)
        if fx and fx_titulo:
            dr.text((fx_x, y - 42), fx, font=f_s, fill=RED)
        elif fx:
            dr.text((xa + nw + 12 + dr.textlength(t1 + " · ", font=f_bs), y + 28), fx, font=f_bs, fill=RED)
        y += 60
        # Hoje: one pill per tag (company/person in the nickname's parentheses) seen today -
        # lit while one of its devices was on the network in the last hour, greyed out after.
        dr.text((xa, y + 3), "Hoje:", font=f_bs, fill=DIM)
        x = x0p = xa + dr.textlength("Hoje:", font=f_bs) + 10
        tags = d.get("tags") or []
        resto = d.get("sem_tag", 0)
        if not tags and not resto:
            dr.text((x, y + 3), "ninguém na rede", font=f_bs, fill=DIM)
        for i, t in enumerate(tags):
            w = int(dr.textlength(t["tag"], font=f_bs)) + 20
            if x + w > xb and x > x0p:
                x, y = xa, y + 31
            if y + 27 > ye + 8:
                resto += len(tags) - i
                break
            if t["on"]:
                dr.rounded_rectangle((x, y, x + w, y + 27), radius=13, fill=(30, 74, 48), outline=GREEN, width=2)
            else:
                dr.rounded_rectangle((x, y, x + w, y + 27), radius=13, fill=None, outline=LINE, width=2)
            dr.text((x + 10, y + 2), t["tag"], font=f_bs, fill=FG if t["on"] else (104, 112, 126))
            x += w + 8
        if resto and (tags or d.get("sem_tag")):
            # never past the card's right edge (it ran into VENCIMENTOS, 24/11/2026): same row if it
            # fits, else the next row, else just the count
            full = f"+ {resto} sem tag" if resto == d.get("sem_tag", 0) else f"+ {resto}"
            cabe = y + 27 <= ye + 8
            if cabe and x + dr.textlength(full, font=f_bs) <= xb:
                dr.text((x, y + 3), full, font=f_bs, fill=DIM)
            elif y + 31 + 27 <= ye + 8:
                dr.text((xa, y + 34), full, font=f_bs, fill=DIM)
            elif cabe and x + dr.textlength(f"+ {resto}", font=f_bs) <= xb:
                dr.text((x, y + 3), f"+ {resto}", font=f_bs, fill=DIM)

    # 1b — gate (bottom of the first column)
    xa, y, xb, ye = head("tags", "PORTÃO — TAGS", "últimas", "tags")
    d = CACHE["tags"]["data"]
    if d:
        last_day = None
        for e in d["eventos"]:
            ts = str(e.get("ts_local") or "")
            day, hm = ts[:10], ts[11:16]
            if y + (54 if day != last_day else 28) > ye:
                break
            if day != last_day:
                try:
                    dd = dt.date.fromisoformat(day)
                    lab = "HOJE" if dd == now.date() else f"{WD_PT[dd.weekday()].upper()} {dd:%d/%m}"
                except ValueError:
                    lab = day
                dr.text((xa, y), lab, font=f_s, fill=DIM)
                y += 26
                last_day = day
            dr.text((xa, y), hm, font=f_bs, fill=BLUE)
            gate = str(e.get("gate") or "").replace("portão ", "")
            gw = dr.textlength(gate, font=f_bs)
            dr.text((xb - gw, y), gate, font=f_bs, fill=DIM)
            dr.text((xa + 62, y), fit(dr, str(e.get("person") or "?"), f_bs, int(xb - xa - 62 - gw - 12)), font=f_bs, fill=FG)
            y += 27
        if not d["eventos"]:
            dr.text((xa, y), "nenhuma passagem registrada", font=f_bs, fill=DIM)

    # 2 — titles falling due
    d = CACHE["venc"]["data"]
    # Tall band: smaller type (pedido Eduardo 30/11/2026; since 09/12/2026 the card has the whole column,
    # six titles with their PAGAR / A CONFERIR line fit), and the "older open titles" count goes up
    # to the title line instead of taking a line of its own.
    cv = VEIC_ON
    fb, fbs = (font(F_BODY, 20), font(F_BODY, 16)) if cv else (f_b, f_bs)
    LN, LS, LSEC, LPLUS = (24, 22, 24, 22) if cv else (28, 29, 27, 26)
    OL1, OLN, PILLH = (21, 19, 19) if cv else (27, 25, 22)
    # "7 d · sem agend. 30 d": the room beside the title does not hold two dates (28/11/2026)
    xa, y, xb, ye = head("venc", "VENCIMENTOS",
                         "sem agendamento · todos" if not VENC_AGENDADOS and not VENC_DIAS_ABERTO else
                         f"sem agendamento · {VENC_DIAS_ABERTO} d" if not VENC_AGENDADOS else
                         f"{VENC_DIAS} d · sem agend. todos" if not VENC_DIAS_ABERTO else
                         f"{VENC_DIAS} d · sem agend. {VENC_DIAS_ABERTO} d" if VENC_DIAS_ABERTO > VENC_DIAS else
                         f"até {WD_PT[(now + dt.timedelta(days=VENC_DIAS)).weekday()]} "
                         f"{now + dt.timedelta(days=VENC_DIAS):%d/%m}" if not (cv and d and d["antigos_n"]) else
                         f"+{d['antigos_n']} antigos · R$ {brl(d['antigos_total'])}", "venc")
    if d:
        hoje = now.date()
        if d["antigos_n"] and not cv:
            ye -= 30
            dr.text((xa, ye + 6), fit(dr, f"+ {d['antigos_n']} mais antigos sem baixa · R$ {brl(d['antigos_total'])}",
                                      f_bs, int(xb - xa)), font=f_bs, fill=DIM)
        # a title due on a weekend is still "falling due" until the next working day (24/11/2026)
        prazo = lambda t: dia_util(dt.date.fromisoformat(t["venc"]))
        avencer = [t for t in d["titulos"] if prazo(t) >= hoje]
        vencidos = [t for t in d["titulos"] if prazo(t) < hoje][::-1]   # most recent first
        f_pl = font(F_HEAD, 17 if cv else 20)
        PILL = {"sim": ("PAGAR", GREEN), "nao": ("NÃO PAGAR", RED), "aguardando": ("AGUARDANDO", BLUE),
                "": ("A CONFERIR", DIM)}
        maxl: dict[int, int] = {}      # id(title) -> guidance lines it may take (3, fewer when the card is full)

        def orient(t: dict, late: bool, draw: bool) -> int:
            """Guidance under a title FALLING DUE with no payment scheduled (pedido Eduardo
            24/11/2026): pay or not, and what the title is about, in up to 3 lines. Returns its height."""
            if late:
                return 0
            if t["agendado"]:
                # tall panel (1920x720, 28/11/2026): a scheduled title also says what it is about, one grey line
                if H < 700 or not t.get("desc"):
                    return 0
                if draw:
                    dr.text((xa, y), fit(dr, t["desc"], fbs, int(xb - xa)), font=fbs, fill=DIM)
                return OL1
            lab, col = PILL[t.get("pagar", "")]
            pw = int(dr.textlength(lab, font=f_pl)) + 14
            txt = t.get("desc") or ("" if t.get("pagar") else "ainda sem conferência do /atualiza")
            n = maxl.get(id(t), 3)
            # the first line is shorter (the pill sits on it): wrap word by word against each line's width
            lines, cur, words = [], "", txt.split()
            for i, w in enumerate(words):
                lim = int(xb - xa - pw - 8) if not lines else int(xb - xa)
                if not cur or dr.textlength(cur + " " + w, font=fbs) <= lim:
                    cur = (cur + " " + w).strip()
                    continue
                if len(lines) == n - 1:
                    cur = cur + " " + " ".join(words[i:])     # out of lines: the rest is cut with "…"
                    break
                lines.append(cur)
                cur = w
            lines.append(fit(dr, cur, fbs, int(xb - xa - pw - 8) if not lines else int(xb - xa)))
            if draw:
                if t.get("pagar"):
                    dr.rounded_rectangle((xa, y + 2, xa + pw, y + 2 + PILLH), radius=5, fill=col)
                    dr.text((xa + 7, y + 1), lab, font=f_pl, fill=CARD)
                else:
                    dr.rounded_rectangle((xa, y + 2, xa + pw, y + 2 + PILLH), radius=5, outline=col, width=2)
                    dr.text((xa + 7, y + 1), lab, font=f_pl, fill=col)
                dr.text((xa + pw + 8, y), lines[0], font=fbs, fill=FG if t.get("pagar") else DIM)
                for i, ln in enumerate(lines[1:], 1):
                    dr.text((xa, y + OLN * i), ln, font=fbs, fill=FG)
            return OL1 + OLN * (len(lines) - 1) + 3

        def linha(t: dict, late: bool) -> None:
            nonlocal y
            y0 = y
            dd = dt.date.fromisoformat(t["venc"])
            v = "R$ " + brl(t["valor"]) if t["valor"] else "valor a definir"
            vw = dr.textlength(v, font=fb)
            dr.text((xb - vw, y), v, font=fb, fill=FG)
            dr.text((xa, y), fit(dr, t["quem"], fb, int(xb - xa - vw - 14)), font=fb, fill=FG)
            y += LN
            if t["agendado"]:
                st, c = "agendado" + (f" {t['agendado']}" if t["agendado"] != "sim" else ""), GREEN
            else:
                st, c = "sem agendamento", (RED if late else AMBER)
            sw = dr.textlength(st, font=fbs)
            dr.ellipse((xb - sw - 20, y + 5, xb - sw - 10, y + 15) if cv else (xb - sw - 22, y + 6, xb - sw - 10, y + 18), fill=c)
            dr.text((xb - sw, y), st, font=fbs, fill=c)
            quando = "hoje" if dd == hoje else f"{WD_PT[dd.weekday()]} {dd:%d/%m}"
            dr.text((xa, y), fit(dr, f"{quando} · {t['o_que']}", fbs, int(xb - xa - sw - 34)), font=fbs, fill=DIM)
            y += LS
            y += orient(t, late, True)
            # hover on /live: the whole note of the sheet (and the whole guidance, when it was cut)
            if t.get("obs") or t.get("desc"):
                lab = PILL[t.get("pagar", "")][0]
                zonas.append({"x": int(xa), "y": int(y0), "w": int(xb - xa), "h": int(y - y0),
                              "titulo": f"{t['quem']} · R$ {brl(t['valor'])} · vence {dd:%d/%m}",
                              "pagar": f"{lab} — {t['desc']}" if t.get("desc") else "",
                              "texto": t.get("obs", "")})

        # What can still be acted on in time comes first (pedido Eduardo 18/11/2026): titles
        # FALLING DUE without a payment scheduled (amber), item by item, soonest first - then the
        # overdue ones without one (red), which until then took every visible row. A title already
        # scheduled (green) is drawn only in the room the others leave. Hidden ones are counted in
        # the section's "+ N" line, coloured when some of them have no payment scheduled.
        secs = [("A VENCER", avencer, False), (f"VENCIDOS SEM BAIXA — ÚLTIMOS {VENC_ATRAS} DIAS", vencidos, True)]
        pick: list[set[int]] = [set(), set()]

        def altura(sel: list[set[int]]) -> int:
            h = 0
            for (_, lista, late), k in zip(secs, sel):
                if not lista and late:
                    continue
                itens = sum(LN + LS + orient(lista[i], late, False) for i in k)
                h += LSEC + (itens + (LPLUS if len(k) < len(lista) else 0) if lista else 30) + 4
            return h

        # Before an open title falling due is left out, its guidance gives up lines - one at a
        # time, the tallest (then the later) first - down to one line each.
        # Approved payments still without a due date (07/12/2026) keep the room of their section
        # header and ONE item at the foot of the card, whatever the dated titles need: a dated title
        # that does not fit goes into its section's "+ N" line, the waiting one stays visible.
        esp = d.get("aguardando") or []
        res = LSEC + LN + LS + 4 if esp else 0
        ye_d = ye - res
        abertos = [t for t in avencer if not t["agendado"]]
        so_abertos = [{i for i, t in enumerate(avencer) if not t["agendado"]}, set()]
        while abertos and altura(so_abertos) > ye_d - y:
            alto = max(abertos, key=lambda t: (orient(t, False, False), t["venc"]))
            if maxl.get(id(alto), 3) == 1:
                break
            maxl[id(alto)] = maxl.get(id(alto), 3) - 1

        # an open title beyond the VENC_DIAS week (28/11/2026) waits behind the overdue open ones.
        # Inside each group of A VENCER the titles marked PAGAR are offered the room first (pedido
        # Eduardo 09/12/2026: an AGUARDANDO title - boleto still to come - took the only free row while
        # a second PAGAR one sat in the "+ N" line); the visible ones are still drawn in date order.
        pag = sorted(range(len(avencer)), key=lambda i: (avencer[i].get("pagar") != "sim", i))
        perto = (hoje + dt.timedelta(days=VENC_DIAS)).isoformat()
        fila = ([(0, i) for i in pag if not avencer[i]["agendado"] and avencer[i]["venc"] <= perto]
                + [(1, i) for i, t in enumerate(vencidos) if not t["agendado"]]
                + [(0, i) for i in pag if not avencer[i]["agendado"] and avencer[i]["venc"] > perto]
                + [(0, i) for i, t in enumerate(avencer) if t["agendado"]]
                + [(1, i) for i, t in enumerate(vencidos) if t["agendado"]])
        for si, i in fila:
            pick[si].add(i)
            if altura(pick) > ye_d - y:
                pick[si].discard(i)
        for (titulo, lista, late), k in zip(secs, pick):
            if not lista and late:
                continue
            if y + LSEC + LPLUS > ye_d:
                break
            dr.text((xa, y), titulo, font=f_s, fill=RED if late else DIM)
            sem = sum(1 for t in lista if not t["agendado"])
            if sem and not late:           # the count that asks for action, on the section's line
                tag = f"{sem} SEM AGENDAMENTO"
                dr.text((xb - dr.textlength(tag, font=f_s), y), tag, font=f_s, fill=AMBER)
            y += LSEC
            if not lista:
                dr.text((xa, y), "nenhum título nos próximos dias", font=fbs, fill=DIM)
                y += 30
            for i, t in enumerate(lista):
                if i in k:
                    linha(t, late)
            resto = [t for i, t in enumerate(lista) if i not in k]
            if resto:
                ag = sum(1 for x in resto if x["agendado"])
                sa = len(resto) - ag           # hidden AND without a payment scheduled: say it, in colour
                nota = (f" ({sa} sem agend.)" if sa and ag else
                        f" ({ag} agendado{'s' if ag > 1 else ''})" if ag else "")
                dr.text((xa, y), fit(dr, f"+ {len(resto)}{nota} · R$ {brl(sum(x['valor'] for x in resto))}",
                                     fbs, int(xb - xa)), font=fbs, fill=(RED if late else AMBER) if sa else DIM)
                y += LPLUS
            y += 4
        # AGUARDANDO ENTREGA/NF (pedido Eduardo 07/12/2026): approved payments with no due date yet -
        # supplier, amount, expected date ("sem data" when unknown) and what it is about. Blue, never
        # "pagar" nor overdue; as many as fit, the rest in one "+ N" line.
        if esp and y + LSEC + LN + LS <= ye:
            tot = f"{len(esp)} · R$ {brl(sum(t['valor'] for t in esp))}" if len(esp) > 1 else ""
            dr.text((xa, y), "AGUARDANDO ENTREGA/NF", font=f_s, fill=BLUE)
            if tot:
                dr.text((xb - dr.textlength(tot, font=f_s), y), tot, font=f_s, fill=BLUE)
            y += LSEC
            for i, t in enumerate(esp):
                falta = len(esp) - i
                if y + LN + LS + (LPLUS if falta > 1 else 0) > ye and i:
                    resto = esp[i:]
                    dr.text((xa, y), fit(dr, f"+ {len(resto)} aguardando · R$ {brl(sum(x['valor'] for x in resto))}",
                                         fbs, int(xb - xa)), font=fbs, fill=BLUE)
                    y += LPLUS
                    break
                y0 = y
                v = "R$ " + brl(t["valor"]) if t["valor"] else "valor a definir"
                vw = dr.textlength(v, font=fb)
                dr.text((xb - vw, y), v, font=fb, fill=FG)
                dr.text((xa, y), fit(dr, t["quem"], fb, int(xb - xa - vw - 14)), font=fb, fill=FG)
                y += LN
                pv = dt.date.fromisoformat(t["previsto"]) if t.get("previsto") else None
                # an open delivery in the Diário = not delivered yet, whatever its date (late or "a definir")
                st = ("aguardando entrega" if (pv and pv >= hoje) or (t.get("previsto_fonte") or "").startswith("diário")
                      else "aguardando NF")
                sw = dr.textlength(st, font=fbs)
                dr.ellipse((xb - sw - 20, y + 5, xb - sw - 10, y + 15) if cv else (xb - sw - 22, y + 6, xb - sw - 10, y + 18),
                           fill=BLUE)
                dr.text((xb - sw, y), st, font=fbs, fill=BLUE)
                quando = f"entrega {WD_PT[pv.weekday()]} {pv:%d/%m}" if pv else "sem data"
                sobre = t.get("desc_card") or t.get("descricao") or t["o_que"]
                dr.text((xa, y), fit(dr, f"{quando} · {sobre}", fbs, int(xb - xa - sw - 34)), font=fbs, fill=DIM)
                y += LS
                zonas.append({"x": int(xa), "y": int(y0), "w": int(xb - xa), "h": int(y - y0),
                              "titulo": f"{t['quem']} · R$ {brl(t['valor'])} · {quando} · aguardando entrega/NF",
                              "pagar": f"AGUARDANDO — {t['desc_card']}" if t.get("desc_card") else "",
                              "texto": t.get("obs", "")})
            y += 4
        # The room the tall panel leaves (28/11/2026): the open titles OLDER than the window, one
        # line each, most recent first - until then only the count and the sum at the bottom.
        velhos = d.get("antigos") or []
        if velhos and y + 27 + 26 <= ye:
            dr.text((xa, y), "MAIS ANTIGOS SEM BAIXA", font=f_s, fill=DIM)
            y += 27
            for i, a in enumerate(velhos):
                if y + 26 > ye:
                    break
                ad = dt.date.fromisoformat(a["venc"])
                v = "R$ " + brl(a["valor"]) if a["valor"] else "—"
                vw = dr.textlength(v, font=f_bs)
                dr.text((xb - vw, y), v, font=f_bs, fill=FG)
                dr.text((xa, y), f"{ad:%d/%m}", font=f_bs, fill=GREEN if a["agendado"] else RED)
                dr.text((xa + 62, y), fit(dr, f"{a['quem']} · {a['o_que']}", f_bs, int(xb - xa - 62 - vw - 12)),
                        font=f_bs, fill=DIM)
                y += 26

    # 3 — suppliers on site (pedido Eduardo 23/11/2026): ONE row per happening. A truck of today
    # that matches an item the Diário expected becomes a single row under PRESENTE HOJE (it used
    # to show twice: the truck and the item). Checked box = the supplier was identified today
    # (camera + Claudinho >= HOJE_CONF, or a tagged device on the Wi-Fi) - presence, NOT "done":
    # green stays for what a Diário recorded.
    # Smaller type in this card (pedido Eduardo 09/12/2026): 20/17 px, the sizes VENCIMENTOS uses next to
    # VEÍCULOS NA OBRA, instead of 24/20 - long items took three lines and pushed the concluded ones out.
    f3b, f3s = font(F_BODY, 20), font(F_BODY, 17)
    dj = CACHE["diario"]["data"]
    xa, y, xb, ye = head("entregas", "FORNECEDORES NA OBRA", f"{WD_PT[now.weekday()]} {now:%d/%m}", "diario")
    if dj:
        dd = dt.date.fromisoformat(dj["date"])
        col = {"part": AMBER, "no": RED}
        rows = [e for e in dj["entregas"] if not _filler(e)]
        feitos = [dict(e, _dia=dd) for e in rows if _recebido(e)]
        falta = [e for e in rows if not _recebido(e)]
        ja = {(_key(e["contrato"]), _key(e["o_que"])) for e in feitos}
        for a in dj.get("anteriores") or []:           # concluded in the diaries before the last one
            ad = dt.date.fromisoformat(a["date"])
            for e in a["entregas"]:
                k = (_key(e["contrato"]), _key(e["o_que"]))
                if not _filler(e) and _recebido(e) and k not in ja:
                    ja.add(k)
                    feitos.append(dict(e, _dia=ad))
        tw = int(xb - xa - 24)
        hj = CACHE["hoje"]["data"]
        hd = dt.date.fromisoformat(hj["dia"]) if hj else now.date()
        antes = hd.isoformat() > dj["date"]             # tonight's Diário is not out yet
        presentes = _presentes(_com_concretagem(hj["caminhoes"], hj.get("concretagem")) if hj and antes else [], falta,
                               CACHE["rede"]["data"] if antes and hd == now.date() else None, hd, now)
        if presentes:
            dr.text((xa, y), "PRESENTE HOJE" if hd == now.date() else f"PRESENTE {WD_PT[hd.weekday()].upper()} {hd:%d/%m}",
                    font=f_s, fill=DIM)
            fonte = " · ".join(x for x in ("pela câmera" if any(not r.get("rede") for r in presentes) else "",
                                           "pela rede" if any(r.get("rede") for r in presentes) else "") if x)
            dr.text((xb - dr.textlength(fonte, font=f3s), y + 2), fonte, font=f3s, fill=BLUE)
            y += 27
            for i, r in enumerate(presentes):
                if y + 46 > ye - 120:                    # always leave room for the Diário's sections
                    dr.text((xa, y - 2), f"+ {len(presentes) - i}", font=f3s, fill=DIM)
                    y += 24
                    break
                ok = r["box"] == "ok"                    # confirmed in the group: green ✓ (Eduardo 20/11/2026)
                on = r["box"] == "on" or ok
                cc = GREEN if ok else BLUE if on else AMBER if r["box"] == "fraco" else DIM
                dr.rounded_rectangle((xa - 1, y + 6, xa + 13, y + 20), radius=3, fill=cc if on else None, outline=cc, width=2)
                if on:
                    dr.line([(xa + 2, y + 13), (xa + 5, y + 17), (xa + 10, y + 9)], fill=CARD, width=3)
                dr.text((xa + 24, y), fit(dr, r["titulo"], f3b, tw), font=f3b, fill=FG)
                y += 24
                sw = dr.textlength(r["st"], font=f3s)
                dr.text((xb - sw, y), r["st"], font=f3s, fill=BLUE if on else DIM)
                det = r["det"]                           # no room: drop the last note rather than cut a word
                while " · " in det and dr.textlength(det, font=f3s) > tw - sw - 12:
                    det = det.rsplit(" · ", 1)[0]
                dr.text((xa + 24, y), fit(dr, det, f3s, int(tw - sw - 12)), font=f3s,
                        fill=GREEN if ok else AMBER if r["box"] == "fraco" else DIM)
                y += 22
            y += 4

        def bloco(e: dict, done: bool, maxl: int, draw: bool) -> int:
            """Height of one delivery; draws it at y when asked."""
            c = GREEN if done else col.get(e["status"], DIM)
            dia = e.get("_dia", dd)
            lines = wrap(dr, e["o_que"], f3b, tw)
            if len(lines) > maxl:
                lines = lines[:maxl - 1] + [fit(dr, " ".join(lines[maxl - 1:]), f3b, tw)]
            # The Diário writes from its own day ("executada ontem"): on the panel, days later, that
            # reads wrong - relative words become that day's date. And it often says the same thing
            # twice ("no canteiro até 19/11" / "no canteiro"): a concluded item shows it ONCE, in
            # green on the right; the grey line keeps only the vendor.
            st, prev = _abs_dia(e["status_label"], dia, now.date()), _abs_dia(e["previsto"], dia, now.date())
            if not prev.strip("—-– "):
                prev = ""
            if not done and e["status"] not in col and re.search(r"n[ãa]o esperad", st, re.I):
                # "não esperada" was true on the Diário's day; under PREVISTO it only says WHEN
                m = re.search(r"semana \d+|\b\d{1,2}/\d{1,2}\b", prev)
                st = m.group(0) if m else "sem data"
            elif done and prev and (RECEBIDO_RE.search(prev) or not RECEBIDO_RE.search(st)):
                if RECEBIDO_RE.search(prev):
                    st, prev = prev, ""
            elif prev and (_key(prev) == _key(st) or _key(st) in _key(prev)):
                st, prev = prev, ""
            if done and not re.search(r"\d{1,2}/\d{1,2}", st):   # every concluded item says its day
                st = f"{WD_PT[dia.weekday()]} {dia:%d/%m}"
            det = " · ".join(t for t in (re.sub(r"^CON-\d+\w?\s*", "", e["contrato"]).strip("—-– "), prev) if t)
            sw = dr.textlength(st, font=f3s)
            # A short status sits on the right of the grey line. A long one ("'marcar a
            # concretagem' é item do plano", 16/11/2026) left the grey text no room and was drawn
            # over it: past half of the width the status takes its own line(s) under the grey text.
            largo = sw > tw * 0.5
            dw = tw if largo else int(tw - sw - 14)
            dl = wrap(dr, det, f3s, dw)[:2] if det else []
            if len(dl) == 2:
                dl[1] = fit(dr, " ".join(wrap(dr, det, f3s, dw)[1:]), f3s, tw)
            sl = wrap(dr, st, f3s, tw)[:2] if largo else []
            if len(sl) == 2:
                sl[1] = fit(dr, " ".join(wrap(dr, st, f3s, tw)[1:]), f3s, tw)
            if draw:
                if done or e["status"] in col:
                    dr.ellipse((xa, y + 7, xa + 12, y + 19), fill=c)
                else:                                   # expected, nothing happened yet: hollow
                    dr.ellipse((xa, y + 7, xa + 12, y + 19), fill=None, outline=DIM, width=2)
                yy = y
                for ln in lines:
                    dr.text((xa + 24, yy), ln, font=f3b, fill=FG)
                    yy += 24
                if not largo:
                    dr.text((xb - sw, yy), st, font=f3s, fill=c)
                for ln in dl:
                    dr.text((xa + 24, yy), ln, font=f3s, fill=DIM)
                    yy += 21
                for ln in sl:
                    dr.text((xa + 24, yy), ln, font=f3s, fill=c)
                    yy += 21
            return 24 * len(lines) + 21 * max(1, len(dl) + len(sl)) + 8

        secs = [("PREVISTO", falta, False, f"diário de {WD_PT[dd.weekday()]} {dd:%d/%m}"),
                ("CONCLUÍDO RECENTEMENTE", feitos, True, "")]
        maxl = 4   # as many lines of text per item as the card has room for
        # (the concluded list is cut with "+ N" anyway: only its first item counts here, so the
        #  EXPECTED items are not squeezed to one line to make room for old news - 28/11/2026)
        while maxl > 1 and sum(27 + (sum(bloco(e, d, maxl, False) for e in (li[:1] if d else li)) if li else 30) + 6
                               for _, li, d, _n in secs if li or not d) > ye - y:
            maxl -= 1
        for titulo, lista, done, nota in secs:
            if not lista and done:
                continue
            if y + 27 + 30 > ye:
                break
            dr.text((xa, y), titulo, font=f_s, fill=DIM)
            if nota:
                dr.text((xb - dr.textlength(nota, font=f3s), y + 2), nota, font=f3s, fill=DIM)
            y += 27
            if not lista:
                dr.text((xa, y), "nada previsto no último diário", font=f3s, fill=DIM)
                y += 30
            for i, e in enumerate(lista):
                h = bloco(e, done, maxl, False)
                if y + h > ye:
                    dr.text((xa, y - 4), f"+ {len(lista) - i}", font=f3s, fill=DIM)
                    break
                bloco(e, done, maxl, True)
                y += h
            y += 6

    # 4 — week plan (type 24 -> 18 on 09/12/2026, pedido Eduardo: a shorter card, VEÍCULOS under it)
    p_b, p_s, p_h, p_x = font(F_BODY, 18), font(F_BODY, 16), font(F_SEMI, 18), font(F_HEAD, 24)
    pl = CACHE["plano"]["data"]
    xa, y, xb, ye = head("plano", f"PLANO DA SEMANA {pl['week']}" if pl else "PLANO DA SEMANA", pl["range"] if pl else "", "plano")
    if pl:
        marks = []
        if dj and dj.get("week") == pl["week"]:
            marks = dj["plano"]
        col = {"ok": GREEN, "part": AMBER, "no": RED, "na": DIM}
        itens = pl["itens"] or ["(semana sem plano na planilha)"]
        # Ênio's own "Realizado" column decides when it is filled: a line he struck through there
        # was NOT executed; an unstruck one was. The Diário's marks only fill what he left out.
        real = [dict(r, item=r["t"]) for r in (pl.get("real") or [])]
        usados: set[int] = set()
        # two lines per item when all of them fit - counting only the items that need the second
        _pw = int(xb - xa - 20 - 150)
        pmax = 2 if y + sum(23 + (21 if len(wrap(dr, i, p_b, _pw)) > 1 else 0) for i in itens) <= ye else 1
        for it in itens:
            if y + 23 > ye:
                break
            rm = _match(it, real) if real else None
            if rm:
                usados.add(id(rm))
            if rm and rm["x"]:
                dr.ellipse((xa, y + 7, xa + 11, y + 18), fill=None, outline=RED, width=2)
                txt = fit(dr, it, p_b, int(xb - xa - 20))
                dr.text((xa + 20, y), txt, font=p_b, fill=DIM)
                dr.line((xa + 20, y + 13, xa + 20 + dr.textlength(txt, font=p_b), y + 13), fill=DIM, width=2)
                y += 23
                continue
            m = {"status": "ok", "status_label": ""} if rm else _match(it, marks)
            c = col.get(m["status"], DIM) if m else LINE
            dr.ellipse((xa, y + 7, xa + 11, y + 18), fill=c if m else None, outline=c if m else DIM, width=2)
            st = m["status_label"] if m and m["status"] != "ok" else ""   # green dot says "concluído"
            sw = dr.textlength(st, font=p_s) if st else 0
            if st:
                dr.text((xb - sw, y + 2), st, font=p_s, fill=c)
            pw = int(xb - xa - 20 - sw - (14 if st else 0))
            lns = wrap(dr, it, p_b, pw)
            if len(lns) > pmax:
                lns = lns[:pmax - 1] + [fit(dr, " ".join(lns[pmax - 1:]), p_b, pw)]
            for ln in lns:
                dr.text((xa + 20, y), ln, font=p_b, fill=FG)
                y += 21
            y += 2
        # What was done beyond the plan is listed in full, under its own heading - it comes before
        # next week's plan, which only gets the room that is left (pedido Eduardo 15/11/2026).
        extras = [r for r in real if id(r) not in usados and not r["x"]]
        if extras and y + 22 + 28 <= ye:
            y += 4
            dr.text((xa, y), f"ALÉM DO PLANO — {len(extras)} FEITO{'S' if len(extras) > 1 else ''}", font=p_h, fill=GREEN)
            y += 22
            for i, r in enumerate(extras):
                if y + 22 > ye:
                    dr.text((xa + 20, y - 2), f"+ {len(extras) - i}", font=p_s, fill=DIM)
                    break
                lns = wrap(dr, r["t"], p_b, int(xb - xa - 20))
                if y + 22 * len(lns) > ye:            # no room for the whole text: one line, cut
                    lns = [fit(dr, r["t"], p_b, int(xb - xa - 20))]
                dr.text((xa + 1, y - 3), "+", font=p_x, fill=GREEN)
                for ln in lns:
                    dr.text((xa + 20, y), ln, font=p_b, fill=FG)
                    y += 22
                y += 1
        nx = pl.get("proxima")
        if nx and y + 46 < ye:
            y += 6
            dr.text((xa, y), f"PRÓXIMA — SEMANA {nx['week']} ({nx['range']})", font=p_h, fill=DIM)
            y += 22
            for it in nx["itens"]:
                if y + 20 > ye:
                    break
                dr.text((xa, y), fit(dr, "· " + it, p_s, int(xb - xa)), font=p_s, fill=DIM)
                y += 20
    # 5 — ENERGIA and INTERNET of the canteiro (28/11/2026; two small cards since 09/12/2026, 106 px
    # wide so VEÍCULOS NA OBRA has the room): the same grammar in both - now · outages in 24 h · when
    # the last one was and how long · the last 24 h as a strip, one over the other, so an internet
    # outage under a power outage reads as cause and effect. The counts of 7 d / 30 d and the list of the
    # outages with their causes left the panel that day: /painel.json `link`. The big number of both is
    # the availability of the last 7 days; the nobreak's charge is the thin vertical bar of ENERGIA,
    # no value (pedido Eduardo 09/12/2026: "98%" read as an uptime and was the battery).
    if ei_on:
        u, ant = CACHE["ups"]["data"], CACHE["antena"]["data"]
        agora = time.time()
        lk = link_resumo(agora)
        f_h, f_n2, f_n3 = font(F_HEAD, 22), font(F_HEAD, 31), font(F_HEAD, 22)
        f_m, f_x = font(F_BODY, 14), font(F_BODY, 13)
        hoje_d = dt.datetime.fromtimestamp(agora, TZ).date()

        def dur(s: float) -> str:
            return f"{int(s // 3600)} h {int(s % 3600 // 60):02d}" if s >= 3600 else \
                f"{round(s / 60)} min" if s >= 60 else f"{int(s)} s"

        def mini(nome: str, num: str, cor, l1: str, c1, n24: int | None, desde: float | None,
                 quedas: list, ruins: list = (), carga: float | None = None) -> None:
            """quedas: [(start, end or None)], any order; ruins: [(start, end)] painted amber."""
            x0, y0, x1, _ = boxes[nome.lower()]
            xa, xb = x0 + 10, x1 - 10
            dr.text((xa, y0 + 9), nome, font=f_h, fill=AMBER)
            dr.line((xa, y0 + 42, xb, y0 + 42), fill=LINE, width=2)
            xs = xb
            if carga is not None:                       # battery: green, amber < 50 %, red < 20 % (the alert's limit)
                xs = xb - 13
                bx, b0, b1 = xb - 9, y0 + 54, y0 + 102
                dr.rectangle((bx + 3, b0 - 4, xb - 3, b0 - 1), fill=(84, 92, 106))
                dr.rounded_rectangle((bx, b0, xb, b1), radius=2, fill=(38, 44, 54), outline=(84, 92, 106))
                alt = round((b1 - b0 - 4) * max(0.0, min(1.0, carga / 100)))
                if alt:
                    dr.rectangle((bx + 2, b1 - 2 - alt, xb - 2, b1 - 2),
                                 fill=GREEN if carga >= 50 else AMBER if carga >= 20 else RED)
            dr.text((xa, y0 + 46), num, font=f_n2, fill=cor)
            dr.text((xa, y0 + 86), fit(dr, l1, f_m, int(xs - xa)), font=f_m, fill=c1)
            nt = "—" if n24 is None else str(n24)
            dr.text((xa, y0 + 104), nt, font=f_n3, fill=DIM if n24 is None else RED if n24 else GREEN)
            x = xa + dr.textlength(nt, font=f_n3) + 5
            dr.text((x, y0 + 113), fit(dr, "quedas 24 h", f_x, int(xb - x) + 2), font=f_x, fill=DIM)
            # the last outage: "última queda" (or its day), then when and how long
            if quedas:
                t0, t1 = max(quedas, key=lambda q: q[0])
                d0 = dt.datetime.fromtimestamp(t0, TZ)
                if t1:
                    dr.text((xa, y0 + 133), "última queda" if d0.date() == hoje_d else f"última {d0:%d/%m}", font=f_x, fill=DIM)
                    dr.text((xa, y0 + 148), f"{d0:%H:%M} · {dur(t1 - t0)}", font=f_x, fill=(196, 203, 214))
                else:
                    dr.text((xa, y0 + 133), "em curso", font=f_x, fill=RED)
                    dr.text((xa, y0 + 148), "desde " + (f"{d0:%H:%M}" if d0.date() == hoje_d else f"{d0:%d/%m}"), font=f_x, fill=RED)
            elif desde:
                dr.text((xa, y0 + 133), "sem quedas", font=f_x, fill=(196, 203, 214))
                dr.text((xa, y0 + 148), f"desde {dt.datetime.fromtimestamp(desde, TZ):%d/%m}", font=f_x, fill=DIM)
            y = y0 + 168
            px = lambda ts: xa + (xb - xa) * max(0.0, min(1.0, (ts - (agora - 86400)) / 86400))
            dr.rectangle((xa, y, xb, y + 10), fill=(38, 44, 54))             # no record
            if desde is not None and desde < agora:
                dr.rectangle((px(desde), y, xb, y + 10), fill=(30, 74, 48))
            for t0, t1, c in [(*r, AMBER) for r in ruins] + [(q0, q1 or agora, RED) for q0, q1 in quedas]:
                if t1 > agora - 86400:
                    dr.rectangle((px(t0), y, max(px(t1), px(t0) + 2), y + 10), fill=c)

        def pct(disp: float | None) -> tuple[str, tuple]:
            if disp is None:
                return "—", DIM
            return ("100%" if disp >= 99.95 else f"{disp:.1f}%".replace(".", ","),
                    GREEN if disp >= 99 else AMBER if disp >= 95 else RED)

        if u:
            batt, st, rt, jan = u.get("batt"), u.get("state"), u.get("runtime_s"), u.get("janelas") or {}
            if st == "battery":
                l1, c1 = (f"bat. {int(rt // 60)} min" if rt else "na bateria"), RED
            elif st == "returning":
                l1, c1 = "voltando", AMBER
            elif st == "grid":
                l1, c1 = "na rede", FG
            else:
                l1, c1 = "sem dados", AMBER
            if age_txt("ups")[0]:
                l1, c1 = "sem dados", AMBER
            # 7 days (less while the record is younger) with power from the grid: from the outages
            # themselves, the one in course included
            ini = max(agora - 7 * 86400, u.get("desde") or agora)
            qs = [(q["start_ts"], q.get("end_ts")) for q in u.get("quedas") or []]
            ep = u.get("episode") or {}
            if st == "battery" and ep.get("start_ts") and all(abs(t0 - ep["start_ts"]) > 60 for t0, _ in qs):
                qs.append((ep["start_ts"], None))
            fora = sum(max(0.0, (t1 or agora) - max(t0, ini)) for t0, t1 in qs)
            num, nc = pct(None if agora - ini < 600 else 100.0 * (1 - fora / (agora - ini)))
            mini("ENERGIA", num, nc, l1, c1, (jan.get("24h") or {}).get("activations", 0), u.get("desde"), qs, carga=batt)
        else:
            mini("ENERGIA", "—", DIM, "sem dados", AMBER, None, None, [])
        # availability measured from Blumenau; the antenna says how it is doing
        num, nc = pct(lk["7d"]["disp"])
        a0 = (ant or {}).get("agora") or {}
        if lk["fora"]:
            l1, c1 = "sem contato", RED
        elif ant and not a0:
            l1, c1 = "sem leitura", AMBER          # the antenna does not answer
        else:
            l1, c1 = (f"{a0['lat_ms']:.0f} ms" if a0.get("lat_ms") else "online"), FG
        ruins = [(m["ts"], m["ts"] + 60) for m in (ant or {}).get("minutos") or []
                 if m["ok"] and ((m.get("s_sem_link") or 0) >= 5 or (m.get("perda") or 0) >= 0.05)]
        mini("INTERNET", num, nc, l1, c1, lk["24h"]["n"], lk["desde"], [(e[0], e[1]) for e in lk["eps"]], ruins)
    with LOCK:
        ZONAS[:] = zonas
    if VEIC_ON:
        with VEIC_LOCK:
            card = VCARD["img"]
        if card is not None:
            im.paste(card, VEIC_GEO[:2])
    return im


RECEBIDO_RE = re.compile(r"\b(entreg(ue|ues|a|ou)|recebid[oa]s?|executad[oa]s?|conclu[ií]d[oa]s?|"
                         r"descarregad[oa]s?|retirad[oa]s?|instalad[oa]s?|chegou|chegaram|no canteiro)\b", re.I)


def _recebido(e: dict) -> bool:
    """Has this delivery already happened? The Diário marks most of them `na` and says it in words
    ("entregue seg 09/11", "executada ontem", "no canteiro"), so the label decides."""
    if e["status"] == "ok":
        return True
    if e["status"] in ("no", "part"):
        return False
    return bool(RECEBIDO_RE.search(e["status_label"]) or RECEBIDO_RE.search(e["previsto"]))


def _compat(tipo: str, o_que: str) -> bool:
    """May a truck of this kind (Claudinho: entrega · retirada · serviço…) be the expected item?
    Only an explicit clash refuses: a "retirada" truck never closes an "Entrega de…" item."""
    k, q = _key(tipo), _key(o_que)
    if k.startswith("retir"):
        return "retir" in q or "entreg" not in q
    if k.startswith("entreg"):
        return "entreg" in q or "retir" not in q
    return True


def _presentes(caminhoes: list[dict], falta: list[dict], rede: dict | None, hd: dt.date, now: dt.datetime) -> list[dict]:
    """Rows of PRESENTE HOJE: {box: ok | on | fraco | nao, titulo, det, st[, rede]}. ``ok`` = the group
    confirmed what the truck was (green ✓, "confirmado · Ênio 11:41"; Claudinho's revision). A truck identified
    with >= HOJE_CONF that matches ONE expected item of its contract takes that item out of
    `falta` (mutated) and shows as a single row with the item's own words. Below HOJE_CONF, or
    with no answer, the box stays empty and nothing moves. A tag on the site Wi-Fi with no truck
    of that company is a row too (suppliers that come by car) - REDE_AVISO_FORA never shows."""
    out: list[dict] = []
    for t in caminhoes:
        if t.get("concretagem"):                     # the pump counter's row (one per pour)
            out.append(_linha_concretagem(t, falta))
            continue
        ident = bool(t["empresa"])
        ult = t.get("ultima") or t["chegou"]          # last arrival of the row (same contract again)
        hh, mm = (int(x) for x in ult.split(":"))
        idade = (now - dt.datetime.combine(hd, dt.time(hh, mm), TZ)).total_seconds()
        st = ((f"saiu {t['saiu']}" if t.get("so_saida") else f"{t['chegou']} → {t['saiu']}") if t["saiu"] else
              f"no canteiro desde {ult}" if 0 <= idade < 7200 else f"{ult} · saída não vista")
        cf = t.get("confirmado")
        if cf:                                       # the group said what it was (adendo 0016, fase 2)
            item = None
            if t["con"]:
                cands = [e for e in falta if e["contrato"].split(" ")[0] == t["con"] and _compat(t["tipo"], e["o_que"])]
                item = cands[0] if len(cands) == 1 else None
            if item:
                falta.remove(item)
            quem = t.get("quem") or t["empresa"] or "Caminhão"
            tit = item["o_que"] if item else (f"{quem} — {t['o_que']}" if t["o_que"] else quem)
            if st.startswith("no canteiro desde"):   # short, so "confirmado · Ênio 11:41" fits beside it
                st = st.replace("no canteiro desde", "desde", 1)
            out.append({"box": "ok", "titulo": tit[:1].upper() + tit[1:], "empresa": t["empresa"],
                        "det": " · ".join(x for x in (f"confirmado\u00a0·\u00a0{cf['por']}\u00a0{cf['em']}".strip(),   # one block: the width cut drops the CON first
                                                      t["con"], "no previsto" if item else "") if x),
                        "st": st})
            continue
        if not (ident and t["conf"] >= HOJE_CONF):
            out.append({"box": "fraco" if ident else "nao", "titulo": "Caminhão " + (t["veiculo"] or "de tipo incerto"),
                        "det": f"provável {t['conf']} % · {t['empresa']}" if ident else "não identificado", "st": st})
            continue
        item = None
        if t["con"]:
            cands = [e for e in falta if e["contrato"].split(" ")[0] == t["con"] and _compat(t["tipo"], e["o_que"])]
            item = cands[0] if len(cands) == 1 else next(
                (e for e in cands if _key(t["tipo"])[:5] and _key(t["tipo"])[:5] in _key(e["o_que"])), None)
        if item:
            falta.remove(item)
        oq = t["o_que"] or f"{t['tipo']} — {t['empresa']}"
        quem = re.sub(r"^CON-\d+\w?\s*", "", item["contrato"]).strip("—-– ") if item else ""
        n = len(t["horas"])
        out.append({"box": "on", "titulo": item["o_que"] if item else oq[:1].upper() + oq[1:], "empresa": t["empresa"],
                    "det": " · ".join(x for x in (quem or t["empresa"], f"{n} caminhões" if n > 1 else "",
                                                  "no previsto" if item else "fora do previsto") if x),
                    "st": st})
    grupos: dict[str, dict] = {}
    for u in (rede or {}).get("unicos") or []:
        tg = u.get("tag") or ""
        if not tg or tg.lower() in REDE_AVISO_FORA:
            continue
        g = grupos.setdefault(tg, {"n": 0, "t0": u.get("t0") or u["ts"], "ts": u["ts"], "on": False})
        g["n"] += 1
        g["t0"], g["ts"], g["on"] = min(g["t0"], u.get("t0") or u["ts"]), max(g["ts"], u["ts"]), g["on"] or bool(u.get("on"))
    for tg, g in sorted(grupos.items(), key=lambda kv: kv[1]["t0"]):
        k = _key(tg)
        if any(r.get("empresa") and (k in _key(r["empresa"]) or _key(r["empresa"]) in k) for r in out):
            continue                                     # that company's truck is already a row
        h0, h1 = (dt.datetime.fromtimestamp(x, TZ) for x in (g["t0"], g["ts"]))
        out.append({"box": "on", "rede": True, "titulo": tg,
                    "det": ("1 aparelho" if g["n"] == 1 else f"{g['n']} aparelhos") + " no Wi-Fi · sem caminhão",
                    "st": f"desde {h0:%H:%M}" if g["on"] else f"{h0:%H:%M} – {h1:%H:%M}"})
    return out


REL_DIA = {"anteontem": -2, "ontem": -1, "hoje": 0, "amanhã": 1, "amanha": 1}


def _abs_dia(txt: str, ref: dt.date, today: dt.date) -> str:
    """"executada ontem" in the Diário of Fri 13/11, read on Sunday -> "executada qui 12/11"."""
    if ref == today:
        return txt

    def sub(m: re.Match) -> str:
        d = ref + dt.timedelta(days=REL_DIA[m.group(0).lower()])
        return f"{WD_PT[d.weekday()]} {d:%d/%m}"
    return re.sub(r"\b(anteontem|ontem|hoje|amanh[ãa])\b", sub, txt, flags=re.I)


def _filler(e: dict) -> bool:
    """The Diário's closing row "Nenhuma outra entrega prevista para hoje" is not a delivery."""
    return not e["contrato"].strip("—-– ") and e["o_que"].lower().startswith(("nenhum", "sem "))


def wrap(dr: ImageDraw.ImageDraw, txt: str, f, maxw: int) -> list[str]:
    lines, cur = [], ""
    for w in txt.split(" "):
        t = (cur + " " + w).strip()
        if dr.textlength(t, font=f) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())[:40]


def _match(item: str, marks: list[dict]) -> dict | None:
    """The Diário rewrites the sheet's wording (and fixes its typos): closest item above 0.7."""
    import difflib  # noqa: WPS433
    k, best, score = _key(item), None, 0.7
    for m in marks:
        r = difflib.SequenceMatcher(None, k, _key(m["item"])).ratio()
        if r > score:
            best, score = m, r
    return best


# ------------------------------------------------------------------ últimas detecções (miniaturas)
# The last DET_N review items of each lens, as Frigate's own preview GIFs, for the /live page to
# lay over the video like Frigate's live dashboard does (pedido Eduardo 23/11/2026). No filter by
# duration and no expiry: always the last three, however old (his rules of the same day). Only
# ENDED items — Frigate has no preview of one still open. A thread of its own: the GIFs must not
# wait for the 60 s render tick, and a slow Frigate must not hold the panel.
FRIGATE_URL = E("FRIGATE_URL", "http://bnu-frigate:5000").rstrip("/")
DET_CAMS = [c.strip() for c in E("DET_CAMERAS", "canteiro_fixa,canteiro").split(",") if c.strip()]
DET_N = int(E("DET_N", "3"))
DET_S = int(E("DET_S", "15"))
DET_CLIP_MAX = int(E("DET_CLIP_MAX_MB", "120")) * 1024 * 1024
DET_CLIP_KEEP = int(E("DET_CLIP_KEEP", "6"))
DET_ID_RE = re.compile(r"^[0-9]+\.[0-9]+-[a-z0-9]+$")
DET_LOCK = threading.Lock()
DET = {"ts": 0.0, "erro": None, "cams": {c: [] for c in DET_CAMS}, "gifs": {}}
DET_CLIP_LOCKS: dict[str, threading.Lock] = {}


def _frigate(path: str, timeout: float = 15) -> bytes:
    with urllib.request.urlopen(FRIGATE_URL + path, timeout=timeout) as r:
        return r.read()


def det_refresh() -> None:
    cams: dict[str, list] = {}
    gifs = dict(DET["gifs"])
    for cam in DET_CAMS:
        # A few more than DET_N: the newest ones may still be open or have no preview yet.
        items = json.loads(_frigate(f"/api/review?cameras={cam}&limit={DET_N + 6}"))
        out = []
        for it in sorted(items, key=lambda i: -i["start_time"]):
            rid = it.get("id", "")
            if len(out) >= DET_N or not it.get("end_time") or not DET_ID_RE.match(rid):
                continue
            if rid not in gifs:
                try:
                    gif = _frigate(f"/api/review/{rid}/preview")
                except OSError:
                    continue                      # preview not there yet: next round
                if gif[:3] != b"GIF":
                    continue
                gifs[rid] = gif
            d = it.get("data") or {}
            out.append({"id": rid, "start": it["start_time"], "end": it["end_time"],
                        "sev": it.get("severity") or "detection", "objetos": d.get("objects") or []})
        cams[cam] = out
    keep = {i["id"] for lst in cams.values() for i in lst}
    with DET_LOCK:
        DET["cams"], DET["gifs"] = cams, {k: v for k, v in gifs.items() if k in keep}
        DET["ts"], DET["erro"] = time.time(), None


def det_loop() -> None:
    while True:
        try:
            det_refresh()
        except Exception as ex:  # noqa: BLE001 — the last good list stays
            with DET_LOCK:
                DET["erro"] = f"{ex.__class__.__name__}: {ex}"[:200]
        time.sleep(DET_S)


def det_clip(rid: str) -> Path | None:
    """The recording of one listed review item, fetched from Frigate on the first click and kept
    on disk (Frigate streams it chunked, with no Range — a browser cannot seek it, iOS not even
    play it; from a file we can answer Range)."""
    with DET_LOCK:
        it = next((i | {"cam": c} for c, lst in DET["cams"].items() for i in lst if i["id"] == rid), None)
        lock = DET_CLIP_LOCKS.setdefault(rid, threading.Lock())
    if not it:
        return None
    d = STATE_DIR / "det-clips"
    f = d / f"{rid}.mp4"
    with lock:
        if f.exists():
            return f
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{rid}.tmp"
        url = f"{FRIGATE_URL}/api/{it['cam']}/start/{it['start'] - 2:.0f}/end/{it['end'] + 2:.0f}/clip.mp4"
        n = 0
        with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as o:
            while chunk := r.read(1 << 16):
                n += len(chunk)
                if n > DET_CLIP_MAX:
                    break
                o.write(chunk)
        if not n or n > DET_CLIP_MAX:
            tmp.unlink(missing_ok=True)
            return None
        # Frigate's clip is fragmented HEVC tagged `hev1`: Chrome plays it, Safari (macOS/iOS)
        # refuses it and the page fell back to the enlarged GIF (seen by Eduardo, 23/11/2026).
        # Rewrap — no re-encode — as `hvc1` with the index up front, which both play.
        out = d / f"{rid}.remux.mp4"
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-c", "copy", "-tag:v", "hvc1",
                            "-movflags", "+faststart", str(out)], check=True, timeout=120,
                           stdin=subprocess.DEVNULL, capture_output=True)
            out.replace(f)
            tmp.unlink(missing_ok=True)
        except (OSError, subprocess.SubprocessError) as ex:
            log(f"det clip {rid}: remux failed ({ex.__class__.__name__}) - serving Frigate's file as is")
            out.unlink(missing_ok=True)
            tmp.replace(f)
        old = sorted(d.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[DET_CLIP_KEEP:]
        for p in old:
            p.unlink(missing_ok=True)
    return f


# ---- the same thumbnails, ready for the TV ------------------------------------------------
# The TV plays `mosaico-tv`, a video: there is no page to lay GIFs over it, so canteiro-mosaico
# (bnu Frigate LXC) burns them in (fase 2, 23/11/2026). It is stdlib-only and must stay light,
# so the drawing is done HERE, where PIL is: each listed item becomes a short loop of raw
# I420 frames TV_W x TV_H with everything already on it - border by severity, "3m atrás",
# the type icon. The composer only asks for the list and copies bytes.
#   /det/tv.json        {w, h, fps, slots: [key | null] * (lenses * DET_N)}  left lens first
#   /det/tv/<key>.yuv   n frames of w*h*3/2 bytes; key = <id>.<crc of the age text>, so a
#                       loop is fetched again only when its label changes (once a minute at most)
TV_W, TV_H, TV_B, TV_FPS = 172, 96, 2, 8
TV_MAX = int(E("DET_TV_MAX_FRAMES", "120"))
TV_COR = {"alert": (229, 72, 77), "detection": (245, 165, 36)}
TV_RGB: dict[str, list] = {}       # id -> bordered RGB frames, no label
TV_YUV: dict[str, bytes] = {}      # key -> I420 loop
TV_LOCK = threading.Lock()
_Y_LUT = [16 + round(v * 219 / 255) for v in range(256)]          # PIL's YCbCr is full range,
_C_LUT = [128 + round((v - 128) * 224 / 255) for v in range(256)]  # video is 16-235 / 16-240


def _idade(ts: float) -> str:
    s = max(0, time.time() - ts)
    if s < 60:
        return "agora"
    if s < 3600:
        return f"{int(s // 60)}m atrás"
    if s < 86400:
        return f"{int(s // 3600)}h atrás"
    return f"{int(s // 86400)}d atrás"


def _tv_icone(tipo: str, px: int) -> Image.Image | None:
    """White silhouette of a detection type as an alpha mask px x px (drawn at 48, shrunk)."""
    m = Image.new("L", (48, 48), 0)
    d = ImageDraw.Draw(m)
    if tipo == "person":
        d.ellipse((18, 2, 30, 14), fill=255)
        d.rounded_rectangle((12, 17, 36, 34), 4, fill=255)
        d.rectangle((16, 32, 23, 46), fill=255)
        d.rectangle((25, 32, 32, 46), fill=255)
    elif tipo == "car":
        d.polygon([(9, 21), (13, 8), (35, 8), (39, 21)], fill=255)
        d.rounded_rectangle((6, 20, 42, 36), 4, fill=255)
        d.rectangle((10, 36, 16, 41), fill=255)
        d.rectangle((32, 36, 38, 41), fill=255)
        d.polygon([(15, 20), (17, 12), (31, 12), (33, 20)], fill=0)
        d.ellipse((10, 25, 16, 31), fill=0)
        d.ellipse((32, 25, 38, 31), fill=0)
    elif tipo == "bus":
        d.rounded_rectangle((8, 4, 40, 36), 6, fill=255)
        d.rectangle((12, 36, 17, 42), fill=255)
        d.rectangle((31, 36, 36, 42), fill=255)
        d.rectangle((12, 11, 36, 23), fill=0)
        d.ellipse((12, 27, 17, 32), fill=0)
        d.ellipse((31, 27, 36, 32), fill=0)
    elif tipo in ("bicycle", "motorcycle"):
        w = 4 if tipo == "bicycle" else 6
        d.ellipse((3, 25, 19, 41), outline=255, width=w)
        d.ellipse((29, 25, 45, 41), outline=255, width=w)
        if tipo == "bicycle":
            d.line([(11, 33), (19, 16), (30, 16), (37, 33)], fill=255, width=4, joint="curve")
            d.line([(20, 18), (24, 33), (31, 18)], fill=255, width=4, joint="curve")
            d.line([(13, 16), (19, 16)], fill=255, width=4)
        else:
            d.polygon([(11, 31), (19, 19), (31, 19), (37, 31), (29, 31), (25, 25), (21, 25), (18, 31)], fill=255)
            d.line([(29, 19), (32, 13), (38, 13)], fill=255, width=4)
    else:
        return None
    return m.resize((px, px), Image.LANCZOS)


def _tv_rotulo(texto: str, objetos: list) -> Image.Image:
    """The label layer (RGBA): a dark fade at the bottom, the age at the left, icons at the right."""
    im = Image.new("RGBA", (TV_W, TV_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fade = 26
    for r in range(fade):
        yy = TV_H - TV_B - fade + r
        d.line([(TV_B, yy), (TV_W - TV_B - 1, yy)], fill=(0, 0, 0, int(200 * (r + 1) / fade)))
    d.text((TV_B + 4, TV_H - TV_B - 4), texto, font=font(F_BODY, 14), fill=(255, 255, 255, 255),
           anchor="ls", stroke_width=1, stroke_fill=(0, 0, 0, 200))
    x = TV_W - TV_B - 4
    for tipo in reversed(list(dict.fromkeys(objetos))):
        ic = _tv_icone(tipo, 13)
        if ic is None:
            continue
        x -= 13
        im.paste(Image.new("RGBA", ic.size, (0, 0, 0, 220)), (x + 1, TV_H - TV_B - 15), ic)   # shadow
        im.paste(Image.new("RGBA", ic.size, (255, 255, 255, 255)), (x, TV_H - TV_B - 16), ic)
        x -= 3
    return im


def tv_slots() -> list:
    with DET_LOCK:
        cams = {c: list(lst) for c, lst in DET["cams"].items()}
    out = []
    for c in DET_CAMS:
        lst = cams.get(c, [])[:DET_N]
        out += [f"{i['id']}.{zlib.crc32(_idade(i['start']).encode()) & 0xffff:04x}" for i in lst]
        out += [None] * (DET_N - len(lst))
    return out


def tv_loop_yuv(key: str) -> bytes | None:
    rid = key.rsplit(".", 1)[0]
    with DET_LOCK:
        it = next((dict(i) for lst in DET["cams"].values() for i in lst if i["id"] == rid), None)
        gif = DET["gifs"].get(rid)
        vivos = {i["id"] for lst in DET["cams"].values() for i in lst}
    if not it or not gif:
        return None
    with TV_LOCK:
        if key in TV_YUV:
            return TV_YUV[key]
        frames = TV_RGB.get(rid)
        if frames is None:
            g = Image.open(io.BytesIO(gif))
            n = getattr(g, "n_frames", 1)
            passo = -(-n // TV_MAX)                # a longer GIF: every 2nd, 3rd... frame, whole event
            frames = []
            for k in range(0, n, passo):
                g.seek(k)
                # Frigate's preview is 4:3 of a 16:9 lens (detect runs on the 640x480 substream):
                # stretching it back to 16:9 undoes the squeeze.
                q = Image.new("RGB", (TV_W, TV_H), TV_COR.get(it["sev"], TV_COR["detection"]))
                q.paste(g.convert("RGB").resize((TV_W - 2 * TV_B, TV_H - 2 * TV_B), Image.BILINEAR), (TV_B, TV_B))
                frames.append(q)
            TV_RGB[rid] = frames
        rot = _tv_rotulo(_idade(it["start"]), it["objetos"])
        partes = []
        for q in frames:
            y, cb, cr = Image.alpha_composite(q.convert("RGBA"), rot).convert("RGB").convert("YCbCr").split()
            partes += [y.point(_Y_LUT).tobytes(),
                       cb.resize((TV_W // 2, TV_H // 2), Image.BOX).point(_C_LUT).tobytes(),
                       cr.resize((TV_W // 2, TV_H // 2), Image.BOX).point(_C_LUT).tobytes()]
        blob = b"".join(partes)
        for k in [k for k in TV_RGB if k not in vivos]:
            del TV_RGB[k]
        for k in [k for k in TV_YUV if k.rsplit(".", 1)[0] not in vivos or k.rsplit(".", 1)[0] == rid]:
            del TV_YUV[k]                          # one loop per item: the old label goes
        TV_YUV[key] = blob
        return blob


# ------------------------------------------------------------------ VEÍCULOS NA OBRA
# Pedido Eduardo 30/11/2026: a card under VENCIMENTOS with the day's UNIQUE vehicles - cars, SUVs,
# pickups, vans and trucks - one photo at a time, VEIC_SLIDE_S (5 s) each, fed live: a vehicle
# shows up in the rotation as soon as it is known.
#   - cars/pickups/vans: canteiro-alertas' vehicle learning on the fixed lens (decision 0011;
#     <VEIC_DIR>/veiculos/veiculos.jsonl + crops/<visit>.jpg) - one item per V-NNN of the day;
#   - trucks: the day's rows of the `hoje` source (alerts 🚚 + Claudinho + the group's
#     confirmation, already one row per truck), with the alert's photo (<VEIC_DIR>/caminhoes/).
#   Nothing is decided here: "unique" is what canteiro-alertas and the hoje source already say.
# Priority (pedido Eduardo 30/11/2026): a vehicle that ARRIVED less than VEIC_NOVO_S (10 min) ago
# is highlighted (amber frame, "CHEGOU · há N min") and comes back every other slide; so does the
# PT lens of the 2nd camera (the brita access behind the shed - in no lens of the mosaic) while
# Frigate sees a vehicle there, for as long as it does (an event open, or one ended less than
# VEIC_PT2_HOLD_S ago: its events come in pieces with gaps of up to ~5 min, 30/11/2026), shown
# live at one frame per second and held VEIC_LIVE_SLIDE_S (30 s) on screen each turn instead of
# the 5 s of the other slides (pedido Eduardo 01/12/2026). A truck that was already parked when
# Frigate restarted has no event at all, so the item also shows while canteiro-enquadra (the lens
# service, which asks the Decisions API) says there is a vehicle there (15/12/2026).
# The card is drawn HERE, as a picture (VEIC_GEO): the PNG carries the slide of its minute, /live
# lays /veic/card.jpg over the PNG (and opens a big view on click), and the TV gets the same
# picture as raw I420 (/veic/tv.json + /veic/tv/<key>.yuv), burned in by canteiro-mosaico.
# Evidence, never state; the owner of a V-NNN never comes here (decision 0011).
VEIC_ON = E("VEIC", "1") == "1" and H >= 700
# x, y, w, h in the PNG: foot of column 4, at the right of ENERGIA / INTERNET (1428, 322, 478, 388 in
# the 1920x720 band; foot of column 2 until 09/12/2026). canteiro-mosaico's VEIC_X/Y/W/H must match;
# all four even (I420).
VEIC_GEO = (1310 + EI_W + 12, 10 + PLANO_H + 12, W - 14 - (1310 + EI_W + 12), H - 10 - (10 + PLANO_H + 12))
VEIC_DIR = Path(E("VEIC_DIR", "/alertas"))                     # canteiro-alertas state, mounted read-only
VEIC_S = int(E("VEIC_S", "20"))                                # re-read the day's vehicles
VEIC_SLIDE_S = float(E("VEIC_SLIDE_S", "5"))
VEIC_LIVE_SLIDE_S = float(E("VEIC_LIVE_SLIDE_S", "30"))        # the live PT2 item stays 30 s (Eduardo 01/12/2026)
VEIC_NOVO_S = int(E("VEIC_NOVO_S", "600"))
VEIC_MESMO_S = int(E("VEIC_MESMO_S", "1800"))   # unidentified car with the same description ≤ this from a shown one = it
VEIC_PT2 = E("VEIC_PT2", "canteiro2_pt")                       # "" = no live item
VEIC_PT2_HOLD_S = int(E("VEIC_PT2_HOLD_S", "300"))
VEIC_PT2_LENTE = Path(E("VEIC_PT2_LENTE", "/enquadra/pt2.json"))   # what canteiro-enquadra publishes
VEIC_PT2_LENTE_S = int(E("VEIC_PT2_LENTE_S", "420"))            # it looks at least every 5 min; older = ignored
VEIC_PT2_LABELS = {s.strip() for s in E("VEIC_PT2_LABELS", "car,truck,bus").split(",") if s.strip()}
VEIC_AGORA = E("VEIC_AGORA")                                    # "YYYY-MM-DDTHH:MM[:SS]": a fake clock (tests)
VEIC_LOCK = threading.Lock()
VEIC = {"itens": [], "ts": 0.0, "erro": None, "pt2": None, "pt2_erro": None}
VCARD = {"key": "", "img": None, "jpg": b"", "yuv": b"", "seq": 0}
_VCACHE: dict[str, object] = {}     # photo / thumbnail / Frigate box caches, by key
_VJSONL: dict[str, tuple] = {}      # path -> (mtime, size, rows)

TIPO_V = {"van_passageiros": ("Van", "f"), "van_carga": ("Van de carga", "f"), "picape_dupla": ("Picape cabine dupla", "f"),
          "picape_simples": ("Picape", "f"), "suv": ("SUV", "m"), "seda": ("Sedã", "m"), "hatch": ("Carro", "m"),
          "utilitario": ("Utilitário", "m"), "outro": ("Veículo", "m")}
COR_V = {"branco": ("branco", "branca"), "prata": ("prata", "prata"), "cinza": ("cinza", "cinza"), "preto": ("preto", "preta"),
         "vermelho": ("vermelho", "vermelha"), "azul": ("azul", "azul"), "verde": ("verde", "verde"), "bege": ("bege", "bege"),
         "marrom": ("marrom", "marrom"), "amarelo": ("amarelo", "amarela"), "laranja": ("laranja", "laranja")}


def veic_agora() -> float:
    if VEIC_AGORA:
        return dt.datetime.fromisoformat(VEIC_AGORA).replace(tzinfo=TZ).timestamp() + (time.time() - _T_START)
    return time.time()


_T_START = time.time()


def _jsonl(path: Path) -> list[dict]:
    """The file's rows, re-parsed only when it changed (veiculos.jsonl is ~1 MB)."""
    st = path.stat()
    old = _VJSONL.get(str(path))
    if old and old[0] == st.st_mtime and old[1] == st.st_size:
        return old[2]
    rows = []
    with path.open(encoding="utf-8") as f:
        for ln in f:
            try:
                rows.append(json.loads(ln))
            except ValueError:
                continue
    _VJSONL[str(path)] = (st.st_mtime, st.st_size, rows)
    return rows


VEIC_CAD = {"mtime": 0.0, "doc": {}}


def _cadastro() -> dict:
    """``veiculos/painel/cadastro.json`` — written by home-ara ``scripts/veiculos_pagina.py painel``
    (regra Eduardo 03/12/2026): per V-NNN the name in the cadastro ("Volkswagen Saveiro, branca")
    and the COMPANY ("Superbeton") — never a person; per visit how it was linked on its own
    ("continuação", "letreiro") and the PT2 photo accepted for it. Missing = the card falls back to
    the camera's description and the fixed lens' crop."""
    f = VEIC_DIR / "veiculos" / "painel" / "cadastro.json"
    try:
        mt = f.stat().st_mtime
    except OSError:
        return {}
    if mt != VEIC_CAD["mtime"]:
        try:
            VEIC_CAD["doc"] = json.loads(f.read_text(encoding="utf-8"))
            VEIC_CAD["mtime"] = mt
        except ValueError:
            pass
    return VEIC_CAD["doc"]


def aviso_veic_texto(empresa: str, hora: str) -> str:
    return (f"\U0001F697 *{empresa} no canteiro* — {hora}\n"
            f"_Aviso automático · veículo da {empresa} visto pela câmera da obra_")


def _avisar_veiculos(agora: float) -> list[str]:
    """One message (text + photo) the first time in the day the camera RECOGNISES a vehicle whose
    company is confirmed in the cadastro (cadastro.json ``empresa``) — like the Wi-Fi notice, and
    sharing its list (rede-hoje.json ``avisados``): a company announced by the network is not
    announced again by the camera, and vice versa. Only a live recognition: ``conhecido`` with the
    gallery ≥ VEIC_AVISO_P, read in the last VEIC_AVISO_MAX_S, not a car leaving; never a visit
    linked later on the page, never one without identification, never the companies in
    VEIC_AVISO_FORA (Ariane, Arquipolis — on site every day; EBC — the owners; Condomínio — a neighbour)."""
    if VEIC_AVISO not in ("teste", "live") or VEIC_AGORA:
        return []
    chat = TEST_JID if VEIC_AVISO == "teste" else OBRA_JID
    if not (WAHA_URL and WAHA_KEY and chat):
        raise RuntimeError("WAHA_URL / WAHA_KEY / chat not set")
    cad_v = _cadastro().get("veiculos") or {}
    novos = []
    for r in _jsonl(VEIC_DIR / "veiculos" / "veiculos.jsonl"):
        vid = r.get("veiculo")
        if (not vid or r.get("dom") == "caminhao"        # a truck already has its own alert in the group
                or r.get("desfecho") != "conhecido" or r.get("direcao") == "saindo"
                or agora - (r.get("ts") or 0) > VEIC_AVISO_MAX_S
                or max((r.get("galeria") or {}).values(), default=0.0) < VEIC_AVISO_P):
            continue
        emp = ((cad_v.get(vid) or {}).get("empresa") or "").strip()
        if emp and emp.lower() not in VEIC_AVISO_FORA:
            novos.append((r, emp))
    if not novos:
        return []
    enviados = []
    with AVISO_LOCK:
        f = STATE_DIR / "rede-hoje.json"
        hoje = dt.datetime.fromtimestamp(agora, TZ).date().isoformat()
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = {}
        if st.get("dia") != hoje:
            st = {"dia": hoje, "vistos": {}, "avisados": []}
        for r, emp in sorted(novos, key=lambda x: x[0]["inicio"]):
            if emp.lower() in {a.lower() for a in st.get("avisados", [])}:
                continue
            hora = f"{dt.datetime.fromtimestamp(r['inicio'], TZ):%H:%M}"
            foto = VEIC_DIR / "veiculos" / "crops" / f"{r['visita']}.jpg"
            if foto.exists():
                ep, body = "sendImage", {"session": WAHA_SESSION, "chatId": chat, "caption": aviso_veic_texto(emp, hora),
                                         "file": {"mimetype": "image/jpeg", "filename": "canteiro.jpg",
                                                  "data": base64.b64encode(foto.read_bytes()).decode()}}
            else:
                ep, body = "sendText", {"session": WAHA_SESSION, "chatId": chat, "text": aviso_veic_texto(emp, hora)}
            req = urllib.request.Request(f"{WAHA_URL}/api/{ep}", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "X-Api-Key": WAHA_KEY})
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
            st.setdefault("avisados", []).append(emp)
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            tmp.replace(f)
            enviados.append(emp)
            log(f"aviso veículo ({VEIC_AVISO}): {emp} {hora} ({r['veiculo']}, {r['visita'][-6:]})")
    return enviados


def aviso_smoke_texto(item: dict, empresa: str | None) -> str:
    hora = f"{dt.datetime.fromtimestamp(item['inicio'], TZ):%H:%M}"
    desc = item.get("desc") or "Veículo"
    if item["key"].startswith("u-"):
        cerca = " · do outro lado da rua, na cerca" if any("cerca" in t for t, *_ in item.get("l2") or []) else ""
        return (f"\U0001F697 *Veículo sem identificação no canteiro* — {hora}\n"
                f"_{desc}{cerca} · câmera da obra · só neste grupo de teste_")
    vid = item["key"][2:]
    if empresa:
        return (f"\U0001F697 *{empresa} no canteiro* — {hora}\n"
                f"_{desc} ({vid}) · {empresa} não avisa no grupo da obra · só neste grupo de teste_")
    return (f"\U0001F697 *Veículo sem empresa confirmada no canteiro* — {hora}\n"
            f"_{desc} ({vid}) · câmera da obra · só neste grupo de teste_")


def _avisar_smoke(itens: list[dict], agora: float) -> list[str]:
    """The cars of the card that the obra group never hears about go to SmokeTests (TEST_JID), one
    message per card item per day, oldest first: unidentified visits (u-…), V-NNN without a
    confirmed company, and companies in VEIC_AVISO_FORA (Ariane, Arquipolis, EBC, Condomínio).
    A V-NNN of any other company is the group's notice (_avisar_veiculos), never repeated here.
    Internal test group: the V-NNN may be named; still never a person."""
    if not VEIC_SMOKE or VEIC_AGORA or not (WAHA_URL and WAHA_KEY and TEST_JID):
        return []
    cad_v = _cadastro().get("veiculos") or {}
    hoje = dt.datetime.fromtimestamp(agora, TZ).date().isoformat()
    f = STATE_DIR / "smoke-veic.json"
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if st.get("dia") != hoje:
        st = {"dia": hoje, "avisados": []}
    feitos = set(st["avisados"])
    enviados = []
    for it in sorted((i for i in itens if i.get("tipo") == "carro"), key=lambda i: i["inicio"]):
        if it["key"] in feitos or len(enviados) >= VEIC_SMOKE_MAX:
            continue
        emp = None
        if it["key"].startswith("v-"):
            emp = ((cad_v.get(it["key"][2:]) or {}).get("empresa") or "").strip() or None
            if emp and emp.lower() not in VEIC_AVISO_FORA:
                continue                                   # the group's notice
        txt = aviso_smoke_texto(it, emp)
        foto = Path(it["foto"]) if it.get("foto") else None
        if foto and foto.exists():
            ep, body = "sendImage", {"session": WAHA_SESSION, "chatId": TEST_JID, "caption": txt,
                                     "file": {"mimetype": "image/jpeg", "filename": "canteiro.jpg",
                                              "data": base64.b64encode(foto.read_bytes()).decode()}}
        else:
            ep, body = "sendText", {"session": WAHA_SESSION, "chatId": TEST_JID, "text": txt}
        req = urllib.request.Request(f"{WAHA_URL}/api/{ep}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Api-Key": WAHA_KEY})
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
        st["avisados"].append(it["key"])
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
        enviados.append(it["key"])
        log(f"aviso veículo (smoke): {it['key']} {emp or ''}")
    return enviados


CHIP_COMO = {"conhecido": ("RECONHECIDO", GREEN), "novo": ("NOVO", AMBER), "promovido": ("CONFIRMADO", GREEN),
             # canteiro-alertas VAGA=1 (adendo 0011, 08/12/2026): o id veio da vaga — da chegada que terminou
             # nela, da saída que começou nela ou de outra observação reconhecida no mesmo lugar
             "vaga": ("PELA VAGA", BLUE)}


def _top(d: dict) -> str:
    return max(d, key=d.get) if d else ""


def _desc_txt(vs: list[dict]) -> tuple[str, str]:
    """("Picape branca", tipo) summed over the rows' descriptors."""
    soma: dict[str, dict[str, float]] = {"tipo": {}, "cor": {}}
    for r in vs:
        for k in soma:
            for c, p in ((r.get("desc") or {}).get(k) or {}).items():
                soma[k][c] = soma[k].get(c, 0) + p
    tipo = _top(soma["tipo"])
    nome, gen = TIPO_V.get(tipo, ("Veículo", "m"))
    cor = COR_V.get(_top(soma["cor"]))
    return (f"{nome} {cor[1 if gen == 'f' else 0]}" if cor else nome), tipo


def _faixa(t0: float, t1: float) -> str:
    """"06:35 – 08:35" (first – last sighting); one time when both fall in the same minute."""
    a = dt.datetime.fromtimestamp(t0, TZ).strftime("%H:%M")
    b = dt.datetime.fromtimestamp(max(t0, t1), TZ).strftime("%H:%M")
    return a if a == b else f"{a} – {b}"


def _na_cerca(r: dict) -> bool:
    return r.get("zona") == "cerca" or r.get("dom") == "cerca"


def _sem_corrigidas(rows: list[dict]) -> list[dict]:
    """Drop what the camera first said of a sighting Eduardo corrected in the cockpit ("não é este",
    home-ara decision 0011 adendo (8)): the line with ``corrige`` is the one that holds."""
    vale = {r["visita"]: i for i, r in enumerate(rows) if r.get("corrige") and r.get("visita")}
    return [r for i, r in enumerate(rows)
            if i >= vale.get(r.get("visita"), 0) or r.get("tipo") or not r.get("veiculo")]


def _carros(dia: dt.date, t0: float, t1: float) -> list[dict]:
    """One item per vehicle the fixed lens learned today (V-NNN), first arrival first — plus one
    per visit it saw but could NOT identify (desfecho "indeterminado", or "ignorado" when the car
    was parked across the street at the fence: pedido Eduardo 01/12/2026, the Superbeton pickup
    and the Naport hatch were seen and never reached the card). A doubt about WHO never hides
    that someone came; the owner of a V-NNN still never comes here."""
    rows = _sem_corrigidas(_jsonl(VEIC_DIR / "veiculos" / "veiculos.jsonl"))
    cad = _cadastro()
    cad_v, cad_k = cad.get("veiculos") or {}, cad.get("visitas") or {}
    antes: dict[str, float] = {}       # V-NNN -> last visit before today
    hoje: dict[str, list[dict]] = {}
    fim: dict[str, float] = {}         # visit -> last sighting (the visit closed 20 min after it)
    com_id: set[str] = set()           # visits that have (or later got) a V-NNN
    sem_id: dict[str, dict] = {}
    for r in rows:
        k = r.get("visita")
        if r.get("tipo") == "fim":
            if k:
                fim[k] = max(fim.get(k, 0.0), float(r.get("fim") or 0.0))
            continue
        if "inicio" not in r or r.get("dom") == "caminhao":      # trucks: _caminhoes_veic, one item per alert
            continue
        if r.get("veiculo"):
            com_id.add(k)
            if r["inicio"] < t0:
                antes[r["veiculo"]] = max(antes.get(r["veiculo"], 0), r["inicio"])
            elif r["inicio"] < t1:
                hoje.setdefault(r["veiculo"], []).append(r)
        elif t0 <= r["inicio"] < t1 and r.get("direcao") != "saindo" and k and (
                r.get("desfecho") == "indeterminado" or (_na_cerca(r) and r.get("desfecho") == "ignorado")):
            sem_id.setdefault(k, r)
    out = []
    for vid, vs in hoje.items():
        vs.sort(key=lambda r: r["inicio"])
        desc, tipo = _desc_txt(vs)
        if tipo == "moto":
            continue
        chegadas, fora = [vs[0]["inicio"]], False
        for r in vs[1:]:
            if fora and r.get("direcao") != "saindo":
                chegadas.append(r["inicio"])
            fora = r.get("direcao") == "saindo"
        fora = vs[-1].get("direcao") == "saindo"
        # first – last sighting of the day (pedido Eduardo 03/12/2026): the last is the latest of the
        # visits' last sightings ("fim" rows) and observations
        ult = max(max(r["inicio"], fim.get(r["visita"], 0.0)) for r in vs)
        hora = _faixa(vs[0]["inicio"], ult)
        if vs[0].get("novo"):
            l2 = [("1ª vez no canteiro", AMBER)]
        elif vid in antes:
            l2 = [(f"já veio em {dt.datetime.fromtimestamp(antes[vid], TZ):%d/%m}", DIM)]
        else:
            l2 = []
        if any(_na_cerca(r) for r in vs):
            l2.append(("parado na cerca", DIM))
        if fora:
            l2.append(("saiu", DIM))
        # the card of 03/12/2026: [company] · name in the cadastro; how it was recognised (chip, from the
        # day's first visit); the PT2 photo when one was accepted for any of the day's visits
        info = cad_v.get(vid) or {}
        l1 = ([(info["empresa"], AMBER, "b"), (" · ", FG, ""), (info.get("nome") or desc, FG, "")] if info.get("empresa")
              else [(info.get("nome") or desc, FG, "")])
        lig = next(((cad_k.get(r["visita"]) or {}).get("ligado") for r in vs
                     if r.get("desfecho") == "promovido" and (cad_k.get(r["visita"]) or {}).get("ligado")), None)
        primeira = vs[0].get("desfecho") or ""
        if primeira == "promovido" and (cad_k.get(vs[0]["visita"]) or {}).get("ligado"):
            chip = ("LIGADO · " + lig.split()[0].upper(), BLUE)
        else:
            chip = CHIP_COMO.get(primeira, ("RECONHECIDO", GREEN))
        pt2 = next((VEIC_DIR / "veiculos" / "painel" / cad_k[r["visita"]]["pt2"] for r in vs
                    if (cad_k.get(r["visita"]) or {}).get("pt2")
                    and (VEIC_DIR / "veiculos" / "painel" / cad_k[r["visita"]]["pt2"]).exists()), None)
        l2.append((vid, DIM))
        foto = pt2 or next((VEIC_DIR / "veiculos" / "crops" / f"{r['visita']}.jpg" for r in vs
                            if (VEIC_DIR / "veiculos" / "crops" / f"{r['visita']}.jpg").exists()), None)
        out.append({"key": "v-" + vid, "tipo": "carro", "inicio": vs[0]["inicio"], "chegada": chegadas[-1],
                    "voltou": len(chegadas) > 1, "hora": hora, "l1": l1, "desc": desc, "l2": l2,
                    "chip": chip, "inteira": bool(pt2), "fim": ult,
                    "foto": str(foto) if foto else None, "foto_ts": vs[0]["inicio"]})
    vistos = [(i["desc"], i["inicio"], i["fim"]) for i in out]
    for k, r in sorted(sem_id.items(), key=lambda kv: kv[1]["inicio"]):
        if k in com_id:
            continue                             # promoted to a V-NNN since: it is in the loop above
        desc, tipo = _desc_txt([r])
        if tipo in ("moto", "outro", ""):
            continue
        # the same description ≤ 30 min from an item already shown, or inside its first – last
        # sighting, = the same car seen again (the Naport hatch at 10:20 and 10:21; the SUV at 15:09
        # that became V-017 at 15:11; the V-016 Saveiro parked half out of frame 08:35, between its
        # 07:10 and 09:09 sightings — 03/12/2026)
        if any(d == desc and a - VEIC_MESMO_S <= r["inicio"] <= b + VEIC_MESMO_S for d, a, b in vistos):
            continue
        vistos.append((desc, r["inicio"], max(r["inicio"], fim.get(k, 0.0))))
        cerca = _na_cerca(r)
        # no "desconhecido": the SEM IDENTIFICAÇÃO chip already says it (Eduardo 03/12/2026)
        l2 = [("do outro lado da rua, na cerca", AMBER)] if cerca else []
        foto = VEIC_DIR / "veiculos" / "crops" / f"{k}.jpg"
        out.append({"key": "u-" + k, "tipo": "carro", "inicio": r["inicio"], "chegada": r["inicio"],
                    "voltou": False, "hora": _faixa(r["inicio"], fim.get(k, 0.0)),
                    "l1": [(desc, FG, "")], "desc": desc, "l2": l2, "chip": ("SEM IDENTIFICAÇÃO", DIM),
                    "foto": str(foto) if foto.exists() else None, "foto_ts": r["inicio"]})
    return out


def _alertas_do_dia(t0: float, t1: float) -> dict[str, dict]:
    """HH:MM of each truck message sent to the group today -> its canteiro-alertas line."""
    out = {}
    p = VEIC_DIR / "alertas.jsonl"
    if not p.exists():
        return out
    for r in _jsonl(p):
        if not (t0 <= (r.get("inicio") or 0) < t1) or not r.get("mensagens"):
            continue
        for m in r["mensagens"]:
            txt = m.get("texto", "") if isinstance(m, dict) else str(m)
            # every truck emoji (ALERTA_RE), not only 🚚/🚧: the pump's 🏗️ alert had no photo (04/12/2026)
            if (not isinstance(m, dict) or m.get("destino") == "grupo") and (h := ALERTA_RE.match(txt)):
                out.setdefault(h.group(2).zfill(5), r)
    return out


def _foto_instantes(ev: dict) -> tuple[float, float] | None:
    """When, on the event's path, the alert photo was taken: (t − atraso, t) of the quadro that became
    the photo - `fonte` "gravacao:inteiro2" names it; it is not always the first one tried. The photo
    is fetched `atraso` before t because the path lags the recording, and that lag is itself a
    measure: the truck is somewhere between the two (Poter 09/12/2026 13:49: first quadro 6,9 s, photo
    3,8 s, atraso 1,75 s - the zoom fell 600 px to the left of the truck). None = the line does not
    say: no zoom, the whole frame."""
    qs = [q for q in ev.get("quadros") or [] if isinstance(q, dict) and not q.get("sem")]
    nome = str(ev.get("fonte") or "").partition(":")[2]
    q = next((x for x in qs if x.get("q") == nome), qs[0] if qs else {})
    if q.get("t") is None:
        return None
    t = ev["inicio"] + float(q["t"])
    return (t - float(q.get("atraso") or 0), t)


def _ponto_trilha(pts: list, ts: float) -> tuple[float, float]:
    """(x, y) of the path at ts, between its two nearest points."""
    pts = sorted(pts, key=lambda p: p[1])
    for (p0, t0), (p1, t1) in zip(pts, pts[1:]):
        if t0 <= ts <= t1:
            k = (ts - t0) / (t1 - t0) if t1 > t0 else 0.0
            return p0[0] + (p1[0] - p0[0]) * k, p0[1] + (p1[1] - p0[1]) * k
    return tuple((pts[0] if ts < pts[0][1] else pts[-1])[0])


def _caminhao_cadastro(eventos: list[str]) -> dict | None:
    """Who the truck of these Frigate events is in the vehicle register (home-ara 0011, addendum
    10/12/2026): {"id", "empresa", "confirmado"} from the canteiro-alertas rows (dom "caminhao") + the
    cadastro. None = not recognised. The company only comes from a confirmed entry."""
    achado = None
    for r in _jsonl(VEIC_DIR / "veiculos" / "veiculos.jsonl"):
        if r.get("dom") == "caminhao" and r.get("veiculo") and (r.get("visita") in eventos or r.get("saida") in eventos):
            achado = r
    if achado is None:
        return None
    info = (_cadastro().get("veiculos") or {}).get(achado["veiculo"]) or {}
    return {"id": achado["veiculo"], "empresa": info.get("empresa") or "", "confirmado": achado.get("desfecho") == "promovido"}


def _caminhoes_veic(dia: dt.date, t0: float, t1: float) -> list[dict]:
    hj = CACHE.get("hoje", {}).get("data")
    if not hj or hj.get("dia") != dia.isoformat():
        return []
    al = _alertas_do_dia(t0, t1)
    out = []
    agora = veic_agora()
    for t in hj["caminhoes"]:
        ch = t["chegou"].zfill(5)
        if VEIC_AGORA:                                 # a fake clock (tests): nothing after it
            hm_ag = dt.datetime.fromtimestamp(agora, TZ).strftime("%H:%M")
            if ch > hm_ag:
                continue
            t = dict(t)
            if t.get("saiu") and t["saiu"].zfill(5) > hm_ag:
                t["saiu"] = None
            if t.get("confirmado") and str(t["confirmado"].get("em", "")).zfill(5) > hm_ag:
                t["confirmado"] = None
        a = al.get(ch)
        s = al.get((t.get("saiu") or "").zfill(5)) if t.get("saiu") else None
        hh, mm = (int(x) for x in ch.split(":"))
        chegada = a["inicio"] if a else dt.datetime.combine(dia, dt.time(hh, mm), TZ).timestamp()
        veic = (t.get("veiculo") or "").strip()
        emp = t.get("empresa") or ""
        cad = _caminhao_cadastro([e["id"] for e in (a, s) if e])
        # the register names the company when the Claudinho did not, or only guessed (below HOJE_CONF) —
        # what someone of the site group confirmed always wins
        if cad and cad["empresa"] and not t.get("confirmado") and t.get("conf", 0) < HOJE_CONF:
            emp = cad["empresa"]
        l1 = "Caminhão" + (f" {veic}" if veic and veic != "caminhão" else "") + (f" · {emp}" if emp else "")
        cf, con, oq = t.get("confirmado"), t.get("con") or "", t.get("o_que") or ""
        if t.get("saiu") and not t.get("so_saida"):
            hora = f"{ch} – {t['saiu']}"
        else:
            hora = t.get("saiu") or ch
        if cf:
            l2 = [("✓ " + (f"saiu {t['saiu']}" if t.get("saiu") else f"confirmado · {cf['por']} {cf['em']}"), GREEN)]
            l2 += [(x, GREEN) for x in (con, oq) if x]
        elif t.get("conf", 0) >= HOJE_CONF:
            l2 = [(f"provável {t['conf']} % · {t.get('tipo') or ''}".rstrip(" ·"), DIM)] + [(x, DIM) for x in (con, oq) if x]
        elif t.get("conf"):
            l2 = [(f"palpite {t['conf']} % · {t.get('tipo') or ''}".rstrip(" ·"), AMBER),
                  (emp or "fornecedor não identificado", AMBER)]
        else:
            l2 = [("aguardando o Claudinho…", AMBER)]
        if t.get("saiu") and not cf:
            l2.append((f"saiu {t['saiu']}", DIM))
        if cad:
            l2.append((cad["id"], DIM))
        ev = (s if (t.get("saiu") and s) else a) or a
        foto = None
        # the exit's photo once it left, else the arrival's (04/12/2026: the pump's exit had no photo -
        # the fixa lens had no recording - and the card showed "sem foto" with the arrival's on disk)
        for e in (ev, a):
            for nome in ((f"{e['id']}.jpg", f"saida-{e['id']}.jpg") if e else ()):
                if (VEIC_DIR / "caminhoes" / nome).exists():
                    foto = str(VEIC_DIR / "caminhoes" / nome)
                    ev = e
                    break
            if foto:
                break
        out.append({"key": "c-" + ch.replace(":", ""), "tipo": "caminhao", "inicio": chegada,
                    "chegada": chegada if not t.get("so_saida") else 0, "voltou": False, "hora": hora,
                    "l1": l1, "l2": l2, "foto": foto, "evento": ev["id"] if ev else None,
                    "camera": ev.get("camera") if ev else None,
                    **({"chip": CHIP_COMO["promovido" if cad["confirmado"] else "conhecido"], "veiculo": cad["id"]} if cad else {}),
                    "foto_ts": _foto_instantes(ev) if ev else None})
    return out


def veic_refresh() -> None:
    agora = veic_agora()
    dia = dt.datetime.fromtimestamp(agora, TZ).date()
    t0 = dt.datetime.combine(dia, dt.time(), TZ).timestamp()
    t1 = min(agora, t0 + 86400)
    itens, erros = [], []
    for fn in (_carros, _caminhoes_veic):
        try:
            itens += fn(dia, t0, t1)
        except Exception as ex:  # noqa: BLE001 — one source failing leaves the other
            erros.append(f"{fn.__name__}: {ex.__class__.__name__}: {ex}"[:160])
    # a car Eduardo said in the cockpit was nothing for the site (a neighbour, passing by) leaves the card
    nada = {str(c["alvo"])[2:] for c in ((CACHE.get("hoje", {}).get("data") or {}).get("correcoes") or [])
            if c.get("tipo") == "nada" and str(c.get("alvo", "")).startswith("v:")}
    itens = [i for i in itens if i["key"] not in nada]
    itens.sort(key=lambda i: i["inicio"])
    if VEIC.get("dia") != dia:                      # a new day: yesterday's pictures go
        _VCACHE.clear()
        VEIC["dia"] = dia
    with VEIC_LOCK:
        VEIC["itens"], VEIC["ts"], VEIC["erro"] = itens, time.time(), "; ".join(erros) or None
    try:
        _avisar_veiculos(agora)
    except Exception as ex:  # noqa: BLE001 — a notice that fails must never take the card down
        log(f"aviso veículo: {ex.__class__.__name__}: {ex}")
    try:
        _avisar_smoke(itens, agora)
    except Exception as ex:  # noqa: BLE001
        log(f"aviso veículo (smoke): {ex.__class__.__name__}: {ex}")


def _pt2_lente(agora: float) -> tuple[float | None, float]:
    """(since when canteiro-enquadra sees a vehicle in the lens, or None; when it last saw the lens
    EMPTY, 0 = never). No file, broken or stale = (None, 0)."""
    try:
        d = json.loads(VEIC_PT2_LENTE.read_text(encoding="utf-8"))
        visto, desde, vazio = float(d["visto_em"]), float(d["desde"]), float(d.get("vazio_em") or 0)
    except (OSError, ValueError, KeyError, TypeError):
        return None, 0.0
    vivo = d.get("veiculo") and abs(agora - visto) < VEIC_PT2_LENTE_S
    return (min(desde, visto) if vivo else None), (vazio if vazio <= agora else 0.0)


def pt2_refresh() -> None:
    """Is there a vehicle under the PT lens of the 2nd camera? An event of a vehicle open now, or
    one that ended less than VEIC_PT2_HOLD_S ago (they come in pieces) - or the lens service sees one. An event that ended before the lens service
    saw the lens empty is over: no tolerance (15/12/2026: the card stayed live on an empty yard)."""
    if not VEIC_PT2:
        return
    agora = veic_agora()
    lente, vazio = _pt2_lente(agora)
    q = urllib.parse.urlencode({"cameras": VEIC_PT2, "labels": ",".join(sorted(VEIC_PT2_LABELS)), "limit": 50,
                                "after": int(agora - VEIC_PT2_HOLD_S - 3600), "before": int(agora) + 1})
    evs = [e for e in json.loads(_frigate(f"/api/events?{q}")) if e.get("end_time") is None or e["end_time"] > vazio]
    vivos = [e for e in evs if e.get("label") in VEIC_PT2_LABELS and e["start_time"] <= agora
             and (e.get("end_time") is None or e["end_time"] > agora - VEIC_PT2_HOLD_S)]
    pt2 = None
    if vivos:
        ini = min(e["start_time"] for e in vivos)
        for e in sorted(evs, key=lambda e: -e["start_time"]):     # the whole run, back through short gaps
            if e.get("label") in VEIC_PT2_LABELS and e["start_time"] < ini and (e.get("end_time") or ini) > ini - VEIC_PT2_HOLD_S:
                ini = e["start_time"]
        pt2 = {"desde": min(ini, lente or ini), "label": vivos[0].get("label"), "fonte": "frigate"}
    elif lente:
        pt2 = {"desde": lente, "label": "car", "fonte": "lente"}
    with VEIC_LOCK:
        VEIC["pt2"], VEIC["pt2_erro"] = pt2, None


def _cover(im: Image.Image, w: int, h: int, cx: float = 0.5, cy: float = 0.5) -> Image.Image:
    r = max(w / im.width, h / im.height)
    im = im.resize((max(w, round(im.width * r)), max(h, round(im.height * r))), Image.LANCZOS)
    x = int(min(max(0, im.width * cx - w / 2), im.width - w))
    y = int(min(max(0, im.height * cy - h / 2), im.height - h))
    return im.crop((x, y, x + w, y + h))


def _foto_crua(it: dict) -> Image.Image | None:
    """The item's picture, cropped around the vehicle when it is a whole frame (truck alerts)."""
    k = "raw-" + it["key"] + (it.get("foto") or "")
    if k in _VCACHE:
        return _VCACHE[k]
    im = None
    try:
        if it.get("foto"):
            im = Image.open(it["foto"]).convert("RGB")
        elif it.get("evento"):
            im = Image.open(io.BytesIO(_frigate(f"/api/events/{it['evento']}/snapshot.jpg?crop=0"))).convert("RGB")
    except Exception:  # noqa: BLE001
        im = None
    if im is not None and it["tipo"] == "caminhao" and it.get("evento") and it.get("foto_ts") and im.width >= 1280:
        try:                                          # whole 2304x1296 frame: zoom to the truck
            ev = json.loads(_frigate(f"/api/events/{it['evento']}"))
            dd = ev.get("data") or {}
            bx = dd.get("box")
            # data.box is where the tracked object ENDED (30/11/2026: a van parked there later);
            # where the truck was in the photo is the point of the path at the photo's time (path
            # points are the bottom centre of the box) - two points when the time is uncertain
            # (_foto_instantes), and the zoom opens to hold both
            pts = [p for p in dd.get("path_data") or [] if isinstance(p, list) and len(p) == 2]
            if bx:
                xy = [_ponto_trilha(pts, t) for t in it["foto_ts"]] if pts else []
                abre = abs(xy[0][0] - xy[1][0]) if xy else 0.0
                bw = min(1.0, max(abre + bx[2] * 1.8, 0.42))
                cw, ch = bw * im.width, bw * im.width / 2
                if xy:
                    cx = (xy[0][0] + xy[1][0]) / 2 * im.width
                    cy = ((xy[0][1] + xy[1][1]) / 2 - bx[3] / 2) * im.height
                else:
                    cx, cy = (bx[0] + bx[2] / 2) * im.width, (bx[1] + bx[3] / 2) * im.height
                x0 = min(max(0, cx - cw / 2), im.width - cw)
                y0 = min(max(0, cy - ch / 2), im.height - ch)
                im = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch)))
        except Exception:  # noqa: BLE001 — no box: the whole frame
            pass
    if im is not None:
        _VCACHE[k] = im
    return im


def _pt2_quadro() -> Image.Image | None:
    """The PT lens of the 2nd camera now (Frigate's latest frame; at VEIC_AGORA, the recording)."""
    try:
        if VEIC_AGORA:
            b = _frigate(f"/api/{VEIC_PT2}/recordings/{veic_agora():.0f}/snapshot.jpg", timeout=20)
        else:
            b = _frigate(f"/api/{VEIC_PT2}/latest.jpg?height=720", timeout=5)
        im = Image.open(io.BytesIO(b)).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    if abs(im.width / im.height - 4 / 3) < 0.05:     # the 640x480 detect stream squeezes a 16:9 lens
        im = im.resize((im.width, im.width * 9 // 16), Image.BILINEAR)
    return im


# ---- rotation: the same order for the PNG, /live and the TV
ROT = {"cur": None, "t0": 0.0, "lastP": False, "ni": 0, "pi": 0, "live_t": 0.0, "live_img": None, "sig": None}


def _novo(it: dict, agora: float) -> bool:
    return bool(it.get("chegada")) and 0 <= agora - it["chegada"] < VEIC_NOVO_S


def _live_item(pt2: dict) -> dict:
    return {"key": "pt2", "tipo": "live", "hora": "", "l1": "Acesso atrás do barracão · veículo na PT2",
            "l2": [(f"ao vivo · desde {dt.datetime.fromtimestamp(pt2['desde'], TZ):%H:%M}", RED)], "foto": None}


def rot_step() -> None:
    agora = veic_agora()
    with VEIC_LOCK:
        itens, pt2 = list(VEIC["itens"]), VEIC["pt2"]
    live = _live_item(pt2) if pt2 else None
    P = [i for i in itens if _novo(i, agora)] + ([live] if live else [])
    A = [i for i in itens if i not in P]
    cur, mono_now = ROT["cur"], time.monotonic()
    keys = {i["key"] for i in itens} | ({"pt2"} if live else set())
    dura = VEIC_LIVE_SLIDE_S if cur and cur["tipo"] == "live" else VEIC_SLIDE_S
    if cur is None or cur["key"] not in keys or mono_now - ROT["t0"] >= dura:
        if P and (not ROT["lastP"] or not A):
            cur, ROT["lastP"] = P[ROT["pi"] % len(P)], True
            ROT["pi"] += 1
        elif A:
            cur, ROT["lastP"] = A[ROT["ni"] % len(A)], False
            ROT["ni"] += 1
        else:
            cur = None
        ROT["cur"], ROT["t0"] = cur, mono_now
    else:
        cur = next((i for i in itens + ([live] if live else []) if i["key"] == cur["key"]), cur)
        ROT["cur"] = cur
    # the live frame: every second while it is on screen; every 30 s otherwise (its thumbnail)
    if live and mono_now - ROT["live_t"] >= (1.0 if cur and cur["tipo"] == "live" else 30.0):
        ROT["live_t"] = mono_now
        q = _pt2_quadro()
        if q is not None:
            ROT["live_img"] = q
    novos = sum(1 for i in itens if _novo(i, agora))
    badge = (int((agora - cur["chegada"]) // 60) if cur and _novo(cur, agora) else None)
    sig = (cur and cur["key"], cur and cur["hora"], cur and str(cur["l2"]), len(itens), novos, bool(live), badge,
           ROT["live_t"] if cur and cur["tipo"] == "live" else 0)
    if sig == ROT["sig"] and VCARD["img"] is not None:
        return
    ROT["sig"] = sig
    img, tira = veic_card(itens, live, cur, agora)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    y, cb, cr = img.convert("YCbCr").split()
    w2, h2 = img.width // 2, img.height // 2
    yuv = (y.point(_Y_LUT).tobytes() + cb.resize((w2, h2), Image.BOX).point(_C_LUT).tobytes()
           + cr.resize((w2, h2), Image.BOX).point(_C_LUT).tobytes())
    with VEIC_LOCK:
        VCARD["seq"] += 1
        VCARD.update(key=f"{(cur or {}).get('key', 'vazio')}.{VCARD['seq']}", img=img, jpg=buf.getvalue(), yuv=yuv,
                     cur=cur and cur["key"], lista=tira)


def veic_loop() -> None:
    nxt = {"veic": 0.0, "pt2": 0.0}
    while True:
        t = time.time()
        for k, fn, every in (("veic", veic_refresh, VEIC_S), ("pt2", pt2_refresh, 3)):
            if t >= nxt[k]:
                nxt[k] = t + every
                try:
                    fn()
                except Exception as ex:  # noqa: BLE001 — the last list stays
                    with VEIC_LOCK:
                        VEIC["erro" if k == "veic" else "pt2_erro"] = f"{ex.__class__.__name__}: {ex}"[:160]
        try:
            rot_step()
        except Exception as ex:  # noqa: BLE001
            log(f"veic: {ex.__class__.__name__}: {ex}")
            time.sleep(2)
        time.sleep(0.25)


def _thumb(it: dict, live_img: Image.Image | None) -> Image.Image | None:
    if it["tipo"] == "live":
        return _cover(live_img, TH_W - 4, TH_H - 4) if live_img is not None else None
    k = "th-" + it["key"] + (it.get("foto") or "")
    if k not in _VCACHE:
        im = _foto_crua(it)
        if im is None:
            return None
        _VCACHE[k] = _cover(im, TH_W - 4, TH_H - 4)
    return _VCACHE[k]


# filmstrip, in card pixels (also /live's click map). Half size since 09/12/2026 (pedido Eduardo:
# 56x32 thumbnails took 26 px the VENCIMENTOS card above needed for a second title).
TH_X0, TH_Y0, TH_W, TH_H, TH_GAP = 16, 361, 28, 16, 4
FOTO_BOX = (16, 58, 462, 298)                                # photo, in card pixels


def _inteira(im: Image.Image, w: int, h: int) -> Image.Image:
    """The whole picture over a darkened, blurred fill of itself: the PT2 crop is nearly square and
    a cover crop would cut the car at the door (card of 03/12/2026)."""
    fundo = ImageEnhance.Brightness(_cover(im, w, h).filter(ImageFilter.GaussianBlur(14))).enhance(0.55)
    r = min(w / im.width, h / im.height)
    p = im.resize((max(1, round(im.width * r)), max(1, round(im.height * r))), Image.LANCZOS)
    fundo.paste(p, ((w - p.width) // 2, (h - p.height) // 2))
    return fundo


def veic_card(itens: list[dict], live: dict | None, cur: dict | None, agora: float) -> tuple[Image.Image, list[str]]:
    """The card (VEIC_GEO size) and the keys of the filmstrip, left to right (/live's click map)."""
    _, _, w, h = VEIC_GEO
    img = Image.new("RGB", (w, h), BG)
    dr = ImageDraw.Draw(img)
    novos = [i for i in itens if _novo(i, agora)]
    dr.rounded_rectangle((0, 0, w - 1, h - 1), radius=10, fill=CARD, outline=AMBER if novos else LINE, width=2 if novos else 1)
    f_t, f_s = font(F_HEAD, 30), font(F_SEMI, 22)
    dr.text((16, 8), "VEÍCULOS NA OBRA", font=f_t, fill=AMBER)
    # right of the title: [amber dot N] [red dot PT2] "N hoje" - short, so it never runs into it
    partes = ([("dot", AMBER), (str(len(novos)), AMBER)] if novos else []) + ([("dot", RED), ("PT2", RED)] if live else []) \
        + [(f"{len(itens)} hoje", DIM)]
    larg = sum(12 if p == "dot" else dr.textlength(p, font=f_s) + 8 for p, _ in partes)
    x = w - 16 - larg
    for p, c in partes:
        if p == "dot":
            dr.ellipse((x, 24, x + 9, 33), fill=c)
            x += 12
        else:
            dr.text((x, 16), p, font=f_s, fill=c)
            x += dr.textlength(p, font=f_s) + 8
    dr.line((16, 50, w - 16, 50), fill=LINE, width=2)
    fx0, fy0, fx1, fy1 = FOTO_BOX
    fw, fh = fx1 - fx0, fy1 - fy0
    if cur is None:
        dr.rounded_rectangle(FOTO_BOX, radius=6, fill=(18, 22, 28))
        msg = "nenhum veículo hoje"
        f_m = font(F_BODY, 24)
        dr.text((fx0 + (fw - dr.textlength(msg, font=f_m)) / 2, fy0 + fh / 2 - 14), msg, font=f_m, fill=DIM)
        return img, []
    src = ROT["live_img"] if cur["tipo"] == "live" else _foto_crua(cur)
    if src is not None:
        k = "card-" + cur["key"] + (cur.get("foto") or "")
        if cur["tipo"] == "live":
            ph = _cover(src, fw, fh)
        else:
            if k not in _VCACHE:
                _VCACHE[k] = _inteira(src, fw, fh) if cur.get("inteira") and src.width / src.height < 1.6                     else _cover(src, fw, fh, 0.5, 0.45)
            ph = _VCACHE[k]
        img.paste(ph, (fx0, fy0))
    else:
        dr.rectangle(FOTO_BOX, fill=(18, 22, 28))
        msg, f_m = ("sem imagem da PT2" if cur["tipo"] == "live" else "sem foto"), font(F_BODY, 22)
        dr.text((fx0 + (fw - dr.textlength(msg, font=f_m)) / 2, fy0 + fh / 2 - 14), msg, font=f_m, fill=DIM)
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    f_p, f_b = font(F_SEMI, 22), font(F_HEAD, 20)
    novo = _novo(cur, agora)
    ring = AMBER if novo else RED if cur["tipo"] == "live" else None
    if ring:
        od.rectangle((fx0, fy0, fx1 - 1, fy1 - 1), outline=ring + (255,), width=4)
    hora = cur["hora"] if cur["tipo"] != "live" else dt.datetime.fromtimestamp(agora, TZ).strftime("%H:%M:%S")
    tw = od.textlength(hora, font=f_p)
    od.rounded_rectangle((fx0 + 8, fy1 - 38, fx0 + 22 + tw, fy1 - 10), radius=5, fill=(0, 0, 0, 175))
    od.text((fx0 + 15, fy1 - 37), hora, font=f_p, fill=FG + (255,))
    if cur.get("chip") and cur["tipo"] != "live":
        txt, cor = cur["chip"]
        bw = od.textlength(txt, font=f_b)
        od.rounded_rectangle((fx1 - 22 - bw, fy1 - 38, fx1 - 8, fy1 - 10), radius=5, fill=tuple(cor) + (235,))
        od.text((fx1 - 15 - bw, fy1 - 36), txt, font=f_b, fill=(16, 20, 26, 255))
    cnt = "PT2" if cur["tipo"] == "live" else f"{itens.index(cur) + 1}/{len(itens)}" if cur in itens else ""
    if cnt:
        cw = od.textlength(cnt, font=f_p)
        od.rounded_rectangle((fx1 - 22 - cw, fy0 + 8, fx1 - 8, fy0 + 36), radius=5, fill=(0, 0, 0, 175))
        od.text((fx1 - 15 - cw, fy0 + 9), cnt, font=f_p, fill=DIM + (255,))
    if novo or cur["tipo"] == "live":
        if novo:
            txt = f"{'VOLTOU' if cur.get('voltou') else 'CHEGOU'} · HÁ {max(1, int((agora - cur['chegada']) // 60))} MIN"
            bg, fg, dot = AMBER, (58, 38, 0), 0
        else:
            txt, bg, fg, dot = "AO VIVO · PT2", RED, (255, 255, 255), 16
        bw = od.textlength(txt, font=f_b)
        od.rounded_rectangle((fx0 + 8, fy0 + 8, fx0 + 22 + dot + bw, fy0 + 36), radius=5, fill=bg + (255,))
        if dot:
            od.ellipse((fx0 + 15, fy0 + 17, fx0 + 25, fy0 + 27), fill=(255, 255, 255, 255))
        od.text((fx0 + 15 + dot, fy0 + 9), txt, font=f_b, fill=fg + (255,))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    dr = ImageDraw.Draw(img)
    f_1, f_1b, f_2 = font(F_BODY, 23), font(F_SEMI, 26), font(F_BODY, 18)
    if isinstance(cur["l1"], str):
        dr.text((16, 304), fit(dr, cur["l1"], f_1, w - 32), font=f_1, fill=FG)
    else:                                              # [(company, AMBER, "b"), (" · ", FG, ""), (name, FG, "")]
        x = 16
        for txt, c, peso in cur["l1"]:
            f = f_1b if peso == "b" else f_1
            if x + dr.textlength(txt, font=f) > w - 16:
                dr.text((x, 302 if peso == "b" else 304), fit(dr, txt, f, int(w - 16 - x)), font=f, fill=c)
                break
            dr.text((x, 302 if peso == "b" else 304), txt, font=f, fill=c)
            x += dr.textlength(txt, font=f)
    x, y2, lim = 16, 334, w - 16
    for i, (txt, c) in enumerate(cur["l2"]):          # the second line: coloured pieces, cut at the edge
        sep = " · " if i else ""
        if x + dr.textlength(sep + txt, font=f_2) > lim:
            dr.text((x, y2), fit(dr, sep + txt, f_2, int(lim - x)), font=f_2, fill=c)
            break
        dr.text((x, y2), sep + txt, font=f_2, fill=c)
        x += dr.textlength(sep + txt, font=f_2)
    tira = ([live] if live else []) + itens
    n = (w - 2 * TH_X0 + TH_GAP) // (TH_W + TH_GAP)
    if len(tira) > n:                                  # the current one stays in view
        i = tira.index(cur) if cur in tira else 0
        a = min(max(0, i - n // 2), len(tira) - n)
        tira = tira[a:a + n]
    for k, it in enumerate(tira):
        x0 = TH_X0 + k * (TH_W + TH_GAP)
        borda = RED if it["tipo"] == "live" else AMBER if _novo(it, agora) else FG if it is cur else None
        th = _thumb(it, ROT["live_img"])
        if th is not None:
            if borda is None and it is not cur:
                th = Image.blend(th, Image.new("RGB", th.size, CARD), 0.45)
            img.paste(th, (x0 + 2, TH_Y0 + 2))
        else:
            dr.rectangle((x0 + 2, TH_Y0 + 2, x0 + TH_W - 3, TH_Y0 + TH_H - 3), fill=(18, 22, 28))
        if borda:
            dr.rectangle((x0, TH_Y0, x0 + TH_W - 1, TH_Y0 + TH_H - 1), outline=borda, width=2)
    return img, [it["key"] for it in tira]


def veic_foto_grande(key: str) -> bytes | None:
    """/veic/foto/<key>.jpg for /live's big view: the item's picture up to 1600 px wide."""
    if key == "pt2":
        im = _pt2_quadro() if VEIC_PT2 else None
    else:
        with VEIC_LOCK:
            it = next((i for i in VEIC["itens"] if i["key"] == key), None)
        im = None
        if it:
            try:
                im = Image.open(it["foto"]).convert("RGB") if it.get("foto") else _foto_crua(it)
            except Exception:  # noqa: BLE001
                im = _foto_crua(it)
    if im is None:
        return None
    im = im.copy()
    im.thumbnail((1600, 1600))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return b.getvalue()


def _l1_txt(it: dict) -> str:
    return it["l1"] if isinstance(it["l1"], str) else "".join(t for t, *_ in it["l1"])


def veic_json() -> dict:
    agora = veic_agora()
    with VEIC_LOCK:
        itens, pt2 = list(VEIC["itens"]), VEIC["pt2"]
        snap = {"ts": VEIC["ts"], "erro": VEIC["erro"], "pt2_erro": VEIC["pt2_erro"], "key": VCARD["key"],
                "cur": VCARD.get("cur"), "tira": VCARD.get("lista", [])}
    x, y, w, h = VEIC_GEO
    n = (w - 2 * TH_X0 + TH_GAP) // (TH_W + TH_GAP)
    snap.update(x=x, y=y, w=w, h=h, pw=W, ph=H, foto=list(FOTO_BOX), tira_box=[TH_X0, TH_Y0, TH_W, TH_H, TH_GAP, n], pt2=pt2,
                itens=[{"key": i["key"], "tipo": i["tipo"], "hora": i["hora"], "l1": _l1_txt(i), "evento": i.get("evento"),
                        "l2": " · ".join(t for t, _ in i["l2"]), "chip": (i.get("chip") or ("",))[0], "novo": _novo(i, agora)} for i in itens])
    return snap


# ------------------------------------------------------------------ cockpit Veículos (03/12/2026)
# globalnet's house cockpit (/house/ara#registros/veiculos) shows every vehicle of the cadastro with its contact,
# visit dates and evidence frames (pedido Eduardo 03/12/2026: "quando acesso um contato, navegar ao
# veículo, às datas das visitas, às fotos"). home-ara's weekly round pushes cockpit.json + the page's
# photos to veiculos/painel/; this adds the visits learned live since then, with their crops.
VCK_IMG_RE = re.compile(r"^V-\d{3}/[A-Za-z0-9._-]+\.jpg$")
VCK_QUADROS = STATE_DIR / "veic-quadros"
VCK_JUNTA_S = 600                                               # live observations this close = one visit
_VCK = {"mtime": 0.0, "data": None}


def veic_cockpit() -> dict:
    f = VEIC_DIR / "veiculos" / "painel" / "cockpit.json"
    mt = f.stat().st_mtime
    if _VCK["mtime"] != mt:
        _VCK["data"], _VCK["mtime"] = json.loads(f.read_text(encoding="utf-8")), mt
    doc = json.loads(json.dumps(_VCK["data"]))                   # a copy: the live visits go in below
    card = {m["id"]: v for v in doc["veiculos"] for m in v["ids"]}
    rows = _sem_corrigidas(_jsonl(VEIC_DIR / "veiculos" / "veiculos.jsonl"))
    fim: dict[str, float] = {}
    for r in rows:
        if r.get("tipo") == "fim" and r.get("visita"):
            fim[r["visita"]] = max(fim.get(r["visita"], 0.0), float(r.get("fim") or 0.0))
    crops = VEIC_DIR / "veiculos" / "crops"
    # The register's `horarios` already folds the raw observations of a camera id into visits up to the
    # last weekly round: older rows only lend their event id (crop, whole frame) to the visit they belong
    # to; newer rows are the visits learned live since — observations ≤ VCK_JUNTA_S apart are one visit.
    corte: dict[str, float] = {}
    for v in doc["veiculos"]:
        for x in v["visitas"]:
            corte[x["vid"]] = max(corte.get(x["vid"], 0.0), x["t"])
    vistos: set[str] = set()
    aberta: dict[str, dict] = {}                                  # vid -> the live visit being extended
    for r in sorted((r for r in rows if r.get("visita") and "inicio" in r and not r.get("tipo")),
                    key=lambda r: r["inicio"]):
        k, vid = r["visita"], r.get("veiculo")
        if not vid or k in vistos or vid not in card:
            continue
        vistos.add(k)
        v = card[vid]
        if k in (v.get("fora") or []):
            continue
        t0 = float(r["inicio"])
        t1 = max(t0, fim.get(k, 0.0), float(r.get("fim") or 0.0))
        info = {"visita": k, "dir": r.get("direcao"), "conf": max((r.get("galeria") or {}).values(), default=None),
                "como": r.get("desfecho"), "crop": (crops / f"{k}.jpg").exists()}
        if t0 <= corte.get(vid, 0.0) + 60:
            hit = next((x for x in v["visitas"] if x["vid"] == vid and not x.get("visita") and abs(x["t"] - t0) <= 120), None)
            if hit:
                hit.update(info, obs=[k])
            continue
        a = aberta.get(vid)
        if a and t0 - a["_t1"] <= VCK_JUNTA_S:
            a["_t1"] = max(a["_t1"], t1)
            a["fim"] = f"{dt.datetime.fromtimestamp(a['_t1'], TZ):%H:%M}"
            a["obs"].append(k)                   # every sighting folded in: the cockpit corrects them together
            if not a["crop"] and info["crop"]:
                a.update(info)
            continue
        d = dt.datetime.fromtimestamp(t0, TZ)
        a = {"dia": f"{d:%Y-%m-%d}", "ini": f"{d:%H:%M}", "fim": f"{dt.datetime.fromtimestamp(t1, TZ):%H:%M}", "t": t0,
             "vid": vid, "cam": r.get("dom") or "nova", "ao_vivo": True, **info, "obs": [k], "_t1": t1}
        aberta[vid] = a
        v["visitas"].append(a)
    for v in doc["veiculos"]:
        for x in v["visitas"]:
            x.pop("_t1", None)
        v["visitas"].sort(key=lambda x: x["t"])
    doc["servido"] = dt.datetime.now(TZ).isoformat(timespec="seconds")
    return doc


def veic_quadro(k: str) -> Path | None:
    """The whole frame of one visit: Frigate's snapshot of the event, kept on disk after the first
    ask (Frigate drops it after its retention)."""
    f = VCK_QUADROS / f"{k}.jpg"
    if f.exists():
        return f
    try:
        body = _frigate(f"/api/events/{k}/snapshot.jpg?bbox=1&quality=85", timeout=20)
    except Exception:  # noqa: BLE001 — gone from Frigate: no frame
        return None
    if not body:
        return None
    VCK_QUADROS.mkdir(parents=True, exist_ok=True)
    f.write_bytes(body)
    return f


# ------------------------------------------------------------------ serve
LOCK = threading.Lock()
LAST = {"png": b"", "ts": 0.0}
ZONAS: list[dict] = []       # hover rectangles of the last frame, in the PNG's own pixels (W x H)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):  # noqa: D401, ANN002 — quiet
        return

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        # /health carries no names (timestamps + error text) and feeds the globalnet LED: open.
        if not _permitido(self.client_address[0], path) and not path.endswith("/health"):
            self.send_error(403)
            return
        if path.endswith("/painel.png"):
            with LOCK:
                body = LAST["png"]
            ctype = "image/png"
        elif path.endswith("/painel.json") or path.endswith("/health"):
            snap = {"ts": LAST["ts"], "fontes": {k: {"ok_ts": c["ok_ts"], "erro": c["erro"]} for k, c in CACHE.items()}}
            if path.endswith("/painel.json"):
                snap["dados"] = {k: c["data"] for k, c in CACHE.items()}
                if "antena" in CACHE:
                    snap["link"] = link_json()
            body, ctype = json.dumps(snap, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        elif path.endswith("/zonas.json"):
            with LOCK:
                snap = {"ts": LAST["ts"], "w": W, "h": H, "zonas": list(ZONAS)}
            body, ctype = json.dumps(snap, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        elif path.endswith("/det.json"):
            with DET_LOCK:
                snap = {"ts": DET["ts"], "erro": DET["erro"], "cams": DET["cams"]}
            body, ctype = json.dumps(snap, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        elif "/det/" in path:
            self._det(path.rsplit("/det/", 1)[1])
            return
        elif VEIC_ON and path.endswith("/veic.json"):
            body, ctype = json.dumps(veic_json(), ensure_ascii=False).encode(), "application/json; charset=utf-8"
        elif VEIC_ON and path.endswith("/veic/card.jpg"):
            with VEIC_LOCK:
                body = VCARD["jpg"]
            ctype = "image/jpeg"
        elif VEIC_ON and path.endswith("/veic/tv.json"):
            # canteiro-mosaico (TV): the card as raw I420, burned in at x, y - it checks the geometry
            with VEIC_LOCK:
                k = VCARD["key"]
            x, y, w, h = VEIC_GEO
            body = json.dumps({"x": x, "y": y, "w": w, "h": h, "key": k}).encode()
            ctype = "application/json"
        elif VEIC_ON and "/veic/tv/" in path:
            with VEIC_LOCK:
                k, body = VCARD["key"], VCARD["yuv"]
            if path.rsplit("/", 1)[1] != k + ".yuv":
                body = b""                          # an older key: the composer asks tv.json again
            ctype = "application/octet-stream"
        elif "/veiculos/" in path:
            self._veiculos(path.split("/veiculos/", 1)[1])
            return
        elif VEIC_ON and "/veic/foto/" in path:
            body, ctype = veic_foto_grande(urllib.parse.unquote(path.rsplit("/", 1)[1]).removesuffix(".jpg")) or b"", "image/jpeg"
        else:
            self.send_error(404)
            return
        if not body:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _manda(self, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _veiculos(self, name: str) -> None:
        """The cockpit's Veículos view (globalnet /house/ara#registros/veiculos, proxied by globalnet):
        cockpit.json = home-ara's export + this week's live visits; img/<V-NNN>/<f>.jpg = the photos
        the page chose; crop/<visita>.jpg = the fixed lens' crop of a visit; quadro/<visita>.jpg = the
        whole frame, Frigate's snapshot of that event (only while Frigate keeps it)."""
        try:
            if name == "cockpit.json":
                self._manda(json.dumps(veic_cockpit(), ensure_ascii=False).encode(), "application/json; charset=utf-8")
                return
            kind, _, rest = name.partition("/")
            if kind == "img" and VCK_IMG_RE.match(rest):
                f = VEIC_DIR / "veiculos" / "painel" / "img" / rest
            elif kind == "crop" and rest.endswith(".jpg") and DET_ID_RE.match(rest[:-4]):
                f = VEIC_DIR / "veiculos" / "crops" / rest
            elif kind == "quadro" and rest.endswith(".jpg") and DET_ID_RE.match(rest[:-4]):
                f = veic_quadro(rest[:-4])
            elif kind == "caminhao" and rest.endswith(".jpg") and DET_ID_RE.match(rest[:-4]):
                # the photo of a truck alert (the cockpit's "Dizer o que é", 07/12/2026); the exit's if only that
                f = next((x for x in (VEIC_DIR / "caminhoes" / rest, VEIC_DIR / "caminhoes" / f"saida-{rest}") if x.exists()), None)
            else:
                f = None
            if not f or not f.exists():
                self.send_error(404)
                return
            self._manda(f.read_bytes(), "image/jpeg", "private, max-age=86400")
        except FileNotFoundError:
            self.send_error(404)
        except Exception as ex:  # noqa: BLE001
            log(f"veiculos {name}: {ex.__class__.__name__}: {ex}")
            self.send_error(503)

    def _det(self, name: str) -> None:
        """/det/<id>.gif = Frigate's preview of a listed item; /det/<id>.mp4 = its recording."""
        if name == "tv.json" or (name.startswith("tv/") and name.endswith(".yuv")):
            if name == "tv.json":
                body = json.dumps({"w": TV_W, "h": TV_H, "fps": TV_FPS, "slots": tv_slots()}).encode()
                ctype = "application/json"
            else:
                key = name[3:-4]
                rid, _, crc = key.rpartition(".")
                body = tv_loop_yuv(key) if DET_ID_RE.match(rid) and re.fullmatch(r"[0-9a-f]{4}", crc) else None
                ctype = "application/octet-stream"
            if not body:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        rid, _, ext = name.rpartition(".")
        if not DET_ID_RE.match(rid) or ext not in ("gif", "mp4"):
            self.send_error(404)
            return
        if ext == "gif":
            with DET_LOCK:
                body = DET["gifs"].get(rid)
            if not body:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/gif")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=86400, immutable")   # the id never changes picture
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            f = det_clip(rid)
        except OSError as ex:
            log(f"det clip {rid}: {ex}")
            f = None
        if not f:
            self.send_error(404)
            return
        size = f.stat().st_size
        a, b = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                a = int(m.group(1))
                b = min(int(m.group(2)), b) if m.group(2) else b
            else:
                a = max(0, size - int(m.group(2)))
            if a > b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        try:
            with f.open("rb") as fh:
                fh.seek(a)
                left = b - a + 1
                while left > 0 and (chunk := fh.read(min(1 << 16, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except OSError:
            pass                                    # the player dropped the connection


def tick() -> None:
    refresh()
    buf = io.BytesIO()
    render().save(buf, "PNG", compress_level=3)
    with LOCK:
        LAST["png"], LAST["ts"] = buf.getvalue(), time.time()
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_DIR / "painel.tmp.png"
        tmp.write_bytes(buf.getvalue())
        tmp.replace(STATE_DIR / "painel.png")
    except OSError as ex:
        log(f"state dir: {ex}")


def main() -> int:
    if "--once" in sys.argv:          # render one PNG to the path given and exit (test)
        for k in TTL:
            TTL[k] = 0
        if VEIC_ON:
            refresh()
            for fn in (veic_refresh, pt2_refresh, rot_step):
                try:
                    fn()
                except Exception as ex:  # noqa: BLE001
                    log(f"veic: {fn.__name__}: {ex.__class__.__name__}: {ex}")
        tick()
        out = Path(sys.argv[sys.argv.index("--once") + 1])
        out.write_bytes(LAST["png"])
        print(json.dumps({k: {"ok": bool(c["ok_ts"]), "erro": c["erro"]} for k, c in CACHE.items()}, ensure_ascii=False))
        return 0
    if len(sys.argv) > 1:
        print(f"unknown argument: {sys.argv[1]}", file=sys.stderr)
        return 2
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=det_loop, daemon=True).start()
    if VEIC_ON:
        threading.Thread(target=veic_loop, daemon=True).start()
    if "ups" in SOURCES:
        threading.Thread(target=link_loop, daemon=True).start()
    log(f"canteiro-painel on :{PORT}, clients {sorted(ALLOW)}")
    while True:
        t0 = time.time()
        try:
            tick()
        except Exception as ex:  # noqa: BLE001
            log(f"tick: {ex.__class__.__name__}: {ex}")
        time.sleep(max(5, RENDER_S - (time.time() - t0)))


if __name__ == "__main__":
    sys.exit(main())
