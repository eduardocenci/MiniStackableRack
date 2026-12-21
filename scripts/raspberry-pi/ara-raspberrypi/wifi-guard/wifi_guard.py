#!/usr/bin/env python3
"""wifi-guard — put the site Wi-Fi profile back when NetworkManager has lost it.

Why: on 2026-09-21 10:34 the first ara Pi restarted and both files in
/etc/netplan (90-NM-*.yaml, where NetworkManager keeps its profiles on
Raspberry Pi OS trixie) came out with 0 bytes. The Pi ran on for two days with
no Wi-Fi profile, unreachable, and was declared dead with healthy hardware.

At boot and every 2 min (wifi-guard.timer): when no saved Wi-Fi profile has the
site SSID *and* a password, write one and bring it up. A profile that is there is
never touched, even while disconnected: being out of range is not a lost profile.

Settings come from /etc/wifi-guard/wifi.json (root, 0600; written by `--init`)
or, if that is unreadable too, from the Imager seed on the boot partition,
/boot/firmware/network-config. The password is never printed or logged.

Second job, the dead link (2026-12-21): from 20/12 03:14 to 21/12 03:30 the main
Pi was "connected" to the obra Wi-Fi for 27 h while no TCP or UDP got through —
not to the router's DNS, not to the cameras, not to the internet — though ping
to the router and the cameras and the DHCP renewals still worked. NetworkManager
saw nothing wrong, so nothing reconnected; the next nightly router restart
dropped the link and the reconnect healed it at once. So, while wlan0 is
connected, every run opens TCP connections to the router (ports 53 and 80) and to
three internet addresses (port 443). A connection or a refusal means the path
works. When every probe times out on LINK_FAILS runs in a row, the active Wi-Fi
profile is brought up again (a fresh association); if that does not cure it, the next bounce
waits twice as long (10, 20, 40, then every 60 min). The router answering while
the internet is down (satellite outage) is not a dead link: nothing is done.
Every decision is appended to /var/lib/wifi-guard/eventos.jsonl, which survives
a reboot (the journal does not).

Authoritative copy: scripts/raspberry-pi/ara-raspberrypi/wifi-guard/wifi_guard.py
Live copy:          /usr/local/sbin/wifi-guard (+ wifi-guard.{service,timer})

Usage: wifi-guard          check; restore if the profile is missing, bounce a dead link
       wifi-guard --check  print the verdict only (exit 1 = would act)
       wifi-guard --init   save the golden copy from the Imager seed
"""
import json
import os
import socket
import subprocess
import sys
import time
import uuid

GOLDEN = os.environ.get("WIFI_GUARD_GOLDEN", "/etc/wifi-guard/wifi.json")
SEED = os.environ.get("WIFI_GUARD_SEED", "/boot/firmware/network-config")
NM_DIR = os.environ.get("WIFI_GUARD_NM_DIR", "/etc/NetworkManager/system-connections")
STATE = os.environ.get("WIFI_GUARD_STATE", "/run/wifi-guard/link.json")
EVENTS = os.environ.get("WIFI_GUARD_EVENTS", "/var/lib/wifi-guard/eventos.jsonl")
DEV = "wlan0"
GW_PORTS = (53, 80)                                   # the Starlink router answers both
NET_PROBES = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443))
PROBE_TIMEOUT_S = 4
LINK_FAILS = 3                                        # runs in a row, 2 min apart
BOUNCE_MIN_S, BOUNCE_MAX_S = 600, 3600


def log(msg):
    print(f"wifi-guard: {msg}", flush=True)


def nmcli(*args, timeout=60):
    return subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)


def valid(s):
    """A settings dict NetworkManager can use, or None."""
    if not isinstance(s, dict):
        return None
    ssid, psk = s.get("ssid"), s.get("psk")
    if not (isinstance(ssid, str) and isinstance(psk, str)):
        return None
    if not 1 <= len(ssid.encode()) <= 32 or not 8 <= len(psk) <= 64:
        return None
    if any(ord(c) < 32 for c in ssid + psk) or ";" in ssid:  # ';' = byte list in a keyfile
        return None
    return {"ssid": ssid, "psk": psk}


