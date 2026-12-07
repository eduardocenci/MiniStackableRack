#!/usr/bin/env python3
"""Wake-on-LAN: switch on a powered-off machine on the mia rack LAN.

Run on mia-raspberrypi (same LAN 192.168.2.0/24, own outlet on the rack strip,
stays up when the minipc is off):

    python3 wol.py                 # wakes mia-proxmox (default MAC)
    python3 wol.py b0:41:6f:07:e3:42

Deployed as ~/wol.py on the Pi (since 2026-12-07), so from any tailnet machine:

    python scripts/devtool.py run mia-raspberrypi "python3 ~/wol.py"

(`devtool.py run` does not forward stdin — piping this file into
`python3 -` hangs until the 120 s timeout and sends nothing.)
Verified 2026-12-07: packet 00:17:12Z → kernel up 00:17:30Z → ping 00:17:49Z.

Sends the magic packet (6 x 0xFF + 16 x MAC) as UDP broadcast to ports 9 and 7,
three times. Stdlib only — no wakeonlan/etherwake package needed.
"""
import socket
import sys
import time

MIA_PROXMOX_MAC = "b0:41:6f:07:e3:42"  # nic0 (Realtek r8169), behind vmbr0 192.168.2.20
BROADCAST = "192.168.2.255"


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise SystemExit(f"bad MAC: {mac}")
    return b"\xff" * 6 + raw * 16


def main() -> None:
    mac = sys.argv[1] if len(sys.argv) > 1 else MIA_PROXMOX_MAC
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
