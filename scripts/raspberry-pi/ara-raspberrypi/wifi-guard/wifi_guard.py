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

Authoritative copy: scripts/raspberry-pi/ara-raspberrypi/wifi-guard/wifi_guard.py
Live copy:          /usr/local/sbin/wifi-guard (+ wifi-guard.{service,timer})

Usage: wifi-guard          check; restore if the profile is missing
       wifi-guard --check  print the verdict only (exit 1 = would restore)
       wifi-guard --init   save the golden copy from the Imager seed
"""
import json
import os
import subprocess
import sys
import uuid

GOLDEN = os.environ.get("WIFI_GUARD_GOLDEN", "/etc/wifi-guard/wifi.json")
SEED = os.environ.get("WIFI_GUARD_SEED", "/boot/firmware/network-config")
NM_DIR = os.environ.get("WIFI_GUARD_NM_DIR", "/etc/NetworkManager/system-connections")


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
        return 0
    log(f"no usable profile for {s['ssid']}")
    return 1 if argv else restore(s)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
