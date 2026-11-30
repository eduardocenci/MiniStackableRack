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
                      and what it is about, up to 3 lines (the "[pagar: …]" mark in Observações)
  ENTREGAS            deliveries of the last Diário de Obra (Drive Diario/<date>/diario.json)
  PLANO DA SEMANA     the week's planned activities (sheet PlanejadoRealizado; with the Diário's
                      status marks when the last Diário is of the same week)

and serves it on HTTP :8557 (/painel.png, /painel.json and /zonas.json - the hover texts of the
/live page - to PAINEL_ALLOW only; /health to anyone) to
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

from PIL import Image, ImageDraw, ImageFont

TZ = ZoneInfo("America/Sao_Paulo")


def E(k: str, d: str = "") -> str:
    return os.environ.get(k, d).strip()


PORT = int(E("PAINEL_PORT", "8557"))
ALLOW = {s.strip() for s in E("PAINEL_ALLOW", "127.0.0.1,10.1.1.160").split(",") if s.strip()}
STATE_DIR = Path(E("STATE_DIR", "/var/lib/canteiro-painel"))
ARA_NTO_URL = E("ARA_NTO_URL", "http://ara-raspberrypi2:5000")
# ENERGIA E INTERNET card (28/11/2026): the canteiro's power station (ups-monitor), the antenna's
# own view (canteiro-relay-vigia :8796) and, measured HERE, whether Blumenau reaches the canteiro.
ARA_UPS_URL = E("ARA_UPS_URL", "http://ara-raspberrypi2:8795")   # "" = no card
ARA_ANT_URL = E("ARA_ANT_URL", "http://ara-raspberrypi2:8796")
EI_H = int(E("EI_H", "318"))                 # height of the card, at the foot of the plan column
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
HOJE_DIA = E("PAINEL_HOJE")            # YYYY-MM-DD: read that day's trucks instead of today's (tests)
DIARIO_N = int(E("DIARIO_N", "3"))     # diaries read: the newest is "the" Diário, the others only list what was concluded
HOJE_CONF = int(E("HOJE_CONF", "60"))  # below this Claudinho's answer is "provável" and gives no automatic baixa
VEREDICTOS = E("VEREDICTOS", "1") == "1"  # read the group's confirmations from the listener (/veredictos)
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
        if t in st.get("avisados", []):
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
# 24/11/2026: "[pagar: sim — até seg 30/11 · taxa dos Bombeiros …]" / "[pagar: não — motivo]".
# No mark = nobody checked the title yet ("A CONFERIR").
PAGAR_RE = re.compile(r"\[\s*pagar\s*:\s*(sim|n[ãa]o)\b[\s—–\-:·,;]*([^\]]*)\]", re.I)


def pagar_marca(obs: str) -> tuple[str, str, str]:
    """Observações -> (pagar: "sim" | "nao" | "", the mark's text, the note without the mark)."""
    m = PAGAR_RE.search(obs or "")
    if not m:
        return "", "", " ".join((obs or "").split())
    resto = (obs[:m.start()] + " " + obs[m.end():]).strip(" |\n\t")
    return ("sim" if m.group(1).lower() == "sim" else "nao"), " ".join(m.group(2).split()), " ".join(resto.split())


def dia_util(d: dt.date) -> dt.date:
    """A due date on a weekend is payable on the next working day (regra Eduardo 24/11/2026).
    Holidays are not known here - the scrutiny writes the real deadline in the mark's text."""
    return d + dt.timedelta(days={5: 2, 6: 1}.get(d.weekday(), 0))
# Financeiro tab, 0-based columns (layout v7 — home-ara finance/sheets_client.py FIELD)
FC = {"id": 0, "fornecedor": 3, "parcela": 9, "data_nf": 10, "numero": 11, "valor_nf": 14, "pago": 20, "obs": 22}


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
    return {"titulos": tit, "antigos_n": antigos_n, "antigos_total": round(antigos_total, 2), "antigos": antigos,
            "guias_fora_n": guias_n, "guias_fora_total": round(guias_total, 2),
            "agendados_fora_n": agend_n, "agendados_fora_total": round(agend_total, 2)}


