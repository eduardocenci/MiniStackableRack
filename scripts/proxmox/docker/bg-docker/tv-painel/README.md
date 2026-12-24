# tv-painel — the bg living-room TV page (AC + câmeras + últimos eventos)

**Since 2026-12-23.** One 1920×1080 H.264 stream for the bg living-room TV (Samsung QN50Q7FA
"TV Sala", Google Cast). On the left, the ar-condicionado panel: the hall temperature, big, with
a trend arrow; AC status; outdoor temperature; % of time on; the 2 h graph of the hall against
the faixa 21,0–21,2 °C; and the liga/desliga bar with each block's duration. On the right, two
live cameras and the "Últimos Eventos" box:

| Tile | What |
|---|---|
| Registro de água · BG | box under the boiler block, same width: the bg water-mains valve (`switch.valvula_registro_agua_geral`, Aqara Zigbee, bg HA; on = **Aberto**: dark box, green valve with water flowing; off = **FECHADO**: red box, white valve, handle across the pipe; anything else = grey "sem sinal"). `VALVE_HA_TOKEN` = `BG_HA_TOKEN` |
| BNU · Boiler | own block at the top right of the panel (left of the BNU camera, apart from the bg AC): boiler temperature + alvo (set point) of `water_heater.boiler_boiler` on the **bnu HA** (REST over the tailnet, `BOILER_HA_TOKEN` = `BNU_HA_TOKEN`); "—" if bnu HA does not answer |
| BNU ao vivo | rotates every 15 s: `frente_principal` → `frente_overview` → `fundos_overview` |
| ARA ao vivo | rotates every 15 s: `canteiro_fixa_sub` → `canteiro_sub` → `canteiro2_fixa_sub` (canteiro 1, canteiro 1 PT, canteiro 2) |
| Últimos Eventos | left column BNU (any camera), right column ARA (any lens): the 2 latest Frigate events of each, as GIFs made from each event's clip (`clip.mp4` → ffmpeg, from 2 s in, 10 s at 5 fps; Frigate's `preview.gif` only as fallback — it gave a 4 s doorbell event ONE frame), labelled small with the event age, as on ARA /live, ticking every minute ("há 12 min · carro", "há 3 h", then the date "22/12"; pessoa, carro, caminhão…) |

Started from bg HA: **`script.ac_na_tv`** (*AC na TV*) / **`script.ac_na_tv_parar`** —
package `scripts/proxmox/homeassistant/bg-homeassistant/packages/ac_na_tv.yaml`. Runbook:
globalnet `docs/runbooks/tv-painel.md`. The thermal side (InfluxDB, Reiri, v1 config):
runbook `ar-condicionado-bg`.

## V2 — parede de câmeras (`tv_parede`, bg HA `script.ac_na_tv_v2`, since 24/12/2026)

The page above is **V1** (`tv_painel`, `script.ac_na_tv`). **V2** (`app/parede.py`) shows all 12
cameras of the bnu Frigate in a 4×3 wall (8 BNU: frente principal, frente, pedestres, garagem,
lateral direita/esquerda, fundos, campainha; 4 ARA: canteiro 1, canteiro 1 PT, canteiro 2,
canteiro 2 PT — the `*_reserva` cameras are left out, same views through the spare Pi) under a
one-line header: hall + trend arrow, AC status and % on, lá fora, registro de água chip (red when
closed), boiler BNU chip, clock, ♪ Antena 1.

- **Cycle 30 s**: 20 s **AO VIVO** (every tile live), then 10 s **REPLAY**: each tile whose camera had
  a detection in the last 24 h plays that event's clip at 2× speed (from 2 s in, 20 s of clip in
  10 s), amber frame + "⟲ há 15 h · carro"; tiles with no detection in 24 h stay live. A thin bar
  under the header shows the cycle (red = live, amber = replay). A detection younger than 10 min
  also gets an amber border + tag while live. `WALL_LIVE_S` / `WALL_REPLAY_S` env.
- **Cost** (measured 24/12/2026 while casting): ~1.4 core of the LXC's 4, ~800 MB RAM (12 decoders
  + up to 12 decoded replay clips held in memory, ~44 MB each). The 8 BNU streams are 960×480 HEVC
  from the NVR; decoding all 12 cameras alone is ~0.6 core.
- **Starts by itself on arrival**: bg HA `tv_chegada.yaml` casts V2 (both scripts set the TV to volume 6) when the house was empty (the three iPhones off the Wi-Fi), the TV is off, the Porta Sala opens and one of those iPhones joins the Wi-Fi within 2 min. **And off on leaving**: if the TV is still casting tv-painel when `binary_sensor.familia_em_casa_bg` stays off for 2 min (nobody home), the cast stops and the TV switches off.
- Same container, encoder, radio and header data as V1 (`compositor.start_encoder`,
  `painel.collect`). `script.ac_na_tv_parar` stops either version.

## How it works

```
bg HA script.ac_na_tv ──Cast──▶ TV 10.1.3.80 ──GET http://10.1.3.25:1984/api/stream.mp4?src=tv_painel──▶
  tv-painel (go2rtc, LXC 104) ── first reader ──▶ starts app/compositor.py (exec source, ON DEMAND)
     ├─ app/painel.py --loop 60   InfluxDB (this LXC, host.docker.internal:8086) → /tmp/tv-painel/painel.png
     ├─ app/eventos.py --loop 15  bnu Frigate API (tailnet :5000) → eventos.json + clip GIFs
     ├─ 1–2 ffmpeg decoders       bnu Frigate go2rtc RTSP (tailnet :8554), the camera on screen (+ the next, 3 s early)
     └─ ffmpeg libx264 10 fps 3 Mbps ──RTSP──▶ go2rtc ──fMP4──▶ TV
  last reader leaves ──▶ go2rtc sends SIGTERM (kill after 5 s); the children die with it (PDEATHSIG)
```

