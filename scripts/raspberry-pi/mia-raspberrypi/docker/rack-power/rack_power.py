#!/usr/bin/env python3
"""rack-power — the mia rack on battery: soft shutdown in phases, WhatsApp with
the phase chart, power-on when the grid returns, and the evidence of every
outage (estratégia v1 de falta de energia da mia, pedido Eduardo 06/12/2026).

Strategy (scripts/ups/mia-ups/README.md):

  phase 0  on battery ≥ 10 s            🔴 falta de energia (with the plan chart)
  phase 1  1 min on battery             Pi monitor off · VMM guests off · NAS into Safe Mode
           (NAS_MODE=safemode, default since 07/12/2026: the NAS's own DSM UPS client
           enters Safe Mode 1 min on battery — ups_wait_time 1 — and DSM restarts it
           after the power loss; rack-power only stops the VM and confirms it, and
           falls back to synopoweroff if /volume1 is still mounted after 4 min.
           NAS_MODE=poweroff = v1: synopoweroff, which leaves the NAS unable to wake
           by WoL once it lost power — test 07/12/2026)
           v1.2: Safe Mode still draws 38 W (test #2, 07/12/2026), so NAS_CUT_AFTER_S
           (60 s) after Safe Mode is seen, Home Assistant switches the NAS's Tapo outlet
           off (NAS_OUTLET); when the grid returns, rack-power switches it on again
           as soon as Home Assistant answers, and DSM boots after the power loss
           (or runtime < 15 min / charge < 50 % held 60 s, after the first 2 min)
  phase 2  10 min                       minipc `systemctl poweroff` (HA, senior)
           (or runtime < 10 min / charge < 35 % held 60 s, after the first 2 min)
  phase 3  —                            only the Pi + network + 5G (~51 W)
  phase 4  runtime < 4 min, or LB / charge < 15 %, held 30 s (never in the first 2 min)
           ⚫ last message; END_ACTION=drain (default since v1.1, test 07/12/2026): no
           UPS command, the Pi, the network and the 5G stay up until the battery is
           empty; the CyberPower then cuts its output and restores it when the grid
           returns, so everything boots by itself. END_ACTION=return (v1) sent NUT
           `shutdown.return` and powered the Pi off — but the CP1000PFCLCD turns its
           output back on after ups.delay.start EVEN ON BATTERY (07/12/2026: back on
           1 min after the cut, everything booted, battery died 4 min later).
  clock    the Pi has no RTC: after a power cut it boots with fake-hwclock's last saved
           time. With an episode open, the service waits for NTP sync (≤ 5 min) before
           measuring the dark gap (/proc/stat btime is right once the clock is).
  recharge after the episode closes, the 60-s grid samples stay tied to it until the
           battery is full again (charge 100 %, no CHRG) → event "recharged".
  grid back (confirmed 10 s): pending phases cancelled; 🟢 energia voltou; after
           2 min of stable grid: monitor on, Wake-on-LAN minipc, then NAS; ✅ rack
           de volta (or ⚠ after 15 min); boot/shutdown logs pulled as evidence.

Every message carries chart.py's PNG (current phase, triggers, AGORA).

Evidence (SQLite /var/lib/rack-power/rack-power.db): UPS variables every 1 s
during an episode (every 60 s otherwise), LAN probes every 5 s, every action
(command, start, end, result), every message, the dark gap. GET /api/report
renders one episode as markdown — the raw material of scripts/ups/mia-ups/tests/.

Two switches:
  MODE     log (no WhatsApp) · shadow (Casa SmokeTests) · live (Casa Miami)
  ACTIONS  off (watch only) · dry (log what it would do, simulate the timings) · on

Remote actions go over the LAN with ONE ssh key whose every use is pinned by a
forced command on the other side (host/, minipc/, nas/ in this folder).

    python3 rack_power.py                       # the service
    python3 rack_power.py --simulate 30         # whole outage at 30× speed, ACTIONS=dry
Stdlib + Pillow (chart.py).
"""
import base64
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

import nut

HERE = os.path.dirname(os.path.abspath(__file__))
DEVICE_W = {"monitor": 17.0, "nas": 45.0, "minipc": 12.0}   # measured 2026-12-07


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


# ── config ─────────────────────────────────────────────────────────────────────

class Config:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        g = env.get
        f = lambda k, d: float(g(k, d))
        self.mode = g("MODE", "log")
        self.actions = g("ACTIONS", "off")
        self.site = g("SITE_LABEL", "MIA")
        self.tz = g("TZ", "America/New_York")
        self.alert_jid = g("ALERT_JID", "")
        self.test_jid = g("TEST_JID", "")
        self.waha_url = g("WAHA_URL", "http://bnu-proxmox:3001").rstrip("/")
        self.waha_key = g("WAHA_KEY", "")
        self.waha_session = g("WAHA_SESSION", "default")
        self.ups_dev = g("UPS_DEV", "ups@127.0.0.1:3493")
        self.nut_user = g("NUT_USER", "rackpower")
        self.nut_password = g("NUT_PASSWORD", "")
        self.port = int(g("PORT", "8796"))
        self.public_url = g("PUBLIC_URL", "http://mia-raspberrypi:8796")
        self.state_dir = g("STATE_DIR", "/var/lib/rack-power")
        self.ssh_key = g("SSH_KEY", os.path.join(self.state_dir, "ssh", "id_ed25519"))
        self.ssh = {"pi": g("PI_SSH", "eduardocenci@127.0.0.1"),
                    "minipc": g("MINIPC_SSH", "root@192.168.2.20"),
                    "nas": g("NAS_SSH", "globalnet@192.168.2.15")}
        self.nas_password = g("NAS_PASSWORD", "")
        self.mac = {"minipc": g("MINIPC_MAC", "b0:41:6f:07:e3:42"),
                    "nas": g("NAS_MAC", "00:11:32:94:c2:48")}
        self.wol_bcast = g("WOL_BROADCAST", "192.168.2.255")
        # name=host:port — "up" = the host answers (open or refused); services need "open"
        self.probes = dict(p.split("=", 1) for p in g(
            "PROBES", "minipc=192.168.2.20:22,pve=192.168.2.20:8006,ha=192.168.2.21:8123,"
                      "docker=192.168.2.23:22,nas=192.168.2.15:5000,nas_ssh=192.168.2.15:22,"
                      "gateway=192.168.2.1:443,internet=1.1.1.1:443,waha=bnu-proxmox:3001").split(",") if "=" in p)
        self.poll_s = f("POLL_S", "1")
        self.probe_s = f("PROBE_S", "5")
        self.sample_grid_s = f("SAMPLE_GRID_S", "60")
        self.alert_after_s = f("ALERT_AFTER_S", "10")
        self.holdoff_s = f("HOLDOFF_S", "120")
        self.p1_after_s = f("P1_AFTER_S", "60")
        self.p1_runtime_s = f("P1_RUNTIME_S", "900")
        self.p1_charge = f("P1_CHARGE", "50")
        self.p2_after_s = f("P2_AFTER_S", "600")
        self.p2_runtime_s = f("P2_RUNTIME_S", "600")
        self.p2_charge = f("P2_CHARGE", "35")
        self.guard_hold_s = f("GUARD_HOLD_S", "60")
        self.end_runtime_s = f("END_RUNTIME_S", "240")
        self.end_charge = f("END_CHARGE", "15")
        self.end_hold_s = f("END_HOLD_S", "30")
        self.input_min_v = f("INPUT_MIN_V", "80")
        self.restore_confirm_s = f("RESTORE_CONFIRM_S", "10")
        self.return_stable_s = f("RETURN_STABLE_S", "120")
        self.return_check_s = f("RETURN_CHECK_S", "900")
        self.nas_vm_timeout_s = f("NAS_VM_TIMEOUT_S", "150")
        self.nas_off_timeout_s = f("NAS_OFF_TIMEOUT_S", "300")
        self.minipc_off_timeout_s = f("MINIPC_OFF_TIMEOUT_S", "180")
        self.end_wait_s = f("END_WAIT_S", "120")
        self.end_action = g("END_ACTION", "drain")        # drain · return (v1, see the docstring)
        self.nas_mode = g("NAS_MODE", "safemode")          # safemode · poweroff (v1)
        self.nas_safe_timeout_s = f("NAS_SAFE_TIMEOUT_S", "240")
        # v1.2 (test of 07/12/2026: Safe Mode still draws 38 W): cut the NAS's outlet this long
        # after Safe Mode is seen (the arrays were released 13 s after SSH went away); 0 = never
        self.nas_cut_after_s = f("NAS_CUT_AFTER_S", "60")
        self.ha_url = g("HA_URL", "http://192.168.2.21:8123").rstrip("/")
        self.ha_token = g("HA_TOKEN", "")
        self.nas_outlet = g("NAS_OUTLET", "switch.den_power_strip_rack_switch_4")
        self.nas_outlet_power = g("NAS_OUTLET_POWER", "sensor.den_power_strip_rack_power_4")
        self.clock_sync_wait_s = f("CLOCK_SYNC_WAIT_S", "300")
        self.recharge_full = f("RECHARGE_FULL", "100")

    def jid(self):
        return {"live": self.alert_jid, "shadow": self.test_jid}.get(self.mode, "")


