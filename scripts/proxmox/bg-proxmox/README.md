# bg-proxmox

Host-level config of the bg Proxmox mini PC (LAN `192.168.0.120`, `10.1.3.20` after the UDR cutover — `scripts/unifi/bg-udr/`).

| Unit | What |
|---|---|
| `systemd/waha-proxy.service` | socat on the LAN :3001 → bnu WAHA over the tailnet (`100.113.204.100:3001`): bg HA sends WhatsApp through it (`bg-homeassistant/packages/whatsapp.yaml`) |
| `systemd/canteiro-tv-proxy.socket` + `.service` | LAN :1984 → bnu-raspberrypi go2rtc (`100.91.64.62:1984`), socket-activated: the bg TV cannot reach the tailnet, so `canteiro_na_tv.yaml` casts the canteiro camera from here |

Copied from the live host on 21/12/2026 (they existed only there). The UDR cutover rewrites their bind address (`proxmox-cutover.sh`); copy the new files back here afterwards.
