#!/usr/bin/env python3
"""canteiro-diario — Diário de Obra ARA: evidence pack, publish (WhatsApp + print), print-only.

Sub-commands of one script (decisão Eduardo 09/09/2026, "execute, deploy"):

  collect [--date D] [--force]   Stage 1 (bnu-raspberrypi, Mon–Fri 20:15 BRT). Builds the
                                 evidence pack of day D and uploads it to Drive
                                 CeuAzul/Diario/<D>/pack/ with public links + manifest.json
                                 (and CeuAzul/Diario/manifest-latest.json, stable link).
  publish [--date D] [--test]    Stage 3 (bnu-raspberrypi, Mon–Fri every 10 min 20:50→23:50).
                                 Waits for Diario/<D>/diario.json (written by the Claude Code
                                 cloud routine — stage 2), renders resumo/completo (Chromium),
                                 uploads the outputs, sends the day's short message
                                 (`mensagem_texto`, decisão Eduardo 30/11/2026 — the resumo JPG
                                 when the JSON has none) to the WhatsApp group and prints the
                                 PDF. Idempotent via sent.json.
  veiculos [--date D] [--force]  Every day 00:40 BRT, weekends too: full-resolution photos of every
                                 vehicle of yesterday, the four lenses of the site, to the PRIVATE
                                 Drive folder CeuAzulInterno/Veiculos/<YYYY-MM>/<D>/ (outside CeuAzul/,
                                 which is shared) + a copy of the vehicle register's photos in
                                 cadastro/ (one tar a month). Without --date it makes up for the last ARQ_DIAS days
                                 (a day is done when its indice.json is there).
  print [--date D]               Print-only role (mia-raspberrypi): prints Diario/<D>/resumo.pdf
                                 once (marker printed-<host>.json; per-day flock like publish).

Pack layout (Drive CeuAzul/Diario/<D>/pack/, all files public "anyone with the link"):
  manifest.json      counts, first/last person event, file index {name: {id, url}}
  events.json        Frigate events of the day (id, start/end BRT, label, score, box, sub_label)
  hist15.json        person/car events per 15 min
  presence.json      Wi-Fi presence: day 06:00–19:00, previous night 20:00→05:00 (strict), arrival
  tags.json          condfy gate passes of the day (via bnu-proxmox → LXC 101), or null
  plan.json          PlanejadoRealizado row of the week (planned / realized)
  whatsapp.md/.json  obra-group messages of the day (waha-listener archive)
  sheets/hour_HH.jpg contact sheets (6 cols) of every Frigate snapshot, per hour
  snaps.zip          every event snapshot (snaps/<id>.jpg, 640×480) in one object — Drive
                     creates files one API call at a time, ~500 loose files took 20 min
  vehicles_sheet.jpg (+ _p2, _p3… when long) / vehicles.json   EVERY car/truck the lens identified,
                     one row per vehicle: a frame at the first identification, +5 s, then every 20 s
                     while it moves; while Frigate has it stationary, one frame when it stops and one
                     every 15 min; a ring on the tracked vehicle (pedido Eduardo 04/12/2026; until
                     then: car events ≥ 20 s, one snapshot each)
  people_sheet.jpg   person close-ups
  frames/<D>_HHMM.jpg (1152×648) + frames_sheet.jpg   timelapse frames of the day (PT lens)
  frames_fixa/<D>_HHMM.jpg + frames_fixa_sheet.jpg    same instants, fixed lens (street/entrance)
  frames_fixa2/<D>_HHMM.jpg + frames_fixa2_sheet.jpg  same instants, fixed lens of the 2nd iM9 (looks at
                     the building — the best view of progress; Timelapse/trabalho-fixa2/ since 28/11/2026)
  montage.jpg        Timelapse/DiaDeTrabalho/<D>.jpg (ontem × hoje; 2×3 [fixa | PT | fixa 2] since 28/11/2026) when present
  sunset_fixa.jpg / sunset_pt.jpg / sunset_fixa2.jpg  the sunset frames of the three lenses
  events_pt2.json, hist15_pt2.json, sheets_pt2/hour_HH.jpg, vehicles_sheet_pt2.jpg, vehicles_pt2.json,
  people_sheet_pt2.jpg (and the same with _fixa)
                     the same Frigate evidence for each FRIGATE_EXTRA lens — by default the PT lens of the
                     2nd iM9 (`canteiro2_pt`, parked on the gravel access behind the shed; pedido Eduardo
                     30/11/2026) and the fixed lens of the 1st iM9 (`canteiro_fixa`, the entrance — the
                     only lens of the vehicle alerts since 04/12/2026). Their snapshots go into the same
                     snaps.zip (event ids are unique).

Env (env/canteiro-diario.env — see canteiro-diario.env.example). Failures (rc≠0) are
posted to ALERT_JID (Casa SmokeTests) — regra Eduardo 04/09/2026.
"""
from __future__ import annotations

import argparse
import base64
import collections
import concurrent.futures as cf
import datetime as dt
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
FAILURES: list[str] = []

# ---------------------------------------------------------------- config
E = os.environ.get
WAHA_URL = E("WAHA_URL", "http://10.1.1.126:3000")
WAHA_KEY = E("WAHA_KEY", "")
WAHA_SESSION = E("WAHA_SESSION", "default")
GROUP_JID = E("GROUP_JID", "")
TEST_JID = E("TEST_JID", GROUP_JID)
ALERT_JID = E("ALERT_JID", TEST_JID)
FRIGATE_URL = E("FRIGATE_URL", "http://bnu-frigate:5000")
FRIGATE_CAMERA = E("FRIGATE_CAMERA", "canteiro")
# extra lenses in the pack, "camera:suffix,…" — files get the suffix (events_pt2.json, sheets_pt2/…);
# empty = only FRIGATE_CAMERA (pedido Eduardo 30/11/2026: detections of the 2nd iM9's PT lens;
# 04/12/2026: + the fixed lens of the 1st iM9, the one the vehicle alerts use)
FRIGATE_EXTRA = [tuple(x.split(":", 1)) for x in E("FRIGATE_EXTRA", "canteiro2_pt:pt2,canteiro_fixa:fixa").replace(" ", "").split(",")
                 if ":" in x]
ARA_NTO_URL = E("ARA_NTO_URL", "http://ara-raspberrypi2:5000")
LISTENER_URL = E("LISTENER_URL", "")
LISTENER_TOKEN = E("LISTENER_TOKEN", "")
OBRA_CHAT_JID = E("OBRA_CHAT_JID", "")
SHEET_ID = E("SHEET_ID", "")
SHEET_TAB = E("SHEET_TAB", "PlanejadoRealizado")
GSA_KEYFILE = E("GSA_KEYFILE", "/config/gsa.json")
PROXMOX_HOST = E("PROXMOX_HOST", "bnu-proxmox")
PROXMOX_USER = E("PROXMOX_USER", "root")
PROXMOX_PW = E("PROXMOX_PW", "")
CONDFY_LXC = E("CONDFY_LXC", "101")
RCLONE_REMOTE = E("RCLONE_REMOTE", "ceuazul:").rstrip("/")
DIARIO_DIR = E("DIARIO_DIR", "Diario")
TIMELAPSE_DIR = E("TIMELAPSE_DIR", "Timelapse")
PRINTER = E("PRINTER", "")
PRINT_OPTIONS = E("PRINT_OPTIONS", "-o media=A4")
STATE_DIR = Path(E("STATE_DIR", "/var/lib/canteiro-diario"))
GITHUB_RAW_JSON = E("GITHUB_RAW_JSON", "")   # optional fallback: raw URL pattern with {date}
GITHUB_TOKEN = E("GITHUB_TOKEN", "")
FIXED_DEVICE_NAMES = {s.strip().lower() for s in
                      E("FIXED_DEVICE_NAMES", "Roteador Starlink,Câmera do canteiro (iM9),Câmera do canteiro 2 (iM9),ara-raspberrypi,ara-raspberrypi2").split(",")}
