#!/usr/bin/env python3
"""waha-listener — generic WhatsApp event platform for the shared bnu WAHA.

Receives WAHA webhook events (``message.any``), archives messages + media per
chat, and runs a small rule engine (rules.yaml): each rule filters by chat /
sender / regex pattern and, on match, queues a pending job on disk and
notifies a trigger URL (e.g. the PC endpoint that spawns a headless Claude
run). Consumers then read the archive through the HTTP API below.

Finance ("Casa, financeiro") is the first rule — future WhatsApp automations
add a rule in rules.yaml, not a new service. No LLM in here — plumbing only.

Runs next to WAHA on LXC 101 (bnu-proxmox), docker network ``waha_default``,
port 8000 in-network (published on the LXC as 8788).

Media durability. WAHA writes each received file to its own disk, puts
``media.url`` in the event and deletes the file WHATSAPP_FILES_LIFETIME
(default 180 s) later. That URL names WAHA as WAHA sees itself
(``http://localhost:3000/api/files/…``) — inside this container localhost
is the listener, which is why every download failed with "connection
refused" until 2026-10-03. So: (1) at webhook time the file is pulled with
the host rewritten to WAHA_BASE_URL; (2) when that copy is missing or gone,
WAHA's messages API is asked to download the media from WhatsApp again
(``?downloadMedia=true`` — works while WhatsApp's CDN keeps the file, up to
about four weeks, per file; then it answers 403/404/410); retries back off
over ~4 min; (3) a repair pass (startup + every MEDIA_REPAIR_HOURS)
re-tries any archived media of the last MEDIA_BACKFILL_DAYS still missing;
(4) GET /media/{id} makes one on-demand try before answering 404.

Env:
  WAHA_BASE_URL        e.g. http://waha:3000 (docker-network name)
  WAHA_API_KEY         X-Api-Key for WAHA's files + messages API
  WAHA_SESSION         default "default" (a webhook event's own session wins)
  LISTENER_TOKEN       shared secret: X-Listener-Token header on read APIs,
                       ?token= on /webhook (WAHA's env-configured hook URL)
  RULES_FILE           default /config/rules.yaml
  DATA_DIR             default /data
  MEDIA_BACKFILL_DAYS  repair window, default 30 (≈ WhatsApp CDN retention)
  MEDIA_REPAIR_HOURS   repair pass period, default 6; 0 = no repair thread
  MEDIA_MAX_PASSES     failed passes before a media is left alone, default 3
  PERGUNTAS_MAX_HORA   questions accepted per hour (all origins), default 20
  PERGUNTAS_MAX_DIA    questions accepted per 24 h (all origins), default 60
  PERGUNTAS_ANEXOS_DIAS  days the files attached to a cockpit question are kept, default 30

Data layout (volume):
  /data/chats/<jid>/messages.jsonl    one line per archived message
  /data/media/<msg_id>.<ext>          media file, named by message id
  /data/media/_meta/<msg_id>.json     sidecar: served filename, mimetype,
                                      size, sha256, source, saved_utc
  /data/media/_failed/<msg_id>.json   not archived yet: passes, last error
  /data/pending/<rule>/<job>.json     queued jobs (wake-word matches); GET
                                      /pending?wait=N holds up to N s (max 55)
                                      until a job is queued — a long-poll, so an
                                      off-LAN consumer (Claudinho) gets it at once
                                      without an inbound port (2026-12-05)
  /data/processed/<rule>/<job>.json   acked jobs (moved on /ack)
  /data/perguntas/<id>.json           the Ask queue of the ARA cockpit (home-ara
                                      decision 0024): one file per question — from the
                                      cockpit (POST /perguntas) or from the obra group
                                      (a rule with `queue: perguntas`) — with its status
                                      and, once the runner on mia-desktop answered, the
                                      answer, the ids it cites, model, cost and duration
  /data/perguntas/anexos/<id>/<n>.<ext>  files attached to a cockpit question (images,
                                      PDF; at most 3, 8 MB each, 12 MB together), kept
                                      PERGUNTAS_ANEXOS_DIAS days; the question keeps
                                      their names and sizes after that
  /data/veredictos/<YYYY-MM-DD>.json  Claudinho's truck verdicts of the day, as
                                      CONFIRMED by the group (PUT /veredictos/{dia},
                                      whole day replaced; canteiro-painel reads it)
  /data/correcoes/<YYYY-MM-DD>.json   what Eduardo said in the cockpit a vehicle of the
                                      day was (POST /correcoes/{dia}, append-only; the
                                      newest record per vehicle holds; canteiro-painel
                                      applies the confirmed ones)
"""
import base64
import binascii
import hashlib
import json
import logging
import mimetypes
import os
import re
import shutil
import threading
import time
import unicodedata
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import yaml
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)    # one INFO line per request otherwise
log = logging.getLogger("waha-listener")

WAHA_BASE_URL = os.environ.get("WAHA_BASE_URL", "http://waha:3000").rstrip("/")
WAHA_API_KEY = os.environ.get("WAHA_API_KEY", "")
WAHA_SESSION = os.environ.get("WAHA_SESSION", "default")
LISTENER_TOKEN = os.environ.get("LISTENER_TOKEN", "")
RULES_FILE = Path(os.environ.get("RULES_FILE", "/config/rules.yaml"))
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
MEDIA_BACKFILL_DAYS = float(os.environ.get("MEDIA_BACKFILL_DAYS", "30"))
MEDIA_REPAIR_HOURS = float(os.environ.get("MEDIA_REPAIR_HOURS", "6"))
MEDIA_MAX_PASSES = int(os.environ.get("MEDIA_MAX_PASSES", "3"))

_JID_RE = re.compile(r"^[A-Za-z0-9@._-]+$")


class _AccessLogFilter(logging.Filter):
    """uvicorn access log: mask the webhook ?token= and drop the dashboard's
    20-second /health polls, which buried every media line in the logs."""
    _token = re.compile(r"token=[^&\s]+")

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 5:
            if args[2] == "/health" and args[4] == 200:
                return False
            if "token=" in str(args[2]):
                record.args = args[:2] + (self._token.sub("token=***", str(args[2])),) + args[3:]
        return True


logging.getLogger("uvicorn.access").addFilter(_AccessLogFilter())


@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_media_repair()
    yield


app = FastAPI(title="waha-listener", docs_url=None, redoc_url=None, lifespan=lifespan)


# ---------------------------------------------------------------- rules ----
def load_rules() -> dict:
    """rules.yaml with ${ENV} expansion; reloaded on every webhook (cheap,
    keeps `docker compose restart` unnecessary for rule tweaks)."""
    try:
        raw = os.path.expandvars(RULES_FILE.read_text())
        cfg = yaml.safe_load(raw) or {}
    except FileNotFoundError:
        log.warning("rules file %s missing — archiving nothing", RULES_FILE)
        return {"archive_chats": [], "rules": []}
    cfg.setdefault("archive_chats", [])
    cfg.setdefault("rules", [])
    return cfg


def archived_chats(cfg: dict) -> set[str] | None:
    """Chats to archive. None means archive everything ('*')."""
    explicit = set(cfg["archive_chats"])
    if "*" in explicit:
        return None
    # a rule with `archive: false` listens to its chat without archiving it
    return explicit | {r["chat"] for r in cfg["rules"] if r.get("chat") and r.get("archive") is not False}


# ----------------------------------------------------------------- auth ----
def require_token(request: Request) -> None:
    if not LISTENER_TOKEN:
        raise HTTPException(500, "LISTENER_TOKEN not configured")
    if request.headers.get("X-Listener-Token") != LISTENER_TOKEN:
        raise HTTPException(401, "bad or missing X-Listener-Token")


def safe_jid(jid: str) -> str:
    if not _JID_RE.match(jid or ""):
        raise HTTPException(400, "bad jid")
    return jid


# ---------------------------------------------------------------- store ----
def append_message(rec: dict) -> None:
    chat_dir = DATA_DIR / "chats" / safe_jid(rec["chat"])
    chat_dir.mkdir(parents=True, exist_ok=True)
    with (chat_dir / "messages.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def iter_records(since_ts: float = 0.0):
    """Every archived message (all chats) with ts >= since_ts."""
    base = DATA_DIR / "chats"
    if not base.exists():
        return
    for chat_dir in sorted(base.iterdir()):
        path = chat_dir / "messages.jsonl"
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("ts", 0) >= since_ts:
                    yield rec


def find_record(msg_id: str) -> dict:
    return next((r for r in iter_records() if r.get("id") == msg_id), {})


# ---------------------------------------------------------------- media ----
MEDIA_DIR = DATA_DIR / "media"
META_DIR = MEDIA_DIR / "_meta"
FAILED_DIR = MEDIA_DIR / "_failed"
TMP_DIR = MEDIA_DIR / "_tmp"
# Webhook-time schedule (seconds before each try). Try 1 reads the copy WAHA
# made on arrival; the rest ask WAHA to download the file from WhatsApp again.
MEDIA_RETRY_DELAYS = (0, 3, 10, 30, 60, 120)
# WAHA names its files <key-id>.<ext>; keep its extensions so served names
# match the ones the consumers already filed (…jpeg, …oga).
_EXT_BY_MIME = {"image/jpeg": ".jpeg", "image/png": ".png", "image/webp": ".webp",
                "audio/ogg": ".oga", "audio/mpeg": ".mp3", "audio/mp4": ".m4a",
                "video/mp4": ".mp4", "application/pdf": ".pdf"}

_media_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="media")
_inflight: set[str] = set()
_inflight_lock = threading.Lock()
_backfill_lock = threading.Lock()
media_stats = {"saved": 0, "failed": 0, "last_saved_utc": None, "last_error": None}
backfill_status: dict = {"running": False, "last": None}


