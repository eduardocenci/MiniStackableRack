# mia-proxmox — host-level config

Proxmox host of the mia rack. LAN `192.168.2.20/24` (vmbr0, static; subnet 192.168.2.0/24 since the 2026-09-04 IP-plan cutover), tailnet
`mia-proxmox` (100.86.13.113). PVE node name is still `ply-proxmox`.

| Guest | What | LAN | Notes |
|---|---|---|---|
| VM 100 | `mia-homeassistant` | `192.168.2.21` | 4 GB |
| VM 101 | Win11 (`mia-win11`) | `192.168.2.22` | 4 GB (keep ≥ 4 GB) |
| LXC 102 | `mia-docker` — Docker host for the `senior-*` containers, since 2026-10-29 | `192.168.2.23` (static, **LAN-only**, not on the tailnet) | 4 cores · 3 GB · 40 GB; reach with `devtool.py guest mia 102 "…"`. Folder: [`../docker/mia-docker/`](../docker/mia-docker/README.md) |

No vzdump backup job is configured on this host (checked 2026-10-29).

## Remote power off / on — Wake-on-LAN (verified 2026-12-07)

Desligar e religar o minipc da mia à distância (ligar / desligar / religar,
tempo de desligamento, tempo para voltar, quando cada serviço volta).

### Commands and interfaces

| Action | Interface | Command (from any tailnet machine) |
|---|---|---|
| **Off** (clean: stops the guests, then powers off) | SSH `root@mia-proxmox` (key) via `devtool.py run` | `python scripts/devtool.py run mia-proxmox "setsid nohup sh -c 'sleep 5; systemctl poweroff' >/dev/null 2>&1 </dev/null &"` |
| **On** | Wake-on-LAN magic packet, sent by **mia-raspberrypi** (same LAN, own outlet, stays up) over SSH | `python scripts/devtool.py run mia-raspberrypi "python3 ~/wol.py"` → UDP broadcast `192.168.2.255:9/7` to `b0:41:6f:07:e3:42` |
| **Is it really off?** | LAN ping from the Pi (**not** `tailscale status`: it kept showing `mia-proxmox` `active` for the whole 8 min it was off) | `python scripts/devtool.py run mia-raspberrypi "ping -c3 -W1 192.168.2.20"` |
| **Did it really cold-boot?** | SSH | `cat /proc/sys/kernel/random/boot_id` (changes on every boot) · `journalctl --list-boots` |

- NIC: nic0 `b0:41:6f:07:e3:42`, Realtek r8169 (`Supports Wake-on: pumbg`).
  `systemd/wol-nic0.service` (oneshot `ethtool -s nic0 wol g`) keeps it armed
  across kernel/driver updates; deploy: copy to `/etc/systemd/system/`,
  `systemctl daemon-reload && systemctl enable --now wol-nic0.service`;
  check `ethtool nic0 | grep Wake-on` → `Wake-on: g`. BIOS needed no change.
- Script: [`../../raspberry-pi/mia-raspberrypi/wol.py`](../../raspberry-pi/mia-raspberrypi/wol.py), deployed as `~/wol.py` on the Pi.
- `devtool.py run` does not forward stdin — `"python3 -" < wol.py` sends nothing.
- **The mia GL KVM has no ATX board** — it cannot press the power button.
  WoL is the only remote power-on. BIOS *Ac Loss Control = Always On*: the
  minipc also starts by itself whenever its power comes back after a cut.

### Typical timeline (measured 2026-12-07; guests: HA VM 100, LXC 102 docker, LXC 103 runner — all `onboot: 1`)

**Power off — about 1 min from command to dark**

| t | What |
|---|---|
| 0 s | `systemctl poweroff` |
| +5 s | host services stop; **tailscaled exits → mia-proxmox, HA, docker and runner leave the tailnet** |
| +10 s | `pve-guests` stopall: shutdown of CT 103, CT 102 and VM 100 in parallel |
| +15 s | CT 103 (runner) off |
| +23 s | CT 102 (docker: senior-*, registry) off |
| +42 s | VM 100 (Home Assistant) off — the slowest guest |
| +45 s | all guests stopped |
| +53 s | host journal ends |
| **+59 s** | **no more LAN ping — machine off** |

**Power on — about 2 min from magic packet to everything back**

