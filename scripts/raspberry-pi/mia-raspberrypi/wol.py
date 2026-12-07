#!/usr/bin/env python3
"""Wake-on-LAN: switch on a powered-off machine on the mia rack LAN.

Run on mia-raspberrypi (same LAN 192.168.2.0/24, own outlet on the rack strip,
stays up when the minipc is off):

    python3 wol.py                 # wakes mia-proxmox (default)
    python3 wol.py nas             # wakes mia-nas-ds918plus (LAN 2)
    python3 wol.py b0:41:6f:07:e3:42

Deployed as ~/wol.py on the Pi (since 2026-12-07), so from any tailnet machine:

    python scripts/devtool.py run mia-raspberrypi "python3 ~/wol.py"

(`devtool.py run` does not forward stdin — piping this file into
`python3 -` hangs until the 120 s timeout and sends nothing.)
Verified 2026-12-07: minipc packet 00:17:12Z → kernel 00:17:30Z → ping 00:17:49Z;
NAS packet 00:43:14Z → kernel 00:43:27Z → ping 00:45:41Z.

Sends the magic packet (6 x 0xFF + 16 x MAC) as UDP broadcast to ports 9 and 7,
three times. Stdlib only — no wakeonlan/etherwake package needed.
"""
import socket
import sys
import time

TARGETS = {
    "proxmox": "b0:41:6f:07:e3:42",  # mia-proxmox nic0 (Realtek r8169), vmbr0 192.168.2.20
    "nas": "00:11:32:94:c2:48",      # mia-nas-ds918plus LAN 2 / eth1 (Intel igb), 192.168.2.15
}
BROADCAST = "192.168.2.255"


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise SystemExit(f"bad MAC: {mac}")
    return b"\xff" * 6 + raw * 16


def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else "proxmox"
    mac = TARGETS.get(arg, arg)
    pkt = magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            for port in (9, 7):
                s.sendto(pkt, (BROADCAST, port))
            time.sleep(0.2)
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} magic packet sent to {mac} via {BROADCAST}")


if __name__ == "__main__":
    main()