class MediaError(RuntimeError):
    """Media not fetched this time — the retry schedule tries again."""


class MediaGone(MediaError):
    """WhatsApp's CDN no longer has the file — retrying this pass is pointless."""


def _utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _read_json(path: Path) -> dict:
    """A sidecar / failure record; {} when missing or half-written."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def waha_url(url: str) -> str:
    """WAHA's media.url → a URL reachable from this container: WAHA has no
    WAHA_BASE_URL of its own, so its URLs say ``http://localhost:3000/…``."""
    parts = urllib.parse.urlsplit(url)
    if (parts.path.startswith("/api/files/")
            or parts.hostname in ("localhost", "127.0.0.1", "0.0.0.0")):
        return WAHA_BASE_URL + parts.path + (f"?{parts.query}" if parts.query else "")
    return url


def clean_filename(name: str | None) -> str:
    """Sender-supplied file name → a safe basename ('' when unusable)."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in name if c.isprintable()).strip().strip(".")[:200]


def media_ext(filename: str, url_path: str, mimetype: str) -> str:
    for cand in (filename, url_path):
        ext = os.path.splitext(cand or "")[1].lower()
        if 1 < len(ext) <= 8 and ext[1:].isalnum():
            return ext
    mime = (mimetype or "").split(";")[0].strip().lower()
    return _EXT_BY_MIME.get(mime) or mimetypes.guess_extension(mime) or ".bin"


def _id_parts(msg_id: str) -> list[str]:
    """``false_<chat>_<key>[_<participant>]`` → its parts ([] for other forms)."""
    parts = msg_id.split("_")
    return parts if len(parts) >= 3 and parts[0] in ("true", "false") else []


def key_id(msg_id: str) -> str:
    """WhatsApp's message key — WAHA's file stem (``3EB0E139218F604DFF854A``)."""
    parts = _id_parts(msg_id)
    return parts[2] if parts else msg_id


def stored_media(msg_id: str) -> tuple[Path, dict] | None:
    """(file, sidecar) of an archived media, or None."""
    meta = _read_json(META_DIR / f"{msg_id}.json")
    if meta.get("file") and (MEDIA_DIR / meta["file"]).is_file():
        return MEDIA_DIR / meta["file"], meta
    for path in MEDIA_DIR.glob(f"{msg_id}.*"):         # file without sidecar
        if path.is_file():
            return path, {}
    return None


def _waha_error(err) -> str:
    """WAHA's media.error (a Boom object) → '403 Forbidden: Failed to fetch…'."""
    if isinstance(err, dict):
        out = err.get("output") or {}
        payload = out.get("payload") or {}
        code = out.get("statusCode") or payload.get("statusCode") or ""
        message = payload.get("message") or err.get("message") or ""
        text = f"{code} {payload.get('error') or ''}: {message}"
        return text.split(" from https://")[0][:200]
    return json.dumps(err)[:200]


def waha_media(client: httpx.Client, session: str, chats: list[str], msg_id: str) -> dict:
    """Ask WAHA to download one message's media from WhatsApp again →
    its ``media`` dict (url, mimetype, filename)."""
    last = "message not found on WAHA"
    for chat in chats:
        r = client.get(
            f"{WAHA_BASE_URL}/api/{session}/chats/{urllib.parse.quote(chat, safe='')}"
            f"/messages/{urllib.parse.quote(msg_id, safe='')}",
            params={"downloadMedia": "true"}, headers={"X-Api-Key": WAHA_API_KEY}, timeout=180)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        msg = r.json() if r.content else None
        if isinstance(msg, list):
            msg = msg[0] if msg else None
        if not msg:
            continue
        media = msg.get("media") or {}
        if media.get("url"):
            return media
        err = media.get("error")
        last = f"WAHA has no media.url ({_waha_error(err) if err else 'no error given'})"
        if isinstance(err, dict) and (err.get("output") or {}).get("statusCode") in (403, 404, 410):
            raise MediaGone(last)
    raise MediaError(last)


