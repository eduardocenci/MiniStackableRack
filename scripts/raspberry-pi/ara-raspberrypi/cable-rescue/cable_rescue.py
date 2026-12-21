#!/usr/bin/env python3
"""ara-cable-rescue — plug a cable between the two canteiro Pis and the main one gets repaired.

Runs on `ara-raspberrypi` (the spare). When the ONLY device talking on its Ethernet port is the
main Pi (known MAC) it:
  1. shares this Pi's internet over the cable (NetworkManager "shared": DHCP + NAT), which puts
     ara-raspberrypi2 back on the tailnet even with no Wi-Fi profile;
  2. logs in with a dedicated key and installs wifi-guard plus the obra Wi-Fi settings there.
Until that key is in the main Pi's authorized_keys, step 2 is refused and step 1 is what lets
bnu-proxmox-linux (whose key is trusted) do it - see README.md.

It must never run a DHCP server on a real network: one frame from any other MAC, before or while
sharing, means "this is a LAN" and the port goes back to being a normal client until the cable
is unplugged.

Authoritative copy: scripts/raspberry-pi/ara-raspberrypi/cable-rescue/cable_rescue.py
Live copy:          ara-raspberrypi:/usr/local/sbin/ara-cable-rescue (+ .service)
"""
import io
import os
import socket
import subprocess
import sys
import tarfile
import time

IFACE = os.environ.get("RESCUE_IFACE", "eth0")
MAIN_MAC = os.environ.get("RESCUE_MAC", "88:a2:9e:3c:7b:9d").lower()
USER = "eduardocenci"
PROFILE, SUBNET = "cable-rescue", "10.42.77."
KEY, KNOWN = "/etc/ara-cable-rescue/id_ed25519", "/etc/ara-cable-rescue/known_hosts"
LISTEN_S = 25          # a Pi asking for DHCP speaks within seconds; a LAN shows several MACs
PAYLOAD = {"wifi-guard": "/usr/local/sbin/wifi-guard",
           "wifi-guard.service": "/etc/systemd/system/wifi-guard.service",
           "wifi-guard.timer": "/etc/systemd/system/wifi-guard.timer",
           "wifi.json": "/etc/wifi-guard/wifi.json"}
REMOTE = r"""set -e
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; tar -xf - -C "$t"
install -m 755 "$t/wifi-guard" /usr/local/sbin/wifi-guard
install -m 644 "$t/wifi-guard.service" "$t/wifi-guard.timer" /etc/systemd/system/
install -d -m 700 /etc/wifi-guard; install -m 600 "$t/wifi.json" /etc/wifi-guard/wifi.json; sync
systemctl daemon-reload; systemctl enable --now wifi-guard.timer; systemctl start wifi-guard.service
/usr/local/sbin/wifi-guard --check"""


def log(msg):
    print(f"ara-cable-rescue: {msg}", flush=True)


def run(*cmd, timeout=60, data=None):
    try:
        return subprocess.run(cmd, capture_output=True, input=data, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 255, b"", str(e).encode())


def own_mac():
    return open(f"/sys/class/net/{IFACE}/address").read().strip().lower()


def carrier():
    try:
        return open(f"/sys/class/net/{IFACE}/carrier").read().strip() == "1"
    except OSError:
        return False


def verdict(macs, own):
    """"lan" = someone else is there, "direct" = only the main Pi, "" = nothing heard."""
    others = {m.lower() for m in macs} - {own.lower()}
    return "" if not others else "direct" if others == {MAIN_MAC} else "lan"