ALERTA_RE = re.compile(r"^(?:\U0001F69A|\U0001F6A7)\s*\*?Caminh[ãa]o\s*(?:de\s+)?(.*?)\s*no canteiro\*?\s*—\s*(\d{1,2}:\d{2})(.*)")
CLAUD_RE = re.compile(r"^\U0001FAE1\s*(\d{1,3})\s*%\s*confiante\s*—\s*([^·]+?)\s*·\s*(.+?)\s*\((CON-\d+\w?)[^)]*\)\s*:\s*(.*)", re.S)
CLAUD2_RE = re.compile(r"^\U0001FAE1\s*(\d{1,3})\s*%\s*confiante\s*—\s*([^·]+?)\s*·\s*([^:(]+?)\s*[:(](.*)", re.S)
SAIU_RE = re.compile(r"^\U0001FAE1\s*Saiu às (\d{1,2}:\d{2})\s*—\s*o caminhão das (\d{1,2}:\d{2})")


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
    rows = _juntar_contratos(rows)
    return {"dia": dia.isoformat(), "caminhoes": rows, "veredictos_n": len(vs), "veredictos_erro": erro}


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
            veic, hora, resto = a.group(1).strip(" *"), a.group(2), a.group(3)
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


def _iso_ts(s: str) -> float:
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return 0.0