| t | What |
|---|---|
| 0 s | magic packet from the Pi |
| +18 s | kernel boot (new `boot_id`) |
| +28 s | `wol-nic0.service` re-arms WoL |
| **+37 s** | **answers ping on the LAN** · +39 s tailscale `Running` (SSH via tailnet works) |
| +35 – 42 s | `pve-guests` startall: VM 100 started, CT 102 / CT 103 started |
| +45 s | Docker containers in LXC 102 started (`registry`, `senior-*`); `senior-postgres` healthy |
| +61 s | `senior-waha` WhatsApp session `default` started |
| +64 s | `senior-n8n` ready (`/healthz` 200) |
| +74 s | `senior-agente` / `senior-mcp` servers up |
| **+2 min 03 s** | **Home Assistant `started`** (the last service to be back) |

So a full off → on cycle costs ~1 min to go dark plus ~2 min to have every
service back, besides however long it stays off. On 2026-12-07 it was dark
from 00:09:48Z to 00:17:44Z (UTC) with zero ping answers, then up 37 s after
the packet. Raw ping log: `mia-raspberrypi:~/wol-test-20261207.log`.

### Power outage (falta de energia) — NOT automated yet

As of 2026-12-07 **nothing shuts the minipc down or wakes it up on a power
cut**: the rack nobreak (CyberPower CP1000PFCLCD, ~120 W load, ~21 min runtime
estimate at full charge) is read by `nut-upsd` + `ups-monitor` on
mia-raspberrypi. Since 2026-12-06 **`rack-power`** on the Pi powers the minipc
off at **10 min** on battery (phase 2, through the forced command
`/usr/local/sbin/rack-power-minipc` ← `rack-power/` in this folder) and wakes it
with Wake-on-LAN when the grid returns. mia-proxmox has no NUT client of its own. (The mia NAS
does: DSM UPS client of `nut-upsd`, Safe Mode at low battery —
`../../synology/mia-synology/README.md`.) Before that
the minipc ran on battery until the nobreak was empty and lost power hard; when
power returns, *Always On* still boots it (the backstop). Strategy v1:
[`../../ups/mia-ups/`](../../ups/mia-ups/README.md).

## Tailnet forwards for mia HA (`systemd/`)

**mia HA cannot originate connections to the tailnet** (its Tailscale add-on
provides inbound only — outbound `curl http://100.x…` times out from inside
HA). mia-proxmox sits on both networks, so two socket-activated
`systemd-socket-proxyd` units forward the bnu Frigate go2rtc ports onto the
rack LAN:

| Unit | Listens | Forwards to | Used by |
|---|---|---|---|
| `frigate-birdseye-proxy.socket` | `192.168.2.20:8554` | `bnu-frigate:8554` (RTSP) | mia HA `camera.frigate_birdseye` (generic camera, `rtsp://192.168.2.20:8554/birdseye`) |
| `frigate-birdseye-hls-proxy.socket` | `192.168.2.20:1984` | `bnu-frigate:1984` (go2rtc API/HLS) | LAN clients fetching HLS/MP4 directly |
| `canteiro-rtsp-proxy.socket` | `192.168.2.20:8555` | `bnu-raspberrypi:8555` (`canteiro-hls`, mediamtx RTSP, TCP) | mia HA `camera.canteiro` (generic camera, `rtsp://192.168.2.20:8555/mosaico-tv`) → HomeKit → the Apple TV — since 2026-11-28 |
| `canteiro-tv-proxy.socket` | `192.168.2.20:8888` | `bnu-raspberrypi:8888` (`canteiro-hls`, mediamtx HLS) | the entertainment-room TV playing the ARA canteiro mosaic (`script.canteiro_na_tv`, below) — since 2026-11-28 |

Deploy: copy the `.socket`/`.service` pairs to `/etc/systemd/system/`,
`systemctl daemon-reload && systemctl enable --now '*.socket'`. The proxy
process exits after 5 min idle; the socket re-spawns it on demand.

**Every socket carries `FreeBind=true`** (since 2026-11-28). Without it the
units bind `192.168.2.20` before `vmbr0` has the address at boot and stay
`failed (Result: resources)` — `Cannot assign requested address` — until
someone restarts them: both birdseye sockets were dead from the reboot of
2026-11-26 to 2026-11-28, so the birdseye cast was down too. Check after a
reboot: `python scripts/devtool.py run mia-proxmox "systemctl is-active canteiro-rtsp-proxy.socket canteiro-tv-proxy.socket frigate-birdseye-proxy.socket frigate-birdseye-hls-proxy.socket"`.

