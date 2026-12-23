# bg — every `192.168.0.x` to move at the UDR cutover

Inventory taken on 21/12/2026 before the cutover, after the backup below. Every
place on bg that holds an old LAN address, with its new value. Claude works
through this list after Eduardo says "bg cutover done" (README step F).

## Result (cutover 22/12/2026, evening)

| Item | Status |
|---|---|
| `zha` | **Done.** Options flow *Reconfigure → choose_serial_port → recommended*: it compared the radio with the last backup and finished `reconfigure_successful` after ~10 min (the SLZB was on Wi-Fi, pings up to 1.1 s). Stored path `socket://10.1.3.12:6638`. Zigbee network on **channel 20**, PAN `FD9C`. *Porta Sala* and *Válvula Registro Água Geral* unavailable right after, until their next report. |
| `smlight` | **Followed by itself** to `10.1.3.12` (after a *Reiniciar core* from HA). |
| `samsungtv` | **Followed by itself** to the TV's DHCP address (`.163`); moves to `.80` when the TV next reconnects. |
| `dlna_dmr` | Stored URL still `.111`; at runtime it already talks to the TV's new address (SSDP). Check after the TV is on `.80`. |
| `esphome` | **Open:** the Apollo TEMP-1 (`90:e5:b1:5f:a9:50`) had not joined the UDR's Wi-Fi by 22/12 22:30. It needs power-cycling on site; then mDNS updates the entry. |
| `iphonedetect` ×3 | **Done** with the *reconfigure* flow (`source: reconfigure`; the options flow only has `consider_home`): Duda `.40`, Jorge `.41`, Silvana `.42`. Jorge's and Silvana's iPhones still held their HUMAX leases (`192.168.0.125/126`) on 22/12: they move when the phone rejoins the Wi-Fi. Duda's iPhone has no reservation until it joins once. |
| `upnp` | **Deleted** 22/12/2026 (Eduardo's OK): the HUMAX in bridge has no IGD. The UniFi Network integration is not added yet. |
| Packages | **Done**: both files deployed from the repo, `check_config` valid, `rest_command`/`script` reloaded; from HA, `10.1.3.20:3001` answers 401 (WAHA wants its key) and `:1984` 200. |
| NetAlertX | **Done**: `SCAN_SUBNETS` → `10.1.3.0/24` (needs `sudo`: the file belongs to uid 20211). Copy of the old file: `/config/netalertx-app.conf.pre-udr`. |
| Tailscale add-on | **Restarted** (`hassio.addon_restart a0d7b954_tailscale`): after HA moved to `.21`, HA answered ping on the tailnet but no TCP (port 8123 and 22) until the restart. |
| bg-proxmox | **Done** by the cutover script; units copied back to `scripts/proxmox/bg-proxmox/systemd/`. |

## Backup

- **Full HA backup `pre-udr-cutover-2026-12-21`**, file `/backup/bb082c30.tar` on the HA VM
  (6.6 MB, 21/12/2026 18:18 BRT).
  - HA 2026.11.3.
  - Add-ons: Tailscale, Get, File editor, NetAlertX, SSH.
  - Folders: share, local apps, ssl, media.
- **Restore** in HA: *Configurações → Sistema → Backups*.

## Home Assistant config entries (`.storage/core.config_entries`)

| Integration | Entry title | Entry id | Field | Old | New | How |
|---|---|---|---|---|---|---|
| `zha` | SLZB-06 | `01KD3V01SH1QY5CZAAWN5PWRAV` | `data.device.path` | `socket://192.168.0.116:6638` | `socket://10.1.3.12:6638` | ZHA → ⋮ → *Reconfigure* → re-configure the current radio → new path. **Manual**: ZHA does not follow the SLZB's IP by itself. If the flow refuses, stop HA and edit the entry. |
| `smlight` | SLZB-06 | `01KD3V3FA2AV4DP1TCNMH3G8Z6` | `data.host` | `192.168.0.116` | `10.1.3.12` | Zeroconf usually updates it. If not, *Reconfigure*. |
| `samsungtv` | 50" QLED (QN50Q7FAAGXZD) | `01KD3V779QNE7CDG3JDXVXFCP9` | `data.host`, `data.ssdp_rendering_control_location` | `192.168.0.111` | `10.1.3.80` | SSDP updates it when the TV is on. Check. |
| `dlna_dmr` | 50" QLED | `01KD3V84EAZ6WHVH6BBFTZYC1G` | `data.url` | `http://192.168.0.111:9197/dmr` | `http://10.1.3.80:9197/dmr` | SSDP updates it. Check. |
| `esphome` | Apollo TEMP-1 5fa950 | `01KD4A6XK8TVSVECNVHJ9ZXP89` | `data.host` | `192.168.0.117` | `10.1.3.71` | mDNS updates it. Check. |
| `iphonedetect` | Duda | `01KD47B30JEC6CRPRYK9A94EXN` | `options.ip_address` | `192.168.0.48` | `10.1.3.40` | *Configurar* (options flow). **Manual.** |
| `iphonedetect` | Jorge | `01KD47CEBKQ4ZZEP5WHRQZWH5C` | `options.ip_address` | `192.168.0.126` | `10.1.3.41` | **Manual**, same way. |
| `iphonedetect` | Silvana | `01KD47DCFQTF3DM5N7P5Z7FV5R` | `options.ip_address` | `192.168.0.125` | `10.1.3.42` | **Manual**, same way. |
| `upnp` | Broadcom 7145 | `01KD3V8Y600WSMH664HTY62AJZ` | `data.host` | `192.168.0.1` | — | **Delete** the entry: in bridge mode the HUMAX has no IGD. Add the **UniFi Network** integration instead (`BG_UNIFI_*`). |

Device registry `configuration_url` values (the "Visit" links) for SLZB-06 and
Apollo follow their config entries.

## Home Assistant YAML (`/homeassistant/packages/`, both now in the repo)

| File | Line | Old | New |
|---|---|---|---|
| `bg-homeassistant/packages/whatsapp.yaml` | `url:` | `http://192.168.0.120:3001/api/sendText` | `http://10.1.3.20:3001/api/sendText` |
| `bg-homeassistant/packages/canteiro_na_tv.yaml` | 5, 6, 34 | `192.168.0.120:1984`; TV `192.168.0.111` | `10.1.3.20:1984`; TV `10.1.3.80` |

`canteiro_na_tv.yaml` was live only, not in the repo. It was copied in as found
on 21/12/2026, before any change.

## Add-ons

| Add-on | File | Old | New |
|---|---|---|---|
| NetAlertX | `/addon_configs/db21ed7f_netalertx_fa/config/app.conf`, `SCAN_SUBNETS` | `'192.168.0.0/24 --interface=enp6s18'` | `'10.1.3.0/24 --interface=enp6s18'`, then restart the add-on. Its device list relearns by itself. |

## bg-proxmox (the cutover script does these)

| What | Old | New |
|---|---|---|
| `vmbr0` address and gateway, `/etc/hosts`, DNS backup | `192.168.0.120`, gw `.1` | `10.1.3.20`, gw `10.1.3.1` |
| `waha-proxy.service` (socat, WhatsApp :3001 → bnu WAHA) | `bind=192.168.0.120` | `bind=10.1.3.20` |
| `canteiro-tv-proxy.socket` (:1984 → bnu go2rtc, canteiro on the TV) | `ListenStream=192.168.0.120:1984` | `ListenStream=10.1.3.20:1984` |

The units are now kept in `scripts/proxmox/bg-proxmox/systemd/`. `/etc/issue`
shows the old URL until the next boot (Proxmox rewrites it).

## Other bg devices (no config to change; they renew by DHCP after their reservation)

Pi `.10`, GL KVM `.11`, SLZB-06 `.12`, VMs/LXCs `.21–.25`, desktop `.30`,
Daikin `.70`, TV `.80`: see the fixed IP list in `README.md`.

## Not affected

- No HA integration or add-on uses the Tailscale subnet routes.
- bg advertises no subnet route today (`tailscale status --json`, 21/12/2026).