- **Nothing runs while nobody watches**: idle, the container is go2rtc alone (~10 MB RAM, 0 % CPU);
  no camera traffic, no InfluxDB queries.
- **Streaming cost** (measured 23/12/2026): ~0.5 of one core of the LXC's 4, ~290 MB RAM,
  ~3.1 Mbps out on the LAN, ~1–2 Mbps in over the tailnet (one BNU camera + one ARA substream).
- **No extra Starlink traffic at ARA**: the canteiro substreams are read from the bnu Frigate's go2rtc,
  which already holds them open 24/7 for detection.
- **Only InfluxDB for the panel** — no HA token here. The panel reads the measurements HA's
  `influxdb:` integration writes (`thermal_logging.yaml`): `climate.ar_condicionado_1_00`
  (`current_temperature`, `state`), `climate.ar_condicionado_1_00_termostato` (`state`,
  `target_temp_low/high`), `sensor.bg_temperatura_externa`, `sensor.ar_condicionado_ligado_1h/24h`,
  `sensor.ar_condicionado_partidas_24h`.
- **Trend arrow**: least-squares slope of the last 10 min of hall readings: ↑ above +0,15 °C/h,
  ↓ below −0,15 °C/h, → in between; the rate is printed under it.
- **Durations on the bar**: each block counts from its real start (also before the 2 h window);
  a block too narrow for its label shows none until it grows (`app/logic.py`).
- **Failures stay visible**: a camera without frames for 5 s shows "sem sinal" (and its decoder retries
  every 3 s); without InfluxDB the last panel stays up to 10 min, then a "Sem dados do InfluxDB" card.
- **Música (rádio)**: since 23/12/2026 the stream carries **Antena 1 Blumenau (FM 88,1)**
  (`AUDIO_URL` = `https://antenaone.crossradio.com.br/stream/1`, AAC 48 kHz ~96 kb/s, re-encoded
  AAC 128 kb/s; ffmpeg reconnects on drops) and the footer reads "♪ Streaming: Antena 1 Blumenau
  (FM 88.1)". Set in `docker-compose.yml` (`AUDIO_URL`, `AUDIO_NAME`, `AUDIO_VOLUME` = gain at the source, **0.5** = half since 24/12/2026); empty `AUDIO_URL` = silent
  stream and the footer goes back to "Ar-condicionado · Casa BG". A file or playlist path in the
  container also works (looped).

## Files

| File | Role |
|---|---|
| `docker-compose.yml` | the container: port 1984, `extra_hosts` (`host.docker.internal` → the LXC, `bnu-frigate`, `bnu-homeassistant` and `bg-homeassistant` → their tailnet IPs), env |
| `Dockerfile` | `alexxit/go2rtc:1.9.14` (ffmpeg 8 + Python 3) + numpy/pillow/matplotlib/requests |
| `go2rtc.yaml` | the one stream `tv_painel` = `exec:python3 /app/compositor.py --out {output}#killsignal=15#killtimeout=5` |
| `app/parede.py` | **V2** camera wall (12 tiles, 20 s live / 10 s replay of each camera's last detection) |
| `app/compositor.py` | builds the frames (painel + live tiles + event GIFs) and feeds the encoder |
| `app/painel.py` | the left panel PNG from InfluxDB + the BNU boiler block from the bnu HA (`python painel.py --out x.png` renders one) |
| `app/eventos.py` | the Últimos Eventos feed from the Frigate API |
| `app/logic.py` | pure helpers (durations, trend, rotation, blocks) — tests in `tests/` |

## Deploy (bg-proxmox-docker, `/opt/tv-painel/`)

```bash
# from the repo root
tar -C scripts/proxmox/docker/bg-docker/tv-painel -czf /tmp/tv-painel.tgz Dockerfile docker-compose.yml go2rtc.yaml app
python scripts/devtool.py push bg-proxmox-docker /tmp/tv-painel.tgz /tmp/tv-painel.tgz
python scripts/devtool.py run bg-proxmox-docker "cd /opt/tv-painel && tar -xzf /tmp/tv-painel.tgz && chown -R root:root . && docker compose up -d --build"
```

`.env` (chmod 600, not committed) holds `INFLUX_TOKEN` = the repo-root `BG_INFLUXDB_TOKEN`
(live copy, REMOTE_ACCESS.md §5).

**Gotcha — names inside this container.** The LXC does not use MagicDNS (`--accept-dns=false`).
Pinning `dns: 100.100.100.100` in the compose file was tried first (23/12/2026) and failed twice:
the Alpine (musl) resolver gets `ndots:0` and never applies the search domain (bare `bnu-frigate`
= "bad address"), and on this LXC MagicDNS answers only tailnet names — the radio's public name
got SERVFAIL, so the radio input held the encoder until go2rtc's 30 s exec timeout. Now the
container keeps the LXC's resolver (the UDR) for public names and reaches the Frigate through
`extra_hosts: bnu-frigate:100.116.190.49` (its tailnet IP, stable per node). If the bnu Frigate
LXC is ever re-joined to the tailnet with a new IP, update that line. The compositor also probes
the radio first (8 s) and starts silent if it does not answer.

## Check without the TV

```bash
curl -s -o /tmp/f.jpg "http://bg-proxmox-docker:1984/api/frame.jpeg?src=tv_painel"   # first frame (panel may still say "carregando…")
ffmpeg -t 20 -i "http://bg-proxmox-docker:1984/api/stream.mp4?src=tv_painel" -c copy /tmp/t.mp4   # 20 s of the real stream
python scripts/devtool.py run bg-proxmox-docker "docker top tv-painel -o args"   # python/ffmpeg only while someone reads
```