SOURCES = {"rede": src_rede, "tags": src_tags, "venc": src_venc, "diario": src_diario, "plano": src_plano,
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
    # tall band (1920x720): the plan column gives its foot to ENERGIA E INTERNET
    ei_on = "ups" in SOURCES and H >= 700
    if ei_on:
        boxes["plano"] = (x4, top, W - pad, bot - EI_H - gap)
        boxes["ei"] = (x4, bot - EI_H, W - pad, bot)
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
    # "7 d · sem agend. 30 d": the room beside the title does not hold two dates (28/11/2026)
    xa, y, xb, ye = head("venc", "VENCIMENTOS",
                         "sem agendamento · todos" if not VENC_AGENDADOS and not VENC_DIAS_ABERTO else
                         f"sem agendamento · {VENC_DIAS_ABERTO} d" if not VENC_AGENDADOS else
                         f"{VENC_DIAS} d · sem agend. todos" if not VENC_DIAS_ABERTO else
                         f"{VENC_DIAS} d · sem agend. {VENC_DIAS_ABERTO} d" if VENC_DIAS_ABERTO > VENC_DIAS else
                         f"até {WD_PT[(now + dt.timedelta(days=VENC_DIAS)).weekday()]} "
                         f"{now + dt.timedelta(days=VENC_DIAS):%d/%m}", "venc")
    if d:
        hoje = now.date()
        if d["antigos_n"]:
            ye -= 30
            dr.text((xa, ye + 6), fit(dr, f"+ {d['antigos_n']} mais antigos sem baixa · R$ {brl(d['antigos_total'])}",
                                      f_bs, int(xb - xa)), font=f_bs, fill=DIM)
        # a title due on a weekend is still "falling due" until the next working day (24/11/2026)
        prazo = lambda t: dia_util(dt.date.fromisoformat(t["venc"]))
        avencer = [t for t in d["titulos"] if prazo(t) >= hoje]
        vencidos = [t for t in d["titulos"] if prazo(t) < hoje][::-1]   # most recent first
        f_pl = font(F_HEAD, 20)
        PILL = {"sim": ("PAGAR", GREEN), "nao": ("NÃO PAGAR", RED), "": ("A CONFERIR", DIM)}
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
                    dr.text((xa, y), fit(dr, t["desc"], f_bs, int(xb - xa)), font=f_bs, fill=DIM)
                return 27
            lab, col = PILL[t.get("pagar", "")]
            pw = int(dr.textlength(lab, font=f_pl)) + 14
            txt = t.get("desc") or ("" if t.get("pagar") else "ainda sem conferência do /atualiza")
            n = maxl.get(id(t), 3)
            # the first line is shorter (the pill sits on it): wrap word by word against each line's width
            lines, cur, words = [], "", txt.split()
            for i, w in enumerate(words):
                lim = int(xb - xa - pw - 8) if not lines else int(xb - xa)
                if not cur or dr.textlength(cur + " " + w, font=f_bs) <= lim:
                    cur = (cur + " " + w).strip()
                    continue
                if len(lines) == n - 1:
                    cur = cur + " " + " ".join(words[i:])     # out of lines: the rest is cut with "…"
                    break
                lines.append(cur)
                cur = w
            lines.append(fit(dr, cur, f_bs, int(xb - xa - pw - 8) if not lines else int(xb - xa)))
            if draw:
                if t.get("pagar"):
                    dr.rounded_rectangle((xa, y + 2, xa + pw, y + 24), radius=5, fill=col)
                    dr.text((xa + 7, y + 1), lab, font=f_pl, fill=CARD)
                else:
                    dr.rounded_rectangle((xa, y + 2, xa + pw, y + 24), radius=5, outline=col, width=2)
                    dr.text((xa + 7, y + 1), lab, font=f_pl, fill=col)
                dr.text((xa + pw + 8, y), lines[0], font=f_bs, fill=FG if t.get("pagar") else DIM)
                for i, ln in enumerate(lines[1:], 1):
                    dr.text((xa, y + 25 * i), ln, font=f_bs, fill=FG)
            return 27 + 25 * (len(lines) - 1) + 3

        def linha(t: dict, late: bool) -> None:
            nonlocal y
            y0 = y
            dd = dt.date.fromisoformat(t["venc"])
            v = "R$ " + brl(t["valor"]) if t["valor"] else "valor a definir"
            vw = dr.textlength(v, font=f_b)
            dr.text((xb - vw, y), v, font=f_b, fill=FG)
            dr.text((xa, y), fit(dr, t["quem"], f_b, int(xb - xa - vw - 14)), font=f_b, fill=FG)
            y += 28
            if t["agendado"]:
                st, c = "agendado" + (f" {t['agendado']}" if t["agendado"] != "sim" else ""), GREEN
            else:
                st, c = "sem agendamento", (RED if late else AMBER)
            sw = dr.textlength(st, font=f_bs)
            dr.ellipse((xb - sw - 22, y + 6, xb - sw - 10, y + 18), fill=c)
            dr.text((xb - sw, y), st, font=f_bs, fill=c)
            quando = "hoje" if dd == hoje else f"{WD_PT[dd.weekday()]} {dd:%d/%m}"
            dr.text((xa, y), fit(dr, f"{quando} · {t['o_que']}", f_bs, int(xb - xa - sw - 34)), font=f_bs, fill=DIM)
            y += 29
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
                itens = sum(57 + orient(lista[i], late, False) for i in k)
                h += 27 + (itens + (26 if len(k) < len(lista) else 0) if lista else 30) + 4
            return h

        # Before an open title falling due is left out, its guidance gives up lines - one at a
        # time, the tallest (then the later) first - down to one line each.
        abertos = [t for t in avencer if not t["agendado"]]
        so_abertos = [{i for i, t in enumerate(avencer) if not t["agendado"]}, set()]
        while abertos and altura(so_abertos) > ye - y:
            alto = max(abertos, key=lambda t: (orient(t, False, False), t["venc"]))
            if maxl.get(id(alto), 3) == 1:
                break
            maxl[id(alto)] = maxl.get(id(alto), 3) - 1

        # an open title beyond the VENC_DIAS week (28/11/2026) waits behind the overdue open ones
        perto = (hoje + dt.timedelta(days=VENC_DIAS)).isoformat()
        fila = ([(0, i) for i, t in enumerate(avencer) if not t["agendado"] and t["venc"] <= perto]
                + [(1, i) for i, t in enumerate(vencidos) if not t["agendado"]]
                + [(0, i) for i, t in enumerate(avencer) if not t["agendado"] and t["venc"] > perto]
                + [(0, i) for i, t in enumerate(avencer) if t["agendado"]]
                + [(1, i) for i, t in enumerate(vencidos) if t["agendado"]])
        for si, i in fila:
            pick[si].add(i)
            if altura(pick) > ye - y:
                pick[si].discard(i)
        for (titulo, lista, late), k in zip(secs, pick):
            if not lista and late:
                continue
            if y + 27 + 26 > ye:
                break
            dr.text((xa, y), titulo, font=f_s, fill=RED if late else DIM)
            sem = sum(1 for t in lista if not t["agendado"])
            if sem and not late:           # the count that asks for action, on the section's line
                tag = f"{sem} SEM AGENDAMENTO"
                dr.text((xb - dr.textlength(tag, font=f_s), y), tag, font=f_s, fill=AMBER)
            y += 27
            if not lista:
                dr.text((xa, y), "nenhum título nos próximos dias", font=f_bs, fill=DIM)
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
                                     f_bs, int(xb - xa)), font=f_bs, fill=(RED if late else AMBER) if sa else DIM)
                y += 26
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
        presentes = _presentes(hj["caminhoes"] if hj and antes else [], falta,
                               CACHE["rede"]["data"] if antes and hd == now.date() else None, hd, now)
        if presentes:
            dr.text((xa, y), "PRESENTE HOJE" if hd == now.date() else f"PRESENTE {WD_PT[hd.weekday()].upper()} {hd:%d/%m}",
                    font=f_s, fill=DIM)
            fonte = " · ".join(x for x in ("pela câmera" if any(not r.get("rede") for r in presentes) else "",
                                           "pela rede" if any(r.get("rede") for r in presentes) else "") if x)
            dr.text((xb - dr.textlength(fonte, font=f_bs), y + 2), fonte, font=f_bs, fill=BLUE)
            y += 27
            for i, r in enumerate(presentes):
                if y + 56 > ye - 120:                    # always leave room for the Diário's sections
                    dr.text((xa, y - 2), f"+ {len(presentes) - i}", font=f_bs, fill=DIM)
                    y += 24
                    break
                ok = r["box"] == "ok"                    # confirmed in the group: green ✓ (Eduardo 20/11/2026)
                on = r["box"] == "on" or ok
                cc = GREEN if ok else BLUE if on else AMBER if r["box"] == "fraco" else DIM
                dr.rounded_rectangle((xa - 1, y + 8, xa + 15, y + 24), radius=3, fill=cc if on else None, outline=cc, width=2)
                if on:
                    dr.line([(xa + 3, y + 16), (xa + 6, y + 20), (xa + 12, y + 12)], fill=CARD, width=3)
                dr.text((xa + 24, y), fit(dr, r["titulo"], f_b, tw), font=f_b, fill=FG)
                y += 28
                sw = dr.textlength(r["st"], font=f_bs)
                dr.text((xb - sw, y), r["st"], font=f_bs, fill=BLUE if on else DIM)
                det = r["det"]                           # no room: drop the last note rather than cut a word
                while " · " in det and dr.textlength(det, font=f_bs) > tw - sw - 12:
                    det = det.rsplit(" · ", 1)[0]
                dr.text((xa + 24, y), fit(dr, det, f_bs, int(tw - sw - 12)), font=f_bs,
                        fill=GREEN if ok else AMBER if r["box"] == "fraco" else DIM)
                y += 28
            y += 4

        def bloco(e: dict, done: bool, maxl: int, draw: bool) -> int:
            """Height of one delivery; draws it at y when asked."""
            c = GREEN if done else col.get(e["status"], DIM)
            dia = e.get("_dia", dd)
            lines = wrap(dr, e["o_que"], f_b, tw)
            if len(lines) > maxl:
                lines = lines[:maxl - 1] + [fit(dr, " ".join(lines[maxl - 1:]), f_b, tw)]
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
            sw = dr.textlength(st, font=f_bs)
            # A short status sits on the right of the grey line. A long one ("'marcar a
            # concretagem' é item do plano", 16/11/2026) left the grey text no room and was drawn
            # over it: past half of the width the status takes its own line(s) under the grey text.
            largo = sw > tw * 0.5
            dw = tw if largo else int(tw - sw - 14)
            dl = wrap(dr, det, f_bs, dw)[:2] if det else []
            if len(dl) == 2:
                dl[1] = fit(dr, " ".join(wrap(dr, det, f_bs, dw)[1:]), f_bs, tw)
            sl = wrap(dr, st, f_bs, tw)[:2] if largo else []
            if len(sl) == 2:
                sl[1] = fit(dr, " ".join(wrap(dr, st, f_bs, tw)[1:]), f_bs, tw)
            if draw:
                if done or e["status"] in col:
                    dr.ellipse((xa, y + 9, xa + 14, y + 23), fill=c)
                else:                                   # expected, nothing happened yet: hollow
                    dr.ellipse((xa, y + 9, xa + 14, y + 23), fill=None, outline=DIM, width=2)
                yy = y
                for ln in lines:
                    dr.text((xa + 24, yy), ln, font=f_b, fill=FG)
                    yy += 28
                if not largo:
                    dr.text((xb - sw, yy), st, font=f_bs, fill=c)
                for ln in dl:
                    dr.text((xa + 24, yy), ln, font=f_bs, fill=DIM)
                    yy += 25
                for ln in sl:
                    dr.text((xa + 24, yy), ln, font=f_bs, fill=c)
                    yy += 25
            return 28 * len(lines) + 25 * max(1, len(dl) + len(sl)) + 9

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
                dr.text((xb - dr.textlength(nota, font=f_bs), y + 2), nota, font=f_bs, fill=DIM)
            y += 27
            if not lista:
                dr.text((xa, y), "nada previsto no último diário", font=f_bs, fill=DIM)
                y += 30
            for i, e in enumerate(lista):
                h = bloco(e, done, maxl, False)
                if y + h > ye:
                    dr.text((xa, y - 4), f"+ {len(lista) - i}", font=f_bs, fill=DIM)
                    break
                bloco(e, done, maxl, True)
                y += h
            y += 6

    # 4 — week plan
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
        _pw = int(xb - xa - 24 - 150)
        pmax = 2 if y + sum(30 + (28 if len(wrap(dr, i, f_b, _pw)) > 1 else 0) for i in itens) <= ye else 1
        for it in itens:
            if y + 30 > ye:
                break
            rm = _match(it, real) if real else None
            if rm:
                usados.add(id(rm))
            if rm and rm["x"]:
                dr.ellipse((xa, y + 9, xa + 14, y + 23), fill=None, outline=RED, width=2)
                txt = fit(dr, it, f_b, int(xb - xa - 24))
                dr.text((xa + 24, y), txt, font=f_b, fill=DIM)
                dr.line((xa + 24, y + 17, xa + 24 + dr.textlength(txt, font=f_b), y + 17), fill=DIM, width=2)
                y += 30
                continue
            m = {"status": "ok", "status_label": ""} if rm else _match(it, marks)
            c = col.get(m["status"], DIM) if m else LINE
            dr.ellipse((xa, y + 9, xa + 14, y + 23), fill=c if m else None, outline=c if m else DIM, width=2)
            st = m["status_label"] if m and m["status"] != "ok" else ""   # green dot says "concluído"
            sw = dr.textlength(st, font=f_bs) if st else 0
            if st:
                dr.text((xb - sw, y + 3), st, font=f_bs, fill=c)
            pw = int(xb - xa - 24 - sw - (14 if st else 0))
            lns = wrap(dr, it, f_b, pw)
            if len(lns) > pmax:
                lns = lns[:pmax - 1] + [fit(dr, " ".join(lns[pmax - 1:]), f_b, pw)]
            for ln in lns:
                dr.text((xa + 24, y), ln, font=f_b, fill=FG)
                y += 28
            y += 2
        # What was done beyond the plan is listed in full, under its own heading - it comes before
        # next week's plan, which only gets the room that is left (pedido Eduardo 15/11/2026).
        extras = [r for r in real if id(r) not in usados and not r["x"]]
        if extras and y + 28 + 28 <= ye:
            y += 4
            dr.text((xa, y), f"ALÉM DO PLANO — {len(extras)} FEITO{'S' if len(extras) > 1 else ''}", font=f_s, fill=GREEN)
            y += 28
            for i, r in enumerate(extras):
                if y + 28 > ye:
                    dr.text((xa + 24, y - 2), f"+ {len(extras) - i}", font=f_bs, fill=DIM)
                    break
                lns = wrap(dr, r["t"], f_b, int(xb - xa - 24))
                if y + 28 * len(lns) > ye:            # no room for the whole text: one line, cut
                    lns = [fit(dr, r["t"], f_b, int(xb - xa - 24))]
                dr.text((xa + 1, y - 3), "+", font=f_t, fill=GREEN)
                for ln in lns:
                    dr.text((xa + 24, y), ln, font=f_b, fill=FG)
                    y += 28
                y += 1
        nx = pl.get("proxima")
        if nx and y + 60 < ye:
            y += 6
            dr.text((xa, y), f"PRÓXIMA — SEMANA {nx['week']} ({nx['range']})", font=f_s, fill=DIM)
            y += 28
            for it in nx["itens"]:
                if y + 26 > ye:
                    break
                dr.text((xa, y), fit(dr, "· " + it, f_bs, int(xb - xa)), font=f_bs, fill=DIM)
                y += 26
    # 5 — ENERGIA E INTERNET of the canteiro (28/11/2026): the nobreak and the internet in the same
    # grammar - now · outages in 24 h / 7 d / 30 d - over two aligned 24 h strips, so an internet
    # outage under a power outage reads as cause and effect; then the outages themselves.
    if ei_on:
        u, ant = CACHE["ups"]["data"], CACHE["antena"]["data"]
        xa, y, xb, ye = head("ei", "ENERGIA E INTERNET", "canteiro", "ups")
        agora = time.time()
        lk = link_resumo(agora)
        f_n2, f_x = font(F_HEAD, 46), font(F_BODY, 15)
        GREY = (104, 112, 126)

        def faixa(y: int, num: str, cor, l1: str, c1, l2: str, cont: list) -> None:
            dr.text((xa, y - 6), num, font=f_n2, fill=cor)
            nw = max(dr.textlength(num, font=f_n2), 96)
            x = xb
            for n, lab in zip(cont[::-1], ("30 d", "7 d", "24 h")):
                nt = "—" if n is None else str(n)
                bw = max(dr.textlength(nt, font=f_t), dr.textlength(lab, font=f_bs)) + 6
                dr.text((x - bw / 2 - dr.textlength(nt, font=f_t) / 2, y - 6), nt, font=f_t,
                        fill=DIM if n is None else RED if n else GREEN)
                dr.text((x - bw / 2 - dr.textlength(lab, font=f_bs) / 2, y + 27), lab, font=f_bs, fill=DIM)
                x -= bw + 12
            tw = int(x - (xa + nw + 12) - 4)
            dr.text((xa + nw + 12, y), fit(dr, l1, f_b, tw), font=f_b, fill=c1)
            dr.text((xa + nw + 12, y + 27), fit(dr, l2, f_bs, tw), font=f_bs, fill=DIM)

        # energy
        if u:
            batt, st, ep = u.get("batt"), u.get("state"), u.get("episode")
            bc = DIM if batt is None else GREEN if batt >= 50 else AMBER if batt >= 20 else RED
            if st == "battery":
                l1, c1 = f"NA BATERIA desde {hhmm(ep['start_ts']) if ep else '?'}", RED
            elif st == "returning":
                l1, c1 = "energia voltando", AMBER
            elif st == "grid":
                l1, c1 = "na rede elétrica", FG
            else:
                l1, c1 = "nobreak sem comunicação", AMBER
            rt = u.get("runtime_s")
            jan = u.get("janelas") or {}
            faixa(y, "—" if batt is None else f"{batt:.0f}%", bc, l1, c1,
                  "nobreak · autonomia " + (f"~{int(rt // 60)} min" if rt else "—"),
                  [(jan.get(k) or {}).get("activations", 0) for k in ("24h", "7d", "30d")])
        else:
            faixa(y, "—", DIM, "nobreak sem dados", AMBER, age_txt("ups")[0], [None, None, None])
        y += 58
        # internet: availability measured from Blumenau; the antenna says how it is doing
        disp = lk["7d"]["disp"]
        dias = (agora - lk["desde"]) / 86400
        dtxt = "—" if disp is None else ("100%" if disp >= 99.995 else f"{disp:.1f}%".replace(".", ","))
        dc = DIM if disp is None else GREEN if disp >= 99 else AMBER if disp >= 95 else RED
        a0 = (ant or {}).get("agora") or {}
        if lk["fora"]:
            l1, c1 = f"SEM CONTATO desde {hhmm(lk['eps'][-1][0])}", RED
        elif ant and not a0:
            l1, c1 = "antena sem resposta", AMBER
        else:
            l1, c1 = "Starlink online", FG
        l2 = " · ".join(x for x in (
            f"{min(7, max(1, round(dias)))} d" if dias >= 1 else "desde hoje",
            f"{a0['lat_ms']:.0f} ms" if a0.get("lat_ms") else "",
            f"perda {100 * a0['perda']:.1f}%".replace(".", ",") if a0.get("perda") else "",
            "de Blumenau") if x)
        faixa(y, dtxt, dc, l1, c1, l2, [lk[k]["n"] for k in ("24h", "7d", "30d")])
        y += 62
        # the two strips
        gx0, gx1 = xa + 70, xb
        px = lambda ts: gx0 + (gx1 - gx0) * max(0.0, min(1.0, (ts - (agora - 86400)) / 86400))

        def tira(y: int, nome: str, vivo_desde: float | None, trechos: list) -> None:
            dr.text((xa, y - 3), nome, font=f_x, fill=GREY)
            dr.rectangle((gx0, y, gx1, y + 12), fill=(38, 44, 54))           # no record
            if vivo_desde is not None and vivo_desde < agora:
                dr.rectangle((px(vivo_desde), y, gx1, y + 12), fill=(30, 74, 48))
            for a, b, cor in trechos:
                if b > agora - 86400:
                    dr.rectangle((px(a), y, max(px(b), px(a) + 2), y + 12), fill=cor)

        uq = (u or {}).get("quedas") or []
        tira(y, "energia", (u or {}).get("desde"),
             [(q["start_ts"], q.get("end_ts") or agora, RED) for q in uq])
        y += 17
        ruins = [(m["ts"], m["ts"] + 60, AMBER) for m in (ant or {}).get("minutos") or []
                 if m["ok"] and ((m.get("s_sem_link") or 0) >= 5 or (m.get("perda") or 0) >= 0.05)]
        tira(y, "internet", lk["desde"], ruins + [(e[0], e[1] or agora, RED) for e in lk["eps"]])
        y += 16
        for hh in (18, 12, 6):
            dr.text((px(agora - hh * 3600) - 10, y), f"-{hh}h", font=f_x, fill=GREY)
        dr.text((gx1 - dr.textlength("agora", font=f_x), y), "agora", font=f_x, fill=GREY)
        y += 22
        # the outages, both kinds, most recent first
        def dur(s: float) -> str:
            return f"{int(s // 3600)} h {int(s % 3600 // 60):02d}" if s >= 3600 else \
                f"{int(s // 60)} min" if s >= 60 else f"{int(s)} s"
        linhas = []
        for q in uq:
            fim = q.get("end_ts")
            mb = q.get("min_batt")
            linhas.append((q["start_ts"], fim, RED if q.get("low_battery") or not fim else AMBER, "energia",
                           "nobreak " + ("esgotando" if q.get("low_battery") else "segurou")
                           + (f" · mín. {mb:.0f}%" if mb is not None else "")))
        for e in lk["eps"]:
            linhas.append((e[0], e[1], RED, "internet", link_causa(e, u, ant)))
        for ev in (ant or {}).get("eventos") or []:      # seen by the antenna only (Blumenau did not notice)
            if ev.get("ev") == "antena_queda" and ev.get("inicio") and not any(
                    e[0] - 60 <= ev["inicio"] <= (e[1] or agora) + 60 for e in lk["eps"]):
                linhas.append((ev["inicio"], ev["inicio"] + (ev.get("s") or 0), AMBER, "internet",
                               "satélite · " + str(ev.get("causa") or "").replace("_", " ").lower()))
        linhas.sort(key=lambda r: r[0], reverse=True)
        if not linhas:
            d0 = min(x for x in ((u or {}).get("desde"), lk["desde"]) if x)
            dr.text((xa, y), f"nenhuma queda de energia ou de internet registrada", font=f_bs, fill=DIM)
            dr.text((xa, y + 25), f"energia desde {dt.datetime.fromtimestamp((u or {}).get('desde') or d0, TZ):%d/%m}"
                                  f" · internet desde {dt.datetime.fromtimestamp(lk['desde'], TZ):%d/%m %H:%M}",
                    font=f_bs, fill=GREY)
        hoje_d = dt.datetime.fromtimestamp(agora, TZ).date()
        for ini, fim, cor, quem, causa in linhas:
            if y + 25 > ye + 8:
                break
            di = dt.datetime.fromtimestamp(ini, TZ)
            dia = "" if di.date() == hoje_d else f"{di:%d/%m} "
            ate = "em curso" if not fim else f"{dt.datetime.fromtimestamp(fim, TZ):%H:%M}"
            esq = f"{dia}{di:%H:%M}→{ate}  {quem}"
            dr.ellipse((xa, y + 7, xa + 12, y + 19), fill=cor)
            dr.text((xa + 20, y), esq, font=f_bs, fill=FG)
            d = " · ".join(x for x in (dur((fim or agora) - ini), causa) if x)
            room = int(xb - xa - 34 - dr.textlength(esq, font=f_bs))
            d = fit(dr, d, f_bs, room)
            dr.text((xb - dr.textlength(d, font=f_bs), y), d, font=f_bs, fill=DIM)
            y += 25
    with LOCK:
        ZONAS[:] = zonas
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
        if self.client_address[0] not in ALLOW and not path.endswith("/health"):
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
