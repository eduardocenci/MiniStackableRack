#!/usr/bin/env python3
"""ara-standby — the spare canteiro Pi: dormant while ara-raspberrypi2 works.

Runs on `ara-raspberrypi` (the first unit, spare since 2026-12-20), both Pis powered and on
the obra LAN at the same time. Every ROUND_S it asks the main Pi for its two core services,
the camera relay (:8554) and netoverview (:5000), over the obra LAN first and the tailnet second.

  main Pi silent on every path for DOWN_S, and this Pi on the obra LAN  -> start the stacks
  main Pi healthy again for UP_S, or this Pi no longer on the obra LAN  -> stop them

Tailnet presence alone is not the test: a Starlink outage takes BOTH Pis off the tailnet (the
LAN path still answers), and a Pi can be on the tailnet with its containers dead.

The state lives in memory: after a boot it is always dormant, so a power cut that restarts both
Pis gives the main one DOWN_S to come back. The containers run with restart=no for that reason.

Authoritative copy: scripts/raspberry-pi/ara-raspberrypi/standby/ara_standby.py
Live copy:          ara-raspberrypi:/usr/local/sbin/ara-standby (+ ara-standby.service)

Usage: ara-standby           the loop (systemd)
       ara-standby --check   print what it sees now, change nothing
"""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request

E = os.environ.get
HOME = E("STANDBY_HOME", "/home/eduardocenci")
MAIN_TAILNET = E("MAIN_TAILNET", "100.65.218.33")
MAIN_MDNS = E("MAIN_MDNS", "ara-raspberrypi2.local")
MAIN_MACS = set(E("MAIN_MACS", "88:a2:9e:3c:7b:9e,88:a2:9e:3c:7b:9d").lower().split(","))
CORE_PORTS = (8554, 5000)
ROUND_S, DOWN_S, UP_S = 30, int(E("DOWN_S", "300")), int(E("UP_S", "600"))
# relay first (the timelapse reads it), netoverview before starlink-names
STACKS = ("canteiro-relay", "dvrip-bridge", "starlink-proxy", "router-proxy", "netoverview",
          "starlink-names", "canteiro-timelapse", "ups-monitor")
UNITS = ("canteiro-relay-vigia.service",)
UPS_USB = ("3746", "ffff")        # EcoFlow RIVER 3 Plus: its cable is on ONE Pi


def log(msg):
    print(f"ara-standby: {msg}", flush=True)