def save_media(client: httpx.Client, msg_id: str, chat: str, media: dict, source: str) -> dict:
    """Stream WAHA's file to data/media/<msg_id>.<ext> + its sidecar."""
    url = waha_url(media["url"])
    url_path = urllib.parse.urlsplit(url).path
    filename = clean_filename(media.get("filename"))
    ext = media_ext(filename, url_path, media.get("mimetype") or "")
    shown = filename or clean_filename(os.path.basename(url_path)) or key_id(msg_id) + ext
    if not os.path.splitext(shown)[1]:
        shown += ext
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TMP_DIR / f"{uuid.uuid4().hex}{ext}"
    digest, size, ctype = hashlib.sha256(), 0, ""
    dest = MEDIA_DIR / f"{msg_id}{ext}"
    try:
        with client.stream("GET", url, headers={"X-Api-Key": WAHA_API_KEY}, timeout=300) as r:
            if r.status_code == 404:
                raise MediaError(f"WAHA file gone (404 {url_path})")
            r.raise_for_status()
            ctype = r.headers.get("content-type", "")
            with tmp.open("wb") as fh:
                for chunk in r.iter_bytes(1 << 16):
                    fh.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        if not size:
            raise MediaError("WAHA served an empty file")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    meta = {"msg_id": msg_id, "chat": chat, "file": dest.name, "filename": shown,
            "mimetype": media.get("mimetype") or ctype, "size": size,
            "sha256": digest.hexdigest(), "source": source, "saved_utc": _utc()}
    META_DIR.mkdir(parents=True, exist_ok=True)
    (META_DIR / f"{msg_id}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
    (FAILED_DIR / f"{msg_id}.json").unlink(missing_ok=True)
    return meta


def _failed_passes(msg_id: str) -> int:
    return _read_json(FAILED_DIR / f"{msg_id}.json").get("passes", 0)


def _record_failure(msg_id: str, chat: str, err: Exception | None) -> None:
    FAILED_DIR.mkdir(parents=True, exist_ok=True)
    (FAILED_DIR / f"{msg_id}.json").write_text(json.dumps(
        {"msg_id": msg_id, "chat": chat, "passes": _failed_passes(msg_id) + 1,
         "last_error": str(err)[:300], "last_try_utc": _utc()}, ensure_ascii=False, indent=1),
        encoding="utf-8")


def archive_media(msg_id: str, chat: str, media: dict | None = None, session: str = "",
                  raw_chat: str = "", delays: tuple | None = None, source: str = "webhook") -> str:
    """Persist one message's media → 'saved' | 'exists' | 'busy' | 'failed'."""
    media = dict(media or {})
    delays = delays or MEDIA_RETRY_DELAYS
    if stored_media(msg_id):
        return "exists"
    with _inflight_lock:
        if msg_id in _inflight:
            return "busy"
        _inflight.add(msg_id)
    # the message is looked up by the archive's canonical chat, the event's
    # raw `from` (lid form) and the chat embedded in the id, in that order
    embedded = (_id_parts(msg_id) or ["", ""])[1]
    chats = list(dict.fromkeys(c for c in (chat, raw_chat, embedded) if c))
    last: Exception | None = None
    try:
        with httpx.Client() as client:
            for attempt, delay in enumerate(delays, 1):
                time.sleep(delay)
                try:
                    if attempt > 1 or not media.get("url"):
                        fresh = waha_media(client, session or WAHA_SESSION, chats, msg_id)
                        media = {**fresh,
                                 "filename": fresh.get("filename") or media.get("filename"),
                                 "mimetype": fresh.get("mimetype") or media.get("mimetype")}
                    meta = save_media(client, msg_id, chat, media, source)
                    with _inflight_lock:
                        media_stats["saved"] += 1
                        media_stats["last_saved_utc"] = meta["saved_utc"]
                    log.info("media %s → %s (%d bytes, %s, %s)", msg_id, meta["file"],
                             meta["size"], meta["filename"], source)
                    return "saved"
                except MediaGone as exc:
                    last = exc
                    break
                except Exception as exc:  # noqa: BLE001 — retried, then recorded
                    last = exc
                    if attempt < len(delays):
                        log.info("media %s try %d/%d failed (%s) — retrying in %ss",
                                 msg_id, attempt, len(delays), exc, delays[attempt])
        _record_failure(msg_id, chat, last)
        with _inflight_lock:
            media_stats["failed"] += 1
            media_stats["last_error"] = f"{_utc()} {msg_id}: {last}"[:400]
        log.warning("media %s NOT archived (%s, %d tries): %s", msg_id, source, attempt, last)
        return "failed"
    except Exception:  # noqa: BLE001 — a pool thread must never die silently
        log.exception("media %s: unexpected error", msg_id)
        return "failed"
    finally:
        with _inflight_lock:
            _inflight.discard(msg_id)


def backfill_media(days: float, force: bool = False) -> dict:
    """Fetch every archived media of the last `days` days still missing."""
    counts = {"days": days, "checked": 0, "exists": 0, "saved": 0, "failed": 0,
              "busy": 0, "gave_up": 0}
    seen: set[str] = set()
    for rec in iter_records(time.time() - days * 86400):
        if not rec.get("has_media") or rec["id"] in seen:
            continue
        seen.add(rec["id"])
        counts["checked"] += 1
        if stored_media(rec["id"]):
            counts["exists"] += 1
            continue
        if not force and _failed_passes(rec["id"]) >= MEDIA_MAX_PASSES:
            counts["gave_up"] += 1
            continue
        hint = {"filename": rec.get("media_name"), "mimetype": rec.get("media_mime")}
        counts[archive_media(rec["id"], rec["chat"], hint, delays=(0, 5), source="backfill")] += 1
    return counts


def run_backfill(days: float, force: bool = False) -> bool:
    """One backfill pass unless one is already running (then False)."""
    if not _backfill_lock.acquire(blocking=False):
        return False
    try:
        backfill_status.update(running=True, started_utc=_utc(), days=days, force=force)
        counts = backfill_media(days, force)
        backfill_status["last"] = {**counts, "finished_utc": _utc()}
        log.info("media backfill pass: %s", counts)
    except Exception:  # noqa: BLE001
        log.exception("media backfill pass crashed")
    finally:
        backfill_status["running"] = False
        _backfill_lock.release()
    return True


def _repair_loop() -> None:
    time.sleep(30)                      # let WAHA settle after a joint restart
    while True:
        run_backfill(MEDIA_BACKFILL_DAYS)
        time.sleep(MEDIA_REPAIR_HOURS * 3600)


def start_media_repair() -> None:
    for leftover in TMP_DIR.glob("*"):
        leftover.unlink(missing_ok=True)
    if MEDIA_REPAIR_HOURS > 0:
        threading.Thread(target=_repair_loop, name="media-repair", daemon=True).start()


def content_disposition(name: str) -> str:
    """RFC 6266: the UTF-8 name in filename*, then an ASCII fallback LAST —
    pre-2026-10-03 clients take whatever follows the final 'filename='."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    fallback = "".join(c if c.isprintable() and c not in '"\\' else "_" for c in folded)
    return (f"attachment; filename*=UTF-8''{urllib.parse.quote(name, safe='')}; "
            f'filename="{fallback}"')


_job_cond = threading.Condition()   # queue_job -> wakes long-polling GET /pending
_job_gen = 0                        # bumped per queued job, under _job_cond
_msg_cond = threading.Condition()   # webhook -> wakes long-polling GET /messages
_msg_gen = 0                        # bumped per archived message, under _msg_cond
LONGPOLL_MAX_S = 55


def notify(rule_name: str, job: dict, notify_url: str) -> None:
    """Fire-and-forget trigger ping, 3 linear-backoff attempts. The pending
    job file stays either way — the scheduled fallback sweeps it."""
    for i in range(1, 4):
        try:
            r = httpx.post(notify_url, json=job, timeout=10,
                           headers={"X-Listener-Token": LISTENER_TOKEN})
            log.info("notify %s attempt %d → HTTP %s", rule_name, i, r.status_code)
            if r.status_code < 400:
                return
        except Exception as exc:  # noqa: BLE001
            log.warning("notify %s attempt %d failed: %s", rule_name, i, exc)
        time.sleep(2 * i)


def queue_job(rule: dict, rec: dict, mode: str) -> dict:
    job = {
        "job_id": f"{int(rec['ts'])}-{uuid.uuid4().hex[:6]}",
        "rule": rule["name"],
        "mode": mode,
        "chat": rec["chat"],
        "message_id": rec["id"],
        "body": rec["body"],
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    pending = DATA_DIR / "pending" / rule["name"]
    pending.mkdir(parents=True, exist_ok=True)
    (pending / f"{job['job_id']}.json").write_text(
        json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("queued job %s rule=%s mode=%s", job["job_id"], rule["name"], mode)
    global _job_gen
    with _job_cond:
        _job_gen += 1
        _job_cond.notify_all()
    if rule.get("notify_url"):
        threading.Thread(target=notify, args=(rule["name"], job, rule["notify_url"]),
                         daemon=True).start()
    return job


# -------------------------------------------------------------- webhook ----
@app.post("/webhook")
async def webhook(request: Request, token: str = Query(default="")):
    if not LISTENER_TOKEN or token != LISTENER_TOKEN:
        raise HTTPException(401, "bad or missing ?token=")
    event = await request.json()
    # 2026.7.2 moved fromMe (wake words are fromMe — the session is Eduardo's
    # own account) off the plain "message" event; the hook now subscribes
    # message.any, and older "message" events stay accepted.
    if event.get("event") not in ("message", "message.any"):
        return {"ok": True, "ignored": event.get("event")}
    p = event.get("payload") or {}
    chat = p.get("from") or ""
    # LID rollout (2026-08-02): lid-addressed chats may arrive with a lid-form
    # `from`; the raw Baileys key carries the phone-number alias — prefer the
    # @g.us/@c.us form so rules.yaml keeps matching one canonical id.
    key = (p.get("_data") or {}).get("key") or {}
    alt = key.get("remoteJidAlt") or ""
    if chat.endswith("@lid") and (alt.endswith("@g.us") or alt.endswith("@c.us")
                                  or alt.endswith("@s.whatsapp.net")):
        chat = alt.replace("@s.whatsapp.net", "@c.us")
    cfg = load_rules()
    wanted = archived_chats(cfg)
    so_regras = wanted is not None and chat not in wanted
    if so_regras and not any(r.get("archive") is False and r.get("chat") == chat for r in cfg["rules"]):
        # Silent drops hid the 2026-08-02 LID addressing break for 3 days —
        # always log the rejected chat id and raw routing key (ids, no body).
        log.info("ignored chat %r key=%s", chat,
                 json.dumps((p.get("_data") or {}).get("key") or {})[:300])
        return {"ok": True, "ignored": "chat not archived"}

    media = p.get("media") or {}
    rec = {
        "id": str(p.get("id") or uuid.uuid4().hex),
        "ts": float(p.get("timestamp") or time.time()),
        "chat": chat,
        "participant": p.get("participant") or "",
        "push_name": p.get("pushName") or (p.get("_data") or {}).get("pushName") or "",
        "from_me": bool(p.get("fromMe")),
        "body": p.get("body") or p.get("caption") or "",
        "has_media": bool(p.get("hasMedia")),
        "media_mime": media.get("mimetype") or "",
        "media_name": media.get("filename") or "",
    }
    if not so_regras:
        append_message(rec)
        global _msg_gen
        with _msg_cond:
            _msg_gen += 1
            _msg_cond.notify_all()
    if rec["has_media"] and not so_regras:
        # own pool, not BackgroundTasks: the retry schedule sleeps for minutes
        # and must not hold the threadpool the sync endpoints run on
        _media_pool.submit(archive_media, rec["id"], chat, media,
                           event.get("session") or "", p.get("from") or "")

    fired = []
    for rule in cfg["rules"]:
        if rule.get("chat") and rule["chat"] != chat:
            continue
        if so_regras and rule.get("archive") is not False:
            continue                         # chat not archived: only its `archive: false` rules
        if rule.get("from_me") and not rec["from_me"]:
            continue
        if rule.get("participant") and rule["participant"] != rec["participant"]:
            continue
        quem = ""
        if rule.get("senders"):
            quem = rule_sender(rule, rec)
            if not quem:
                continue                     # anyone else: ignored, no trace beyond the archive
        pattern = rule.get("pattern")
        if pattern and not re.search(pattern, rec["body"], re.IGNORECASE):
            continue
        if rule.get("queue") == "perguntas":
            texto = re.sub(pattern, "", rec["body"], count=1, flags=re.IGNORECASE).strip() if pattern else rec["body"].strip()
            fired.append(pergunta_criar(texto, origem="whatsapp", audiencia=rule.get("audiencia") or "grupo",
                                        quem=quem, message_id=rec["id"], chat=chat, ts=rec["ts"])["id"])
            continue
        mode = "default"
        for name, extra in (rule.get("modes") or {}).items():
            if re.search(extra, rec["body"], re.IGNORECASE):
                mode = name
                break
        fired.append(queue_job(rule, rec, mode)["job_id"])
    return {"ok": True, "archived": None if so_regras else rec["id"], "jobs": fired}


# ------------------------------------------------------------- read API ----
@app.get("/health")
def health():
    return {"ok": True, "rules": [r["name"] for r in load_rules()["rules"]],
            "media": media_stats}


def _pending_jobs(rule: str) -> list[dict]:
    jobs = []
    for f in sorted((DATA_DIR / "pending").glob(f"{rule or '*'}/*.json")):
        jobs.append(json.loads(f.read_text(encoding="utf-8")))
    return jobs


@app.get("/pending", dependencies=[Depends(require_token)])
def pending(rule: str = Query(default=""), wait: float = Query(default=0, ge=0)):
    """Queued jobs of a rule. With ``wait`` > 0 and nothing queued, hold the
    request (long-poll, up to LONGPOLL_MAX_S) until a job is queued. Runs in
    the threadpool (sync def), so a held request blocks no other endpoint."""
    with _job_cond:
        seen = _job_gen          # taken before listing: a job queued in between is not missed
    jobs = _pending_jobs(rule)
    deadline = time.monotonic() + min(wait, LONGPOLL_MAX_S)
    while not jobs and time.monotonic() < deadline:
        with _job_cond:
            if _job_gen == seen:
                _job_cond.wait(timeout=max(0.0, deadline - time.monotonic()))
            seen = _job_gen
        jobs = _pending_jobs(rule)
    return {"jobs": jobs}


@app.post("/ack/{rule}/{job_id}", dependencies=[Depends(require_token)])
def ack(rule: str, job_id: str):
    src = DATA_DIR / "pending" / safe_jid(rule) / f"{safe_jid(job_id)}.json"
    if not src.exists():
        raise HTTPException(404, "no such pending job")
    dest = DATA_DIR / "processed" / rule
    dest.mkdir(parents=True, exist_ok=True)
    src.rename(dest / src.name)
    return {"ok": True}


def _messages_since(chat: str, since: float) -> list[dict]:
    path = DATA_DIR / "chats" / safe_jid(chat) / "messages.jsonl"
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("ts", 0) > since:
                out.append(rec)
    return out


@app.get("/messages", dependencies=[Depends(require_token)])
def messages(chat: str, since: float = 0.0, limit: int = 200,
             wait: float = Query(default=0, ge=0)):
    """Archived messages of a chat newer than ``since``. With ``wait`` > 0 and
    nothing newer, hold the request (long-poll, up to LONGPOLL_MAX_S) until a
    message is archived — how the /atualiza watcher (home-ara decision 0023)
    learns of group traffic without polling. Sync def: runs in the threadpool."""
    with _msg_cond:
        seen = _msg_gen
    out = _messages_since(chat, since)
    deadline = time.monotonic() + min(wait, LONGPOLL_MAX_S)
    while not out and time.monotonic() < deadline:
        with _msg_cond:
            if _msg_gen == seen:
                _msg_cond.wait(timeout=max(0.0, deadline - time.monotonic()))
            seen = _msg_gen
        out = _messages_since(chat, since)
    return {"messages": out[-limit:]}


@app.get("/media", dependencies=[Depends(require_token)])
def media_index():
    """Archive health: files stored, media not archived yet, repair passes."""
    stored = sum(1 for p in MEDIA_DIR.glob("*") if p.is_file()) if MEDIA_DIR.exists() else 0
    failed = ([_read_json(p) for p in sorted(FAILED_DIR.glob("*.json"))]
              if FAILED_DIR.exists() else [])
    return {"stored": stored, "failed": failed, "stats": media_stats, "backfill": backfill_status}


@app.post("/media/backfill", dependencies=[Depends(require_token)])
def media_backfill(days: float = Query(default=MEDIA_BACKFILL_DAYS, gt=0, le=400),
                   force: bool = False):
    """Start a repair pass now (background) — e.g. after an outage."""
    if backfill_status["running"]:
        raise HTTPException(409, "a backfill pass is already running")
    threading.Thread(target=run_backfill, args=(days, force), daemon=True).start()
    return {"ok": True, "started": True, "days": days, "force": force}


@app.get("/media/{msg_id}", dependencies=[Depends(require_token)])
def media(msg_id: str):
    found = stored_media(safe_jid(msg_id))
    if not found:
        # Not archived (yet): one on-demand try through WAHA before the 404.
        rec = find_record(msg_id)
        hint = {"filename": rec.get("media_name"), "mimetype": rec.get("media_mime")}
        result = archive_media(msg_id, rec.get("chat") or "", hint, delays=(0,),
                               source="on-demand")
        found = stored_media(msg_id)
        if not found:
            why = _read_json(FAILED_DIR / f"{msg_id}.json").get("last_error")
            detail = f"{result}: {why}" if why else result
            raise HTTPException(404, f"no media for that message id ({detail})")
    path, meta = found
    disposition = content_disposition(meta.get("filename") or path.name)
    return FileResponse(path, media_type=meta.get("mimetype") or None,
                        headers={"Content-Disposition": disposition})


@app.get("/chats", dependencies=[Depends(require_token)])
def chats():
    base = DATA_DIR / "chats"
    if not base.exists():
        return {"chats": []}
    return {"chats": sorted(p.name for p in base.iterdir() if p.is_dir())}


# -------------------------------------------------------------- perguntas ----
# The Ask queue of the ARA cockpit (home-ara decision 0024, cockpit plan step 6).
# A question enters from the cockpit (globalnet proxies POST /perguntas) or from
# the obra group (a rule with `queue: perguntas` and `senders`); the runner on
# mia-desktop (`python -m canteiro.perguntas loop`, home-ara) long-polls
# GET /perguntas?status=fila&wait=50&runner=1, answers in a read-only headless
# Claude session and writes the answer back with PUT /perguntas/{id}. Plumbing
# only: no LLM here, and the listener never sends the answer anywhere — the
# runner does (WhatsApp), the cockpit reads it from here.
PERGUNTAS_DIR = DATA_DIR / "perguntas"
PERGUNTAS_MAX_HORA = int(os.environ.get("PERGUNTAS_MAX_HORA", "20"))
PERGUNTAS_MAX_DIA = int(os.environ.get("PERGUNTAS_MAX_DIA", "60"))
PERGUNTA_MAX_CHARS = 600
PERGUNTA_STATUS = ("fila", "rodando", "respondida", "erro", "recusada")
PERGUNTA_RUNNER_FIELDS = ("status", "resposta", "citados", "encontrado", "encaminhar", "modelo",
                          "custo_usd", "dur_s", "dados", "envio", "erro", "iniciada", "concluida",
                          "sessao", "passos", "tentativas", "etapa")
# Conversations of the cockpit (home-ara decision 0026): turns are questions
# of this same queue, with their own limits.
CONVERSA_MAX_HORA = int(os.environ.get("CONVERSA_MAX_HORA", "60"))
CONVERSA_MAX_DIA = int(os.environ.get("CONVERSA_MAX_DIA", "200"))
CONVERSA_TURNO_MAX_CHARS = 2000
CONVERSA_MAX_TURNOS = 40
PERGUNTA_ID_RE = re.compile(r"^P-\d{8}-\d{6}-[0-9a-f]{4}$")
# Files attached to a question (cockpit only — the group door carries none).
PERGUNTA_ANEXOS_DIR = PERGUNTAS_DIR / "anexos"
PERGUNTA_ANEXOS_MAX = 3
PERGUNTA_ANEXO_MAX_BYTES = 8 * 1024 * 1024
PERGUNTA_ANEXOS_TOTAL_BYTES = 12 * 1024 * 1024
PERGUNTA_ANEXOS_DIAS = int(os.environ.get("PERGUNTAS_ANEXOS_DIAS", "30"))
PERGUNTA_ANEXO_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
                      "image/gif": ".gif", "application/pdf": ".pdf"}
_perg_lock = threading.Lock()
_perg_runner = {"visto_epoch": None}


def rule_sender(rule: dict, rec: dict) -> str:
    """Who of the rule's `senders` wrote the message ('' = nobody on the list).
    `senders` maps a name to `me` (the WAHA account itself, typed by its owner:
    service posts carry no participant and never count) or to a participant JID."""
    for nome, quem in (rule.get("senders") or {}).items():
        if quem == "me":
            if rec["from_me"] and rec.get("participant"):
                return nome
        elif quem and quem == rec.get("participant"):
            return nome
    return ""


def _perguntas(limit: int = 0) -> list[dict]:
    """Stored questions, newest first (the id sorts by creation time)."""
    if not PERGUNTAS_DIR.exists():
        return []
    files = sorted(PERGUNTAS_DIR.glob("P-*.json"), reverse=True)
    out = [d for d in (_read_json(f) for f in (files[:limit] if limit else files)) if d]
    # two questions of the same second differ only by the random suffix
    out.sort(key=lambda d: (d.get("criada") or 0, d.get("id") or ""), reverse=True)
    return out


def anexo_tipo(raw: bytes) -> str | None:
    """The type of an attached file, read from its first bytes (never from its
    name or from what the browser said): PNG, JPEG, WebP, GIF or PDF — else None."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if raw.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def anexos_ler(body: dict) -> list[dict]:
    """`anexos: [{nome, b64}]` of a POST -> [{nome, tipo, raw}], refusing what is
    over the limits or is not an image / PDF."""
    itens = body.get("anexos") or []
    if not isinstance(itens, list) or len(itens) > PERGUNTA_ANEXOS_MAX:
        raise HTTPException(413, f"at most {PERGUNTA_ANEXOS_MAX} files")
    out, total = [], 0
    for a in itens:
        if not isinstance(a, dict) or not isinstance(a.get("b64"), str):
            raise HTTPException(400, "anexos: [{nome, b64}]")
        try:
            raw = base64.b64decode(a["b64"], validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "anexo: bad base64")
        total += len(raw)
        if not raw or len(raw) > PERGUNTA_ANEXO_MAX_BYTES or total > PERGUNTA_ANEXOS_TOTAL_BYTES:
            raise HTTPException(413, f"file over {PERGUNTA_ANEXO_MAX_BYTES // 2**20} MB "
                                     f"(or {PERGUNTA_ANEXOS_TOTAL_BYTES // 2**20} MB together)")
        tipo = anexo_tipo(raw)
        if not tipo:
            raise HTTPException(415, "only images (PNG, JPEG, WebP, GIF) and PDF")
        nome = re.sub(r"[\x00-\x1f/\\\\:*?\"<>|]+", "_", str(a.get("nome") or "")).strip(" .")[:120]
        out.append({"nome": nome or f"anexo{PERGUNTA_ANEXO_EXT[tipo]}", "tipo": tipo, "raw": raw})
    return out


def anexos_expirar(agora: float | None = None) -> int:
    """Delete the attachment folders older than PERGUNTA_ANEXOS_DIAS days."""
    agora = agora or time.time()
    n = 0
    if PERGUNTA_ANEXOS_DIR.exists():
        for d in PERGUNTA_ANEXOS_DIR.iterdir():
            if d.is_dir() and agora - d.stat().st_mtime > PERGUNTA_ANEXOS_DIAS * 86400:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    return n


def _pergunta_save(doc: dict) -> None:
    PERGUNTAS_DIR.mkdir(parents=True, exist_ok=True)
    path = PERGUNTAS_DIR / f"{doc['id']}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def pergunta_criar(texto: str, origem: str, audiencia: str, quem: str,
                   message_id: str = "", chat: str = "", ts: float | None = None,
                   anexos: list[dict] | None = None, conversa: dict | None = None) -> dict:
    """Queue one question. Over the hourly/daily limit it is stored as
    `recusada` (never answered) so the refusal itself is on record.
    `conversa` = {conversa, entidade, turno, modo} for a turn of a cockpit
    conversation (decision 0026): those count against their own limits."""
    global _job_gen
    now = time.time()
    with _perg_lock:
        de_conversa = bool(conversa)
        recentes = [p for p in _perguntas(CONVERSA_MAX_HORA + PERGUNTAS_MAX_DIA + 100)
                    if p.get("status") != "recusada" and now - float(p.get("criada") or 0) < 86400
                    and bool(p.get("conversa")) == de_conversa]
        hora = sum(1 for p in recentes if now - float(p.get("criada") or 0) < 3600)
        max_hora = CONVERSA_MAX_HORA if de_conversa else PERGUNTAS_MAX_HORA
        max_dia = CONVERSA_MAX_DIA if de_conversa else PERGUNTAS_MAX_DIA
        motivo = None
        if not texto:
            motivo = "pergunta vazia"
        elif hora >= max_hora:
            motivo = f"limite de {max_hora} {'turnos de conversa' if de_conversa else 'perguntas'} por hora"
        elif len(recentes) >= max_dia:
            motivo = f"limite de {max_dia} {'turnos de conversa' if de_conversa else 'perguntas'} por dia"
        doc = {
            "id": time.strftime("P-%Y%m%d-%H%M%S-", time.gmtime(now)) + uuid.uuid4().hex[:4],
            "criada": now, "criada_utc": _utc(),
            "origem": origem, "audiencia": audiencia, "quem": quem,
            "message_id": message_id, "chat": chat, "mensagem_ts": ts,
            "texto": texto[:CONVERSA_TURNO_MAX_CHARS if de_conversa else PERGUNTA_MAX_CHARS],
            "status": "recusada" if motivo else "fila",
            "erro": motivo, "resposta": None, "citados": [],
        }
        if conversa:
            doc.update({k: conversa[k] for k in ("conversa", "entidade", "turno", "modo") if k in conversa})
        if anexos and not motivo:
            pasta = PERGUNTA_ANEXOS_DIR / doc["id"]
            pasta.mkdir(parents=True, exist_ok=True)
            doc["anexos"] = []
            for n, a in enumerate(anexos, 1):
                (pasta / f"{n}{PERGUNTA_ANEXO_EXT[a['tipo']]}").write_bytes(a["raw"])
                doc["anexos"].append({"n": n, "nome": a["nome"], "tipo": a["tipo"], "bytes": len(a["raw"]),
                                      "sha256": hashlib.sha256(a["raw"]).hexdigest()})
            doc["anexos_ate"] = now + PERGUNTA_ANEXOS_DIAS * 86400
            anexos_expirar(now)
        _pergunta_save(doc)
    log.info("pergunta %s origem=%s quem=%s status=%s", doc["id"], origem, quem, doc["status"])
    with _job_cond:
        _job_gen += 1
        _job_cond.notify_all()
    return doc