WORKDAY_START, WORKDAY_END = 6, 19       # presence day window (BRT hours)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def fail(msg: str) -> None:
    print("FAIL: " + msg, file=sys.stderr)
    FAILURES.append(msg)


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(TZ):%H:%M:%S}] {msg}", flush=True)


def rc_remote(*parts: str) -> str:
    return RCLONE_REMOTE + "/" + "/".join(p.strip("/") for p in parts if p)


def run(cmd: list[str], timeout: int = 600, check: bool = False) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(cmd[:3])}… rc={r.returncode}: {(r.stderr or r.stdout)[-300:]}")
    return r


# ---------------------------------------------------------------- WhatsApp (WAHA)
def waha_post(endpoint: str, payload: dict, timeout: int = 120) -> int:
    req = urllib.request.Request(f"{WAHA_URL}/api/{endpoint}", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "X-Api-Key": WAHA_KEY})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status


def send_text(chat: str, text: str) -> int:
    return waha_post("sendText", {"session": WAHA_SESSION, "chatId": chat, "text": text})


def send_image(chat: str, path: Path, caption: str) -> int:
    b64 = base64.b64encode(path.read_bytes()).decode()
    return waha_post("sendImage", {"session": WAHA_SESSION, "chatId": chat,
                                   "file": {"mimetype": "image/jpeg", "filename": path.name, "data": b64},
                                   "caption": caption})


def send_alert(text: str) -> None:
    """Best-effort: never let the alert itself break the run."""
    if not (WAHA_URL and WAHA_KEY and ALERT_JID):
        print("alerta nao configurado: " + text.replace("\n", " | "), file=sys.stderr)
        return
    try:
        send_text(ALERT_JID, text)
    except Exception as e:  # noqa: BLE001
        print(f"alerta falhou: {e}", file=sys.stderr)


# ---------------------------------------------------------------- helpers
def day_bounds(d: dt.date) -> tuple[int, int]:
    a = dt.datetime(d.year, d.month, d.day, tzinfo=TZ)
    return int(a.timestamp()), int((a + dt.timedelta(days=1)).timestamp())