def from_golden():
    try:
        with open(GOLDEN, encoding="utf-8") as f:
            return valid(json.load(f))
    except (OSError, ValueError):
        return None


def from_seed():
    try:
        import yaml  # python3-yaml: a cloud-init dependency, on every Imager install
        with open(SEED, encoding="utf-8") as f:
            wifis = yaml.safe_load(f)["network"]["wifis"]
        for dev in wifis.values():
            for ssid, ap in dev["access-points"].items():
                s = valid({"ssid": str(ssid), "psk": str((ap or {}).get("password", ""))})
                if s:
                    return s
    except Exception as e:  # any damage to the seed means "no seed"; type only, never content
        log(f"seed not usable ({type(e).__name__})")
    return None


def write_durable(path, text):
    """0600, fsynced, renamed into place: a power cut leaves the old file or the new one."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".{os.path.basename(path)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    dfd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def has_profile(ssid):
    """True/False, or None when NetworkManager cannot be asked (then do nothing)."""
    r = nmcli("-t", "-e", "no", "-f", "UUID,TYPE", "connection", "show")
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        uid, _, kind = line.partition(":")
        if kind != "802-11-wireless":
            continue
        q = nmcli("-s", "-e", "no", "-g", "802-11-wireless.ssid,802-11-wireless-security.psk",
                  "connection", "show", uid)
        got = q.stdout.split("\n")
        if q.returncode == 0 and len(got) >= 2 and got[0] == ssid and got[1]:
            return True
    return False


def keyfile(s):
    esc = lambda v: v.replace("\\", "\\\\").replace(" ", "\\s")
    uid = uuid.uuid5(uuid.NAMESPACE_DNS, "wifi-guard." + s["ssid"])
    return (f"[connection]\nid=wifi-guard\nuuid={uid}\ntype=wifi\nautoconnect=true\n"
            f"autoconnect-retries=0\n\n[wifi]\nmode=infrastructure\nssid={esc(s['ssid'])}\n\n"
            f"[wifi-security]\nkey-mgmt=wpa-psk\npsk={esc(s['psk'])}\n\n"
            "[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n")


def restore(s):
    path = os.path.join(NM_DIR, "wifi-guard.nmconnection")
    write_durable(path, keyfile(s))
    nmcli("connection", "load", path)
    if not has_profile(s["ssid"]):
        log("FAILED: profile written but NetworkManager does not list it")
        return 1
    log(f"profile for {s['ssid']} restored")
    try:
        up = nmcli("--wait", "45", "connection", "up", "id", "wifi-guard")
        log("connected" if up.returncode == 0 else "not connected yet (out of range?); autoconnect stays on")
    except subprocess.TimeoutExpired:
        log("not connected yet; autoconnect stays on")
    return 0


def event(**kw):
    """One line in the persistent record; a failure to write never stops the guard."""
    kw = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **kw}
    try:
        os.makedirs(os.path.dirname(EVENTS), exist_ok=True)
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except OSError:
        pass


def wlan_state():
    """(connected, gateway, profile uuid) of wlan0 — (False, None, None) when unknown."""
    try:
        r = nmcli("-t", "-e", "no", "-f", "GENERAL.STATE,IP4.GATEWAY",
                  "device", "show", DEV, timeout=20)
        a = nmcli("-t", "-e", "no", "-f", "UUID,DEVICE", "connection", "show", "--active", timeout=20)
    except subprocess.TimeoutExpired:
        return False, None, None
    if r.returncode != 0:
        return False, None, None
    f = dict(l.split(":", 1) for l in r.stdout.splitlines() if ":" in l)
    connected = f.get("GENERAL.STATE", "").startswith("100")
    gw = f.get("IP4.GATEWAY") or None
    uid = next((l.split(":")[0] for l in a.stdout.splitlines() if l.endswith(":" + DEV)), None)
    return connected, gw, uid


def tcp_ok(host, port):
    """True when the path works: connected, or refused (an RST came back)."""
    try:
        socket.create_connection((host, port), timeout=PROBE_TIMEOUT_S).close()
        return True
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


def probe(gw):
    """{"gw": bool, "net": bool} — any answer on the router / on the internet."""
    return {"gw": any(tcp_ok(gw, p) for p in GW_PORTS),
            "net": any(tcp_ok(h, p) for h, p in NET_PROBES)}


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(s):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(s, f)
    except OSError:
        pass


def bounce(uid):
    """Re-activate the active profile: NetworkManager tears the link down and associates afresh.
    Never `nmcli device disconnect`: that also blocks autoconnect on the device, so a failed
    `up` right after it (router restarting) would leave the Pi off the Wi-Fi for good."""
    try:
        up = nmcli("--wait", "45", "connection", "up", "uuid", uid, timeout=60)
        ok = up.returncode == 0
    except subprocess.TimeoutExpired:
        ok = False
    try:
        nmcli("device", "set", DEV, "autoconnect", "yes", timeout=20)  # whatever happened above
    except subprocess.TimeoutExpired:
        pass
    return ok


def link_guard(report_only, now=None):
    """The dead-link check (module docstring). Returns 1 when it acted or would act."""
    now = time.time() if now is None else now
    connected, gw, uid = wlan_state()
    st = load_state()
    if not (connected and gw and uid):
        if st.get("fails"):
            save_state({**st, "fails": 0})
        return 0                       # not connected: NetworkManager's autoconnect is in charge
    p = probe(gw)
    if p["gw"] or p["net"]:
        if st.get("fails") or st.get("bounces"):
            log(f"link ok again (router {'answers' if p['gw'] else 'silent'}, "
                f"internet {'ok' if p['net'] else 'down'})")
            if not report_only:
                event(ev="link_ok", fails=st.get("fails", 0), bounces=st.get("bounces", 0), **p)
                save_state({"fails": 0, "bounces": 0, "last_bounce": st.get("last_bounce")})
        elif report_only:
            log(f"ok: link works (router {'answers' if p['gw'] else 'silent'}, "
                f"internet {'ok' if p['net'] else 'down'})")
        return 0
    fails, bounces = st.get("fails", 0) + 1, st.get("bounces", 0)
    wait = min(BOUNCE_MIN_S * 2 ** max(bounces - 1, 0), BOUNCE_MAX_S) if bounces else 0
    due = fails >= LINK_FAILS and now - (st.get("last_bounce") or 0) >= wait
    log(f"dead link: connected to {gw} but no TCP answer from it or the internet "
        f"({fails} run{'s' if fails > 1 else ''} in a row)")
    if report_only:
        return 1
    if not due:
        save_state({**st, "fails": fails})
        event(ev="link_dead", fails=fails, bounces=bounces)
        return 0
    ok = bounce(uid)
    log(f"Wi-Fi reconnected ({'up' if ok else 'not up yet'}); bounce {bounces + 1}")
    event(ev="bounce", fails=fails, n=bounces + 1, up=ok)
    save_state({"fails": 0, "bounces": bounces + 1, "last_bounce": now})
    return 1


def main(argv):
    if argv == ["--init"]:
        s = from_seed()
        if not s:
            log("no usable Wi-Fi settings in the Imager seed")
            return 1
        write_durable(GOLDEN, json.dumps(s) + "\n")
        log(f"golden copy saved for {s['ssid']}")
        return 0
    if argv not in ([], ["--check"]):
        print(__doc__)
        return 2
    s = from_golden()
    if not s:
        s = from_seed()
        if not s:
            log("FAILED: neither the golden copy nor the Imager seed is usable")
            return 1
        log("golden copy missing or damaged, using the Imager seed")
        if not argv:
            write_durable(GOLDEN, json.dumps(s) + "\n")
    have = has_profile(s["ssid"])
    if have is None:
        log("NetworkManager not answering; nothing changed")
        return 0
    if have:
        if argv:
            log(f"ok: profile for {s['ssid']} present")
        return link_guard(bool(argv))
    log(f"no usable profile for {s['ssid']}")
    return 1 if argv else restore(s)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