def listen(sock, seconds, seen, own):
    """Collect source MACs; returns early on a foreign one or when the cable goes."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and carrier():
        sock.settimeout(1)
        try:
            frame, addr = sock.recvfrom(64)
        except socket.timeout:
            continue
        except OSError:
            time.sleep(1)
            continue
        if addr[2] == socket.PACKET_OUTGOING or len(frame) < 12:
            continue
        seen.add(frame[6:12].hex(":"))
        if verdict(seen, own) == "lan":
            break
    return verdict(seen, own)


def firewall(on):
    """Docker's FORWARD policy is DROP, which blocks NetworkManager's sharing: open this cable only."""
    net = SUBNET + "0/24"
    for rule in (["-i", IFACE, "-s", net, "-j", "ACCEPT"],
                 ["-o", IFACE, "-d", net, "-m", "conntrack", "--ctstate", "RELATED,ESTABLISHED", "-j", "ACCEPT"]):
        while run("iptables", "-w", "-D", "DOCKER-USER", *rule).returncode == 0:
            pass
        if on:
            run("iptables", "-w", "-I", "DOCKER-USER", *rule)


def stop_sharing():
    # delete, not "down": `device connect` would pick the profile again and restart the DHCP server
    run("nmcli", "connection", "delete", PROFILE)
    firewall(False)


def share():
    stop_sharing()
    firewall(True)
    # save no: the profile lives in memory only and never survives a reboot
    run("nmcli", "connection", "add", "save", "no", "type", "ethernet", "ifname", IFACE, "con-name", PROFILE,
        "autoconnect", "no", "ipv4.method", "shared", "ipv4.addresses", SUBNET + "1/24",
        "ipv6.method", "link-local")
    return run("nmcli", "--wait", "30", "connection", "up", PROFILE).returncode == 0


def unshare():
    stop_sharing()
    run("nmcli", "device", "connect", IFACE)        # back to a normal DHCP client


def peer_ip():
    for line in run("ip", "-4", "neigh", "show", "dev", IFACE).stdout.decode().splitlines():
        f = line.split()
        if f and f[0].startswith(SUBNET) and MAIN_MAC in line.lower():
            return f[0]
    return ""


def payload():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, path in PAYLOAD.items():
            t.add(path, arcname=name)
    return buf.getvalue()


def repair(ip):
    """"ok", "refused" (key not trusted there yet) or "failed"."""
    r = run("ssh", "-i", KEY, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={KNOWN}",
            f"{USER}@{ip}", "sudo -n sh -c '" + REMOTE.replace("'", "'\\''") + "'",
            timeout=240, data=payload())
    if r.returncode == 0:
        return "ok"
    return "refused" if b"Permission denied" in r.stderr else "failed"


def session(sock):
    """One cable, from plug to unplug."""
    own, seen = own_mac(), set()
    v = ""
    while carrier() and not v:
        v = listen(sock, LISTEN_S, seen, own)
        if v == "direct":                            # heard only the main Pi: listen once more in full
            v = listen(sock, LISTEN_S, seen, own)
    if v != "direct":
        if v == "lan":
            log("normal network on the cable - doing nothing")
        while carrier():
            time.sleep(2)
        return
    log("direct cable to ara-raspberrypi2 - sharing internet")
    if not share():
        log("could not start sharing")
    state, next_try = "", 0.0
    while carrier():
        if listen(sock, 5, seen, own) == "lan":
            log("another device appeared - no longer sharing")
            break
        ip = peer_ip()
        if ip and state != "ok" and time.monotonic() >= next_try:
            new = repair(ip)
            if new != state:
                log({"ok": "wifi-guard and Wi-Fi settings installed on ara-raspberrypi2",
                     "refused": "ara-raspberrypi2 is online through this cable, but does not trust the rescue "
                                "key yet - finish from bnu-proxmox-linux",
                     "failed": "could not configure ara-raspberrypi2, trying again"}[new])
            state, next_try = new, time.monotonic() + 60
    unshare()
    while carrier():
        time.sleep(2)


def main(argv):
    if argv == ["--stop"]:                          # ExecStopPost: leave nothing behind
        unshare()
        return 0
    stop_sharing()
    while True:
        if carrier():
            # opened per session: ETH_P_ALL, source addresses only (64 bytes of each frame)
            with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(3)) as s:
                s.bind((IFACE, 0))
                session(s)
            log("cable unplugged")
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
