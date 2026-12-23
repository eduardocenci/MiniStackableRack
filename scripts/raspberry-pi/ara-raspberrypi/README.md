# ara-raspberrypi2 — canteiro Pi (House Hangar, Araquari SC)

The "computadorzinho" installed in the site shed (barracão) at the ARA build,
powered up together with the Starlink kit and the Intelbras camera on
2026-08-18 (home-ara DOC-2026-197/200). **ara is a home build, not a rack
site**, but since 2026-08-26 it IS a dashboard site: registered in
`globalnet/architecture.yaml` as `home: true` (nodes `ara_rpi`/`ara_nto` +
camera/router probes; `make fleet` audits this Pi like the rack ones —
decisão Eduardo). Since 2026-08-29 **every service here is a Docker
container** (netoverview + the ones in [`docker/`](docker/)). Only
netoverview self-updates via the 5-min pull cron with prune (see
[`../README.md`](../README.md)) — the other four are local builds or
pinned images, updated deliberately.

**Replacement unit since 2026-09-28.** The original Pi (8 GB, 58 GB SD)
went offline ~2026-09-21 and was declared dead — wrongly: on 2026-12-20 its hardware
tested healthy; a restart had left its Wi-Fi profiles empty ([`wifi-guard/`](wifi-guard/)). A second Pi 4 was flashed
and staged on the **mia** LAN with this whole folder deployed, credentials
included. Its containers stay dormant until [`site-gate/`](site-gate/)
sees the ara LAN, so on site it is plug and play: power, Wi-Fi, and
everything comes up. **The old unit is now the spare** (Pi reserva,
backup): powered on the ara LAN next to this one, with its containers stopped until
this one fails ([`standby/`](standby/)). Never start its containers by hand while this
one works: two relays mean two main-stream pulls, more than the Starlink uplink
carries. [`cable-rescue/`](cable-rescue/): an Ethernet cable between the two repairs
this one.

**Not on the spare yet:** camera 2 (its key, `ARA_CANTEIRO_CAM2_KEY`, is missing from
the root `.env`, so its four streams are left out of the spare's `mediamtx.yml`: a
placeholder key would lock the camera) and the `canteiro-enquadra` key.

| Fact | Value |
|---|---|
| Hardware | Raspberry Pi 4 Model B Rev 1.5, **4 GB** RAM, **32 GB** SD. OS hostname `ara-raspberrypi2`; wlan0 `88:a2:9e:3c:7b:9e`, eth0 `88:a2:9e:3c:7b:9d` |
| OS | Raspberry Pi OS (Debian 13 trixie), aarch64, desktop image (LightDM). Docker 29.8 / Compose v5.5, Tailscale 1.102 |
| Network | Wi-Fi `wlan0` on the house LAN `192.168.1.0/24` (Starlink router `192.168.1.1`, DHCP). NetworkManager profile `netplan-wlan0-Cenci_starlink`, written by Imager |
| Tailnet | `ara-raspberrypi2` (100.65.218.33), joined 2026-09-29 as a new node. The first unit, now the spare, is `ara-raspberrypi` (100.66.255.82). The bnu consumers reach whichever works through [`canteiro-forwarder`](../bnu-raspberrypi/docker/canteiro-forwarder/). Two consumers hardcode the IP because MagicDNS doesn't resolve inside their containers: bnu `canteiro-watchdog` (`ARA_HOST`) and HA `frigate_whatsapp.py`. The rest use the name |
| SSH | `ssh eduardocenci@ara-raspberrypi2`, **key only**. Imager's public-key mode sets `PasswordAuthentication no`, so the `RASPBERRYPI_PW` fallback does not work over SSH here. Sudo is passwordless |
| Site gate | [`site-gate/`](site-gate/): the containers start only once the Pi sees the ara LAN |

## LAN devices at ara (reachable only through this Pi)

