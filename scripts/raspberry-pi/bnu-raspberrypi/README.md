# bnu-raspberrypi — rack Pi (Blumenau SC)

Network monitoring node of the bnu rack; also the bnu-side hub of the ARA
build-site camera (restream, live pages and WhatsApp reports). It no longer
drives its attached screen — the mpv wall view (`canteiro-screen`) was
removed on 2026-08-29 (decisão Eduardo: camera on the Pi screen not needed).

| Fact | Value |
|---|---|
| Hardware | Raspberry Pi 4 Model B Rev 1.5, 4 GB RAM, 29 GB SD (`/dev/mmcblk0p2`) |
| OS | Raspberry Pi OS (Debian 13 trixie), aarch64, desktop image (labwc/LightDM) |
| Tailnet | `bnu-raspberrypi` (100.91.64.62) |
| SSH | `python scripts/devtool.py run bnu-raspberrypi "<cmd>"` — password from `.env`; the key works only from cenci-surface9 (`REMOTE_ACCESS.md` §3) |
| USB | rack **nobreak/UPS SMS Premium 1500 VA** (`PRM1500BiBiW`) over a Prolific PL2303 USB-serial adapter → `/dev/ttyUSB0` (since 2026-10-28), owned by the [`ups-monitor`](docker/ups-monitor/) container; also a USB mini keyboard/touchpad (Riitek) |

## Services

| Service | What it does |
|---|---|
| [`docker/globalnet/`](docker/globalnet/) | Multi-site dashboard container (`tailnet/globalnet:current` — pulled from the private tailnet registries, port 5001→5050); its ARA cockpit reads the `house.db` that [`docker/house-sync/`](docker/house-sync/) puts in its data volume |
| netoverview | LAN discovery container (`tailnet/netoverview:current` — pulled from the private tailnet registries, host networking; compose lives on the Pi at `~/netoverview/`, sourced from the netoverview repo) |
| [`docker/go2rtc/`](docker/go2rtc/) | Restream hub of the ARA canteiro camera — one Starlink copy of each stream fanned out to the bnu Frigate NVR (LXC 105); also serves the live **mosaic** `[fixed lens | PT lens]` (`canteiro_mosaico`, composed by `canteiro-mosaico` in the Frigate LXC — [`../../proxmox/frigate/bnu-frigate/`](../../proxmox/frigate/bnu-frigate/)) to the TV cast, and hosts the `/live` page |
| [`docker/canteiro-hls/`](docker/canteiro-hls/) | mediamtx container: the single puller of both HEVC mains from the ara relay (paths `canteiro`, `canteiro-fixa`, `alwaysAvailable`), receiver of the published mosaic (path `mosaico`, RTSP `:8555`), and the HLS packager (4 s segments, ~35 s window) of the browser `/live` page — which plays `/hls/mosaico` since 2026-11-14. go2rtc's own HLS window (~1 s) kept collapsing (2026-08-29) |
| `canteiro-quadros@bnu` (code in [`../ara-raspberrypi/canteiro-quadros/`](../ara-raspberrypi/canteiro-quadros/)) | systemd unit (2026-12-01): the far end of the canteiro frame-drop record — one video-only reader per canteiro stream on the local go2rtc, frames lost and stutters a minute in `/var/lib/canteiro-quadros/`; diffed against `@ara` on ara-raspberrypi2 to split camera from Starlink path |
| [`docker/canteiro-forwarder/`](docker/canteiro-forwarder/) | haproxy container (since 2026-12-20): one address on this Pi for the canteiro Pi's streams, Wi-Fi list, nobreak and antenna; uses `ara-raspberrypi2` or, when it is down, the spare `ara-raspberrypi` |
| [`canteiro-watchdog/`](canteiro-watchdog/) | container, 60 s loop ([`docker/canteiro-jobs/`](docker/canteiro-jobs/)): WhatsApp alert with the last frame when the ARA canteiro relay drops, recovery message when it returns |
| [`canteiro-presenca/`](canteiro-presenca/) | container, daily 20:00 America/Sao_Paulo ([`docker/canteiro-jobs/`](docker/canteiro-jobs/)): WhatsApp report of how many people were at the ARA obra today, from the ara netoverview `/api/presence` |
| [`canteiro-sunset-compare/`](canteiro-sunset-compare/) | container, Mon–Fri 20:10 America/Sao_Paulo ([`docker/canteiro-jobs/`](docker/canteiro-jobs/)): fetches the baseline's + today's sunset frames of both lenses (`lentefixa` + `posicao1`, `Luminancia125`) from Drive `CeuAzul/Timelapse/` (rclone), builds the 2×2 before/after mosaic grid (row 1 baseline, row 2 today) and sends "Dia de Trabalho" (Mon–Fri), "Semana de Trabalho" (Fridays) and "Mês de Trabalho" (day 25) to WhatsApp via WAHA `sendImage` |
| [`canteiro-vigia/`](canteiro-vigia/) | container, 10 s loop, own image ([`docker/canteiro-vigia/`](docker/canteiro-vigia/)): **empty-obra watch** — armed while no person's device is on the canteiro Wi-Fi (Fri evening → Mon morning in practice, holidays and empty weeknights too): every person/vehicle Frigate tracks on the ARA camera = one WhatsApp message per episode to "Casa Céu Azul" with the snapshot and whether a known device joined the Wi-Fi in the following minute (🟢, also disarms) or none did (🔴 "alguém estranho"); car first + person after = second message with the person's photo. Wi-Fi read from the Starlink router's `associatedTimeS` through the ara `router-proxy`. Decisão Eduardo 22/10/2026 |
| [`docker/ups-monitor/`](docker/ups-monitor/) | container, 0.5 s loop, own image: reads the rack **nobreak** over USB-serial → WhatsApp **Casa Blumenau** on *falta de energia* (≥ 10 s on battery), *bateria < 20 %* and *energia voltou*. Counts every transfer to battery (*ativações*) for the globalnet nobreak card (`:8795`, `GET /api/stats`). Decisão Eduardo 11/11/2026 |
| [`docker/house-sync/`](docker/house-sync/) | container, 30 s loop, stock Python image (no build): fetches the ARA cockpit's derived database **`house.db`** and page bundle from the home-ara GitHub release `house-db` into globalnet's data volume (`house/ara/`), checks sha256 + SQLite integrity, swaps atomically, keeps 3 releases. `:8798/health`. **Consumer: the globalnet container** (`/house/ara`, `/api/house/ara/db/...`). Runbook: globalnet `docs/runbooks/house-sync.md` |
| wayvnc | VNC access to the desktop session |

