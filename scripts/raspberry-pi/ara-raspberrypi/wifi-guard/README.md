# wifi-guard — puts the obra Wi-Fi profile back when it is lost, and reconnects a dead link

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
`sudo wifi-guard --check` only reports (exit 1 = would restore or reconnect).

## Dead link — "conectado" no Wi-Fi mas sem tráfego (since 2026-12-21)

**What happened.** On 20/12/2026 03:02 the Starlink router did its nightly restart and
`ara-raspberrypi2` rejoined on the 2.4 GHz BSSID (`…:26:fc:6c`) instead of its usual 5 GHz one
(`…:36:fc:6c`). From 03:14 nothing but ping got through: the router's DNS, its gRPC API, the camera
RTSP, the internet and Tailscale all timed out, while ping to the router and the cameras and the
DHCP renewals every 15 min still worked. NetworkManager kept saying *connected*, so nothing
reconnected: the obra was dark for **27 h** (no cameras, no alerts, no nobreak warnings, no
timelapse) — sem câmeras, sem alertas de caminhão, sem aviso de falta de energia. The Starlink app
listed the Pi as connected all along, and a "Reboot Router" from the app at ~09:28 left no trace on
the Pi. The next nightly router restart (21/12 03:30) dropped the link; the Pi rejoined on 5 GHz
and everything came back within a minute. Why only ping passed is not known (Pi Wi-Fi firmware or
router); the evidence is in `~/claude-workspace/ara2-rescue/` on bnu-proxmox-linux.

**The rule.** Every run, while wlan0 is connected: open TCP connections to the gateway (ports 53
and 80 — the Starlink router answers both) and to `1.1.1.1`, `8.8.8.8`, `9.9.9.9` on 443. A
connection *or a refusal* means the path works. **Ping is not used**: it kept working through
the whole outage.

| Router | Internet | Verdict |
|---|---|---|
| answers | any | link ok (satellite outage alone is not fixed by reconnecting the Wi-Fi) |
| silent | answers | link ok |
| silent | silent, 3 runs in a row (~6 min) | **dead link** → `nmcli connection up` of the active profile (a fresh association), then `nmcli device set wlan0 autoconnect yes` — never `device disconnect`, which blocks autoconnect |

If a reconnect does not cure it, the next one waits 10, 20, 40, then 60 min; the count resets when
the link works again. Not connected at all = left to NetworkManager's own autoconnect.

**Record.** `/var/lib/wifi-guard/eventos.jsonl` (persistent; the journal is in RAM and a reboot
loses it): `link_dead` (each failed run before a reconnect), `bounce` (`n`, `up`), `link_ok` (the
episode ended). State between runs: `/run/wifi-guard/link.json`.

```bash
ssh eduardocenci@ara-raspberrypi2 'sudo wifi-guard --check; cat /var/lib/wifi-guard/eventos.jsonl 2>/dev/null | tail'
```
