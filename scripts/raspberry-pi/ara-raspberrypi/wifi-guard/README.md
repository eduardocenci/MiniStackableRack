# wifi-guard — puts the obra Wi-Fi profile back when it is lost

On 2026-09-21 10:34 the first canteiro Pi restarted and both files in `/etc/netplan` (where
NetworkManager keeps its profiles) came out with 0 bytes. It ran on until at least 23/09 with no
Wi-Fi settings — "network is unreachable" in every container log — and was declared dead. Found on
the bench on 2026-12-20. Why the files were written empty is not known.

`wifi-guard.timer` runs at boot and every 2 min: if no saved profile has the site SSID **and** a
password, it writes one and connects. A profile that exists is never touched. Settings: golden copy
`/etc/wifi-guard/wifi.json` (root, 0600), else the Imager seed `/boot/firmware/network-config`.
The password is never printed.

| File | Live copy |
|---|---|
| `wifi_guard.py` | `/usr/local/sbin/wifi-guard` (755) |
| `wifi-guard.service`, `wifi-guard.timer` | `/etc/systemd/system/` |

First install: `sudo wifi-guard --init`, then `sudo systemctl enable --now wifi-guard.timer`.
`sudo wifi-guard --check` only reports (exit 1 = would restore).
