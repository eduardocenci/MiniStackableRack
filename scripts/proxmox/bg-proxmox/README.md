# bg-proxmox — host-level config

Proxmox host of the bg rack (Bento Gonçalves). LAN `192.168.0.120/24`
(vmbr0, static, gateway Claro HUMAX `192.168.0.1`), tailnet `bg-proxmox`
(100.93.109.40). Guests: VM 100 `bg-homeassistant` (LAN `192.168.0.115`),
VM 101 ubuntu, VM 103 Win11, LXC 102 plex. Firewall: `pve-firewall` disabled.

**UDR cutover (planned, `scripts/unifi/bg-udr/`):** bg moves to `10.1.3.0/24`
and this host to `10.1.3.20`, already staged on vmbr0 as a second address
(21/12/2026). `proxmox-cutover.sh` rewrites the bind address of both units
below (`192.168.0.120` → `10.1.3.20`); copy the new files back here
afterwards, and the bg HA package (`10.1.3.20:1984`, TV `10.1.3.80`) too.

## Tailnet forwards for the bg LAN (`systemd/`)

bg-homeassistant and the bg TV cannot originate connections to the tailnet,
so bg-proxmox — on both networks — re-serves the two bnu services they need
on its LAN address:

| Unit | Listens | Forwards to | Used by |
|---|---|---|---|
| `waha-proxy.service` (socat, always on) | `192.168.0.120:3001` | bnu-proxmox `100.113.204.100:3001` → WAHA | bg HA `rest_command.send_whatsapp_bg` (`packages/whatsapp.yaml`) |
| `canteiro-tv-proxy.socket` (socket-activated `systemd-socket-proxyd`) | `192.168.0.120:1984` | bnu-raspberrypi go2rtc `100.91.64.62:1984` | bg HA `script.canteiro_na_tv` → the TV fetches `http://192.168.0.120:1984/api/stream.mp4?src=canteiro_mosaico_tv` |

The unit files here match the live host (`md5sum`, 21/12/2026). Deploy: copy
them to `/etc/systemd/system/`, `systemctl daemon-reload`, then `systemctl
enable --now waha-proxy.service canteiro-tv-proxy.socket`. The canteiro proxy process exits after 5 min idle
and the socket re-spawns it on the next connection; `FreeBind=true` lets the
socket bind before vmbr0 has its address at boot.

The forward exposes bnu's whole go2rtc API on the bg LAN — unauthenticated,
the same LAN + tailnet trust it already has at bnu (and that mia-proxmox
grants bnu Frigate's go2rtc).

## Canteiro na TV (bg)

On-demand cast of the ARA canteiro camera to the living-room TV, twin of
bnu's — see `../homeassistant/bg-homeassistant/packages/canteiro_na_tv.yaml`
for the chain and the start/stop webhook bookmarks (`BG_TV_WEBHOOK_ON/OFF`
in the repo-root `.env`). That file is the live one as found on 21/12/2026;
its header comment still says "HEVC passthrough", but the URL it casts is the
mosaic described below.

- **Never pull from ara here.** bg reads bnu's go2rtc, which already holds the
  single Starlink copy; while the bg TV plays, bnu's WAN upload carries one
  extra copy of the cast stream. Since the evening of 2026-11-14 that is the
  two-lens mosaic `canteiro_mosaico_tv` (H.264 1920×540, composed at bnu):
  ~1.2 Mbps, measured through this forward 2026-11-15 (HTTP 200, 3.0 MB in
  20 s, first byte at 0.2 s). Earlier that day it was the 2560×720
  `canteiro_mosaico` (~3 Mbps; Samsung Cast receivers stay idle on it), and
  before, the PT lens alone (`src=canteiro`, HEVC, ~2 Mbps, 2026-10-29).
  bnu→bg tailnet path is direct (no DERP).
- **Progressive only, for now.** On the bnu TV the progressive
  `stream.mp4?src=canteiro_mosaico_tv` rebuffers every 5-10 s, so bnu casts
  the same picture as mediamtx HLS (`:8888/mosaico-tv/index.m3u8?cookieCheck=1`
  on canteiro-hls). This host forwards only go2rtc's `:1984`, so the bg TV
  cannot use that HLS URL until a `:8888` forward exists here.
- **The first cast needs a one-time "Permitir" on the TV.** The Samsung
  receiver answers HA's launch with `USER_PENDING_AUTHORIZATION` and shows an
  allow/deny prompt; until someone accepts it with the remote, every cast
  times out after 30 s in HA (how to diagnose it is in `REMOTE_ACCESS.md` →
  *BG site specifics*). Accepted 2026-10-29; expect the prompt again after a
  TV reset or if HA's IP changes — which the UDR cutover does.
- **Verified 2026-10-29:** start link → Default Media Receiver, ~15 s
  buffering (keyframe wait), then `playing` with the position advancing in
  real time; bnu go2rtc showed bg-proxmox as one extra `mp4` consumer and
  still one ara producer. Stop link → `media_stop`, the TV's Cast entity back
  to `off` and the consumer gone. That was the HEVC `src=canteiro`; no
  mosaic URL has been seen on this TV yet.
- TV: Samsung QN50Q7FAAGXZD (2025, Tizen, **Wi-Fi**, MAC `28:07:08:02:db:c1`)
  at `192.168.0.111` (DHCP on the HUMAX; fixed `10.1.3.80` on the UDR after
  the cutover). HA entities:
  `media_player.50_qled` (Cast — the one to use), `media_player.50_qled_2`
  (DLNA — Samsung's DMR drops endless live streams, dead end),
  `media_player.tv_sala_qn50q7faagxzd` (samsungtv, power/source).
