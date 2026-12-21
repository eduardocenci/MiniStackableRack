#!/usr/bin/env python3
"""rack-power (bnu) — desligamento seguro do rack de Blumenau.

Two jobs, both run from bnu-raspberrypi (the last machine to go off):

  falta de energia  on battery for MINIPC_AFTER_S (10 min, as in mia) — or battery
                    < 35 % / low-battery flag held 60 s, never in the first 2 min —
                    the minipc (bnu-proxmox: Home Assistant, WAHA, Frigate, Win11) is
                    powered off cleanly. The Pi, the router and the internet run until
                    the battery is empty (mia's END_ACTION=drain). Grid back for 2 min
                    -> Wake-on-LAN until the minipc answers.
  planned           `planned-off --confirm bnu`: minipc off -> confirmed dark -> the Pi
                    powers itself off. At the next boot the Pi wakes the minipc if it
                    did not start by itself.

The UPS is read from ups-monitor's HTTP API (it owns the serial port and already sends
the WhatsApp messages); this service sends none: the bnu WAHA runs on the minipc.
Never acts on a stale or missing UPS reading. State is one small JSON file, written only
when something changes (the Pi's SD card is slow). Remote actions use one ssh key pinned
by forced commands on the other side. Durations use the monotonic clock: the Pi has no RTC.

    rack_power.py                              the service
    rack_power.py planned-off --confirm bnu    ask the running service for a planned shutdown
    rack_power.py check                        test ssh to both ends, change nothing
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


class Config:
    def __init__(self, env=None):
        g = (os.environ if env is None else env).get
        f = lambda k, d: float(g(k, d))
        self.actions = g("ACTIONS", "dry")                     # on · dry (log only)
        self.state_dir = g("STATE_DIR", "/var/lib/rack-power")
        self.port = int(g("PORT", "8796"))
        self.ups_url = g("UPS_URL", "http://127.0.0.1:8795/api/status")
        self.minipc = g("MINIPC_HOST", "10.1.1.50")
        self.mac = g("MINIPC_MAC", "78:55:36:03:fb:ed")
        self.bcast = g("WOL_BROADCAST", "10.1.1.255")
        self.ssh = {"minipc": g("MINIPC_SSH", "root@10.1.1.50"),
                    "pi": g("PI_SSH", "eduardocenci@127.0.0.1")}
        self.ups_stale_s = f("UPS_STALE_S", "15")
        self.minipc_after_s = f("MINIPC_AFTER_S", "600")
        self.guard_charge = f("GUARD_CHARGE", "35")
        self.guard_holdoff_s = f("GUARD_HOLDOFF_S", "120")
        self.guard_hold_s = f("GUARD_HOLD_S", "60")
        self.grid_stable_s = f("GRID_STABLE_S", "120")
        self.off_timeout_s = f("OFF_TIMEOUT_S", "300")
        self.dark_confirm_s = f("DARK_CONFIRM_S", "30")        # no answer for this long = off
        self.self_start_s = f("SELF_START_S", "60")            # let the BIOS start it first
        self.wol_every_s = f("WOL_EVERY_S", "60")
        self.return_give_up_s = f("RETURN_GIVE_UP_S", "900")


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as fh:
            return fh.read().strip()
    except OSError:
        return "?"


class Engine:
    """idle -> battery -> stopping -> off -> returning -> idle.

    step(now, ups, up): now = monotonic seconds; ups = {"on_battery","charge","low"} or
    None when unknown; up = the minipc answers on the LAN."""

    def __init__(self, cfg, act, state=None, save=lambda s: None, boot="?"):
        self.cfg, self.act, self.save = cfg, act, save
        self.s = state or {"phase": "idle", "reason": None, "boot": boot, "events": []}
        self.grid_since = self.bad_since = self.dark_since = None
        self.t = None                    # monotonic start of the current phase
        self.last_wol = None
        self.fresh_boot = self.s.get("boot") != boot
        if self.s["phase"] != "idle" or self.fresh_boot:
            self.s["boot"] = boot
            if self.s["phase"] != "idle" and self.fresh_boot:
                # The Pi itself went off in the middle: whatever the plan was, the only
                # thing left to do is to get the minipc back.
                self.event(f"Pi booted during phase {self.s['phase']} ({self.s['reason']})")
                self.s["phase"] = "returning"
            elif self.s["phase"] == "stopping":
                self.event("service restarted while the minipc was stopping")
            self.save(self.s)

    def event(self, text):
        log(text)
        self.s["events"] = (self.s["events"] + [{"ts": time.time(), "text": text}])[-60:]

    def go(self, phase, now, text, reason=None):
        self.s["phase"] = phase
        if reason is not None or phase == "idle":
            self.s["reason"] = reason
        self.t, self.dark_since, self.last_wol = now, None, None
        self.event(f"{phase}: {text}")
        self.save(self.s)

    def planned(self, now):
        if self.s["phase"] not in ("idle", "battery"):
            self.event(f"planned shutdown refused: phase {self.s['phase']}")
            self.save(self.s)
            return False
        self.stop_minipc(now, "planned shutdown requested", "planned")
        return True

    def stop_minipc(self, now, why, reason):
        self.go("stopping", now, f"{why} -> minipc poweroff", reason)
        ok = self.act.minipc_off()
        if not ok:
            self.event("minipc poweroff command FAILED")
            self.save(self.s)

    def step(self, now, ups, up):
        c = self.cfg
        if self.t is None:
            self.t = now
        on_batt = bool(ups and ups["on_battery"])
        on_grid = bool(ups and not ups["on_battery"])
        if on_grid:
            self.grid_since = self.grid_since if self.grid_since is not None else now
        elif on_batt:                                   # unknown changes nothing
            self.grid_since = None
        stable = self.grid_since is not None and now - self.grid_since >= c.grid_stable_s
        self.dark_since = None if up else (self.dark_since if self.dark_since is not None else now)
        dark = self.dark_since is not None and now - self.dark_since >= c.dark_confirm_s
        phase = self.s["phase"]

        if phase == "idle":
            if on_batt:
                self.bad_since = None
                self.go("battery", now, f"grid lost (battery {ups['charge']:.0f} %)", "outage")

        elif phase == "battery":
            el = now - self.t
            if on_grid and now - self.grid_since >= 10:
                self.go("idle", now, f"grid back after {el:.0f} s, nothing was switched off")
                return
            if not on_batt:
                return
            bad = ups["low"] or ups["charge"] < c.guard_charge
            self.bad_since = (self.bad_since if self.bad_since is not None else now) if bad else None
            if el >= c.minipc_after_s:
                self.stop_minipc(now, f"{el / 60:.0f} min on battery", "outage")
            elif el >= c.guard_holdoff_s and bad and now - self.bad_since >= c.guard_hold_s:
                self.stop_minipc(now, f"battery low ({ups['charge']:.0f} %) after {el:.0f} s", "outage")

        elif phase == "stopping":
            if dark:
                planned = self.s["reason"] == "planned"
                self.go("off", now, f"minipc is off (took ~{now - self.t - c.dark_confirm_s:.0f} s)")
                if planned:
                    self.event("planned shutdown: powering the Pi off")
                    self.save(self.s)
                    if not self.act.pi_off():
                        self.event("Pi poweroff command FAILED")
                        self.save(self.s)
            elif now - self.t >= c.off_timeout_s and up:
                # Never take the Pi down while the minipc is still running.
                self.go("idle", now, f"minipc still up after {c.off_timeout_s:.0f} s - gave up, Pi stays on")

        elif phase == "off":
            if up:
                self.go("idle", now, "minipc is up again")
            elif self.s["reason"] == "outage" and stable:
                self.go("returning", now, "grid stable -> waking the minipc")

        elif phase == "returning":
            el = now - self.t
            if up:
                self.go("idle", now, f"minipc is back after {el:.0f} s")
            elif on_batt:
                self.go("off", now, "grid lost again before the minipc was back", "outage")
            elif el >= c.return_give_up_s:
                self.go("idle", now, f"minipc did NOT come back in {el / 60:.0f} min - press its power button")
            elif on_grid and el >= c.self_start_s and (
                    self.last_wol is None or now - self.last_wol >= c.wol_every_s):
                self.last_wol = now
                self.act.wol()
                self.event("Wake-on-LAN sent")
                self.save(self.s)


class Actions:
    def __init__(self, cfg):
        self.cfg = cfg

    def ssh(self, target, word, timeout=30):
        c = self.cfg
        cmd = ["ssh", "-i", f"{c.state_dir}/ssh/id_ed25519", "-o", "BatchMode=yes",
               "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=yes",
               "-o", f"UserKnownHostsFile={c.state_dir}/ssh/known_hosts", c.ssh[target], word]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
            log(f"ssh {target} {word}: rc={p.returncode} {(p.stdout + p.stderr).decode('utf-8', 'replace').strip()[-300:]}")
            return p.returncode == 0
        except (subprocess.TimeoutExpired, OSError) as e:
            log(f"ssh {target} {word}: {e!r}")
            return False

    def switch_off(self, target):
        if self.cfg.actions != "on":
            log(f"[dry] {target} poweroff")
            return True
        return any(self.ssh(target, "poweroff") for _ in range(3))

    def minipc_off(self):
        return self.switch_off("minipc")

    def pi_off(self):
        return self.switch_off("pi")

    def wol(self):
        if self.cfg.actions != "on":
            log("[dry] wol")
            return
        pkt = b"\xff" * 6 + bytes.fromhex(self.cfg.mac.replace(":", "")) * 16
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for port in (9, 7, 9, 7):
                    s.sendto(pkt, (self.cfg.bcast, port))
        except OSError as e:
            log(f"wol: {e!r}")


def host_up(host):
    """The host answers: port open, or refused (an RST also proves it is alive)."""
    for port in (22, 8006):
        try:
            socket.create_connection((host, port), timeout=2).close()
            return True
        except ConnectionRefusedError:
            return True
        except OSError:
            pass
    return False


def parse_ups(st, stale_s):
    """ups-monitor /api/status -> reading, or None when it must not be trusted."""
    r = st.get("reading")
    if not st.get("comm_ok") or not r or st["ts"] - (st.get("read_ts") or 0) > stale_s:
        return None
    if st["state"] not in ("grid", "battery", "returning"):
        return None
    return {"on_battery": st["state"] == "battery", "charge": float(r["battery_pct"]),
            "low": bool(r["flags"]["low_battery"])}


def read_ups(cfg):
    try:
        with urllib.request.urlopen(cfg.ups_url, timeout=5) as resp:
            return parse_ups(json.load(resp), cfg.ups_stale_s)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_state(path, s):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w") as fh:
            json.dump(s, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError as e:
        log(f"state not saved: {e!r}")


def serve(cfg):
    path, req = f"{cfg.state_dir}/state.json", f"{cfg.state_dir}/planned.request"
    try:
        with open(path) as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = None
    if os.path.exists(req):                     # never honour a request from before this start
        os.remove(req)
    act = Actions(cfg)
    eng = Engine(cfg, act, state, lambda s: save_state(path, s), boot_id())
    save_state(path, eng.s)
    view = {"ups": None, "minipc_up": None, "loop": time.monotonic()}

    class H(BaseHTTPRequestHandler):            # read-only: nothing here can switch anything off
        def do_GET(self):
            alive = time.monotonic() - view["loop"] < 120
            if self.path == "/health":
                code, body = (200 if alive else 503), {"ok": alive}
            elif self.path == "/api/status":
                code, body = 200, {"actions": cfg.actions, "phase": eng.s["phase"],
                                   "reason": eng.s["reason"], "ups": view["ups"],
                                   "minipc_up": view["minipc_up"], "events": eng.s["events"][-20:],
                                   "rule": {"minipc_after_s": cfg.minipc_after_s, "guard_charge": cfg.guard_charge,
                                            "grid_stable_s": cfg.grid_stable_s}}
            else:
                code, body = 404, {"error": "not found"}
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    threading.Thread(target=ThreadingHTTPServer(("", cfg.port), H).serve_forever, daemon=True).start()
    log(f"rack-power bnu: ACTIONS={cfg.actions} phase={eng.s['phase']} minipc off after {cfg.minipc_after_s:.0f} s on battery")
    while True:
        ups, up = read_ups(cfg), host_up(cfg.minipc)
        now = time.monotonic()
        view.update(ups=ups, minipc_up=up, loop=now)
        if os.path.exists(req):
            os.remove(req)
            eng.planned(now)
        eng.step(now, ups, up)
        time.sleep(2)


def main(argv):
    cfg = Config()
    if argv[:1] == ["planned-off"]:
        if argv[1:] != ["--confirm", "bnu"]:
            sys.exit("This powers off the whole bnu rack. Add: --confirm bnu")
        with open(f"{cfg.state_dir}/planned.request", "w") as fh:
            fh.write("1")
        print("requested: minipc first, then this Pi. Follow with: docker logs -f rack-power")
    elif argv[:1] == ["check"]:
        a = Actions(cfg)
        ok = [a.ssh("minipc", "bootinfo"), a.ssh("pi", "bootinfo"), read_ups(cfg) is not None, host_up(cfg.minipc)]
        print("minipc ssh, pi ssh, ups, minipc up:", ok)
        sys.exit(0 if all(ok) else 1)
    elif argv:
        sys.exit(__doc__)
    else:
        serve(cfg)


if __name__ == "__main__":
    main(sys.argv[1:])