class Clock:
    def now(self):
        return time.time()

    def sleep(self, s):
        time.sleep(max(0.0, s))


def tzinfo(name):
    try:
        return ZoneInfo(name) if ZoneInfo else None
    except Exception:
        return None


def hhmm(ts, tz):
    return datetime.fromtimestamp(ts, tzinfo(tz)).strftime("%H:%M")


def dur(s):
    s = int(round(max(0, s)))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        m, r = divmod(s, 60)
        return f"{m} min" if r == 0 or m >= 10 else f"{m} min {r:02d} s"
    h, r = divmod(s, 3600)
    return f"{h} h {r // 60:02d} min"


def chart_triggers(c):
    """The red dashed lines of chart.py, written from the live thresholds."""
    return [
        (c.p1_after_s / 60, "GATILHO FASE 1", f"{dur(c.p1_after_s)} na bateria",
         f"(ou autonomia < {c.p1_runtime_s / 60:.0f} min / bateria < {c.p1_charge:.0f} %)", 1),
        (c.p2_after_s / 60, "GATILHO FASE 2", f"{dur(c.p2_after_s)} na bateria",
         f"(ou autonomia < {c.p2_runtime_s / 60:.0f} min / bateria < {c.p2_charge:.0f} %)", 2),
        (None, "GATILHO FIM", f"autonomia < {c.end_runtime_s / 60:.0f} min",
         f"(ou bateria < {c.end_charge:.0f} % / nobreak sinaliza bateria baixa)", 4),
    ]


def host_boot_ts():
    try:
        with open("/proc/stat") as fh:
            for line in fh:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except OSError:
        pass
    return None


def clock_synced():
    """True when the kernel clock is NTP-synchronised. The Pi has no RTC: after a power
    cut it boots with fake-hwclock's last saved time, so boot time and every timestamp
    are wrong until systemd-timesyncd steps the clock (07/12/2026: "dark 5 s" that was
    really minutes). ntp_adjtime(modes=0) is read-only and allowed in a container."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.ntp_adjtime(ctypes.create_string_buffer(512)) != 5   # 5 = TIME_ERROR (unsynced)
    except Exception:
        return True


# ── store ──────────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS episodes(
  id INTEGER PRIMARY KEY, start_ts REAL, end_ts REAL, state TEXT, phase INTEGER DEFAULT 0,
  data TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS samples(
  ts REAL, episode_id INTEGER, status TEXT, charge REAL, runtime REAL, load_pct REAL,
  load_w REAL, input_v REAL, output_v REAL, battery_v REAL);
CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts);
CREATE TABLE IF NOT EXISTS probes(ts REAL, episode_id INTEGER, name TEXT, state TEXT, ms REAL);
CREATE INDEX IF NOT EXISTS probes_ts ON probes(ts);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, ts REAL, episode_id INTEGER, kind TEXT, text TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, created_ts REAL, kind TEXT, episode_id INTEGER, jid TEXT, text TEXT,
  png BLOB, status TEXT, attempts INTEGER DEFAULT 0, next_try_ts REAL, sent_ts REAL, last_error TEXT);
"""