def run(*cmd, timeout=180):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def tcp(host, port, timeout=4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def on_site():
    """Same test as site-gate: default route via the obra router AND a Starlink gRPC port."""
    if " via 192.168.1.1 " not in run("ip", "-4", "route", "show", "default").stdout:
        return False
    return tcp("192.168.1.1", 9000) or tcp("192.168.100.1", 9200)


def lan_addresses():
    out = []
    try:
        out.append(socket.getaddrinfo(MAIN_MDNS, None, socket.AF_INET)[0][4][0])
    except OSError:
        pass
    for line in run("ip", "-4", "neigh").stdout.splitlines():
        f = line.split()
        if "lladdr" in f and f[f.index("lladdr") + 1].lower() in MAIN_MACS:
            out.append(f[0])
    return [a for a in dict.fromkeys(out) if a.startswith("192.168.1.")]


def main_ok():
    """The path that answered on ALL core ports ("lan" / "tailnet"), or ""."""
    paths = [("lan", a) for a in lan_addresses()] + [("tailnet", MAIN_TAILNET)]
    for name, host in paths:
        if all(tcp(host, p) for p in CORE_PORTS):
            return name
    return ""


def ups_here():
    base = "/sys/bus/usb/devices"
    for d in os.listdir(base) if os.path.isdir(base) else ():
        try:
            ids = tuple(open(f"{base}/{d}/{n}").read().strip() for n in ("idVendor", "idProduct"))
        except OSError:
            continue
        if ids == UPS_USB:
            return True
    return False


def compose(stack, *args):
    for n in ("compose.yml", "docker-compose.yml"):
        f = f"{HOME}/{stack}/{n}"
        if os.path.isfile(f):
            return run("docker", "compose", "-f", f, *args)
    return subprocess.CompletedProcess(args, 1, "", "no compose file")


def start_all():
    """Idempotent; returns what did not start."""
    failed = []
    for s in STACKS:
        if s == "ups-monitor" and not ups_here():
            continue
        if compose(s, "up", "-d", "--no-build").returncode:
            failed.append(s)
            continue
        ids = compose(s, "ps", "-q").stdout.split()
        if ids:
            run("docker", "update", "--restart=no", *ids)
    failed += [u for u in UNITS if run("systemctl", "start", u).returncode]
    return failed


def heal():
    """Every 5 min while active: newest netoverview image (its cron would start it while dormant),
    then whatever is not running."""
    run("/usr/local/bin/fleet-image-update", "netoverview", f"{HOME}/netoverview", timeout=1800)
    return start_all()


def clock_ok():
    """No RTC on a Pi: started before NTP, the timelapse would keep a shifted schedule all day."""
    return run("timedatectl", "show", "-p", "NTPSynchronized", "--value").stdout.strip() == "yes"


def stop_all():
    failed = [u for u in UNITS if run("systemctl", "stop", u).returncode]
    return failed + [s for s in reversed(STACKS) if compose(s, "stop", "-t", "15").returncode]


def notify(text):
    """One line to Casa SmokeTests, with the timelapse's alert settings. Never fatal."""
    try:
        env = dict(l.strip().split("=", 1) for l in open(f"{HOME}/canteiro-timelapse/env/alerts.env")
                   if "=" in l and not l.startswith("#"))
        req = urllib.request.Request(
            env["ALERT_WAHA_URL"] + "/api/sendText", method="POST",
            headers={"Content-Type": "application/json", "X-Api-Key": env["ALERT_WAHA_KEY"]},
            data=json.dumps({"session": env.get("ALERT_WAHA_SESSION") or "default",
                             "chatId": env["ALERT_CHAT_JID"], "text": text}).encode())
        urllib.request.urlopen(req, timeout=30).close()
    except Exception as e:
        log(f"notify failed ({type(e).__name__})")


class Standby:
    """The decision, without clocks or I/O: feed it one observation per round."""

    def __init__(self):
        self.active, self.bad_since, self.good_since = False, None, None

    def step(self, now, ok, site):
        """-> "start", "stop" or "" (nothing to change)."""
        if ok:
            self.bad_since = None
            self.good_since = now if self.good_since is None else self.good_since
        else:
            self.good_since = None
            # off-site time never counts as "main Pi down"
            self.bad_since = None if not site else now if self.bad_since is None else self.bad_since
        if not self.active and site and self.bad_since is not None and now - self.bad_since >= DOWN_S:
            self.active = True
            return "start"
        if self.active and (not site or (ok and now - self.good_since >= UP_S)):
            self.active, self.bad_since = False, None
            return "stop"
        return ""


def main(argv):
    if argv == ["--check"]:
        print(json.dumps({"on_site": on_site(), "main_lan": lan_addresses(),
                          "main_ok_via": main_ok() or None, "ups_usb_here": ups_here()}))
        return 0
    if argv:
        print(__doc__)
        return 2
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    sb = Standby()
    stop_all()                                   # dormant after every boot or restart
    log("dormant")
    next_heal, seen = 0.0, None
    while True:
        now, via = time.monotonic(), main_ok()
        site = on_site() and (sb.active or clock_ok())
        if (via, site) != seen:
            log(f"main Pi: {via or 'no answer'} · on the obra LAN: {site}")
            seen = (via, site)
        act = sb.step(now, bool(via), site)
        if act == "start":
            log("main Pi down - taking over")
            bad = start_all()
            next_heal = now + 300
            notify("🔁 *Pi reserva do canteiro assumiu* — o ara-raspberrypi2 não responde há "
                   f"{DOWN_S // 60} min" + (f". Não subiu: {', '.join(bad)}" if bad else "."))
        elif act == "stop":
            log("going dormant")
            bad = stop_all()
            notify("✅ *Pi reserva do canteiro em espera de novo*" +
                   (" — o ara-raspberrypi2 voltou" if site else " — saiu da rede da obra") +
                   (f". Não parou: {', '.join(bad)}" if bad else "."))
        elif sb.active and now >= next_heal:     # restart=no: a crashed container is raised here
            bad, next_heal = heal(), now + 300
            if bad:
                log(f"not running: {', '.join(bad)}")
        time.sleep(ROUND_S)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