def _perguntas_envelope(items: list[dict]) -> dict:
    return {"perguntas": items, "runner": dict(_perg_runner),
            "limites": {"hora": PERGUNTAS_MAX_HORA, "dia": PERGUNTAS_MAX_DIA, "chars": PERGUNTA_MAX_CHARS,
                        "anexos": PERGUNTA_ANEXOS_MAX, "anexo_bytes": PERGUNTA_ANEXO_MAX_BYTES,
                        "anexos_bytes": PERGUNTA_ANEXOS_TOTAL_BYTES, "anexos_dias": PERGUNTA_ANEXOS_DIAS,
                        "anexo_tipos": sorted(PERGUNTA_ANEXO_EXT)}}


@app.get("/perguntas", dependencies=[Depends(require_token)])
def perguntas_get(status: str = Query(default=""), limit: int = Query(default=30, ge=1, le=500),
                  wait: float = Query(default=0, ge=0), runner: int = Query(default=0),
                  acoes: int = Query(default=0)):
    """Questions, newest first; `status=fila` = what waits for the runner (oldest
    first). With `wait` and nothing matching, long-poll like /pending. `runner=1`
    marks the caller as the answering runner (its last-seen time is what the
    cockpit shows when questions wait because that machine is off)."""
    def pick() -> list[dict]:
        items = _perguntas(0 if status else limit)
        if status:
            items = [p for p in items if p.get("status") == status]
            if status == "fila":
                items.reverse()
            items = items[:limit]
        return items
    if runner:
        _perg_runner["visto_epoch"] = time.time()
    with _job_cond:
        seen = _job_gen
    out = pick()
    # the runner also executes the confirmed actions of conversations (decision
    # 0026): one of those waiting ends its long-poll too
    # (`acoes=1` only while the runner's executor is idle — else it would spin)
    contar = (lambda: len(_acoes_confirmadas())) if runner and acoes else (lambda: 0)
    n_acoes = contar()
    deadline = time.monotonic() + min(wait, LONGPOLL_MAX_S)
    while not out and not n_acoes and time.monotonic() < deadline:
        with _job_cond:
            if _job_gen == seen:
                _job_cond.wait(timeout=max(0.0, deadline - time.monotonic()))
            seen = _job_gen
        out = pick()
        n_acoes = contar()
    if runner:
        _perg_runner["visto_epoch"] = time.time()
    return {**_perguntas_envelope(out), "acoes_confirmadas": n_acoes}