class Store:
    def __init__(self, path):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).lastrowid

    def meta(self, k, default=None):
        r = self.q("SELECT value FROM meta WHERE key=?", (k,))
        return json.loads(r[0]["value"]) if r else default

    def set_meta(self, k, v):
        self.x("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (k, json.dumps(v)))

    # episodes: data is a JSON dict, loaded into ep["data"]
    def _ep(self, row):
        if row:
            row["data"] = json.loads(row["data"] or "{}")
        return row

    def episode(self, eid):
        r = self.q("SELECT * FROM episodes WHERE id=?", (eid,))
        return self._ep(r[0]) if r else None

    def open_episode(self):
        r = self.q("SELECT * FROM episodes WHERE end_ts IS NULL ORDER BY id DESC LIMIT 1")
        return self._ep(r[0]) if r else None

    def last_episode(self):
        r = self.q("SELECT * FROM episodes ORDER BY id DESC LIMIT 1")
        return self._ep(r[0]) if r else None

    def new_episode(self, ts, data):
        eid = self.x("INSERT INTO episodes(start_ts, state, phase, data) VALUES(?, 'outage', 0, ?)",
                     (ts, json.dumps(data)))
        return self.episode(eid)

    def save(self, ep):
        self.x("UPDATE episodes SET end_ts=?, state=?, phase=?, data=? WHERE id=?",
               (ep.get("end_ts"), ep["state"], ep["phase"], json.dumps(ep["data"]), ep["id"]))

    def event(self, ts, eid, kind, text, data=None):
        self.x("INSERT INTO events(ts, episode_id, kind, text, data) VALUES(?,?,?,?,?)",
               (ts, eid, kind, text, json.dumps(data) if data is not None else None))

    def sample(self, ts, eid, r):
        self.x("INSERT INTO samples VALUES(?,?,?,?,?,?,?,?,?,?)",
               (ts, eid, r["status"], r["charge"], r["runtime"], r["load_pct"], r["load_w"],
                r["input_v"], r["output_v"], r["battery_v"]))

    def last_sample_ts(self):
        r = self.q("SELECT MAX(ts) AS t FROM samples")
        return r[0]["t"] if r else None

    def enqueue(self, ts, kind, eid, jid, text, png, status="pending"):
        return self.x("INSERT INTO outbox(created_ts, kind, episode_id, jid, text, png, status, next_try_ts) "
                      "VALUES(?,?,?,?,?,?,?,?)", (ts, kind, eid, jid, text, png, status, ts))

    def prune(self, now):
        self.x("DELETE FROM samples WHERE episode_id IS NULL AND ts < ?", (now - 90 * 86400,))
        self.x("DELETE FROM probes WHERE episode_id IS NULL AND ts < ?", (now - 30 * 86400,))


# ── remote actions ─────────────────────────────────────────────────────────────

class Executor:
    """ssh (forced commands), Wake-on-LAN, NUT instcmd. ACTIONS != on → nothing runs;
    each call is recorded as an event either way."""

    TYPICAL = {  # dry-run durations (s), measured 2026-12-07
        ("nas", "vm-stop"): 80, ("nas", "poweroff"): 110, ("minipc", "poweroff"): 59,
        ("nas", "safemode"): 30,
        ("nas", "safemode"): 30,
    }

    def __init__(self, cfg, store, clock):
        self.cfg, self.store, self.clock = cfg, store, clock

    @property
    def live(self):
        return self.cfg.actions == "on"

    def _record(self, eid, name, cmd, t0, rc, out):
        t1 = self.clock.now()
        self.store.event(t1, eid, "action", f"{name}: rc={rc} ({dur(t1 - t0)})",
                         {"name": name, "cmd": cmd, "start": t0, "end": t1, "rc": rc,
                          "out": (out or "")[-4000:], "mode": self.cfg.actions})
        log(f"action {name} rc={rc} {self.cfg.actions} {(out or '').strip()[-200:]}")

    def ssh(self, eid, target, arg, stdin=None, timeout=60):
        dest = self.cfg.ssh[target]
        cmd = ["ssh", "-i", self.cfg.ssh_key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
               "-o", "StrictHostKeyChecking=accept-new",
               "-o", f"UserKnownHostsFile={os.path.join(self.cfg.state_dir, 'ssh', 'known_hosts')}",
               dest, arg]
        t0 = self.clock.now()
        shown = f"ssh {dest} {arg}"
        if not self.live:
            self._record(eid, f"{target} {arg}", shown, t0, 0, f"[{self.cfg.actions}] not run")
            return 0, ""
        try:
            p = subprocess.run(cmd, input=stdin.encode() if stdin else None, capture_output=True,
                               timeout=timeout)
            rc, out = p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            rc, out = 124, "timeout"
        except OSError as e:
            rc, out = 127, str(e)
        self._record(eid, f"{target} {arg}", shown, t0, rc, out)
        return rc, out

    def wol(self, eid, target):
        mac = self.cfg.mac[target]
        t0 = self.clock.now()
        if not self.live:
            self._record(eid, f"wol {target}", f"magic packet {mac}", t0, 0, f"[{self.cfg.actions}] not sent")
            return True
        try:
            raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
            pkt = b"\xff" * 6 + raw * 16
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for _ in range(3):
                    for port in (9, 7):
                        s.sendto(pkt, (self.cfg.wol_bcast, port))
            self._record(eid, f"wol {target}", f"magic packet {mac} → {self.cfg.wol_bcast}:9,7 ×3", t0, 0, "sent")
            return True
        except OSError as e:
            self._record(eid, f"wol {target}", f"magic packet {mac}", t0, 1, str(e))
            return False

    def _ha(self, path, payload=None, timeout=15):
        req = urllib.request.Request(f"{self.cfg.ha_url}/api/{path}",
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     method="POST" if payload is not None else "GET",
                                     headers={"Authorization": f"Bearer {self.cfg.ha_token}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "null")

    def ha_switch(self, eid, entity, on):
        """Home Assistant switch.turn_on / turn_off → True when HA accepted it."""
        service = "turn_on" if on else "turn_off"
        t0 = self.clock.now()
        shown = f"HA switch.{service} {entity}"
        if not self.live:
            self._record(eid, f"ha {service}", shown, t0, 0, f"[{self.cfg.actions}] not run")
            return True
        if not self.cfg.ha_token:
            self._record(eid, f"ha {service}", shown, t0, 1, "HA_TOKEN not configured")
            return False
        try:
            self._ha(f"services/switch/{service}", {"entity_id": entity})
            rc, out = 0, "ok"
        except (OSError, ValueError) as e:     # URLError / HTTPError / timeout / bad JSON
            rc, out = 1, repr(e)
        self._record(eid, f"ha {service}", shown, t0, rc, out)
        return rc == 0

    def ha_state(self, entity):
        """→ the entity's state string, or None (dry run, no token, HA down)."""
        if not self.live or not self.cfg.ha_token:
            return None
        try:
            return (self._ha(f"states/{entity}", timeout=8) or {}).get("state")
        except (OSError, ValueError):
            return None

    def instcmd(self, eid, cmd):
        t0 = self.clock.now()
        if not self.live:
            self._record(eid, f"nut {cmd}", f"INSTCMD {cmd}", t0, 0, f"[{self.cfg.actions}] not sent")
            return True
        try:
            r = nut.instcmd(self.cfg.ups_dev, self.cfg.nut_user, self.cfg.nut_password, cmd)
            self._record(eid, f"nut {cmd}", f"INSTCMD {cmd}", t0, 0, r)
            return True
        except (OSError, nut.NutError) as e:
            self._record(eid, f"nut {cmd}", f"INSTCMD {cmd}", t0, 1, str(e))
            return False


# ── probes ─────────────────────────────────────────────────────────────────────

def tcp_probe(hostport, timeout=1.5):
    host, _, port = hostport.rpartition(":")
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return "open", (time.monotonic() - t0) * 1000
    except ConnectionRefusedError:
        return "refused", (time.monotonic() - t0) * 1000
    except OSError:
        return "down", None


class Prober:
    """Every PROBE_S: TCP connect to each target in parallel. state: open · refused · down."""

    def __init__(self, cfg, store, probe=tcp_probe):
        self.cfg, self.store, self.probe = cfg, store, probe
        self.state = {}       # name → (state, ts)
        self.episode_id = None
        self.lock = threading.Lock()

    def round(self, now):
        res = {}

        def one(n, hp):
            res[n] = self.probe(hp)
        ths = [threading.Thread(target=one, args=(n, hp), daemon=True) for n, hp in self.cfg.probes.items()]
        [t.start() for t in ths]
        [t.join(4) for t in ths]
        eid = self.episode_id
        with self.lock:
            for n, (st, ms) in res.items():
                prev = self.state.get(n, (None, 0))[0]
                self.state[n] = (st, now)
                if eid is not None or st != prev:
                    self.store.x("INSERT INTO probes VALUES(?,?,?,?,?)", (now, eid, n, st, ms))

    def get(self, name):
        with self.lock:
            return self.state.get(name, (None, 0))[0]

    def up(self, name):
        return self.get(name) in ("open", "refused")

    def open(self, name):
        return self.get(name) == "open"


# ── the strategy ───────────────────────────────────────────────────────────────

PHASE_NAME = {0: "espera", 1: "NAS + monitor", 2: "minipc", 3: "só o Pi", 4: "fim"}


class Engine:
    def __init__(self, cfg, store, clock, executor, prober, outbox=None, chart=None, boot_ts=None):
        self.cfg, self.store, self.clock, self.ex, self.pr = cfg, store, clock, executor, prober
        self.outbox = outbox
        self.chart = chart
        self.lock = threading.RLock()
        self.reading, self.read_ts, self.read_error = None, None, None
        self.since = {}               # guard name → ts it became true
        self.workers = {}             # name → Thread
        self.last_grid_sample = 0.0
        self.ep = store.open_episode()
        if self.ep:
            last = store.last_sample_ts()
            if boot_ts and last and boot_ts > last + 5 and self.ep["state"] in ("outage", "return"):
                d = self.ep["data"]
                d["dark_from"], d["dark_to"] = max(last, self.ep["start_ts"]), boot_ts
                self.store.event(boot_ts, self.ep["id"], "dark",
                                 f"Pi was off {dur(boot_ts - d['dark_from'])} (last sample → boot)")
                store.save(self.ep)
            log(f"resumed episode #{self.ep['id']} state={self.ep['state']} phase={self.ep['phase']}")
            self.pr.episode_id = self.ep["id"]
        else:
            rech = self._recharging()
            if rech:   # grid samples written while the recharge was not yet tracked
                store.x("UPDATE samples SET episode_id=? WHERE episode_id IS NULL AND ts>?",
                        (rech["id"], rech["end_ts"]))

    # ── helpers
    def t_on(self, now):
        return now - self.ep["start_ts"]

    def held(self, name, cond, now):
        if not cond:
            self.since.pop(name, None)
            return 0.0
        self.since.setdefault(name, now)
        return now - self.since[name]

    def event(self, kind, text, data=None, ts=None):
        self.store.event(ts or self.clock.now(), self.ep["id"] if self.ep else None, kind, text, data)
        log(f"[{kind}] {text}")

    def is_outage(self, r):
        return (r["ob"] and not r["cal"]) or (r["input_v"] is not None and r["input_v"] < self.cfg.input_min_v)

    def _worker(self, name, fn):
        th = threading.Thread(target=self._run_worker, args=(name, fn), name=name, daemon=True)
        self.workers[name] = th
        th.start()

    def _run_worker(self, name, fn):
        try:
            fn()
        except Exception as e:  # an action must never kill the service
            log(f"worker {name} crashed: {e!r}")
            with self.lock:
                if self.ep:
                    self.event("error", f"{name} crashed: {e!r}")

    def busy(self):
        return [n for n, t in self.workers.items() if t.is_alive()]

    # ── one poll
    def step(self, r, now):
        with self.lock:
            if r is None:
                return
            self.reading, self.read_ts = r, now
            out = self.is_outage(r)
            ep = self.ep
            if ep is None:
                if out:
                    self._open(r, now)
                else:
                    self._grid_sample(r, now)
                return
            self.store.sample(now, ep["id"], r)
            d = ep["data"]
            if r["charge"] is not None:
                d["min_charge"] = min(d.get("min_charge", 1e9), r["charge"])
            d["max_load_w"] = max(d.get("max_load_w", 0), r["load_w"])
            if ep["state"] == "outage":
                self._outage(r, now, out)
            elif ep["state"] == "return":
                if out:
                    self.event("flap", "on battery again during the power-on — new episode")
                    self._close(now, "interrupted")
                    self._open(r, now)
                else:
                    self._return(r, now)
            if self.ep:
                self.store.save(self.ep)

    def _recharging(self):
        """The last closed episode whose battery is not full again yet, or None."""
        last = self.store.last_episode()
        if not last or not last["end_ts"] or "recharged_ts" in last["data"]:
            return None
        mc = last["data"].get("min_charge")     # 0.0 = battery emptied (07/12/2026): not falsy here
        return last if mc is not None and mc < self.cfg.recharge_full else None

    def _grid_sample(self, r, now):
        if now - self.last_grid_sample < self.cfg.sample_grid_s:
            return
        self.last_grid_sample = now
        rech = self._recharging()
        self.store.sample(now, rech["id"] if rech else None, r)
        if rech and (r["charge"] or 0) >= self.cfg.recharge_full and "CHRG" not in (r["status"] or ""):
            d = rech["data"]
            d["recharged_ts"] = now
            since = d.get("restored_ts") or rech["end_ts"]
            self.store.save(rech)
            self.store.event(now, rech["id"], "recharged",
                             f"battery full again {dur(now - since)} after the grid returned "
                             f"(from {d.get('min_charge')} %)")
            log(f"[recharged] episode #{rech['id']}: {dur(now - since)}")

    def _open(self, r, now):
        self.ep = self.store.new_episode(now, {"start_charge": r["charge"], "start_load_w": r["load_w"],
                                              "start_runtime": r["runtime"], "phase_ts": {}, "trigger": {},
                                              "off": {}, "back": {}, "msgs": {}})
        self.pr.episode_id = self.ep["id"]
        self.since.clear()
        self.store.sample(now, self.ep["id"], r)
        self.event("outage", f"on battery — episode #{self.ep['id']} (input {r['input_v']:.0f} V, "
                             f"charge {r['charge']} %, load {r['load_w']:.0f} W, runtime {r['runtime']} s)")

    def _close(self, now, state):
        self.ep["state"], self.ep["end_ts"] = state, now
        self.store.save(self.ep)
        self.event("closed", f"episode #{self.ep['id']} {state}")
        self.ep = None
        self.pr.episode_id = None
        self.since.clear()

    # ── on battery
    def _outage(self, r, now, out):
        ep, d, c = self.ep, self.ep["data"], self.cfg
        if not out:
            d.setdefault("clear_since", now)
            if now - d["clear_since"] >= c.restore_confirm_s:
                self._restored(r, now)
            return
        if d.pop("clear_since", None) is not None:
            self.event("flap", "grid dropped again before the restore was confirmed")
        t = self.t_on(now)
        rt = r["runtime"] if r["runtime"] is not None else 1e9
        ch = r["charge"] if r["charge"] is not None else 100.0
        after_holdoff = t >= c.holdoff_s
        g1 = self.held("g1", after_holdoff and (rt < c.p1_runtime_s or ch < c.p1_charge), now)
        g2 = self.held("g2", after_holdoff and (rt < c.p2_runtime_s or ch < c.p2_charge), now)
        g4 = self.held("g4", after_holdoff and (rt < c.end_runtime_s or r["lb"] or ch < c.end_charge), now)

        if "fall" not in d["msgs"] and t >= c.alert_after_s:
            self._message("fall", now)
        if ep["phase"] < 1 and (t >= c.p1_after_s or g1 >= c.guard_hold_s):
            why = (f"{dur(c.p1_after_s)} na bateria" if t >= c.p1_after_s
                   else f"autonomia {rt / 60:.0f} min / bateria {ch:.0f} %")
            self._phase1(now, why)
        if ep["phase"] < 2 and (t >= c.p2_after_s or g2 >= c.guard_hold_s):
            why = (f"{dur(c.p2_after_s)} na bateria" if t >= c.p2_after_s
                   else f"autonomia {rt / 60:.0f} min / bateria {ch:.0f} %")
            if ep["phase"] < 1:
                self._phase1(now, why)
            self._phase2(now, why)
        if ep["phase"] < 4 and g4 >= c.end_hold_s:
            why = ("o nobreak sinalizou bateria baixa" if r["lb"] else
                   f"autonomia {rt / 60:.0f} min · bateria {ch:.0f} %")
            if ep["phase"] < 1:
                self._phase1(now, why)
            if ep["phase"] < 2:
                self._phase2(now, why)
            self._phase4(now, why)

    def _enter(self, phase, now, why):
        ep = self.ep
        ep["phase"] = phase
        ep["data"]["phase_ts"][str(phase)] = now
        ep["data"]["trigger"][str(phase)] = why
        self.event("phase", f"phase {phase} ({PHASE_NAME[phase]}) — gatilho: {why}", {"phase": phase})

    def _phase1(self, now, why):
        self._enter(1, now, why)
        eid = self.ep["id"]
        self._worker("monitor_off", lambda: self._monitor_off(eid))
        self._worker("nas_off", lambda: self._nas_off(eid))
        self._worker("phase1_msg", lambda: self._after(["monitor_off", "nas_off"], "phase1", eid))

    def _phase2(self, now, why):
        self._enter(2, now, why)
        eid = self.ep["id"]
        self._worker("minipc_off", lambda: self._minipc_off(eid))
        self._worker("phase2_msg", lambda: self._after(["phase1_msg", "minipc_off"], "phase2", eid, then_phase=3))

    def _phase4(self, now, why):
        self._enter(4, now, why)
        eid = self.ep["id"]
        self._worker("end", lambda: self._end(eid))

    def _after(self, names, kind, eid, then_phase=None):
        """Wait for the workers `names`, then send the phase message (and move on)."""
        for n in names:
            th = self.workers.get(n)
            if th and th is not threading.current_thread():
                th.join()
        with self.lock:
            if not self.ep or self.ep["id"] != eid or self.ep["state"] != "outage":
                return  # grid came back meanwhile: the volta message says what happened
            if then_phase and self.ep["phase"] < then_phase:
                self.ep["phase"] = then_phase
                self.ep["data"]["phase_ts"][str(then_phase)] = self.clock.now()
                self.event("phase", f"phase {then_phase} ({PHASE_NAME[then_phase]})")
            if self.ep["phase"] < 4:
                self._message(kind, self.clock.now())
            self.store.save(self.ep)

    def _mark_off(self, eid, dev, ts, note=None):
        with self.lock:
            if self.ep and self.ep["id"] == eid:
                self.ep["data"]["off"][dev] = ts
                if note:
                    self.ep["data"].setdefault("notes", {})[dev] = note
                self.store.save(self.ep)
        self.store.event(ts, eid, "off" if ts else "fail", f"{dev} {'off' if ts else 'NOT off'}"
                         + (f" — {note}" if note else ""))

    def _cancelled(self, eid):
        with self.lock:
            return not self.ep or self.ep["id"] != eid or self.ep["state"] != "outage"

    def _wait_dark(self, eid, names, timeout):
        """→ ts the probes `names` all went down (2 rounds in a row), or None."""
        t0 = self.clock.now()
        first = None
        while self.clock.now() - t0 < timeout:
            if all(not self.pr.up(n) for n in names):
                first = first or self.clock.now()
                if self.clock.now() - first >= self.cfg.probe_s * 2 - 0.5:
                    return first
            else:
                first = None
            self.clock.sleep(1)
        return None

    def _wait_nas_safe(self, eid, pw, t_start):
        """→ ts the NAS was seen in DSM Safe Mode, or None after NAS_SAFE_TIMEOUT_S.
        Safe Mode = /volume1 unmounted. The rack-power key (~globalnet/.ssh) and the
        forced command live on /volume1, so once it is gone the login itself fails
        (ssh rc 255): that counts as Safe Mode too, as does the NAS not answering at all."""
        while self.clock.now() - t_start < self.cfg.nas_safe_timeout_s:
            if self._cancelled(eid):
                return None
            rc, out = self.ex.ssh(eid, "nas", "volume", stdin=pw, timeout=20)
            if (rc == 0 and out.strip() == "0") or rc == 255 or self.pr.get("nas") == "down":
                return self.clock.now()
            self.clock.sleep(10)
        return None

    def _cut_nas_outlet(self, eid, safe_ts):
        """NAS_CUT_AFTER_S after Safe Mode was seen, switch the NAS's outlet off (HA is still
        up: the minipc goes only in phase 2). DSM gives no 'Safe Mode reached' signal outside:
        SSH goes first, the arrays ~15 s later (test #2), hence the fixed wait."""
        c = self.cfg
        if c.nas_cut_after_s <= 0:
            return
        while self.clock.now() - safe_ts < c.nas_cut_after_s:
            if self._cancelled(eid):
                return
            self.clock.sleep(1)
        if self._cancelled(eid):
            return
        before = self.ex.ha_state(c.nas_outlet_power)
        ok = self.ex.ha_switch(eid, c.nas_outlet, False)
        if ok and self.ex.live:
            self.clock.sleep(5)
            state = self.ex.ha_state(c.nas_outlet)
            ok = state == "off"
            if not ok:
                self.store.event(self.clock.now(), eid, "fail", f"NAS outlet still '{state}' after turn_off")
        now = self.clock.now()
        with self.lock:
            if self.ep and self.ep["id"] == eid:
                self.ep["data"]["outlet_off"] = now if ok else None
                self.store.save(self.ep)
        self.store.event(now, eid, "outlet" if ok else "fail",
                         f"NAS outlet {'off' if ok else 'NOT off'} ({c.nas_outlet}; was {before} W) "
                         f"{dur(now - safe_ts)} after Safe Mode was seen")

    def _monitor_off(self, eid):
        rc, _ = self.ex.ssh(eid, "pi", "monitor-off", timeout=20)
        self._mark_off(eid, "monitor", self.clock.now() if rc == 0 else None,
                       None if rc == 0 else f"xrandr rc={rc}")

    def _nas_off(self, eid):
        if self.pr.get("nas") == "down" and self.pr.get("nas_ssh") == "down" and self.ex.live:
            self._mark_off(eid, "nas", self.clock.now(), "já estava desligado")
            return
        pw = self.cfg.nas_password + "\n"
        safe = self.cfg.nas_mode == "safemode"
        if not self.ex.live:
            self.ex.ssh(eid, "nas", "vm-stop", stdin=pw)
            self.clock.sleep(self.ex.TYPICAL[("nas", "vm-stop")])
            last = "volume" if safe else "poweroff"
            self.ex.ssh(eid, "nas", last, stdin=pw)
            self.clock.sleep(self.ex.TYPICAL[("nas", "safemode" if safe else "poweroff")])
            self._mark_off(eid, "nas", self.clock.now(),
                           "modo seguro" if safe else f"[{self.cfg.actions}] tempo típico")
            return
        t_start = self.clock.now()
        self.ex.ssh(eid, "nas", "vm-stop", stdin=pw, timeout=60)
        t0 = self.clock.now()
        while self.clock.now() - t0 < self.cfg.nas_vm_timeout_s:
            if self._cancelled(eid):
                return
            rc, out = self.ex.ssh(eid, "nas", "vm-running", stdin=pw, timeout=30)
            if rc == 0 and out.strip() == "0":
                break
            if safe and rc == 255:      # Safe Mode already unmounted /volume1 (our key lives there)
                break
            self.clock.sleep(10)
        if self._cancelled(eid):
            return
        if safe:
            ts = self._wait_nas_safe(eid, pw, t_start)
            if ts:
                self._mark_off(eid, "nas", ts, "modo seguro")
                self._cut_nas_outlet(eid, ts)
                return
            if self._cancelled(eid):
                return
            self.store.event(self.clock.now(), eid, "fallback",
                             f"NAS still has /volume1 mounted {dur(self.clock.now() - t_start)} after phase 1 "
                             f"— DSM Safe Mode did not happen; synopoweroff instead")
        rc, out = self.ex.ssh(eid, "nas", "poweroff", stdin=pw, timeout=60)
        if rc != 0:
            self._mark_off(eid, "nas", None, f"synopoweroff rc={rc} {out.strip()[-120:]}")
            return
        ts = self._wait_dark(eid, ["nas", "nas_ssh"], self.cfg.nas_off_timeout_s)
        self._mark_off(eid, "nas", ts, None if ts else f"ainda responde após {dur(self.cfg.nas_off_timeout_s)}")

    def _minipc_off(self, eid):
        if self.pr.get("minipc") == "down" and self.pr.get("pve") == "down" and self.ex.live:
            self._mark_off(eid, "minipc", self.clock.now(), "já estava desligado")
            return
        rc, out = self.ex.ssh(eid, "minipc", "poweroff", timeout=30)
        if not self.ex.live:
            self.clock.sleep(self.ex.TYPICAL[("minipc", "poweroff")])
            self._mark_off(eid, "minipc", self.clock.now(), f"[{self.cfg.actions}] tempo típico")
            return
        if rc != 0:
            self._mark_off(eid, "minipc", None, f"poweroff rc={rc} {out.strip()[-120:]}")
            return
        ts = self._wait_dark(eid, ["minipc", "pve"], self.cfg.minipc_off_timeout_s)
        self._mark_off(eid, "minipc", ts, None if ts else f"ainda responde após {dur(self.cfg.minipc_off_timeout_s)}")

    def _end(self, eid):
        t0 = self.clock.now()
        while self.clock.now() - t0 < self.cfg.end_wait_s:   # let NAS / minipc finish cleanly
            others = [n for n in self.busy() if n in ("nas_off", "minipc_off", "monitor_off")]
            if not others:
                break
            self.clock.sleep(1)
        with self.lock:
            if self._cancelled(eid):
                return
            mid = self._message("end", self.clock.now())
        if mid and self.outbox:
            t0 = self.clock.now()   # the ⚫ must leave before the Pi goes down
            while self.clock.now() - t0 < 45:
                self.outbox.run_once(self.clock.now())
                if self.store.q("SELECT status FROM outbox WHERE id=?", (mid,))[0]["status"] != "pending":
                    break
                self.clock.sleep(2)
        with self.lock:
            if self._cancelled(eid):
                return
            self.ep["data"]["end_ts"] = self.clock.now()
            self.store.save(self.ep)
        if self.cfg.end_action == "return":
            self.ex.instcmd(eid, "shutdown.return")
            self.event("halt", "Pi powering off; the nobreak cuts its output after ups.delay.shutdown")
            self.ex.ssh(eid, "pi", "poweroff", timeout=20)
        else:
            self.event("drain", "no UPS command: the Pi, the network and the 5G run until the battery "
                                "is empty; the nobreak restores its output when the grid returns")

    # ── grid back
    def _restored(self, r, now):
        ep, d = self.ep, self.ep["data"]
        d["restored_ts"] = d.pop("clear_since", now)
        if d.get("dark_to"):
            d["restored_ts"] = min(d["restored_ts"], d["dark_to"])  # the Pi booted on grid power
        self.since.clear()
        shed = bool(d["off"]) or ep["phase"] >= 1
        self.event("restored", f"grid back after {dur(d['restored_ts'] - ep['start_ts'])} on battery "
                               f"(phase {ep['phase']}, min charge {d.get('min_charge')} %)")
        if not shed and not d.get("dark_to"):
            if "fall" in d["msgs"]:
                self._message("restore_simple", now)
            self._close(now, "closed")
            return
        ep["state"] = "return"
        self._message("restore", now)

    def _return(self, r, now):
        ep, d, c = self.ep, self.ep["data"], self.cfg
        t = now - d["restored_ts"]
        for name in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh"):
            if name not in d["back"] and self.pr.open(name):
                d["back"][name] = now
                self.event("back", f"{name} answering {dur(now - d['restored_ts'])} after the grid returned")
        w = d.setdefault("woke", {})
        if t < c.return_stable_s:
            return
        if "monitor" not in w:
            w["monitor"] = now
            eid = ep["id"]
            self._worker("monitor_on", lambda: self.ex.ssh(eid, "pi", "monitor-on", timeout=20))
        eid = ep["id"]
        if "minipc" not in d["back"]:
            if "minipc" not in w or (now - w["minipc"] >= 300 and "minipc2" not in w):
                key = "minipc" if "minipc" not in w else "minipc2"
                w[key] = now
                self.ex.wol(eid, "minipc")
        if "outlet_off" in d and "outlet" not in w and "nas" not in d["back"]:
            # HA lives on the minipc: try as soon as it answers, then every 30 s
            if self.pr.open("ha") and now - w.get("outlet_try", 0) >= 30:
                w["outlet_try"] = now
                if self.ex.ha_switch(eid, c.nas_outlet, True):
                    w["outlet"] = now
                    self.event("outlet", f"NAS outlet on ({c.nas_outlet}) {dur(now - d['restored_ts'])} "
                                         f"after the grid returned")
        cut = "outlet_off" in d
        nas_due = ("minipc" in d["back"] or ("minipc" in w and now - w["minipc"] >= 240)) and \
            (not cut or ("outlet" in w and now - w["outlet"] >= 120))   # DSM boots by itself; WoL = fallback
        if "nas" not in d["back"] and nas_due:
            if "nas" not in w or (now - w["nas"] >= 600 and "nas2" not in w):
                key = "nas" if "nas" not in w else "nas2"
                w[key] = now
                self.ex.wol(eid, "nas")
        need = ["minipc", "ha", "nas"]
        if all(n in d["back"] for n in need):
            self._message("back", now)
            self._finish(now)
        elif t >= c.return_check_s:
            d["missing"] = [n for n in need if n not in d["back"]]
            self._message("missing", now)
            self._finish(now)

    def _finish(self, now):
        eid = self.ep["id"]
        self._close(now, "closed")
        self._worker(f"evidence_{eid}", lambda: self.pull_evidence(eid))

    def pull_evidence(self, eid):
        """After power-on: what each device logged about its shutdown and boot."""
        pw = self.cfg.nas_password + "\n"
        for target, arg, stdin in (("minipc", "bootinfo", None), ("minipc", "journal-prev", None),
                                   ("minipc", "journal-boot", None), ("nas", "bootinfo", pw),
                                   ("nas", "log", pw), ("pi", "bootinfo", None)):
            self.ex.ssh(eid, target, arg, stdin=stdin, timeout=60)
        self.store.event(self.clock.now(), eid, "evidence", "boot/shutdown logs pulled")

    # ── messages
    def _now_status(self, now):
        r = self.reading or {}
        rt = r.get("runtime")
        return (f"carga {r.get('load_w', 0):.0f} W · bateria {r.get('charge') or 0:.0f} %"
                + (f" · autonomia estimada {rt / 60:.0f} min" if rt else ""))

    def text(self, kind, now):
        ep, d, c, S = self.ep, self.ep["data"], self.cfg, self.cfg.site
        tz = c.tz
        t = now - ep["start_ts"]
        trig = d["trigger"]
        off = d["off"]
        notes = d.get("notes", {})

        def offtxt(dev, label):
            if off.get(dev):
                started = d["phase_ts"].get("1" if dev in ("nas", "monitor") else "2")
                took = f" (levou {dur(off[dev] - started)})" if started and dev != "monitor" else ""
                state = "em modo seguro" if notes.get(dev) == "modo seguro" else "desligado"
                cut = ""
                if dev == "nas" and "outlet_off" in d:
                    cut = (f", tomada desligada às {hhmm(d['outlet_off'], tz)}" if d["outlet_off"]
                           else ", ⚠ tomada NÃO desligada (Home Assistant)")
                return f"{label} {state} às {hhmm(off[dev], tz)}{took}{cut}"
            return f"⚠ {label} NÃO confirmou o desligamento — {notes.get(dev, 'sem resposta')}"

        if kind == "fall":
            return (f"🔴 *{S} — Falta de energia* às {hhmm(ep['start_ts'], tz)}. O rack está no nobreak: "
                    f"{self._now_status(now)}.\n"
                    + (f"Plano: com {dur(c.p1_after_s)} o NAS entra em modo seguro"
                       + (" e desligo a tomada dele" if c.nas_cut_after_s > 0 else "")
                       + "; apago o monitor do Pi; "
                       if c.nas_mode == "safemode" else
                       f"Plano: aos {dur(c.p1_after_s)} desligo o NAS e o monitor do Pi; ")
                    + f"aos {dur(c.p2_after_s)} o minipc "
                    f"(Home Assistant, senior). O Raspberry Pi, a rede e a internet ficam até o fim e avisam aqui.")
        if kind == "phase1":
            return (f"🟡 *{S} — Fase 1 concluída* — gatilho: {trig.get('1')} ({hhmm(d['phase_ts']['1'], tz)}).\n"
                    f"{offtxt('nas', 'NAS')}; {offtxt('monitor', 'monitor do Pi').replace('desligado', 'apagado')}.\n"
                    f"Agora: {self._now_status(now)}. Próximo: minipc aos {dur(c.p2_after_s)} na bateria.")
        if kind == "phase2":
            return (f"🟡 *{S} — Fase 2 concluída* — gatilho: {trig.get('2')} ({hhmm(d['phase_ts']['2'], tz)}).\n"
                    f"{offtxt('minipc', 'minipc')} — Home Assistant e senior fora.\n"
                    f"Fase 3: só o Raspberry Pi, a rede e a internet. {self._now_status(now)}. "
                    f"Aviso de novo antes do fim (autonomia < {c.end_runtime_s / 60:.0f} min).")
        if kind == "end":
            if c.end_action == "return":
                return (f"⚫ *{S} — Bateria no fim* — {trig.get('4')}, após {dur(t)} na bateria.\n"
                        f"O Raspberry Pi desliga agora e o nobreak corta a saída em seguida: internet e rack fora "
                        f"até a energia voltar. Quando voltar, tudo religa sozinho e eu aviso.")
            return (f"⚫ *{S} — Bateria no fim* — {trig.get('4')}, após {dur(t)} na bateria.\n"
                    f"O Raspberry Pi, a rede e a internet seguem até a bateria acabar (poucos minutos); aí o "
                    f"rack apaga. Quando a energia voltar, o nobreak religa sozinho e eu aviso.")
        if kind == "restore_simple":
            return (f"✅ *{S} — Energia voltou* às {hhmm(d['restored_ts'], tz)} — {dur(d['restored_ts'] - ep['start_ts'])} "
                    f"na bateria (mínimo {d.get('min_charge', 0):.0f} %). Nada foi desligado.")
        if kind == "restore":
            if d.get("dark_to"):
                return (f"🟢 *{S} — Energia voltou* — o rack ficou {dur(d['dark_to'] - d['dark_from'])} desligado "
                        f"(de {hhmm(d['dark_from'], tz)} a {hhmm(d['dark_to'], tz)}), depois de {dur(d['dark_from'] - ep['start_ts'])} "
                        f"na bateria. Tudo está ligando sozinho; confiro e aviso.")
            return (f"🟢 *{S} — Energia voltou* às {hhmm(d['restored_ts'], tz)} após {dur(d['restored_ts'] - ep['start_ts'])} "
                    f"na bateria (mínimo {d.get('min_charge', 0):.0f} %). Com a rede estável por {dur(c.return_stable_s)} "
                    f"religo o minipc e depois o NAS.")
        if kind in ("back", "missing"):
            b, r0 = d["back"], d["restored_ts"]
            item = lambda n, label: f"{label} em {dur(b[n] - r0)}" if n in b else f"{label} ✗"
            line = ", ".join([item("minipc", "minipc"), item("ha", "Home Assistant"), item("nas", "NAS")])
            rep = f"{c.public_url}/api/report?episode={ep['id']}"
            if kind == "back":
                return f"✅ *{S} — Rack de volta*: {line} (contado da volta da energia). Relatório: {rep}"
            miss = ", ".join({"minipc": "minipc", "ha": "Home Assistant", "nas": "NAS"}[n] for n in d["missing"])
            w = d.get("woke", {})
            wol = "; ".join(f"Wake-on-LAN {label}: {sum(k in w for k in (dev, dev + '2'))}×"
                            for dev, label in (("minipc", "minipc"), ("nas", "NAS")) if dev in d["missing"]
                            or (dev == "minipc" and "ha" in d["missing"]))
            if "nas" in d["missing"] and "outlet_off" in d and "outlet" not in w:
                hint = (f" Não consegui religar a tomada do NAS ({c.nas_outlet}): ligue no Home Assistant "
                        "ou no botão da régua.")
            else:
                hint = None
            hint = hint or ((" O NAS devia ter voltado sozinho do modo seguro: aperte o botão dele." if c.nas_mode == "safemode"
                     else " O NAS não acorda por Wake-on-LAN depois de ficar sem energia desligado: "
                          "precisa apertar o botão dele.") if "nas" in d["missing"] else "")
            return (f"⚠ *{S} — {miss} não voltou* {dur(now - d['restored_ts'])} após a energia voltar. {line}. "
                    f"{wol}.{hint} Relatório: {rep}")
        raise ValueError(kind)

    def chart_png(self, now, kind=None):
        if not self.chart:
            return None
        ep = self.ep
        d, c = ep["data"], self.cfg
        t_min = (now - ep["start_ts"]) / 60
        end_t = d.get("restored_ts") or d.get("dark_from") or now
        p1 = d["phase_ts"].get("1")
        p2 = d["phase_ts"].get("2")
        off = d["off"]
        rel = lambda ts: (ts - ep["start_ts"]) / 60
        nas_dt = 1.5 if c.nas_mode == "safemode" else 6.2   # Safe Mode: to be measured; synopoweroff 6.2 (07/12)
        plan = {
            "monitor": rel(off["monitor"]) if off.get("monitor") else (rel(p1) if p1 else c.p1_after_s / 60),
            "nas": rel(off["nas"]) if off.get("nas") else (rel(p1) + nas_dt if p1 else c.p1_after_s / 60 + nas_dt),
            "minipc": rel(off["minipc"]) if off.get("minipc") else (rel(p2) + 1 if p2 else c.p2_after_s / 60 + 1),
        }
        rt = (self.reading or {}).get("runtime")
        if d["phase_ts"].get("4"):
            plan["end"] = rel(d["phase_ts"]["4"])
        elif ep["phase"] >= 3 and rt:
            plan["end"] = t_min + max(0.5, (rt - c.end_runtime_s) / 60)
        else:
            plan["end"] = 40.0      # test 07/12/2026: phase 4 at 39 min (charge 14 %)
        rows = self.store.q("SELECT CAST((ts-?)/60 AS INT) AS m, AVG(load_w) AS w FROM samples "
                            "WHERE episode_id=? AND ts<=? GROUP BY m", (ep["start_ts"], ep["id"], end_t))
        measured = {r["m"]: r["w"] for r in rows}
        now_min = min(t_min, rel(end_t)) if kind not in ("back", "missing", "restore", "restore_simple") else rel(end_t)
        phase = ep["phase"]
        titles = {
            "fall": "FASE 0 · falta de energia — plano", "phase1": "FASE 1 concluída — NAS e monitor desligados",
            "phase2": "FASE 2 concluída — minipc desligado · agora FASE 3", "end": "FASE 4 · fim da bateria",
            "restore": "energia voltou — religando", "restore_simple": "energia voltou",
            "back": "rack de volta", "missing": "energia voltou — falta religar",
        }
        title = f"{c.site} · nobreak — {titles.get(kind, PHASE_NAME[phase])}"
        sub = f"{now_min:.0f} min na bateria · {self._now_status(now)}"
        now_label = None
        if kind in ("back", "missing", "restore", "restore_simple"):
            sub = (f"{now_min:.0f} min na bateria · bateria mínima {d.get('min_charge', 0):.0f} % · "
                   f"energia de volta às {hhmm(end_t, c.tz)}")
            now_label = f"ENERGIA VOLTOU · {now_min:.0f} min"
        try:
            return self.chart.render(now_min, phase, plan=plan, measured=measured, title=title, subtitle=sub,
                                     now_label=now_label, triggers=chart_triggers(c),
                                     footer=f"episódio #{ep['id']} · {hhmm(ep['start_ts'], c.tz)}")
        except Exception as e:
            log(f"chart failed: {e!r}")
            return None

    def _message(self, kind, now):
        ep = self.ep
        if kind in ep["data"]["msgs"]:
            return None
        text = self.text(kind, now)
        png = self.chart_png(now, kind)
        jid = self.cfg.jid()
        status = "pending" if jid else "logged"
        mid = self.store.enqueue(now, kind, ep["id"], jid, text, png, status)
        ep["data"]["msgs"][kind] = mid
        self.store.save(ep)
        self.event("message", f"{kind} → {self.cfg.mode}: {text.splitlines()[0]}", {"outbox": mid})
        return mid

    # ── views
    def status(self, now):
        with self.lock:
            ep = self.ep
            return {
                "mode": self.cfg.mode, "actions": self.cfg.actions, "now": now,
                "reading": self.reading, "read_age_s": round(now - self.read_ts, 1) if self.read_ts else None,
                "read_error": self.read_error,
                "episode": None if not ep else {"id": ep["id"], "state": ep["state"], "phase": ep["phase"],
                                                "phase_name": PHASE_NAME[ep["phase"]],
                                                "on_battery_s": round(now - ep["start_ts"]), "data": ep["data"]},
                "probes": {n: s for n, (s, _) in self.pr.state.items()},
                "workers": self.busy(),
                "thresholds": {k: getattr(self.cfg, k) for k in (
                    "alert_after_s", "holdoff_s", "p1_after_s", "p1_runtime_s", "p1_charge", "p2_after_s",
                    "p2_runtime_s", "p2_charge", "guard_hold_s", "end_runtime_s", "end_charge", "end_hold_s",
                    "restore_confirm_s", "return_stable_s", "return_check_s")},
            }


# ── delivery ───────────────────────────────────────────────────────────────────

def waha_post(cfg, path, payload):
    if not cfg.waha_key:
        return False, "WAHA_KEY not configured"
    req = urllib.request.Request(f"{cfg.waha_url}/api/{path}", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Api-Key": cfg.waha_key})
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return 200 <= resp.status < 300, None
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}"
    except (urllib.error.URLError, OSError) as e:
        return False, str(getattr(e, "reason", e))


def waha_send(cfg, jid, text, png):
    if png:
        ok, err = waha_post(cfg, "sendImage", {
            "session": cfg.waha_session, "chatId": jid, "caption": text,
            "file": {"mimetype": "image/png", "filename": "nobreak.png", "data": base64.b64encode(png).decode()}})
        if ok:
            return ok, None
        log(f"sendImage failed ({err}) — sending the text alone")
    return waha_post(cfg, "sendText", {"session": cfg.waha_session, "chatId": jid, "text": text})


class Outbox:
    """Oldest first; the head blocks the rest so the phases never arrive out of order."""

    def __init__(self, cfg, store, send=None):
        self.cfg, self.store = cfg, store
        self.send = send or (lambda jid, text, png: waha_send(cfg, jid, text, png))
        self.lock = threading.Lock()

    def run_once(self, now):
        with self.lock:
            rows = self.store.q("SELECT * FROM outbox WHERE status='pending' ORDER BY id LIMIT 1")
            if not rows or (rows[0]["next_try_ts"] or 0) > now:
                return None
            row = rows[0]
            ok, err = self.send(row["jid"], row["text"], row["png"])
            n = row["attempts"] + 1
            if ok:
                self.store.x("UPDATE outbox SET status='sent', sent_ts=?, attempts=?, last_error=NULL WHERE id=?",
                             (now, n, row["id"]))
                self.store.event(now, row["episode_id"], "sent", f"#{row['id']} {row['kind']} sent (attempt {n})")
            elif now - row["created_ts"] > 6 * 3600:
                self.store.x("UPDATE outbox SET status='failed', attempts=?, last_error=? WHERE id=?",
                             (n, err, row["id"]))
            else:
                self.store.x("UPDATE outbox SET attempts=?, last_error=?, next_try_ts=? WHERE id=?",
                             (n, err, now + min(120, 5 * 2 ** min(n - 1, 5)), row["id"]))
                log(f"send #{row['id']} {row['kind']} failed (attempt {n}): {err}")
            return ok


# ── report ─────────────────────────────────────────────────────────────────────

def report(store, cfg, eid):
    ep = store.episode(eid)
    if not ep:
        return f"# episode {eid}: not found\n"
    d, tz = ep["data"], cfg.tz
    utc = lambda ts: datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%M:%S") if ts else "—"
    rel = lambda ts: f"+{dur(ts - ep['start_ts'])}" if ts else "—"
    out = [f"# rack-power — episode #{eid}", "",
           f"- start (on battery): {datetime.fromtimestamp(ep['start_ts'], timezone.utc):%Y-%m-%d %H:%M:%S} UTC "
           f"({hhmm(ep['start_ts'], tz)} {tz})",
           f"- state: {ep['state']} · highest phase: {ep['phase']} ({PHASE_NAME[ep['phase']]})",
           f"- start: charge {d.get('start_charge')} %, load {d.get('start_load_w')} W, runtime {d.get('start_runtime')} s",
           f"- min charge {d.get('min_charge')} % · max load {d.get('max_load_w')} W",
           f"- grid back: {utc(d.get('restored_ts'))} UTC ({rel(d.get('restored_ts'))})",
           f"- dark (Pi off): {utc(d.get('dark_from'))} → {utc(d.get('dark_to'))} UTC"
           + (f" = {dur(d['dark_to'] - d['dark_from'])}" if d.get("dark_to") else ""),
           f"- battery full again: {utc(d.get('recharged_ts'))} UTC"
           + (f" = {dur(d['recharged_ts'] - (d.get('restored_ts') or ep['end_ts']))} after the grid returned"
              if d.get("recharged_ts") else (" — still recharging" if ep.get("end_ts") else "")),
           f"- mode {cfg.mode} · actions {cfg.actions} · end {cfg.end_action}", "",
           "## Phases", "", "| Phase | UTC | t | Trigger |", "|---|---|---|---|"]
    for p, ts in sorted(d.get("phase_ts", {}).items()):
        out.append(f"| {p} {PHASE_NAME[int(p)]} | {utc(ts)} | {rel(ts)} | {d['trigger'].get(p, '')} |")
    out += ["", "## Devices off / back", "", "| Device | off (UTC) | t | back after grid |", "|---|---|---|---|"]
    for dev in ("monitor", "nas", "minipc"):
        b = d.get("back", {}).get(dev)
        out.append(f"| {dev} | {utc(d['off'].get(dev))} | {rel(d['off'].get(dev))} | "
                   f"{dur(b - d['restored_ts']) if b and d.get('restored_ts') else '—'} |")
    for n in ("ha", "docker", "pve", "nas_ssh"):
        b = d.get("back", {}).get(n)
        if b:
            out.append(f"| {n} | | | {dur(b - d['restored_ts'])} |")
    out += ["", "## Timeline (UTC)", "", "| UTC | t | Kind | What |", "|---|---|---|---|"]
    for e in store.q("SELECT * FROM events WHERE episode_id=? ORDER BY ts, id", (eid,)):
        out.append(f"| {utc(e['ts'])} | {rel(e['ts'])} | {e['kind']} | {e['text'].replace('|', '/')} |")
    out += ["", "## Messages", "", "| # | Kind | Queued | Sent | Status | Text |", "|---|---|---|---|---|---|"]
    for m in store.q("SELECT id, kind, created_ts, sent_ts, status, attempts, last_error, text FROM outbox "
                     "WHERE episode_id=? ORDER BY id", (eid,)):
        out.append(f"| {m['id']} | {m['kind']} | {utc(m['created_ts'])} | {utc(m['sent_ts'])} | {m['status']} | "
                   f"{m['text'].splitlines()[0].replace('|', '/')} |")
    out += ["", "## Battery — one row per minute", "", "| t (min) | status | charge % | runtime s | load W | input V | battery V |",
            "|---|---|---|---|---|---|---|"]
    for s in store.q("SELECT CAST((ts-?)/60 AS INT) AS m, status, MIN(charge) c, MIN(runtime) r, AVG(load_w) w, "
                     "MIN(input_v) v, MIN(battery_v) b FROM samples WHERE episode_id=? AND ts<=? GROUP BY m ORDER BY m",
                     (ep["start_ts"], eid, ep.get("end_ts") or 1e12)):
        out.append(f"| {s['m']} | {s['status']} | {s['c']} | {s['r']} | {s['w']:.0f} | {s['v']} | {s['b']} |")
    if ep.get("end_ts"):
        r0 = d.get("restored_ts") or ep["end_ts"]
        out += ["", "## Recharge — one row per 15 min after the grid returned", "",
                "| t after grid | status | charge % | runtime s | load W |", "|---|---|---|---|---|"]
        for s in store.q("SELECT CAST((ts-?)/900 AS INT) AS k, status, MAX(charge) c, MAX(runtime) r, AVG(load_w) w "
                         "FROM samples WHERE episode_id=? AND ts>? GROUP BY k ORDER BY k", (r0, eid, ep["end_ts"])):
            out.append(f"| {dur(s['k'] * 900)} | {s['status']} | {s['c']} | {s['r']} | {s['w']:.0f} |")
    out += ["", "## Reachability changes (LAN probes every 5 s)", "", "| UTC | t | Probe | State |", "|---|---|---|---|"]
    last = {}
    for p in store.q("SELECT ts, name, state FROM probes WHERE episode_id=? ORDER BY ts", (eid,)):
        if last.get(p["name"]) != p["state"]:
            out.append(f"| {utc(p['ts'])} | {rel(p['ts'])} | {p['name']} | {p['state']} |")
            last[p["name"]] = p["state"]
    out += ["", "## Actions (full output)", ""]
    for e in store.q("SELECT ts, data FROM events WHERE episode_id=? AND kind='action' ORDER BY ts", (eid,)):
        a = json.loads(e["data"])
        out += [f"### {utc(a['start'])} `{a['cmd']}` → rc {a['rc']} ({dur(a['end'] - a['start'])}, {a['mode']})", "",
                "```", (a["out"] or "").strip()[-3000:], "```", ""]
    return "\n".join(out) + "\n"


# ── threads / HTTP ─────────────────────────────────────────────────────────────

def probe_loop(cfg, prober, clock, stop):
    while not stop.is_set():
        t0 = time.monotonic()
        try:
            prober.round(clock.now())
        except Exception as e:
            log(f"probe round failed: {e!r}")
        stop.wait(max(0.5, cfg.probe_s - (time.monotonic() - t0)))


def outbox_loop(outbox, clock, stop):
    while not stop.is_set():
        try:
            outbox.run_once(clock.now())
        except Exception as e:
            log(f"outbox failed: {e!r}")
        stop.wait(2)


def make_handler(cfg, engine, store, clock):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            last = store.last_episode()
            eid = int(qs.get("episode", [last["id"] if last else 0])[0])
            try:
                if u.path == "/health":
                    ok = engine.read_ts and clock.now() - engine.read_ts < 30
                    return self._send(200 if ok else 503, b"ok\n" if ok else b"no UPS reading\n", "text/plain")
                if u.path in ("/", "/api/status"):
                    return self._send(200, json.dumps(engine.status(clock.now()), default=str, indent=1).encode(),
                                      "application/json")
                if u.path == "/api/episodes":
                    rows = store.q("SELECT id, start_ts, end_ts, state, phase FROM episodes ORDER BY id DESC LIMIT 50")
                    return self._send(200, json.dumps(rows).encode(), "application/json")
                if u.path == "/api/timeline":
                    ev = store.q("SELECT ts, kind, text, data FROM events WHERE episode_id=? ORDER BY ts, id", (eid,))
                    return self._send(200, json.dumps(ev).encode(), "application/json")
                if u.path == "/api/report":
                    return self._send(200, report(store, cfg, eid).encode(), "text/markdown; charset=utf-8")
                if u.path == "/api/chart.png":
                    import chart
                    m = qs.get("minute", [None])[0]
                    png = chart.render(float(m) if m else None, int(qs.get("phase", ["0"])[0]))
                    return self._send(200, png, "image/png")
                if u.path == "/api/message.png":
                    r = store.q("SELECT png FROM outbox WHERE id=?", (int(qs.get("id", ["0"])[0]),))
                    if r and r[0]["png"]:
                        return self._send(200, r[0]["png"], "image/png")
                return self._send(404, b"not found\n", "text/plain")
            except Exception as e:
                return self._send(500, f"{e!r}\n".encode(), "text/plain")
    return H


def run(cfg, clock=None, prober_probe=tcp_probe, ups_reader=None, stop=None, serve=True):
    clock = clock or Clock()
    store = Store(os.path.join(cfg.state_dir, "rack-power.db"))
    import chart
    prober = Prober(cfg, store, prober_probe)
    ex = Executor(cfg, store, clock)
    outbox = Outbox(cfg, store)
    if type(clock) is Clock and store.open_episode() and not clock_synced():
        t0 = time.monotonic()
        log("episode open and clock not NTP-synced (no RTC) — waiting before measuring the dark gap")
        while not clock_synced() and time.monotonic() - t0 < cfg.clock_sync_wait_s:
            time.sleep(2)
        log(f"clock {'synced' if clock_synced() else 'STILL NOT synced'} after {time.monotonic() - t0:.0f} s")
    engine = Engine(cfg, store, clock, ex, prober, outbox, chart, boot_ts=host_boot_ts())
    stop = stop or threading.Event()
    log(f"rack-power: mode={cfg.mode} actions={cfg.actions} ups={cfg.ups_dev} http=:{cfg.port} "
        f"p1={cfg.p1_after_s:g}s p2={cfg.p2_after_s:g}s end<runtime {cfg.end_runtime_s:g}s end={cfg.end_action} "
        f"nas={cfg.nas_mode} cut={cfg.nas_cut_after_s:g}s ha_token={'yes' if cfg.ha_token else 'NO'}")
    threading.Thread(target=probe_loop, args=(cfg, prober, clock, stop), daemon=True).start()
    threading.Thread(target=outbox_loop, args=(outbox, clock, stop), daemon=True).start()
    if serve:
        srv = ThreadingHTTPServer(("0.0.0.0", cfg.port), make_handler(cfg, engine, store, clock))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    last_prune = 0
    while not stop.is_set():
        t0 = time.monotonic()
        try:
            r = ups_reader() if ups_reader else nut.reading(nut.list_vars(cfg.ups_dev))
            engine.read_error = None
        except (OSError, nut.NutError) as e:
            r = None
            if engine.read_error != str(e):
                log(f"UPS read failed: {e}")
            engine.read_error = str(e)
        try:
            engine.step(r, clock.now())
        except Exception as e:
            log(f"step failed: {e!r}")
        if clock.now() - last_prune > 86400:
            store.prune(clock.now())
            last_prune = clock.now()
        clock.sleep(max(0.05, cfg.poll_s - (time.monotonic() - t0)))
    return engine


# ── simulation (dry run of a whole outage, compressed) ─────────────────────────

class SimClock(Clock):
    def __init__(self, speed):
        self.speed, self.t0, self.r0 = speed, time.time(), time.monotonic()

    def now(self):
        return self.t0 + (time.monotonic() - self.r0) * self.speed

    def sleep(self, s):
        time.sleep(max(0.0, s) / self.speed)


def simulate(speed, outage_min=None, grid_back_after_end_min=3.0):
    """A whole outage against a fake UPS and fake devices: ACTIONS forced to dry,
    a throwaway database, messages per MODE (shadow → SmokeTests)."""
    env = dict(os.environ)
    env["ACTIONS"] = "dry"
    env["STATE_DIR"] = env.get("SIM_STATE_DIR", "/tmp/rack-power-sim")
    env["SITE_LABEL"] = env.get("SITE_LABEL", "MIA") + " (simulação)"
    cfg = Config(env)
    cfg.poll_s = 1.0 / speed * 2
    cfg.probe_s = 0.5
    db = os.path.join(cfg.state_dir, "rack-power.db")
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(db + suffix):
            os.remove(db + suffix)
    clock = SimClock(speed)
    start = clock.now() + 5
    st = {"energy_wh": 57.0, "dark": False}

    def load_w(t):
        w = 49.0
        e = engine_box[0]
        off = e.ep["data"]["off"] if e and e.ep else {}
        for dev, watts in DEVICE_W.items():
            if dev not in off:
                w += watts
        return w

    last = [clock.now()]

    def reader():
        now = clock.now()
        t = now - start
        out = t >= 0 and (outage_min is None or t < outage_min * 60) and not st.get("grid_back")
        e = engine_box[0]
        if e and e.ep and e.ep["data"].get("end_ts") and not st.get("grid_back_at"):
            st["grid_back_at"] = now + grid_back_after_end_min * 60
        if st.get("grid_back_at") and now >= st["grid_back_at"]:
            st["grid_back"] = True
            out = False
        w = load_w(t)
        if out:
            st["energy_wh"] -= w * (now - last[0]) / 3600
        last[0] = now
        frac = max(0.0, st["energy_wh"] / 57.0)
        return {"status": "OB DISCHRG" if out else "OL CHRG", "ob": out, "ol": not out, "lb": frac < 0.1,
                "cal": False, "charge": round(100 * frac), "runtime": round(st["energy_wh"] / w * 3600 * 0.85),
                "load_pct": round(w / 6), "load_w": w, "input_v": 0.0 if out else 120.0, "output_v": 120.0,
                "battery_v": 24.0, "delay_shutdown": 60, "delay_start": 120}

    def probe(hp):
        e = engine_box[0]
        d = e.ep["data"] if e and e.ep else None
        host = hp.rsplit(":", 1)[0]
        dev = {"192.168.2.20": "minipc", "192.168.2.21": "minipc", "192.168.2.23": "minipc",
               "192.168.2.15": "nas"}.get(host)
        if d and dev:
            if dev in d["off"] and not d.get("restored_ts"):
                return "down", None
            if d.get("restored_ts"):
                woke = d.get("woke", {}).get(dev)
                if not woke or clock.now() - woke < (40 if dev == "minipc" else 160):
                    return ("down", None) if dev in d["off"] else ("open", 1.0)
        return "open", 1.0

    engine_box = [None]
    store = Store(db)
    import chart
    prober = Prober(cfg, store, probe)
    ex = Executor(cfg, store, clock)
    outbox = Outbox(cfg, store)
    engine = Engine(cfg, store, clock, ex, prober, outbox, chart)
    engine_box[0] = engine
    stop = threading.Event()
    threading.Thread(target=probe_loop, args=(cfg, prober, clock, stop), daemon=True).start()
    threading.Thread(target=outbox_loop, args=(outbox, clock, stop), daemon=True).start()
    log(f"SIMULATION ×{speed}: mode={cfg.mode} actions=dry db={db}")
    seen_episode = None
    while True:
        engine.step(reader(), clock.now())
        if engine.ep:
            seen_episode = engine.ep["id"]
        elif seen_episode:
            break
        time.sleep(cfg.poll_s)
    t_end = time.monotonic()
    while store.q("SELECT 1 FROM outbox WHERE status='pending'") and time.monotonic() - t_end < 120:
        time.sleep(1)
    for th in list(engine.workers.values()):
        th.join(30 / speed + 5)
    stop.set()
    print(report(store, cfg, seen_episode))
    return store, seen_episode


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    if len(sys.argv) > 1 and sys.argv[1] == "--simulate":
        sp = float(sys.argv[2]) if len(sys.argv) > 2 else 30
        om = float(sys.argv[3]) if len(sys.argv) > 3 else None
        simulate(sp, om)
    else:
        run(Config())