## Casting Frigate to the entertainment-room TV

The working path is **mia HA `script.cast_frigate_birdseye`** — it runs
`camera.play_stream` (`camera.frigate_birdseye` → `media_player.qn90f9745`,
the Samsung QN90F's built-in Google Cast receiver). The TV must be on and on
Wi-Fi (off = off the network, see the canteiro section below); stop by
turning the TV off. Full chain:

```
bnu Frigate birdseye (restream, continuous) ─tailnet─▶ mia-proxmox :8554 forward
  ─▶ mia HA generic camera ─HLS :8123─▶ Samsung QN90F cast receiver (192.168.2.81)
```

## ARA canteiro (obra) camera on the Apple TV — HomeKit camera (THE path, decisão Eduardo 2026-11-28)

Eduardo wants the canteiro on the **Apple TV**, not on the Samsung's own Cast
receiver. HA cannot push video to an Apple TV (AirPlay `play_url`, re-tested
2026-11-28 with the canteiro HLS: `/play` accepted, `/playback-info` → 500,
nothing on screen — pyatv 0.18.0, tvOS 26.6, same as 2026-08-26). What works
natively is a **HomeKit camera**: the Apple TV shows the cameras of the Apple
Home it belongs to.

```
canteiro-hls on bnu-raspberrypi :8555 path mosaico-tv (RTSP, H.264 1920×1080 15 fps, no audio)
  ─tailnet─▶ mia-proxmox canteiro-rtsp-proxy :8555
  ─▶ mia HA camera.canteiro (generic camera "Canteiro ARA")
  ─▶ mia HA HomeKit accessory "Canteiro ARA (HomeKit)" (accessory mode, port 21064, video_codec copy)
  ─HomeKit (SRTP on the rack LAN)─▶ Apple TV "Entertainment Room" / iPhone Home app
```

- **Both HA pieces live only in HA storage** (config entries created through
  the config-flow API on 2026-11-28, no YAML): generic camera entry
  `01M8HSXC2VTNWY32W646BC8N7W` (`stream_source rtsp://192.168.2.20:8555/mosaico-tv`,
  `rtsp_transport tcp`) and HomeKit entry `01M8HSYW3X62CMXYW9XQ8C6BVW`
  (`mode: accessory`, `include_entities: [camera.canteiro]`,
  `entity_config.camera.canteiro.video_codec: copy` — the source is already
  H.264, so HA does not transcode).
- **Pairing (once, from an iPhone):** HA → Notifications → *HomeKit Pairing*
  shows the QR and the 8-digit code; Home app → `+` → Add Accessory → scan →
  "Add anyway" (uncertified) → put it in the same Home the Apple TV belongs
  to. The code is also re-shown by reloading the entry
  (`devtool.py ha mia POST /api/config/config_entries/entry/01M8HSYW3X62CMXYW9XQ8C6BVW/reload`)
  while it is unpaired.
- **Watching on the Apple TV:** hold the TV button → Control Center → Home
  (house icon) → cameras → *Canteiro ARA*; or Siri: "show the Canteiro
  camera". It opens picture-in-picture and can go full screen. HA cannot
  force it onto the screen — it is opened from the remote, Siri or the Home
  app.
- The stream is pulled only while someone is watching (HA starts ffmpeg per
  HomeKit session; the forward exits after 5 min idle). No load on ara's
  Starlink: it reads the copy that already exists at bnu.
- Verified 2026-11-28: RTSP `DESCRIBE` through the forward → 200 (H264
  `profile-level-id=644428`); `GET /api/camera_proxy/camera.canteiro` returns
  the mosaic (236 kB JPEG); HomeKit port `192.168.2.21:21064` open, entry
  `loaded`. **Paired from the iPhone and seen playing on the Apple TV the
  same day (Eduardo, 2026-11-28).**
- Check: `python scripts/devtool.py ha mia GET /api/states/camera.canteiro`.
- ⚠ Found in passing: `camera.frigate_birdseye` still has
  `stream_source rtsp://192.168.0.21:8554/birdseye` — an address from before
  the 2026-09-04 IP cutover, so the birdseye camera (and its cast) cannot
  work until that entry points at `rtsp://192.168.2.20:8554/birdseye`. Not
  changed here.

## Casting the ARA canteiro (obra) camera to the TV's own Cast receiver (alternative)

Built first on 2026-11-28, before Eduardo chose the Apple TV; kept because it
is the only path HA can start and stop by itself.
**mia HA `script.canteiro_na_tv`** ("Canteiro na TV", since 2026-11-28) casts
the canteiro mosaic `[fixed lens | PT lens]` + data band — the same picture
the bnu and bg TVs show — to `media_player.qn90f9745`;
`script.canteiro_na_tv_parar` closes the Cast app (the TV stays on). Both
live in the package
[`../homeassistant/mia-homeassistant/packages/canteiro_na_tv.yaml`](../homeassistant/mia-homeassistant/packages/canteiro_na_tv.yaml)
(deployed at `/config/packages/`). Chain:

```
ara canteiro-relay ─tailnet (one Starlink copy per lens)─▶ bnu: canteiro-hls + canteiro-mosaico
  ─▶ canteiro-hls on bnu-raspberrypi :8888 path mosaico-tv (H.264 1920×1080, ~3 Mbps, HLS fMP4)
  ─tailnet─▶ mia-proxmox canteiro-tv-proxy :8888 ─rack LAN─▶ Samsung QN90F cast receiver (192.168.2.81)
```

- URL cast: `http://192.168.2.20:8888/mosaico-tv/index.m3u8?cookieCheck=1`
  (`application/x-mpegURL`, `stream_type: LIVE`, `hlsVideoSegmentFormat: fmp4`)
  — identical to bnu's, through this host's forward. Why HLS and why
  `mosaico-tv`: [`../../raspberry-pi/bnu-raspberrypi/docker/go2rtc/README.md`](../../raspberry-pi/bnu-raspberrypi/docker/go2rtc/README.md).
- A mia viewer adds **no** load on ara's Starlink — the TV reads the copy
  that already exists at bnu (~3 Mbps of bnu upload while it plays).
- Run it: HA → Scripts → *Canteiro na TV*, or
  `python scripts/devtool.py ha mia POST /api/services/script/turn_on '{"entity_id":"script.canteiro_na_tv"}'`.
- Test the forward without the TV:
  `python scripts/devtool.py run mia-raspberrypi "curl -s 'http://192.168.2.20:8888/mosaico-tv/index.m3u8?cookieCheck=1'"`
  (verified 2026-11-28: playlist 200, a 4 s segment of 1.5 MB in 1.1 s).
- ⚠ **Not yet seen on the TV (2026-11-28).** The QN90F was not on the network:
  UniFi last saw its Wi-Fi MAC `80:0d:3f:8c:2f:1c` on 2026-09-02 (before the
  09-04 IP cutover), nothing answers on `192.168.2.81`, no `:8009` Cast port
  on the whole /24, and `media_player.qn90f9745` is `unavailable` — while the
  HS300 outlet "TV 75" drew 250 W, i.e. the set was on, just offline. Put the
  TV back on Wi-Fi `Cenci` (Settings → Connection → Network); the first cast
  may show Samsung's one-time *Allow* prompt (bg needed it: the receiver
  answers `USER_PENDING_AUTHORIZATION` until accepted). The same applies to
  `script.cast_frigate_birdseye`. When the TV is off it leaves the network —
  casting does not wake it.
- No auto-resume automation here (bnu has
  `automation.canteiro_na_tv_retomar_apos_travar` for a TV left on 24 h);
  rerun the script if the picture stalls after a `canteiro-hls` restart.

## The AirPlay attempt (`cast-birdseye.sh`)

`cast-birdseye.sh` (deployed at `/usr/local/bin/cast-birdseye`) is the
**AirPlay attempt at the Apple TV — currently non-functional**: pyatv 0.18
`play_url` is broken against tvOS 26.6 (AirPlay /play accepted, no playback
session, `/playback-info` → 500; reproduced with Apple's reference HLS
stream). pyatv lives in `/opt/pyatv-venv`. Revisit when pyatv gains AirPlay 2
video. The Apple TV ("Entertainment Room", 192.168.2.80, pairing mandatory)
remains paired with mia HA; its AirPlay credential lives in HA's
`core.config_entries` and is read at runtime by the script, never stored.