@app.get("/perguntas/{pid}", dependencies=[Depends(require_token)])
def pergunta_get(pid: str):
    if not PERGUNTA_ID_RE.match(pid or ""):
        raise HTTPException(400, "bad id")
    doc = _read_json(PERGUNTAS_DIR / f"{pid}.json")
    if not doc:
        raise HTTPException(404, "no such question")
    return {**doc, "runner": dict(_perg_runner)}


@app.get("/perguntas/{pid}/anexos/{n}", dependencies=[Depends(require_token)])
def pergunta_anexo(pid: str, n: int):
    """One file attached to a question (the runner reads it; the cockpit shows it)."""
    if not PERGUNTA_ID_RE.match(pid or ""):
        raise HTTPException(400, "bad id")
    doc = _read_json(PERGUNTAS_DIR / f"{pid}.json")
    meta = next((a for a in (doc or {}).get("anexos") or [] if a.get("n") == n), None)
    if not meta:
        raise HTTPException(404, "no such attachment")
    path = PERGUNTA_ANEXOS_DIR / pid / f"{n}{PERGUNTA_ANEXO_EXT[meta['tipo']]}"
    if not path.exists():
        raise HTTPException(410, f"attachment expired (kept {PERGUNTA_ANEXOS_DIAS} days)")
    return Response(content=path.read_bytes(), media_type=meta["tipo"],
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@app.post("/perguntas", dependencies=[Depends(require_token)])
async def pergunta_post(request: Request):
    """A question from the cockpit: {texto, quem?, anexos?: [{nome, b64}]}. Audience
    is always `cockpit` here — the group audience exists only for questions the
    webhook queued, and those never carry files."""
    try:
        body = json.loads((await request.body()).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "body must be JSON")
    texto = " ".join(str((body or {}).get("texto") or "").split()) if isinstance(body, dict) else ""
    if not texto:
        raise HTTPException(400, "texto is required")
    if len(texto) > PERGUNTA_MAX_CHARS:
        raise HTTPException(413, f"texto longer than {PERGUNTA_MAX_CHARS} characters")
    doc = pergunta_criar(texto, origem="cockpit", audiencia="cockpit",
                         quem=str(body.get("quem") or "cockpit")[:40], anexos=anexos_ler(body))
    if doc["status"] == "recusada":
        return JSONResponse(status_code=429, content=doc)
    return doc


@app.put("/perguntas/{pid}", dependencies=[Depends(require_token)])
async def pergunta_put(pid: str, request: Request):
    """The runner's updates: status and, with the answer, everything logged about it."""
    if not PERGUNTA_ID_RE.match(pid or ""):
        raise HTTPException(400, "bad id")
    raw = await request.body()
    if len(raw) > 64 * 1024:
        raise HTTPException(413, "too large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict) or ("status" in body and body["status"] not in PERGUNTA_STATUS):
        raise HTTPException(400, "bad body")
    global _job_gen
    with _perg_lock:
        doc = _read_json(PERGUNTAS_DIR / f"{pid}.json")
        if not doc:
            raise HTTPException(404, "no such question")
        doc.update({k: v for k, v in body.items() if k in PERGUNTA_RUNNER_FIELDS})
        doc["atualizada_utc"] = _utc()
        _pergunta_save(doc)
    with _job_cond:
        _job_gen += 1
        _job_cond.notify_all()
    return doc


# -------------------------------------------------------------- conversas ----
# Conversations of the ARA cockpit (home-ara decision 0026). A conversation is
# tied to one entity of the house (`decisao:DEC-085`, `contrato:CON-064`…) and is
# a sequence of turns; each turn is a question of the Ask queue above (same
# runner, same read-only session) carrying `conversa`/`entidade`/`turno`/`modo`.
# The conversation record keeps the actions the model PROPOSED and their life
# (proposta -> confirmada -> rodando -> pr -> feita | falhou; or descartada /
# recusada). Only the cockpit confirms (POST .../acoes/<n>); only the runner
# moves a confirmed action on (PUT). Cockpit-only: no rule of the group door
# ever creates or reads a conversation. Plumbing only — no LLM, no git here.
CONVERSAS_DIR = DATA_DIR / "conversas"
CONVERSA_ID_RE = re.compile(r"^CV-\d{8}-\d{6}-[0-9a-f]{4}$")
CONVERSA_ENTIDADE_RE = re.compile(r"^[a-z_]{2,20}:[A-Za-z0-9_.:#/\-]{1,80}$")
CONVERSA_MODOS = ("conversa", "decidir")
ACAO_TIPOS = ("registrar_decisao", "ligar_doc_contrato", "ligar_doc_contato", "ligar_doc_elemento",
              "nota_documento", "abrir_pendencia")
ACAO_STATUS = ("proposta", "confirmada", "rodando", "pr", "feita", "falhou", "recusada", "descartada")
ACAO_RUNNER_FIELDS = ("status", "erro", "pr", "branch", "commit", "visivel", "etapa", "iniciada",
                      "concluida", "log")
CONVERSA_MAX_ACOES = 60
_conv_lock = threading.Lock()


def _conversa_path(cid: str) -> Path:
    if not CONVERSA_ID_RE.match(cid or ""):
        raise HTTPException(400, "bad conversation id")
    return CONVERSAS_DIR / f"{cid}.json"


def _conversa_save(doc: dict) -> None:
    CONVERSAS_DIR.mkdir(parents=True, exist_ok=True)
    path = CONVERSAS_DIR / f"{doc['id']}.json"
    tmp = path.with_suffix(".json.tmp")
    doc["atualizada"] = time.time()
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _conversa_load(cid: str) -> dict:
    doc = _read_json(_conversa_path(cid))
    if not doc:
        raise HTTPException(404, "no such conversation")
    return doc


def _conversas() -> list[dict]:
    if not CONVERSAS_DIR.exists():
        return []
    out = [d for d in (_read_json(f) for f in CONVERSAS_DIR.glob("CV-*.json")) if d]
    out.sort(key=lambda d: d.get("atualizada") or d.get("criada") or 0, reverse=True)
    return out


def _turnos(doc: dict) -> list[dict]:
    return [t for t in (_read_json(PERGUNTAS_DIR / f"{pid}.json") for pid in doc.get("turnos") or []) if t]


def _conversa_resumo(doc: dict) -> dict:
    turnos = _turnos(doc)
    ult = turnos[-1] if turnos else {}
    return {"id": doc["id"], "entidade": doc.get("entidade"), "titulo": doc.get("titulo"),
            "criada": doc.get("criada"), "atualizada": doc.get("atualizada"), "turnos": len(turnos),
            "status": ult.get("status"), "ultima": (ult.get("texto") or "")[:160],
            "acoes": {s: n for s in ACAO_STATUS
                      if (n := sum(1 for a in doc.get("acoes") or [] if a.get("status") == s))},
            "decisao": (doc.get("decisao") or {}).get("id")}


def _conversa_completa(doc: dict) -> dict:
    return {**doc, "turnos": _turnos(doc), "runner": dict(_perg_runner)}


def _texto(body: dict, chave: str = "texto", maximo: int = CONVERSA_TURNO_MAX_CHARS) -> str:
    texto = str((body or {}).get(chave) or "").strip()
    texto = re.sub(r"[ \t]+", " ", re.sub(r"\r\n?", "\n", texto))
    if len(texto) > maximo:
        raise HTTPException(413, f"{chave} longer than {maximo} characters")
    return texto


async def _json_body(request: Request, maximo: int = 64 * 1024) -> dict:
    raw = await request.body()
    if len(raw) > maximo:
        raise HTTPException(413, "too large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "body must be an object")
    return body


def _bump() -> None:
    global _job_gen
    with _job_cond:
        _job_gen += 1
        _job_cond.notify_all()


def _turno_novo(doc: dict, texto: str, modo: str, anexos: list[dict] | None = None) -> dict:
    """Queue the next turn of a conversation (caller holds _conv_lock)."""
    if modo not in CONVERSA_MODOS:
        raise HTTPException(400, f"modo must be one of {CONVERSA_MODOS}")
    turnos = _turnos(doc)
    if any(t.get("status") in ("fila", "rodando") for t in turnos):
        raise HTTPException(409, "a turn of this conversation is still running")
    if len(turnos) >= CONVERSA_MAX_TURNOS:
        raise HTTPException(409, f"conversation reached {CONVERSA_MAX_TURNOS} turns — start a new one")
    if not texto:
        texto = "Rascunhe a decisão." if modo == "decidir" else ""
    if not texto:
        raise HTTPException(400, "texto is required")
    p = pergunta_criar(texto, origem="cockpit", audiencia="cockpit", quem="cockpit", anexos=anexos,
                       conversa={"conversa": doc["id"], "entidade": doc["entidade"],
                                 "turno": len(turnos) + 1, "modo": modo})
    if p["status"] != "recusada":
        doc.setdefault("turnos", []).append(p["id"])
        _conversa_save(doc)
    return p


@app.get("/conversas", dependencies=[Depends(require_token)])
def conversas_get(entidade: str = Query(default=""), limit: int = Query(default=30, ge=1, le=500)):
    """Conversations, most recently active first (optionally of one entity)."""
    items = [d for d in _conversas() if not entidade or d.get("entidade") == entidade][:limit]
    return {"conversas": [_conversa_resumo(d) for d in items], "runner": dict(_perg_runner),
            "limites": {"turno_chars": CONVERSA_TURNO_MAX_CHARS, "turnos": CONVERSA_MAX_TURNOS,
                        "hora": CONVERSA_MAX_HORA, "dia": CONVERSA_MAX_DIA, "acoes": list(ACAO_TIPOS)}}


@app.post("/conversas", dependencies=[Depends(require_token)])
async def conversa_post(request: Request):
    """Start a conversation on an entity: {entidade, texto, modo?, titulo?, anexos?}."""
    body = await _json_body(request, 18 * 1024 * 1024)
    entidade = str(body.get("entidade") or "").strip()
    if not CONVERSA_ENTIDADE_RE.match(entidade):
        raise HTTPException(400, "entidade must be <class>:<id>")
    texto = _texto(body)
    anexos = anexos_ler(body)
    now = time.time()
    doc = {"id": time.strftime("CV-%Y%m%d-%H%M%S-", time.gmtime(now)) + uuid.uuid4().hex[:4],
           "criada": now, "criada_utc": _utc(), "entidade": entidade, "quem": "cockpit",
           "titulo": (_texto(body, "titulo", 140) or texto.split("\n")[0])[:140], "turnos": [], "acoes": []}
    with _conv_lock:
        p = _turno_novo(doc, texto, str(body.get("modo") or "conversa"), anexos)
    if p["status"] == "recusada":
        return JSONResponse(status_code=429, content={"conversa": None, "pergunta": p})
    log.info("conversa %s entidade=%s", doc["id"], entidade)
    return {"conversa": _conversa_completa(doc), "pergunta": p}


@app.get("/conversas/{cid}", dependencies=[Depends(require_token)])
def conversa_get(cid: str):
    return _conversa_completa(_conversa_load(cid))


@app.post("/conversas/{cid}/turnos", dependencies=[Depends(require_token)])
async def conversa_turno(cid: str, request: Request):
    """The next turn: {texto, modo: conversa | decidir, anexos?}."""
    body = await _json_body(request, 18 * 1024 * 1024)
    texto = _texto(body)
    anexos = anexos_ler(body)
    with _conv_lock:
        doc = _conversa_load(cid)
        p = _turno_novo(doc, texto, str(body.get("modo") or "conversa"), anexos)
    if p["status"] == "recusada":
        return JSONResponse(status_code=429, content={"pergunta": p})
    return {"conversa": _conversa_completa(doc), "pergunta": p}


@app.put("/conversas/{cid}", dependencies=[Depends(require_token)])
async def conversa_put(cid: str, request: Request):
    """The runner, after a turn: {turno, titulo?, rascunho?, propor?: [{tipo, params, descricao, ...}]}.
    Proposals are appended as `proposta`; the runner has already refused what is
    off the list (it records those as `recusada`, with the reason)."""
    body = await _json_body(request)
    with _conv_lock:
        doc = _conversa_load(cid)
        if body.get("titulo"):
            doc["titulo"] = str(body["titulo"])[:140]
        if "rascunho" in body:
            r = body["rascunho"]
            doc["rascunho"] = ({**r, "turno": body.get("turno"), "em": time.time()}
                               if isinstance(r, dict) else None)
        for a in body.get("propor") or []:
            if not isinstance(a, dict) or a.get("tipo") not in ACAO_TIPOS + ("fora_da_lista",):
                continue
            acoes = doc.setdefault("acoes", [])
            if len(acoes) >= CONVERSA_MAX_ACOES:
                break
            st = a.get("status") if a.get("status") in ("proposta", "recusada") else "proposta"
            acoes.append({"n": len(acoes) + 1, "tipo": a["tipo"], "params": a.get("params") or {},
                          "descricao": str(a.get("descricao") or "")[:1200],
                          "mudancas": a.get("mudancas") if isinstance(a.get("mudancas"), list) else [],
                          "motivo": str(a.get("motivo") or "")[:600], "turno": body.get("turno"),
                          "status": st, "erro": a.get("erro"), "proposta_em": time.time()})
        _conversa_save(doc)
    _bump()
    return _conversa_completa(doc)


def _acao(doc: dict, n: int) -> dict:
    a = next((x for x in doc.get("acoes") or [] if x.get("n") == n), None)
    if not a:
        raise HTTPException(404, "no such action")
    return a


@app.post("/conversas/{cid}/acoes/{n}", dependencies=[Depends(require_token)])
async def conversa_acao_cockpit(cid: str, n: int, request: Request):
    """The cockpit's answer to a proposed action: {op: confirmar | descartar, quem}."""
    body = await _json_body(request)
    op = body.get("op")
    if op not in ("confirmar", "descartar"):
        raise HTTPException(400, "op must be confirmar or descartar")
    with _conv_lock:
        doc = _conversa_load(cid)
        a = _acao(doc, n)
        if a.get("status") != "proposta":
            raise HTTPException(409, f"action is {a.get('status')}, not proposta")
        quem = str(body.get("quem") or "Eduardo (cockpit)")[:60]
        if op == "confirmar":
            a.update(status="confirmada", confirmado_por=quem, confirmado_em=time.time(),
                     confirmado_utc=_utc())
        else:
            a.update(status="descartada", descartado_por=quem, descartado_em=time.time())
        _conversa_save(doc)
    _bump()
    log.info("conversa %s acao %s %s por %s", cid, n, op, quem)
    return _conversa_completa(doc)


@app.post("/conversas/{cid}/decisao", dependencies=[Depends(require_token)])
async def conversa_decisao(cid: str, request: Request):
    """Eduardo confirms the decision of the conversation from the draft form:
    {texto (his words), status, falta?, alvo?, contratos?, nodes?, contatos?,
    resumo?, opcoes?, evidencias?, quem}. Stored as an already confirmed
    `registrar_decisao` action — the form IS the confirmation."""
    body = await _json_body(request)
    texto = _texto(body, "texto", 600)
    if not texto:
        raise HTTPException(400, "texto (the decision in Eduardo's words) is required")
    status = body.get("status")
    if status not in ("pendente", "efetivada", "superada"):
        raise HTTPException(400, "status must be pendente, efetivada or superada")
    falta = _texto(body, "falta", 400)
    if status == "pendente" and not falta:
        raise HTTPException(400, "a pending decision needs falta")
    alvo = str(body.get("alvo") or "").strip()
    if alvo and not re.match(r"^DEC-\d{3}$", alvo):
        raise HTTPException(400, "alvo must be DEC-NNN")

    def ids(chave):
        v = body.get(chave) or []
        return [str(x).strip() for x in v if str(x).strip()][:30] if isinstance(v, list) else []

    params = {"alvo": alvo or None, "titulo": texto, "status": status, "falta": falta or None,
              "contratos": ids("contratos"), "nodes": ids("nodes"), "contatos": ids("contatos"),
              "supera": ids("supera"),
              "contexto": {"resumo": _texto(body, "resumo", 2500) or None,
                           "opcoes": [str(o)[:300] for o in (body.get("opcoes") or [])][:8]
                           if isinstance(body.get("opcoes"), list) else [],
                           "evidencias": ids("evidencias")}}
    quem = str(body.get("quem") or "Eduardo (cockpit)")[:60]
    with _conv_lock:
        doc = _conversa_load(cid)
        if any(a.get("tipo") == "registrar_decisao" and a.get("status") in ("confirmada", "rodando", "pr")
               for a in doc.get("acoes") or []):
            raise HTTPException(409, "a decision of this conversation is already being recorded")
        acoes = doc.setdefault("acoes", [])
        a = {"n": len(acoes) + 1, "tipo": "registrar_decisao", "params": params,
             "descricao": ("muda " + alvo if alvo else "nova decisão") + f" — {status}: {texto}",
             "mudancas": [], "turno": (doc.get("rascunho") or {}).get("turno"),
             "status": "confirmada", "confirmado_por": quem, "confirmado_em": time.time(),
             "confirmado_utc": _utc(), "proposta_em": time.time()}
        acoes.append(a)
        _conversa_save(doc)
    _bump()
    log.info("conversa %s decisao confirmada por %s", cid, quem)
    return _conversa_completa(doc)


def _acoes_confirmadas() -> list[dict]:
    out = []
    for d in reversed(_conversas()):
        for a in d.get("acoes") or []:
            if a.get("status") == "confirmada":
                out.append({**a, "conversa": d["id"], "entidade": d.get("entidade")})
    out.sort(key=lambda a: a.get("confirmado_em") or 0)
    return out


@app.get("/acoes", dependencies=[Depends(require_token)])
def acoes_get(status: str = Query(default="confirmada")):
    """Actions waiting for the runner (oldest confirmation first)."""
    if status != "confirmada":
        raise HTTPException(400, "only status=confirmada")
    return {"acoes": _acoes_confirmadas()}


@app.put("/conversas/{cid}/acoes/{n}", dependencies=[Depends(require_token)])
async def conversa_acao_runner(cid: str, n: int, request: Request):
    """The runner moves an action on: {status, erro?, pr?, branch?, commit?, visivel?, etapa?}."""
    body = await _json_body(request)
    if "status" in body and body["status"] not in ACAO_STATUS:
        raise HTTPException(400, "bad status")
    with _conv_lock:
        doc = _conversa_load(cid)
        a = _acao(doc, n)
        if a.get("status") in ("proposta", "descartada"):
            raise HTTPException(409, f"action is {a.get('status')} — only the cockpit confirms")
        a.update({k: v for k, v in body.items() if k in ACAO_RUNNER_FIELDS})
        if a.get("tipo") == "registrar_decisao" and body.get("decisao"):
            doc["decisao"] = {"id": str(body["decisao"])[:10], "acao": n}
        _conversa_save(doc)
    _bump()
    return _conversa_completa(doc)


# ------------------------------------------------------------- veredictos ----
# Adendo 0016 (home-ara, 20/11/2026), fase 2: when someone on the obra group says
# what a truck came to do, Claudinho reopens the case and the CONFIRMED verdict
# is published here — the whole day at once, so a republish is idempotent — and
# canteiro-painel shows it ("confirmado · Ênio 11:41"). Plumbing only: the
# listener stores what it is given; who may confirm is decided in Claudinho.
VEREDICTOS_DIR = DATA_DIR / "veredictos"
_DIA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VEREDICTOS_MAX_BYTES = 256 * 1024


def _veredictos_path(dia: str) -> Path:
    if not _DIA_RE.match(dia or ""):
        raise HTTPException(400, "dia must be YYYY-MM-DD")
    return VEREDICTOS_DIR / f"{dia}.json"


@app.get("/veredictos", dependencies=[Depends(require_token)])
def veredictos_get(dia: str):
    path = _veredictos_path(dia)
    if not path.exists():
        return {"dia": dia, "veredictos": [], "atualizado": None}
    return _read_json(path) or {"dia": dia, "veredictos": [], "atualizado": None}


@app.put("/veredictos/{dia}", dependencies=[Depends(require_token)])
async def veredictos_put(dia: str, request: Request):
    path = _veredictos_path(dia)
    raw = await request.body()
    if len(raw) > VEREDICTOS_MAX_BYTES:
        raise HTTPException(413, "too large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "body must be JSON")
    items = body.get("veredictos") if isinstance(body, dict) else None
    if not isinstance(items, list) or not all(
            isinstance(v, dict) and isinstance(v.get("alerta_id"), str) and v["alerta_id"] for v in items):
        raise HTTPException(400, "body must be {veredictos: [{alerta_id, ...}, ...]}")
    doc = {"dia": dia, "veredictos": items, "atualizado": _utc()}
    VEREDICTOS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    log.info("veredictos %s: %d", dia, len(items))
    return {"ok": True, "dia": dia, "n": len(items)}


# ------------------------------------------------------------- correcoes ----
# home-ara decision 0016, adendo 07/12/2026: Eduardo says in the cockpit what a
# vehicle of the day was — (a) for the site: company, contract, what it came
# for; (b) whose car it is (owner, internal); (c) nothing for the site: passing
# on the street, a neighbour, a wrong detection. One file per day, append-only:
# every POST is a new record and the newest record of an `alvo` is what holds
# (`status: desfeita` withdraws it; `proposta` = suggested, waiting for his
# click). canteiro-painel applies the confirmed ones to its cards; the cockpit
# reads them back through globalnet. Plumbing only — nothing here goes to a group.
CORRECOES_DIR = DATA_DIR / "correcoes"
CORRECAO_TIPOS = ("obra", "dono", "nada")
CORRECAO_STATUS = ("confirmada", "proposta", "desfeita")
CORRECAO_MOTIVOS = ("rua", "vizinho", "deteccao", "outro")
CORRECAO_ALVO_RE = re.compile(r"^(c:[A-Za-z0-9_@.\-]{6,120}|v:[A-Za-z0-9_.\-]{2,60})$")
CORRECAO_CAMPOS = {"empresa": 120, "contrato": 12, "operacao": 20, "conteudo": 400, "motivo": 20,
                   "texto": 400, "contato": 12, "contato_nome": 120, "veiculo": 40, "hora": 13,
                   "rotulo": 160, "evento": 60, "quem": 80, "origem": 20, "veiculo_id": 12}
CORRECOES_MAX = 400


def _correcoes_path(dia: str) -> Path:
    if not _DIA_RE.match(dia or ""):
        raise HTTPException(400, "dia must be YYYY-MM-DD")
    return CORRECOES_DIR / f"{dia}.json"


def correcoes_vigentes(itens: list) -> list:
    """The newest record of each alvo, unless it was withdrawn."""
    ult = {}
    for r in itens:
        ult[r.get("alvo")] = r
    return [r for r in ult.values() if r.get("status") != "desfeita"]


@app.get("/correcoes", dependencies=[Depends(require_token)])
def correcoes_get(dia: str):
    doc = _read_json(_correcoes_path(dia)) or {"dia": dia, "itens": []}
    itens = doc.get("itens") or []
    return {"dia": dia, "correcoes": correcoes_vigentes(itens), "historico": itens,
            "atualizado": doc.get("atualizado")}


_correcoes_lock = threading.Lock()


@app.post("/correcoes/{dia}", dependencies=[Depends(require_token)])
async def correcoes_post(dia: str, request: Request):
    path = _correcoes_path(dia)
    try:
        body = json.loads((await request.body())[:64 * 1024].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "body must be an object")
    alvo, tipo = str(body.get("alvo") or ""), body.get("tipo")
    status = body.get("status") or "confirmada"
    if not CORRECAO_ALVO_RE.match(alvo):
        raise HTTPException(400, "alvo must be c:<alert message id> or v:<vehicle key>")
    if status not in CORRECAO_STATUS:
        raise HTTPException(400, f"status must be one of {CORRECAO_STATUS}")
    if status != "desfeita" and tipo not in CORRECAO_TIPOS:
        raise HTTPException(400, f"tipo must be one of {CORRECAO_TIPOS}")
    if tipo == "nada" and status != "desfeita" and body.get("motivo") not in CORRECAO_MOTIVOS:
        raise HTTPException(400, f"motivo must be one of {CORRECAO_MOTIVOS}")
    if tipo == "obra" and status != "desfeita" and not (body.get("empresa") or body.get("contrato") or body.get("conteudo")):
        raise HTTPException(400, "obra needs empresa, contrato or conteudo")
    if tipo == "dono" and status != "desfeita" and not (body.get("contato") or body.get("contato_nome")):
        raise HTTPException(400, "dono needs contato")
    rec = {"id": f"CR-{dia.replace('-', '')}-{time.strftime('%H%M%S', time.gmtime())}-{uuid.uuid4().hex[:4]}",
           "alvo": alvo, "tipo": tipo, "status": status, "em": _utc()}
    for k, mx in CORRECAO_CAMPOS.items():
        v = body.get(k)
        if v is not None and v != "":
            rec[k] = str(v).strip()[:mx]
    with _correcoes_lock:
        doc = _read_json(path) or {"dia": dia, "itens": []}
        itens = doc.get("itens") or []
        if len(itens) >= CORRECOES_MAX:
            raise HTTPException(429, "too many corrections for one day")
        itens.append(rec)
        doc.update(dia=dia, itens=itens, atualizado=_utc())
        CORRECOES_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    log.info("correcao %s %s %s %s", dia, alvo, tipo, status)
    return {"ok": True, "correcao": rec, "correcoes": correcoes_vigentes(itens)}


# ----------------------------------------------------------------- rodada ----
# home-ara decision 0023 (05/12/2026): the /atualiza watcher on mia-desktop
# publishes here the state of the automatic rounds — idle, waiting for quiet,
# round running since HH:MM, last round and what it changed — and house-sync on
# the cockpit host copies it next to house.db, so /house/ara can show
# "aguardando · rodada em andamento". Plumbing only: the listener stores what it
# is given. The document carries counts, times and states — never message or
# e-mail content — which is why the GET needs no token (like /health).
RODADA_PATH = DATA_DIR / "rodada.json"
RODADA_MAX_BYTES = 16 * 1024


@app.get("/rodada")
def rodada_get():
    doc = _read_json(RODADA_PATH)
    return doc or {"estado": None, "recebido": None}


@app.put("/rodada", dependencies=[Depends(require_token)])
async def rodada_put(request: Request):
    raw = await request.body()
    if len(raw) > RODADA_MAX_BYTES:
        raise HTTPException(413, "too large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict) or not isinstance(body.get("estado"), str):
        raise HTTPException(400, "body must be {estado: str, ...}")
    doc = {**body, "recebido": _utc(), "recebido_epoch": time.time()}
    tmp = RODADA_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(RODADA_PATH)
    return {"ok": True}


@app.exception_handler(Exception)
async def unhandled(_request: Request, exc: Exception):
    log.exception("unhandled error: %s", exc)
    return JSONResponse(status_code=500, content={"ok": False, "error": str(exc)})