| Device | Address | Notes |
|---|---|---|
| Intelbras iM9+ Full Color ("iM9 M Full Color-9411", model iM9-M) | `192.168.1.56` | Dual-lens site camera: RTSP channel 1 = **PT lens** (motorized, auto-tracking; parked at its rest position looking RIGHT — nothing automated moves it since 2026-11-14, [`ptz/`](ptz/) is a manual tool), channel 2 = **fixed lens** (re-aimed by Eduardo on 2026-11-14 to look LEFT, to the street, so the two lenses side by side give an "almost 180°" view — the mosaic `[fixed | PT]` is the view everywhere; its 640×480 substream is relayed as `canteiro-alt-sub` → bnu Frigate camera `canteiro_fixa` detect; its HEVC main as `canteiro-alt` → bnu `canteiro-hls` path `canteiro-fixa` → that camera's record since 2026-11-05 and the left half of the live mosaic — two main streams 24/7 over the uplink, measured, see `REMOTE_ACCESS.md` "Canteiro uplink"). RTSP always on at `:554` (Digest, user `admin`, password = the **Device Password** set in the Mibo app, `.env` `ARA_CANTEIRO_CAM_KEY`). ONVIF on `:80`. DHCP lease — pin a reservation in the Starlink app if it drifts. |
| Starlink router | `192.168.1.1` | House LAN gateway. Local gRPC `:9000` (client names — [`starlink-names/`](starlink-names/)) |
| Starlink dish | `192.168.100.1` | Behind the router. Local gRPC `:9200` (no auth): live throughput, latency, power draw, obstruction — relayed to the tailnet as `ara-raspberrypi2:9200` by [`docker/starlink-proxy/`](docker/starlink-proxy/) |

### iM9 ONVIF event/stream facts (probed live 2026-08-26, fw 2.800.00IB00N.0.R)

- **ONVIF events work**: `WSPullPointSupport=true`, `CreatePullPointSubscription`
  + `PullMessages` deliver notifications (WS-UsernameToken auth, same pattern
  as [`ptz/canteiro-ptz.py`](ptz/canteiro-ptz.py)).
- Topic set is **motion-only**: `VideoSource/MotionAlarm` (per-lens
  `Source=VideoSource000/001`, `State=true/false`), `RuleEngine/TamperDetector/
  Tamper`, `VideoSource/GlobalSceneChange`, `DigitalInput`, media-config
  changes. **No person/vehicle topics** — the human detection behind
  auto-tracking is not exposed locally (Imou cloud/Mibo app only, like the
  PTZ presets; CGI stays 401). Object classification therefore has to happen
  on our side (e.g. bnu Frigate) from the relayed stream.
- Every lens has a **640×480 H264 substream**: `subtype=1` in the RTSP path
  (`rtsp://192.168.1.56:554/cam/realmonitor?channel=<1|2>&subtype=1`) —
  cheap detect feed. Channel 1's is relayed as `canteiro-sub` and feeds the
  bnu Frigate object detection (person/vehicle) — see
  [`docker/canteiro-relay/`](docker/canteiro-relay/).
- **OSD/watermark** — the top-left **"intelbras" corner logo is NOT removable
  at the camera on any interface** (fully probed 2026-08-26):
  - ONVIF media service reports `OSD="true"` but exposes only ONE OSD object,
    `OSDTIME` (bottom-left date/time; movable/removable via `SetOSD`/`DeleteOSD`
    — **don't**, it is the ground-truth stamp the timelapse relies on).
    `GetOSDOptions` is `Image="0"`, text-only.
  - **RPC2 authenticates where the HTTP CGI is 401-locked** — the reusable win
    here. `configManager.cgi` returns 401, but the Dahua/Intelbras **RPC2** JSON
    API works with the device password (`admin` + `ARA_CANTEIRO_CAM_KEY`):
    `POST http://192.168.1.56/RPC2_Login` `global.login` → challenge/response
    (`h1=MD5(user:realm:pass)`, `h2=MD5(user:random:h1)`, both UPPER) → then
    `configManager.getConfig`/`setConfig` on `http://192.168.1.56/RPC2`. This is
    the S.I.M. Next / DMSS backend, scriptable — **use it for any future
    camera-config change** (auth pattern mirrors [`ptz/canteiro-ptz.py`](ptz/canteiro-ptz.py)).
  - Even over RPC2 the **logo is not a config object**: `VideoWidget` (both
    channels) carries only `TimeTitle` (on) + `ChannelTitle`/`CustomTitle`/
    `Covers` (all `EncodeBlend=false`/empty); every candidate name (`Logo`,
    `Watermark`, `VideoWatermark`, `ChannelLogo`, …) returns `result:false`.
    It is firmware-burned branding (`magicBox`: Vendor=IntelBras, type iM9-M,
    fw 2.800.00IB00N.0.R). The Mibo app has no watermark toggle either
    (confirmed by Eduardo 2026-08-26).
  - **Only real removal path = pixel-level on our own frames.** The timelapse
    capture already re-encodes to JPEG, so `-vf delogo=x=8:y=38:w=350:h=82`
    drops the logo (leaves a small blur smudge over the roof corner). The live
    relay is copy-only (no re-encode on this Pi) → live TV + bnu Frigate
    recordings keep the logo unless the whole stream is re-encoded. A privacy
    `Cover` written via RPC2 `setConfig` would blank the corner everywhere, but
    as a black box over real scene pixels.

## Services

| Service | What it does |
|---|---|
| [`docker/canteiro-relay/`](docker/canteiro-relay/) | mediamtx container (pinned 1.20.1): pulls the iM9 camera streams and re-serves them on the tailnet at `rtsp://ara-raspberrypi2:8554/canteiro` (+ `canteiro-alt`, `canteiro-sub`). Tailnet consumers, all on bnu-raspberrypi: `canteiro-hls` (the two HEVC mains) and go2rtc (the two substreams), which fan out to the bnu Frigate NVR (recording + person/vehicle detection of the obra since 2026-08-26) and, as the mosaic `[fixed lens | PT lens]` since 2026-11-14, to the TV and the browser `/live` page. **Single upstream for everything at bnu** — pause the bnu `canteiro-watchdog` container before any restart longer than a blip |
| [`canteiro-relay-vigia/`](canteiro-relay-vigia/) | systemd unit (2026-11-26): reads the relay's API every 5 s and RECORDS every camera stream whose VIDEO stopped while its audio goes on (`MODE=shadow` since 2026-11-27: reopening the session did not bring the video back; the mosaic shows the lens' substream meanwhile) — the minutes of "SEM SINAL" of one lens of the mosaic that no hop could see (no timeout anywhere). Since 2026-11-27 also the long-term record of the camera at the source: a line a minute (rate of each stream, ping and Wi-Fi of the camera) and a line per event, with the 2 min before every stall, in `/var/lib/canteiro-relay-vigia/{amostras,eventos}-YYYY-MM.jsonl`; `canteiro-camera-saude.py` there joins it with the mosaic's own events into a daily report |
| [`canteiro-quadros/`](canteiro-quadros/) | systemd template unit (2026-12-01), enabled as `@ara` here and `@bnu` on bnu-raspberrypi: one video-only `ffmpeg -c copy` reader per canteiro stream (all 8) timestamps every frame on arrival — frames lost, stutters > 0.5/1/2 s, simultaneous stutters across streams — a line a minute in `/var/lib/canteiro-quadros/quadros-YYYY-MM.jsonl`. The two ends diff directly: on both = camera / site Wi-Fi, only at bnu = the Starlink + Tailscale path; `canteiro-quadros-relatorio.py` gives antes × depois (e.g. a Starlink plan change) |
| [`wifi-guard/`](wifi-guard/) | systemd timer (boot + every 2 min; on this Pi since 2026-12-21): restores the obra Wi-Fi profile if it is lost, and **reconnects a dead link** — Wi-Fi "connected" but no TCP answer from the router nor the internet for ~6 min (the 27 h outage of 20–21/12/2026, when only ping got through). Record: `/var/lib/wifi-guard/eventos.jsonl` |
| netoverview (Docker) | LAN discovery/ARP monitor of the house LAN `192.168.1.0/24` · web UI `http://ara-raspberrypi2:5000` · standard fleet compose (`netoverview/netoverview_docker/docker-compose.yml` → `~/netoverview/`), self-updates via the 5-min pull cron · its `/api/presence` feeds the daily 20:00 obra-presence WhatsApp report ([`../bnu-raspberrypi/canteiro-presenca/`](../bnu-raspberrypi/canteiro-presenca/)) |
| [`timelapse/`](timelapse/) | `canteiro-timelapse` container ([`docker/canteiro-timelapse/`](docker/canteiro-timelapse/), supercronic in America/Sao_Paulo): daily construction-timelapse frames off the local relay — 8 solar windows (sunrise T…T+20 + sunset T−20…T+20, NOAA per day), each shot from both lenses together — fixed lens (`lentefixa/`, left half of the mosaic) + PT lens at rest (`posicao1/`, right half); **the camera is never moved** since 2026-11-14 (until 2026-11-13 the PT lens was also walked to `posicao2/`/`posicao3/` and re-anchored — history only); worker-presence frames (PT lens) every 15 min 07:00–18:00 (`trabalho/`) → 20:00 `rclone move` to Google Drive `CeuAzul/Timelapse/` **plus an upload-on-container-start catch-up** (replaces the old timer's `Persistent=true` after shed power cuts), deleting local copies on confirmed transfer (AI ground-truth for build progress; see home-ara CLAUDE.md) |
| [`starlink-names/`](starlink-names/) | `starlink-names` container ([`docker/starlink-names/`](docker/starlink-names/), 5 min): Starlink router gRPC `wifi_get_clients` → auto-nickname new devices in netoverview with the names the Starlink app shows; never overwrites manual renames. Display-only (presence report names) — the bnu HA Frigate gate suppresses on ANY non-fixed device online |
| [`docker/dvrip-bridge/`](docker/dvrip-bridge/) | socat container (alpine/socat pinned): bridges the camera's DVRIP port `37777` onto the tailnet (`ara-raspberrypi2:37777` → `192.168.1.56:37777`) |
| [`docker/starlink-proxy/`](docker/starlink-proxy/) | socat container (alpine/socat pinned): bridges the Starlink **dish** gRPC API onto the tailnet (`ara-raspberrypi2:9200` → `192.168.100.1:9200`) — globalnet reads live WAN throughput + dish watts from it for the ARA dashboard card |
| [`docker/router-proxy/`](docker/router-proxy/) | socat container (alpine/socat pinned): bridges the Starlink **router** gRPC API onto the tailnet (`ara-raspberrypi2:9000` → `192.168.1.1:9000`) — bnu `canteiro-vigia` reads `wifi_get_clients` (`associatedTimeS` = the second each phone joined the Wi-Fi) to arm/disarm the empty-obra watch and judge each detection |
| [`docker/ups-monitor/`](docker/ups-monitor/) | `ups-monitor` container (`:8795`, since 2026-11-24): reads the canteiro nobreak — an **EcoFlow RIVER 3 Plus** (286 Wh) plugged into a Pi USB port, HID Power Device `3746:ffff` — every 2 s and messages WhatsApp on *falta de energia* · *bateria < 20 %* · *energia voltou* to Casa Céu Azul (`MODE=live` since 2026-11-24 14:50 BRT); `/api/status` + `/api/stats` feed the ARA **Nobreak (UPS)** card on globalnet. Same rule and API as the bnu rack [`ups-monitor`](../bnu-raspberrypi/docker/ups-monitor/) |