def http_json(url: str, timeout: int = 60, headers: dict | None = None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def http_bytes(url: str, timeout: int = 60) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def pil():
    from PIL import Image, ImageDraw, ImageFont  # noqa: WPS433
    try:
        font = ImageFont.truetype(FONT, 22)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    return Image, ImageDraw, font


def contact_sheet(items: list[tuple[str, Path | bytes, bool]], out: Path, cols: int = 6,
                  tw: int = 320, th: int = 240, quality: int = 80) -> None:
    """items: (label, image path or bytes, highlight). Writes a JPEG contact sheet."""
    Image, ImageDraw, font = pil()
    rows = max(1, (len(items) + cols - 1) // cols)
    sheet = Image.new("RGB", (cols * tw, rows * th), "black")
    dr = ImageDraw.Draw(sheet)
    for i, (label, src, hl) in enumerate(items):
        try:
            im = Image.open(io.BytesIO(src) if isinstance(src, bytes) else src).convert("RGB").resize((tw, th))
        except Exception:  # noqa: BLE001
            im = Image.new("RGB", (tw, th), "gray")
        x, y = (i % cols) * tw, (i // cols) * th
        sheet.paste(im, (x, y))
        dr.rectangle([x, y, x + min(tw, len(label) * 12 + 6), y + 26], fill=(0, 0, 0))
        dr.text((x + 3, y + 1), label, fill=(255, 255, 0) if hl else (255, 255, 255), font=font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=quality)


# ---------------------------------------------------------------- vehicle tracks (04/12/2026)
# Every car/truck the lens identifies, followed for as long as Frigate keeps tracking it (one Frigate
# event = one tracked vehicle): a frame at the first identification, one 5 s later, then one every
# 20 s until the track ends (pedido Eduardo 04/12/2026 — the sheet used to keep only events ≥ 20 s,
# with one snapshot each). Frames come from the recording at that instant: the lens's own recording
# (main stream), else its continuous sub-stream twin `<lens>_reserva` (640×480, 1 day); the first
# frame falls back to the event snapshot. A ring marks the tracked vehicle (Frigate path_data).
VEH_LABELS = {x for x in E("VEH_LABELS", "car,bus,truck").replace(" ", "").split(",") if x}
VEH_PRIMEIRO_S = float(E("VEH_PRIMEIRO_S", "5"))
VEH_CICLO_S = float(E("VEH_CICLO_S", "20"))
VEH_MAX_FRAMES = int(E("VEH_MAX_FRAMES", "400"))      # safety cap per vehicle (≈ 2 h 13 min)
# a vehicle Frigate marks STATIONARY (its own lifecycle: `stationary` / `active` in /api/timeline) gets
# one frame when it stops and then one every 15 min until it moves again (pedido Eduardo 04/12/2026);
# a stop shorter than VEH_PARADO_MIN_S counts as moving (Frigate flaps on a truck manoeuvring)
VEH_PARADO_S = float(E("VEH_PARADO_S", "900"))
VEH_PARADO_MIN_S = float(E("VEH_PARADO_MIN_S", "60"))
VEH_COLS, VEH_TW, VEH_TH, VEH_ROWS_PAGE = 6, 320, 180, 10
RESERVA_SFX = E("FRIGATE_RESERVA_SFX", "_reserva")


def stationary_spans(event_id: str, st: float, en: float) -> list[tuple[float, float]]:
    """[(from, to)] the vehicle stood still, from Frigate's lifecycle of the event (`stationary` →
    `active`/`gone`); stops shorter than VEH_PARADO_MIN_S are dropped. [] when the timeline is missing."""
    try:
        tl = http_json(f"{FRIGATE_URL}/api/timeline?source_id={urllib.parse.quote(event_id)}&limit=1000", 30)
    except Exception:  # noqa: BLE001
        return []
    spans, since = [], None
    for x in sorted(tl, key=lambda x: x.get("timestamp") or 0):
        ct, ts = x.get("class_type"), x.get("timestamp") or 0
        if ct == "stationary" and since is None:
            since = ts
        elif ct in ("active", "gone") and since is not None:
            spans.append((since, ts)); since = None
    if since is not None:
        spans.append((since, en))
    return [(a, min(b, en)) for a, b in spans if min(b, en) - a >= VEH_PARADO_MIN_S]


def track_times(st: float, en: float, parado: list[tuple[float, float]] | None = None) -> list[tuple[float, bool]]:
    """(t, stationary): first identification, +5 s, then every 20 s while the vehicle moves; while
    Frigate has it stationary, one frame when it stops and one every 15 min; when it moves again, a
    frame at that instant and the 20 s cycle restarts from there."""
    out: list[tuple[float, bool]] = []
    segs, t = [], st                      # (from, to, stationary)
    for a, b in sorted(parado or []):
        if a > t:
            segs.append((t, a, False))
        segs.append((max(a, t), b, True)); t = b
    if t < en or not segs:
        segs.append((t, en, False))
    for i, (a, b, still) in enumerate(segs):
        if still:
            k = a
            while k < b:
                out.append((k, True)); k += VEH_PARADO_S
            continue
        cand = [a, a + VEH_PRIMEIRO_S] if i == 0 else [a]
        k = cand[-1] + VEH_CICLO_S
        while k <= b:
            cand.append(k); k += VEH_CICLO_S
        out += [(c, False) for c in cand if c <= b or c == a]
    ded: list[tuple[float, bool]] = []
    for t, still in sorted(out):
        if ded and t - ded[-1][0] < 3:      # a stop/move right on a cycle frame: keep one
            continue
        ded.append((t, still))
    return ded[:VEH_MAX_FRAMES]


def rec_frame(camera: str, t: float) -> tuple[bytes | None, str]:
    for cam, src in ((camera, "rec"), (camera + RESERVA_SFX, "sub")):
        try:
            return http_bytes(f"{FRIGATE_URL}/api/{cam}/recordings/{t:.3f}/snapshot.jpg?height={VEH_TH * 2}", 30), src
        except Exception:  # noqa: BLE001
            continue
    return None, ""


def path_point(e: dict, t: float) -> tuple[float, float] | None:
    """Last centroid Frigate recorded for the vehicle up to t (path_data: [[x, y], ts], normalized)."""
    pts = [p for p in (e.get("data", {}).get("path_data") or []) if isinstance(p, list) and len(p) == 2]
    best = None
    for (xy, ts) in pts:
        if ts <= t + 0.5:
            best = xy
    if best is None and pts:
        best = pts[0][0]
    return tuple(best) if best else None


def vehicle_tracks(ev: list[dict], camera: str, tag: str, pack: Path, snaps: Path) -> dict:
    Image, ImageDraw, font = pil()
    try:                                   # smaller than the hour sheets: "V12 08:47:32 parado ·sub" fits a tile
        from PIL import ImageFont  # noqa: WPS433
        font = ImageFont.truetype(FONT, 17)
    except Exception:  # noqa: BLE001
        pass
    veh = [e for e in ev if e["label"] in VEH_LABELS]
    if not veh:
        return {"vehicles": 0, "frames": 0, "pages": 0}
    jobs = []
    for n, e in enumerate(veh, 1):
        en = e["end_time"] or dt.datetime.now(TZ).timestamp()
        parado = stationary_spans(e["id"], e["start_time"], en)
        for t, still in track_times(e["start_time"], en, parado):
            jobs.append((n, e, t, still))
    with cf.ThreadPoolExecutor(4) as ex:
        got = list(ex.map(lambda j: rec_frame(camera, j[2]), jobs))
    tiles, index = [], []      # tiles: (vehicle n, PIL image, label, highlight)
    cur = None
    for (n, e, t, still), (raw, src) in zip(jobs, got):
        off = t - e["start_time"]
        im = None
        if raw:
            try:
                im = Image.open(io.BytesIO(raw)).convert("RGB")
            except Exception:  # noqa: BLE001
                im = None
        if im is None and off == 0 and (snaps / f"{e['id']}.jpg").exists():
            im, src = Image.open(snaps / f"{e['id']}.jpg").convert("RGB"), "snap"
        if im is None:
            im, src = Image.new("RGB", (VEH_TW, VEH_TH), (70, 70, 70)), ""
        im = im.resize((VEH_TW, VEH_TH))       # the 640×480 sub-stream is the same 16:9 view, squeezed
        p = path_point(e, t) if src in ("rec", "sub") else None
        if p:
            dr = ImageDraw.Draw(im)
            cx, cy = p[0] * VEH_TW, p[1] * VEH_TH
            for r_, w_, c_ in ((15, 5, (0, 0, 0)), (14, 3, (255, 220, 0))):
                dr.ellipse([cx - r_, cy - r_, cx + r_, cy + r_], outline=c_, width=w_)
        hhmmss = dt.datetime.fromtimestamp(t, TZ).strftime("%H:%M:%S")
        if off == 0:
            label = f"V{n} {hhmmss} {e['label']}"
        elif still:
            label = f"V{n} {hhmmss} parado"
        else:
            label = f"V{n} +{off:.0f}s {hhmmss[:8]}"
        if src == "sub":
            label += " ·sub"
        elif not src:
            label += " ·sem gravação"
        tiles.append((n, im, label, off == 0))
        if cur is None or cur["v"] != n:
            en = e["end_time"]
            cur = {"v": n, "event_id": e["id"], "label": e["label"],
                   "start": dt.datetime.fromtimestamp(e["start_time"], TZ).strftime("%H:%M:%S"),
                   "end": dt.datetime.fromtimestamp(en, TZ).strftime("%H:%M:%S") if en else None,
                   "dur_s": round((en or e["start_time"]) - e["start_time"]), "frames": []}
            index.append(cur)
        cur["frames"].append({"t": hhmmss, "off_s": round(off), "src": src or None, "parado": still})
    # lay out: each vehicle starts on a new row; pages of VEH_ROWS_PAGE rows
    rows, row, last = [], [], None
    for n, im, label, hl in tiles:
        if row and (n != last or len(row) == VEH_COLS):
            rows.append(row); row = []
        row.append((n, im, label, hl)); last = n
    if row:
        rows.append(row)
    names = []
    for pg in range(0, len(rows), VEH_ROWS_PAGE):
        chunk = rows[pg:pg + VEH_ROWS_PAGE]
        sheet = Image.new("RGB", (VEH_COLS * VEH_TW, len(chunk) * VEH_TH), "black")
        dr = ImageDraw.Draw(sheet)
        for ri, r in enumerate(chunk):
            for ci, (n, im, label, hl) in enumerate(r):
                x, y = ci * VEH_TW, ri * VEH_TH
                sheet.paste(im, (x, y))
                dr.rectangle([x, y, x + min(VEH_TW, int(dr.textlength(label, font=font)) + 6), y + 22], fill=(0, 0, 0))
                dr.text((x + 3, y + 1), label, fill=(255, 255, 0) if hl else (255, 255, 255), font=font)
                if ci == 0 and not hl:      # continuation row of a long track
                    dr.line([x + 1, y, x + 1, y + VEH_TH], fill=(255, 220, 0), width=3)
        name = f"vehicles_sheet{tag}.jpg" if pg == 0 else f"vehicles_sheet{tag}_p{pg // VEH_ROWS_PAGE + 1}.jpg"
        sheet.save(pack / name, quality=80)
        names.append(name)
        page_no = len(names)
        for r in chunk:
            for n, *_ in r:
                index[n - 1].setdefault("pages", [])
                if page_no not in index[n - 1]["pages"]:
                    index[n - 1]["pages"].append(page_no)
    (pack / f"vehicles{tag}.json").write_text(json.dumps(
        {"camera": camera, "rule": f"first identification, +{VEH_PRIMEIRO_S:.0f} s, then every {VEH_CICLO_S:.0f} s while it moves; "
                                   f"stationary (Frigate) ≥ {VEH_PARADO_MIN_S:.0f} s: one frame when it stops, then every {VEH_PARADO_S / 60:.0f} min",
         "sheets": names, "vehicles": index}, ensure_ascii=False, indent=0), encoding="utf-8")
    nframes = len(tiles)
    log(f"vehicles {camera}: {len(veh)} vehicles, {nframes} frames, {len(names)} pages, "
        f"{sum(1 for _, s in got if s == 'sub')} from the sub-stream, {sum(1 for _, s in got if not s)} missing")
    return {"vehicles": len(veh), "frames": nframes, "pages": len(names),
            "frames_sub": sum(1 for _, s in got if s == "sub"), "frames_missing": sum(1 for _, s in got if not s)}


# ---------------------------------------------------------------- stage 1: collect
def collect_frigate(d: dt.date, pack: Path, camera: str = "", sfx: str = "") -> dict:
    """Frigate evidence of one lens. The main lens (FRIGATE_CAMERA) writes events.json, hist15.json,
    sheets/, vehicles_sheet.jpg, people_sheet.jpg; an extra lens writes the same names with `_<sfx>`.
    Snapshots of every lens land in pack/snaps/ — zip_snaps() packs them once at the end."""
    camera = camera or FRIGATE_CAMERA
    tag = f"_{sfx}" if sfx else ""
    a, b = day_bounds(d)
    ev = http_json(f"{FRIGATE_URL}/api/events?camera={camera}&after={a}&before={b}&limit=5000", 120)
    ev.sort(key=lambda e: e["start_time"])
    slim = []
    for e in ev:
        st = dt.datetime.fromtimestamp(e["start_time"], TZ)
        en = dt.datetime.fromtimestamp(e["end_time"], TZ) if e.get("end_time") else None
        slim.append({"id": e["id"], "camera": camera, "start": st.strftime("%H:%M:%S"), "end": en.strftime("%H:%M:%S") if en else None,
                     "dur_s": round((e["end_time"] or e["start_time"]) - e["start_time"]),
                     "label": e["label"], "score": round(float(e.get("data", {}).get("top_score") or e.get("top_score") or 0), 2),
                     "box": [round(v, 3) for v in (e.get("data", {}).get("box") or [])],
                     "sub_label": e.get("sub_label")})
    (pack / f"events{tag}.json").write_text(json.dumps(slim, ensure_ascii=False, indent=0), encoding="utf-8")
    # 15-min histogram
    bins: dict[int, dict] = collections.defaultdict(lambda: {"person": 0, "car": 0, "other": 0})
    for e in ev:
        st = dt.datetime.fromtimestamp(e["start_time"], TZ)
        k = st.hour * 60 + (st.minute // 15) * 15
        bins[k][e["label"] if e["label"] in ("person", "car") else "other"] += 1
    hist = [{"t": f"{k // 60:02d}:{k % 60:02d}", "min": k, **v} for k, v in sorted(bins.items())]
    (pack / f"hist15{tag}.json").write_text(json.dumps(hist), encoding="utf-8")
    # snapshots
    snaps = pack / "snaps"
    snaps.mkdir(parents=True, exist_ok=True)

    def get(e):
        p = snaps / f"{e['id']}.jpg"
        try:
            p.write_bytes(http_bytes(f"{FRIGATE_URL}/api/events/{e['id']}/snapshot.jpg?quality=80", 90))
            return True
        except Exception as ex:  # noqa: BLE001
            print(f"snapshot {e['id']}: {ex}", file=sys.stderr)
            return False
    with cf.ThreadPoolExecutor(6) as ex:
        ok = sum(ex.map(get, ev))
    log(f"frigate {camera}: {len(ev)} events, {ok} snapshots")
    # hourly contact sheets
    byhour: dict[int, list] = collections.defaultdict(list)
    for e in ev:
        byhour[dt.datetime.fromtimestamp(e["start_time"], TZ).hour].append(e)
    for hr, es in sorted(byhour.items()):
        items = []
        for e in es:
            st = dt.datetime.fromtimestamp(e["start_time"], TZ)
            dur = (e["end_time"] or e["start_time"]) - e["start_time"]
            items.append((f"{st:%H:%M:%S} {e['label'][:3]} {dur:.0f}s", snaps / f"{e['id']}.jpg", e["label"] == "car"))
        contact_sheet(items, pack / f"sheets{tag}" / f"hour_{hr:02d}.jpg")
    # vehicles: every car/truck, followed while tracked (vehicle_tracks) — and people close-ups (tall boxes)
    vt = vehicle_tracks(ev, camera, tag, pack, snaps)
    ppl = [e for e in ev if e["label"] == "person" and (e.get("data", {}).get("box") or [0, 0, 0, 0])[3] >= 0.45]
    if ppl:
        contact_sheet([(f"{dt.datetime.fromtimestamp(e['start_time'], TZ):%H:%M:%S} per", snaps / f"{e['id']}.jpg", False)
                       for e in ppl[:96]], pack / f"people_sheet{tag}.jpg", cols=6, tw=320, th=240)
    persons = [e for e in ev if e["label"] == "person"]
    return {"events": len(ev), "person_events": len(persons), "car_events": sum(e["label"] == "car" for e in ev),
            "first_person": dt.datetime.fromtimestamp(persons[0]["start_time"], TZ).strftime("%H:%M") if persons else None,
            "last_person": dt.datetime.fromtimestamp(persons[-1]["start_time"], TZ).strftime("%H:%M") if persons else None,
            "snapshots": ok, "vehicle_events": vt["vehicles"], "vehicle_frames": vt["frames"],
            "vehicle_sheets": vt["pages"], "vehicle_frames_sub": vt.get("frames_sub", 0),
            "vehicle_frames_missing": vt.get("frames_missing", 0)}


def zip_snaps(pack: Path) -> dict:
    """One object instead of ~500 (now every lens in the pack): Drive creates files one API call at a
    time (~0.4 files/s observed). snaps/<event_id>.jpg inside — publish extracts the ones diario.json cites."""
    import zipfile  # noqa: WPS433
    snaps = pack / "snaps"
    fs = sorted(snaps.glob("*.jpg")) if snaps.exists() else []
    with zipfile.ZipFile(pack / "snaps.zip", "w", zipfile.ZIP_STORED) as zf:
        for p in fs:
            zf.write(p, f"snaps/{p.name}")
    shutil.rmtree(snaps, ignore_errors=True)
    return {"snaps_zip": len(fs)}


def presence_window(f: dt.datetime, t: dt.datetime) -> list[dict]:
    fu, tu = f.astimezone(dt.timezone.utc), t.astimezone(dt.timezone.utc)
    d = http_json(f"{ARA_NTO_URL}/api/presence?from={fu:%Y-%m-%dT%H:%M:%SZ}&to={tu:%Y-%m-%dT%H:%M:%SZ}", 60)
    out = []
    for x in d.get("devices", []):
        name = (x.get("display_name") or x.get("hostname") or x.get("ip") or "")
        if name.lower() in FIXED_DEVICE_NAMES or (x.get("hostname") or "").lower().startswith("ara-raspberrypi"):
            continue
        def brt(s):
            try:
                return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(TZ).strftime("%H:%M")
            except Exception:  # noqa: BLE001
                return s
        out.append({"name": name, "ip": x.get("ip"), "mac": x.get("mac"), "first_seen": brt(x.get("first_seen_window_utc", "")),
                    "last_seen": brt(x.get("last_seen_window_utc", "")), "present_at_start": x.get("present_at_window_start"),
                    "transitions": x.get("transitions")})
    return out


def collect_presence(d: dt.date, pack: Path) -> dict:
    day0 = dt.datetime(d.year, d.month, d.day, tzinfo=TZ)
    res = {"note": ("last_seen is clamped to the window end: a device seen at 16:00 and again at 06:30 next day "
                    "shows last_seen=window end. Use the strict night window for absence; never infer lodging."),
           "day_06_19": presence_window(day0 + dt.timedelta(hours=WORKDAY_START), day0 + dt.timedelta(hours=WORKDAY_END)),
           "prev_night_20_05": presence_window(day0 - dt.timedelta(hours=4), day0 + dt.timedelta(hours=5)),
           "arrival_05_08": presence_window(day0 + dt.timedelta(hours=5), day0 + dt.timedelta(hours=8))}
    (pack / "presence.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"devices_day": len(res["day_06_19"])}


CONDFY_QUERY = """
import sqlite3, json
c = sqlite3.connect("file:/data/condfy.db?mode=ro", uri=True)
rows = [dict(zip(("ts_local","person","gate","method"), r)) for r in c.execute(
    "select ts_local, person, gate, method from events where ts_local >= '{d0}' and ts_local < '{d1}' order by ts_utc")]
print("TAGS_JSON=" + json.dumps(rows, ensure_ascii=False))
"""


def collect_tags(d: dt.date, pack: Path) -> dict:
    """Gate passes via bnu-proxmox → pct exec <LXC> → docker exec condfy-bridge (paramiko, password).
    The dates are baked into the base64 payload so the remote command carries no nested quotes."""
    if not PROXMOX_PW:
        (pack / "tags.json").write_text("null", encoding="utf-8")
        return {"tags": None, "reason": "PROXMOX_PW not set"}
    try:
        import paramiko  # noqa: WPS433
        d1 = d + dt.timedelta(days=1)
        b64 = base64.b64encode(CONDFY_QUERY.format(d0=d.isoformat(), d1=d1.isoformat()).encode()).decode()
        cmd = (f"pct exec {CONDFY_LXC} -- docker exec condfy-bridge python3 -c "
               f"\"import base64;exec(base64.b64decode('{b64}').decode())\"")
        cli = paramiko.SSHClient()
        cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        cli.connect(PROXMOX_HOST, username=PROXMOX_USER, password=PROXMOX_PW, timeout=30, allow_agent=False, look_for_keys=False)
        _, out, err = cli.exec_command(cmd, timeout=90)
        txt = out.read().decode(); e = err.read().decode(); cli.close()
        line = next((ln for ln in txt.splitlines() if ln.startswith("TAGS_JSON=")), None)
        if line is None:
            raise RuntimeError(f"no TAGS_JSON in output; stderr: {e.strip()[-160:]}")
        rows = json.loads(line[len("TAGS_JSON="):])
        (pack / "tags.json").write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
        return {"tags": len(rows)}
    except Exception as ex:  # noqa: BLE001
        print(f"tags: {ex}", file=sys.stderr)
        (pack / "tags.json").write_text("null", encoding="utf-8")
        return {"tags": None, "reason": str(ex)[:120]}


MONTHS_PT = {"janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
             "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}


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


def collect_plan(d: dt.date, pack: Path) -> dict:
    """PlanejadoRealizado row whose date range contains d. Week 1 = 6–12 Jul 2026; ranges carry no year."""
    if not SHEET_ID or not Path(GSA_KEYFILE).exists():
        (pack / "plan.json").write_text("null", encoding="utf-8")
        return {"plan": None, "reason": "sheet not configured"}
    try:
        import gspread  # noqa: WPS433
        gc = gspread.service_account(filename=GSA_KEYFILE)
        grade = _grade_plano(gc, SHEET_ID, SHEET_TAB)
        rows = [[c["v"] for c in g] for g in grade]
        year = 2026
        prev_month = 0
        weeks = []
        for g, r in list(zip(grade, rows))[2:]:
            if len(r) < 2 or not r[0].strip().isdigit():
                continue
            m = re.match(r"\s*(\d+)\s+(\w+)\s*-\s*(\d+)\s+(\w+)", r[1].strip(), re.I)
            if not m:
                continue
            d1, m1, d2, m2 = int(m.group(1)), MONTHS_PT.get(m.group(2).lower(), 0), int(m.group(3)), MONTHS_PT.get(m.group(4).lower(), 0)
            if m1 and m1 < prev_month:
                year += 1
            prev_month = m1 or prev_month
            y2 = year + 1 if (m2 and m2 < m1) else year
            start, end = dt.date(year, m1, d1), dt.date(y2, m2, d2)
            weeks.append({"week": int(r[0]), "range": r[1].strip(), "start": start.isoformat(), "end": end.isoformat(),
                          "planned": r[2] if len(r) > 2 else "", "realized": r[3] if len(r) > 3 else "",
                          # line by line, with the strikethrough Ênio uses in "Realizado" for what was
                          # NOT executed (riscado = true) - `realized` alone reads every line as done
                          "realized_itens": [{"texto": i["t"], "riscado": i["x"]} for i in (g[3]["itens"] if len(g) > 3 else [])],
                          "planned_itens": [{"texto": i["t"], "riscado": i["x"]} for i in (g[2]["itens"] if len(g) > 2 else [])]})
        found = None
        for i, w in enumerate(weeks):
            if w["start"] <= d.isoformat() <= w["end"]:
                found = dict(w)
                # next week's row → Friday "Resumo da semana" / "Plano da próxima semana"; null while Ênio has not filled it
                nxt = weeks[i + 1] if i + 1 < len(weeks) else None
                found["next"] = ({k: nxt[k] for k in ("week", "range", "start", "end", "planned")}
                                 if nxt and nxt["planned"].strip() else None)
                break
        (pack / "plan.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"plan_week": found["week"] if found else None}
    except Exception as ex:  # noqa: BLE001
        print(f"plan: {ex}", file=sys.stderr)
        (pack / "plan.json").write_text("null", encoding="utf-8")
        return {"plan": None, "reason": str(ex)[:120]}


def collect_whatsapp(d: dt.date, pack: Path) -> dict:
    if not (LISTENER_URL and LISTENER_TOKEN and OBRA_CHAT_JID):
        (pack / "whatsapp.json").write_text("null", encoding="utf-8")
        return {"whatsapp": None, "reason": "listener not configured"}
    try:
        a, b = day_bounds(d)
        q = urllib.parse.urlencode({"chat": OBRA_CHAT_JID, "since": a, "limit": 500})
        msgs = http_json(f"{LISTENER_URL.rstrip('/')}/messages?{q}", 60, {"X-Listener-Token": LISTENER_TOKEN})
        if isinstance(msgs, dict):
            msgs = msgs.get("messages") or msgs.get("items") or []
        keep = []
        for m in msgs:
            ts = m.get("timestamp") or m.get("ts") or m.get("t") or 0
            ts = float(ts)
            if ts > 10**12:
                ts /= 1000
            if not (a <= ts < b):
                continue
            keep.append({"time": dt.datetime.fromtimestamp(ts, TZ).strftime("%H:%M"),
                         "author": m.get("author_name") or m.get("pushName") or m.get("author") or m.get("from") or "?",
                         "text": m.get("body") or m.get("text") or m.get("caption") or "",
                         "media": m.get("media_name") or m.get("filename") or (m.get("media") or {}).get("filename") if isinstance(m.get("media"), dict) else m.get("media_name")})
        (pack / "whatsapp.json").write_text(json.dumps(keep, ensure_ascii=False, indent=0), encoding="utf-8")
        lines = [f"# WhatsApp — grupo da obra — {d.isoformat()} (horários Brasília)", ""]
        for m in keep:
            lines.append(f"- **{m['time']} {m['author']}**: {m['text']}" + (f" 📎[{m['media']}]" if m.get("media") else ""))
        (pack / "whatsapp.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"whatsapp": len(keep)}
    except Exception as ex:  # noqa: BLE001
        print(f"whatsapp: {ex}", file=sys.stderr)
        (pack / "whatsapp.json").write_text("null", encoding="utf-8")
        return {"whatsapp": None, "reason": str(ex)[:120]}


def collect_timelapse(d: dt.date, pack: Path, tmp: Path) -> dict:
    Image, ImageDraw, font = pil()
    src = tmp / "tl"; src.mkdir(parents=True, exist_ok=True)
    r = run(["rclone", "copy", rc_remote(TIMELAPSE_DIR, "trabalho", f"{d:%Y-%m}"), str(src),
             "--include", f"{d.isoformat()}_*.jpg", "--transfers", "8"], timeout=900)
    if r.returncode:
        fail(f"rclone timelapse trabalho rc={r.returncode}: {r.stderr[-200:]}")
    frames = sorted(src.glob(f"{d.isoformat()}_*.jpg"))
    out = pack / "frames"; out.mkdir(parents=True, exist_ok=True)
    items = []
    for f in frames:
        im = Image.open(f).convert("RGB")
        im.resize((1152, 648)).save(out / f.name, quality=80)
        items.append((f.name[11:13] + ":" + f.name[13:15], f, False))
    if items:
        contact_sheet(items, pack / "frames_sheet.jpg", cols=5, tw=480, th=270, quality=82)
    # the fixed lenses, same instants: trabalho-fixa/ (1st iM9, street/entrance) since 14/11/2026 and
    # trabalho-fixa2/ (2nd iM9, looking at the building) since 28/11/2026 — either may be missing
    counts = {}
    for pasta, nome in (("trabalho-fixa", "frames_fixa"), ("trabalho-fixa2", "frames_fixa2")):
        srcf = tmp / f"tl_{nome}"; srcf.mkdir(parents=True, exist_ok=True)
        run(["rclone", "copy", rc_remote(TIMELAPSE_DIR, pasta, f"{d:%Y-%m}"), str(srcf),
             "--include", f"{d.isoformat()}_*.jpg", "--transfers", "8"], timeout=900)
        fs = sorted(srcf.glob(f"{d.isoformat()}_*.jpg"))
        counts[nome] = len(fs)
        if not fs:
            continue
        outf = pack / nome; outf.mkdir(parents=True, exist_ok=True)
        itemsf = []
        for f in fs:
            Image.open(f).convert("RGB").resize((1152, 648)).save(outf / f.name, quality=80)
            itemsf.append((f.name[11:13] + ":" + f.name[13:15], f, False))
        contact_sheet(itemsf, pack / f"{nome}_sheet.jpg", cols=5, tw=480, th=270, quality=82)
    # montage (posted to the group at ~20:12) and, as its fallback, the two halves of the
    # sunset mosaic: fixed lens (left, street) + PT lens at rest (right) — 14/11/2026;
    # until then the fallback was the PT lens at posicao2/posicao3 (no longer shot)
    got_montage = False
    r = run(["rclone", "copyto", rc_remote(TIMELAPSE_DIR, "DiaDeTrabalho", f"{d.isoformat()}.jpg"), str(tmp / "montage.jpg")], timeout=300)
    if r.returncode == 0 and (tmp / "montage.jpg").exists():
        shutil.copy(tmp / "montage.jpg", pack / "montage.jpg"); got_montage = True
    for pos, nome in (("lentefixa", "fixa"), ("posicao1", "pt"), ("lentefixa2", "fixa2")):
        dst = tmp / f"sun_{pos}"; dst.mkdir(exist_ok=True)
        r = run(["rclone", "copy", rc_remote(TIMELAPSE_DIR, pos, "por-do-sol"), str(dst), "--include", f"{d.isoformat()}_*.jpg"], timeout=300)
        fs = sorted(dst.glob("*.jpg"))
        if fs:
            Image.open(fs[0]).convert("RGB").resize((1600, 900)).save(pack / f"sunset_{nome}.jpg", quality=82)
    return {"frames": len(frames), **counts, "montage": got_montage}


def drive_publish_pack(d: dt.date, pack: Path, tmp: Path) -> dict:
    """Upload pack/, make it public (anyone with the link), index file ids → manifest links."""
    remote_pack = rc_remote(DIARIO_DIR, d.isoformat(), "pack")
    run(["rclone", "copy", str(pack), remote_pack, "--transfers", "8", "--checkers", "8"], timeout=1800, check=True)
    r = run(["rclone", "link", remote_pack], timeout=120)
    folder_link = r.stdout.strip() if r.returncode == 0 else ""
    if r.returncode:
        fail(f"rclone link pack rc={r.returncode}: {r.stderr[-200:]}")
    r = run(["rclone", "lsjson", "-R", "--files-only", remote_pack], timeout=300, check=True)
    files = {}
    for x in json.loads(r.stdout):
        fid = x.get("ID")
        files[x["Path"]] = {"id": fid, "size": x.get("Size"),
                            "url": f"https://drive.google.com/uc?export=download&id={fid}" if fid else None}
    r = run(["rclone", "lsjson", "--dirs-only", rc_remote(DIARIO_DIR, d.isoformat())], timeout=120)
    return {"folder_link": folder_link, "files": files,
            "pack_folder_id": next((x.get("ID") for x in (json.loads(r.stdout) if r.returncode == 0 else []) if x.get("Path") == "pack"), None)}


def day_folder_id(d: dt.date) -> str | None:
    r = run(["rclone", "lsjson", "--dirs-only", rc_remote(DIARIO_DIR)], timeout=120)
    if r.returncode:
        return None
    return next((x.get("ID") for x in json.loads(r.stdout) if x.get("Path") == d.isoformat()), None)


def cmd_collect(d: dt.date, force: bool) -> int:
    if d.weekday() >= 5 and not force:
        log(f"{d} é fim de semana — sem diário (use --force)."); return 0
    tmp = Path(tempfile.mkdtemp(prefix="diario-"))
    pack = tmp / "pack"; pack.mkdir()
    manifest = {"date": d.isoformat(), "weekday": ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"][d.weekday()] + "-feira" if d.weekday() < 5 else ["sábado", "domingo"][d.weekday() - 5],
                "generated_at": dt.datetime.now(TZ).isoformat(timespec="seconds"), "host": socket.gethostname(), "sources": {}}
    passos = [("frigate", lambda: collect_frigate(d, pack))]
    passos += [(f"frigate_{sfx}", (lambda c=cam, s=sfx: collect_frigate(d, pack, c, s))) for cam, sfx in FRIGATE_EXTRA]
    passos += [("snaps", lambda: zip_snaps(pack)), ("presence", lambda: collect_presence(d, pack)),
               ("tags", lambda: collect_tags(d, pack)), ("plan", lambda: collect_plan(d, pack)),
               ("whatsapp", lambda: collect_whatsapp(d, pack)), ("timelapse", lambda: collect_timelapse(d, pack, tmp))]
    for name, fn in passos:
        try:
            manifest["sources"][name] = fn(); log(f"{name}: {manifest['sources'][name]}")
        except Exception as ex:  # noqa: BLE001
            fail(f"{name}: {ex}"); manifest["sources"][name] = {"error": str(ex)[:200]}
    if manifest["sources"].get("frigate", {}).get("events", 0) == 0:
        fail("frigate: 0 eventos no dia (câmera/Frigate fora?) — pack gerado mesmo assim")
    # upload + links
    try:
        pub = drive_publish_pack(d, pack, tmp)
        manifest.update({"pack_folder_link": pub["folder_link"], "pack_folder_id": pub["pack_folder_id"], "files": pub["files"]})
        manifest["day_folder_id"] = day_folder_id(d)
        mpath = tmp / "manifest.json"
        mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        run(["rclone", "copyto", str(mpath), rc_remote(DIARIO_DIR, d.isoformat(), "manifest.json")], timeout=120, check=True)
        run(["rclone", "copyto", str(mpath), rc_remote(DIARIO_DIR, "manifest-latest.json")], timeout=120, check=True)
        links = {}
        for p in (rc_remote(DIARIO_DIR, d.isoformat(), "manifest.json"), rc_remote(DIARIO_DIR, "manifest-latest.json")):
            r = run(["rclone", "link", p], timeout=120)
            links[p] = r.stdout.strip() if r.returncode == 0 else f"ERR {r.stderr[-100:]}"
        log("manifest links: " + json.dumps(links))
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        (STATE_DIR / f"collect-{d.isoformat()}.json").write_text(json.dumps({"links": links, "sources": manifest["sources"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as ex:  # noqa: BLE001
        fail(f"upload do pack: {ex}")
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILURES else 0


# ---------------------------------------------------------------- stage 3: publish / print
def drive_get(remote_path: str, dest: Path, timeout: int = 300) -> bool:
    r = run(["rclone", "copyto", remote_path, str(dest)], timeout=timeout)
    return r.returncode == 0 and dest.exists()


def drive_exists(remote_path: str) -> bool:
    r = run(["rclone", "lsjson", remote_path], timeout=120)
    return r.returncode == 0 and bool(json.loads(r.stdout or "[]"))


def fetch_diario_json(d: dt.date, dest: Path) -> bool:
    if drive_get(rc_remote(DIARIO_DIR, d.isoformat(), "diario.json"), dest):
        return True
    if GITHUB_RAW_JSON:
        try:
            url = GITHUB_RAW_JSON.format(date=d.isoformat())
            req = urllib.request.Request(url, headers={"Authorization": f"token {GITHUB_TOKEN}"} if GITHUB_TOKEN else {})
            with urllib.request.urlopen(req, timeout=60) as r:
                dest.write_bytes(r.read())
            return True
        except Exception as ex:  # noqa: BLE001
            print(f"github fallback: {ex}", file=sys.stderr)
    return False


def day_lock(role: str, d: dt.date):
    """One <role> (publish | print) of a day at a time: the */10 cron tick and a manual `docker exec …`
    must not overlap (both would send the image / print before the Drive marker exists — a `print`
    run spends ~1½ min in rclone before `lp`). Non-blocking — the loser logs and exits 0. Returns the
    open lock file (held until the process exits) or None."""
    import fcntl  # noqa: WPS433  (POSIX only — the script runs on the Pis)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(STATE_DIR / f"{role}-{d.isoformat()}.lock", "w")  # noqa: SIM115
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def cmd_publish(d: dt.date, test: bool, force: bool) -> int:
    if d.weekday() >= 5 and not force:
        return 0
    lock = day_lock("publish", d)
    if lock is None:
        log(f"{d}: outro publish em andamento — nada a fazer."); return 0
    marker = rc_remote(DIARIO_DIR, d.isoformat(), "sent.json")
    if not force and drive_exists(marker):
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="diario-pub-"))
    dj = tmp / "diario.json"
    if not fetch_diario_json(d, dj):
        log(f"{d}: diario.json ainda não existe — nada a fazer."); shutil.rmtree(tmp, ignore_errors=True); return 0
    try:
        diario = json.loads(dj.read_text(encoding="utf-8"))
        pack = tmp / "pack"; pack.mkdir()
        run(["rclone", "copy", rc_remote(DIARIO_DIR, d.isoformat(), "pack"), str(pack), "--transfers", "8",
             "--exclude", "snaps/**"], timeout=900, check=True)
        # only the snapshots the routine picked (from snaps.zip; legacy packs have snaps/ files)
        wanted = {s["event_id"] for s in diario.get("snaps", []) if s.get("event_id")}
        if wanted:
            (pack / "snaps").mkdir(exist_ok=True)
            zpath = pack / "snaps.zip"
            if zpath.exists():
                import zipfile  # noqa: WPS433
                with zipfile.ZipFile(zpath) as zf:
                    for eid in wanted:
                        try:
                            (pack / "snaps" / f"{eid}.jpg").write_bytes(zf.read(f"snaps/{eid}.jpg"))
                        except KeyError:
                            print(f"snap {eid} not in zip", file=sys.stderr)
            else:
                for eid in wanted:
                    drive_get(rc_remote(DIARIO_DIR, d.isoformat(), "pack", "snaps", f"{eid}.jpg"), pack / "snaps" / f"{eid}.jpg", 120)
        import diario_render  # noqa: WPS433
        out = tmp / "out"; out.mkdir()
        res = diario_render.render(diario, pack, out)
        log(f"render: {res}")
        for name in ("resumo.pdf", "completo.pdf", "resumo.jpg", "resumo.html", "completo.html", "semana.pdf", "semana.jpg", "semana.html"):
            p = out / name
            if p.exists():
                run(["rclone", "copyto", str(p), rc_remote(DIARIO_DIR, d.isoformat(), name)], timeout=300, check=True)
        status = {"date": d.isoformat(), "host": socket.gethostname(), "at": dt.datetime.now(TZ).isoformat(timespec="seconds"),
                  "render": res, "test": test}
        chat = TEST_JID if test else GROUP_JID
        texto = (diario.get("mensagem_texto") or "").strip()
        try:
            if texto:   # the short message replaces the resumo image (decisão Eduardo 30/11/2026)
                status["whatsapp"] = {"chat": chat, "modo": "texto", "http": send_text(chat, texto)}
            else:       # diário written before the `mensagem` block existed
                caption = diario.get("caption") or f"📋 Diário de Obra {d:%d/%m}"
                status["whatsapp"] = {"chat": chat, "modo": "imagem", "http": send_image(chat, out / "resumo.jpg", caption)}
            log(f"whatsapp ({status['whatsapp']['modo']}) → {chat}: {status['whatsapp']['http']}")
        except Exception as ex:  # noqa: BLE001
            fail(f"whatsapp send: {ex}"); status["whatsapp"] = {"error": str(ex)[:200]}
        if (out / "semana.jpg").exists():   # Friday: the weekly page as a 2nd image (decisão Eduardo 10/09/2026)
            sem = diario.get("semana") or {}
            cap2 = sem.get("caption") or f"📋 Resumo da semana {sem.get('week') or diario.get('week')}"
            try:
                status["whatsapp_semana"] = {"chat": chat, "http": send_image(chat, out / "semana.jpg", cap2)}
                log(f"whatsapp (semana) → {chat}: {status['whatsapp_semana']['http']}")
            except Exception as ex:  # noqa: BLE001
                fail(f"whatsapp sendImage semana: {ex}"); status["whatsapp_semana"] = {"error": str(ex)[:200]}
        status["print"] = do_print(out / "resumo.pdf")
        if not FAILURES or force:
            mp = tmp / "sent.json"; mp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
            run(["rclone", "copyto", str(mp), marker], timeout=120, check=True)
    except Exception as ex:  # noqa: BLE001
        fail(f"publish: {ex.__class__.__name__}: {ex}")
        traceback.print_exc()
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILURES else 0


def do_print(pdf: Path) -> dict:
    if not PRINTER:
        return {"skipped": "PRINTER not set"}
    if not pdf.exists():
        fail("print: resumo.pdf ausente"); return {"error": "no pdf"}
    cmd = ["lp", "-d", PRINTER] + PRINT_OPTIONS.split() + [str(pdf)]
    r = run(cmd, timeout=120)
    if r.returncode:
        err = (r.stderr or r.stdout).strip()[-200:]
        # `lp -d X` says "The printer or class does not exist" whenever it cannot look X up — also when
        # cupsd itself is unreachable (10/09/2026: the container held a dead /run/cups/cups.sock after the
        # host's midnight `cups restart` by logrotate, while the host queue was fine). Tell them apart.
        probe = run(["lpstat", "-r"], timeout=30)
        if "not running" in (probe.stdout + probe.stderr):
            err += (" | lpstat -r: scheduler is not running — cupsd inacessível de dentro do container"
                    " (socket do CUPS morto? recriar o container: docker compose up -d)")
        fail(f"lp rc={r.returncode}: {err}"); return {"error": err[-300:]}
    log(f"print: {r.stdout.strip()}")
    return {"job": r.stdout.strip()}


def cmd_print(d: dt.date, force: bool) -> int:
    if d.weekday() >= 5 and not force:
        return 0
    lock = day_lock("print", d)
    if lock is None:
        log(f"{d}: outro print em andamento — nada a fazer."); return 0
    host = socket.gethostname()
    marker = rc_remote(DIARIO_DIR, d.isoformat(), f"printed-{host}.json")
    if not force and drive_exists(marker):
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="diario-print-"))
    pdf = tmp / "resumo.pdf"
    if not drive_get(rc_remote(DIARIO_DIR, d.isoformat(), "resumo.pdf"), pdf):
        shutil.rmtree(tmp, ignore_errors=True); return 0      # not published yet
    status = {"date": d.isoformat(), "host": host, "at": dt.datetime.now(TZ).isoformat(timespec="seconds"), "print": do_print(pdf)}
    if not FAILURES:
        mp = tmp / "printed.json"; mp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
        run(["rclone", "copyto", str(mp), marker], timeout=120)
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILURES else 0


# ---------------------------------------------------------------- vehicle photo archive (10/12/2026)
# Full-resolution photos of every vehicle of the day, all four lenses, every day of the week — Frigate
# forgets them after ~10 days and the pack only keeps thumbnails (pedido Eduardo 10/12/2026). They go to a
# PRIVATE Drive folder: CeuAzul/ is shared with the family and the architect's office, and these frames
# show plates and faces. Nothing here is ever linked, sent or posted.
ARQ_REMOTE = E("ARQ_REMOTE", "ceuazul,root_folder_id=root:CeuAzulInterno/Veiculos").rstrip("/")
ARQ_CAMERAS = [tuple(x.split(":", 1)) for x in
               E("ARQ_CAMERAS", "canteiro_fixa:fixa1,canteiro:pt1,canteiro2_pt:pt2,canteiro2_fixa:fixa2").split(",") if ":" in x]
ARQ_DIAS = int(E("ARQ_DIAS", "8"))              # a missed night is made up for while Frigate still has the video
ARQ_MAX = int(E("ARQ_MAX", "12"))               # photos per vehicle, at most
ARQ_CADASTRO = Path(E("ARQ_CADASTRO", "/alertas/veiculos"))


def espalhar(ts: list[float], n: int) -> list[float]:
    """At most n of the instants, the first and the last included, evenly spread."""
    if len(ts) <= n:
        return ts
    if n <= 1:
        return ts[:n]
    return [ts[round(i * (len(ts) - 1) / (n - 1))] for i in range(n)]


def instantes_foto(melhores: list[float], trilha: list[float], n: int = ARQ_MAX) -> list[float]:
    """The instants to keep of one vehicle: where it is whole in the frame first, then the instants of
    the vehicles sheet, ≥ 1.5 s apart, n at most — in time order."""
    out = sorted(melhores)[:n]
    resto = [t for t in trilha if all(abs(t - m) >= 1.5 for m in out)]
    return sorted(out + espalhar(resto, n - len(out)))


def melhores_instantes(e: dict, camera: str, en: float) -> list[float]:
    """Up to 2 instants in which the vehicle shows whole, from home-ara's canteiro.quadros (the recording
    runs up to ~2 s off the track: the offset is measured). [] when the package or the track is missing."""
    data = e.get("data") or {}
    path, box = data.get("path_data"), data.get("box")
    if not path or not box:
        return []
    try:
        from canteiro import quadros as Q  # noqa: WPS433
        from canteiro.veiculos import atraso_gravacao  # noqa: WPS433
        c = [t for _, t in Q.candidatos_livres(path, box, e["start_time"], en, Q.ZONAS_OCLUSAO.get(camera), n=2)]
        if not c:
            return []
        dl = atraso_gravacao(FRIGATE_URL, camera, path, box, c[0], [e["start_time"] - 6, en + 6])
        return [t - dl for t in c]
    except Exception as ex:  # noqa: BLE001
        log(f"{e['id']}: best instants unavailable — {ex.__class__.__name__}: {ex}")
        return []


def quadro_cheio(camera: str, t: float) -> tuple[bytes | None, str]:
    for cam, src in ((camera, "rec"), (camera + RESERVA_SFX, "sub")):
        try:
            return http_bytes(f"{FRIGATE_URL}/api/{cam}/recordings/{t:.3f}/snapshot.jpg", 60), src
        except Exception:  # noqa: BLE001
            continue
    return None, ""


def ids_cadastro(arq: Path) -> dict[str, str]:
    """Frigate event id → V-NNN, from the vehicle register's log (the last line of each visit wins)."""
    ids: dict[str, str] = {}
    if arq.exists():
        for ln in arq.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            for k in (r.get("visita"), r.get("saida")):
                if k and r.get("veiculo"):
                    ids[k] = r["veiculo"]
    return ids


def nome_foto(t: float, lente: str, evento: str, vid: str | None) -> str:
    h = dt.datetime.fromtimestamp(t, TZ).strftime("%H%M%S")
    return "_".join(x for x in (h, lente, vid, evento.rsplit("-", 1)[-1]) if x) + ".jpg"


def arquivar_dia(d: dt.date, dest: Path, ids: dict[str, str]) -> dict:
    """Every vehicle of the day into dest/*.jpg. Returns the index."""
    a, b = day_bounds(d)
    vistos = []
    for camera, lente in ARQ_CAMERAS:
        ev = http_json(f"{FRIGATE_URL}/api/events?camera={camera}&after={a}&before={b}&limit=5000", 120)
        for e in sorted((e for e in ev if e["label"] in VEH_LABELS), key=lambda e: e["start_time"]):
            st = e["start_time"]
            en = e.get("end_time") or st
            vid, fotos = ids.get(e["id"]), []
            trilha = [t for t, _ in track_times(st, en, stationary_spans(e["id"], st, en))]
            for t in instantes_foto(melhores_instantes(e, camera, en), trilha):
                raw, src = quadro_cheio(camera, t)
                if raw:
                    nome = nome_foto(t, lente, e["id"], vid)
                    (dest / nome).write_bytes(raw)
                    fotos.append({"arquivo": nome, "fonte": src})
            if not fotos:                        # no recording left: the event's own picture (640×480)
                try:
                    raw = http_bytes(f"{FRIGATE_URL}/api/events/{e['id']}/snapshot.jpg?quality=95", 60)
                    nome = nome_foto(st, lente, e["id"], vid)
                    (dest / nome).write_bytes(raw)
                    fotos.append({"arquivo": nome, "fonte": "snap"})
                except Exception:  # noqa: BLE001
                    pass
            vistos.append({"evento": e["id"], "lente": lente, "camera": camera, "label": e["label"], "veiculo": vid,
                           "inicio": dt.datetime.fromtimestamp(st, TZ).strftime("%H:%M:%S"),
                           "dur_s": round(en - st), "fotos": fotos})
    vistos.sort(key=lambda v: v["inicio"])
    fontes = collections.Counter(f["fonte"] for v in vistos for f in v["fotos"])
    return {"dia": d.isoformat(), "gerado": dt.datetime.now(TZ).isoformat(timespec="seconds"),
            "veiculos": len(vistos), "fotos": sum(fontes.values()), "fontes": dict(fontes),
            "sem_foto": sum(not v["fotos"] for v in vistos), "eventos": vistos}


def cmd_veiculos(d: dt.date | None, force: bool) -> int:
    """Archive the vehicle photos of one day (--date), or of every complete day of the last ARQ_DIAS that
    is not in Drive yet, plus a copy of the vehicle register's photos."""
    hoje = dt.datetime.now(TZ).date()
    lock = day_lock("veiculos", hoje)
    if lock is None:
        log("outro arquivo de veículos em andamento — nada a fazer."); return 0
    dias = [d] if d else [hoje - dt.timedelta(days=n) for n in range(ARQ_DIAS, 0, -1)]
    ids = ids_cadastro(ARQ_CADASTRO / "veiculos.jsonl")
    for dia in dias:
        remoto = f"{ARQ_REMOTE}/{dia:%Y-%m}/{dia.isoformat()}"
        if not force and drive_exists(f"{remoto}/indice.json"):
            continue
        tmp = Path(tempfile.mkdtemp(prefix="veiculos-"))
        try:
            idx = arquivar_dia(dia, tmp, ids)
            if idx["fotos"]:
                run(["rclone", "copy", str(tmp), remoto, "--transfers", "8"], timeout=5400, check=True)
            (tmp / "indice.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
            run(["rclone", "copyto", str(tmp / "indice.json"), f"{remoto}/indice.json"], timeout=300, check=True)
            log(f"veículos {dia}: {idx['veiculos']} veículo(s), {idx['fotos']} foto(s) {idx['fontes']}, "
                f"{idx['sem_foto']} sem foto")
        except Exception as ex:  # noqa: BLE001
            fail(f"arquivo de veículos {dia}: {ex}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    # the register's own photos live only on the Pi's SD card (and crops/ is pruned after 60 days): one tar
    # a month, rewritten every night — Drive takes ~0.2 file/s, the register has more than a thousand
    if ARQ_CADASTRO.exists():
        try:
            tmp = Path(tempfile.mkdtemp(prefix="cadastro-"))
            tar = tmp / f"cadastro-{hoje:%Y-%m}.tar"
            with tarfile.open(tar, "w") as tf:
                for nome in ("veiculos.json", "veiculos.jsonl", "refs", "crops", "painel"):
                    if (ARQ_CADASTRO / nome).exists():
                        tf.add(ARQ_CADASTRO / nome, arcname=nome)
            run(["rclone", "copyto", str(tar), f"{ARQ_REMOTE}/cadastro/{tar.name}"], timeout=3600, check=True)
            log(f"cadastro de veículos copiado para o Drive ({tar.stat().st_size / 1e6:.0f} MB)")
        except Exception as ex:  # noqa: BLE001
            fail(f"cópia do cadastro de veículos: {ex}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILURES else 0


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["collect", "publish", "print", "veiculos", "alerttest"])
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, America/Sao_Paulo)")
    ap.add_argument("--test", action="store_true", help="publish: send the message/image to TEST_JID instead of GROUP_JID")
    ap.add_argument("--force", action="store_true", help="ignore weekday and marker checks")
    a = ap.parse_args()
    d = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(TZ).date()
    if a.cmd == "alerttest":
        fail("teste de alerta (alerttest)"); return 1
    if a.cmd == "veiculos":
        return cmd_veiculos(d if a.date else None, a.force)
    if a.cmd == "collect":
        return cmd_collect(d, a.force)
    if a.cmd == "publish":
        return cmd_publish(d, a.test, a.force)
    return cmd_print(d, a.force)


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:  # noqa: BLE001
        fail("excecao: " + traceback.format_exc().strip().splitlines()[-1])
        rc = 1
    if rc:
        host = socket.gethostname()
        corpo = "\n".join(f"• {f}" for f in FAILURES[-8:]) or "• (sem detalhe registrado)"
        send_alert(f"⚠️ canteiro-diario {sys.argv[1] if len(sys.argv) > 1 else ''} em {host} falhou (rc={rc})\n{corpo}")
    sys.exit(rc)