## Docker auto-update cron (and disk-space guard)

Both containers self-update via the user crontab (`crontab -l` as
`eduardocenci`) — the 5-min updater described in the root `CLAUDE.md` and in
[`../../fleet-image/`](../../fleet-image/), which pulls from the two private
tailnet registries (bnu first, then mia) and ends with `docker image prune -f`
after every update:

```
*/5 * * * * /usr/local/bin/fleet-image-update globalnet $HOME/globalnet
*/5 * * * * /usr/local/bin/fleet-image-update netoverview /home/eduardocenci/netoverview netoverview
```

Until 2026-12-05 these were `docker compose pull` lines against DockerHub.

The prune is not optional on this Pi. Every pull of a new `:latest` untags
the previous image, and with a 29 GB SD card the dangling layers eventually
fill the root filesystem: on 2026-08-24 the disk hit 91 % with **65 dangling
images (12.15 GB reclaimable)** accumulated under `/var/lib/containerd`
(Docker uses the containerd image store here, so `du` shows the space there,
not in `/var/lib/docker`). `docker image prune -f` removes dangling images
only — never the tagged `:latest` images the running containers use — so it
is safe to run right after each pull. `sudo apt-get clean` freed another
2.8 GB of package cache in the same incident (91 % → 40 %).

If the crontab is ever rewritten, keep **both** lines: the netoverview pull
line was found missing on 2026-08-24 (presumably clobbered when the
globalnet line was installed), which had left the netoverview container
7 weeks stale.

The user crontab is the **only** auto-update mechanism on this Pi. A legacy
root-crontab updater (`*/5` → `/usr/local/bin/netoverview-update.sh`, a
pull + compare-image-id + `docker compose up -d --force-recreate` script
logging to `/var/log/netoverview-update.log`) duplicated the netoverview
line above; it was removed on 2026-08-29 (root crontab cleared, script and
log deleted). If a root crontab ever reappears here, it is not supposed to
exist.
