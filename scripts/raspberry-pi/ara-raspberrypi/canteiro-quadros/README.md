# canteiro-quadros — frames lost and stutters of the canteiro streams, at both ends of the uplink

Request: Eduardo, 2026-12-01 ("os frames das câmeras têm bastante drops — implemente um
monitoramento; posso mudar de plano da Starlink agora para você diagnosticar se melhora").
In production since 2026-12-01 14:53 BRT on two hosts:

| Unit | Host | Reads from | What it sees |
|---|---|---|---|
| `canteiro-quadros@ara` | ara-raspberrypi2 | `canteiro-relay` (mediamtx, `127.0.0.1:8554`) | camera → relay over the site Wi-Fi only |
| `canteiro-quadros@bnu` | bnu-raspberrypi | `go2rtc` (`127.0.0.1:8554`) | the same streams after Starlink + Tailscale |

Same lens labels on both (`pt`, `fixa`, `pt2`, `fixa2` and their `_sub`), so the two records
diff directly: **a drop seen on both = the camera / site Wi-Fi; a drop seen only at bnu = the
uplink path**. A stutter that hits ≥ 6 of the 8 streams in the same second cannot be one
camera — at bnu it is the path.

The code lives here (next to `canteiro-relay-vigia`) for both hosts: one template unit,
`--hop` selects the preset.

## What it measures

[`canteiro-quadros.py`](canteiro-quadros.py) (stdlib Python). One
`ffmpeg -c copy -map 0:v:0 -f framecrc -flush_packets 1` reader per stream — video only, no
decoding (~1 % CPU each) — and every packet is timestamped on arrival. Once a minute one JSON
line per host goes to `/var/lib/canteiro-quadros/quadros-YYYY-MM.jsonl`, per stream:

| Field | Meaning |
|---|---|
| `n`, `fps` | frames received in the window |
| `nominal` | frame step (trimmed mean of the dts steps — the iM9 stamps 15 fps as alternating 0.044/0.089 s, so the median lies) |
| `perdidos` | frames that never arrived: dts steps > 2 × nominal |
| `trav_05`, `trav_1`, `trav_2` | arrival gaps > 0.5 / 1 / 2 s (what a viewer sees as a stutter) |
| `trav_s` | seconds of stutter (Σ gap − nominal for gaps > 0.5 s) |
| `gap_max`, `aberto_s` | largest gap; open gap at the window's end (frozen but connected) |
| `ev` | `[epoch_end, gap]` for every gap > 1 s — for simultaneity across streams |
| `quedas`, `fora_s` | reader restarts (ffmpeg exit / 10 s RTSP timeout) and seconds without a reader |

Plus counts of `docker logs -f` lines of the relay / go2rtc (`descartes` = mediamtx
"reader is too slow / discarding", `fechou` = session errors).

**Read-only**: it is one more consumer of producers that are already up (Frigate's record
and detect keep all 8 pulled on bnu), so it adds no upload over the Starlink.

## Report — antes × depois

```bash
scp eduardocenci@ara-raspberrypi2:/var/lib/canteiro-quadros/quadros-2026-12.jsonl q-ara.jsonl
python scripts/devtool.py run bnu-raspberrypi "cat /var/lib/canteiro-quadros/quadros-2026-12.jsonl" | grep '^{' > q-bnu.jsonl
scp eduardocenci@ara-raspberrypi2:/var/lib/canteiro-relay-vigia/amostras-2026-12.jsonl antena.jsonl
python canteiro-quadros-relatorio.py q-ara.jsonl q-bnu.jsonl --corte 2026-12-01T15:30 \
    [--desde …] [--ate …] --antena antena.jsonl [--mosaico eventos.jsonl]
```

Per period and hop: fps, frames lost/h, stutters/h, % of time stuttering, simultaneous
stutters (≥ 6 streams) per hour with their duration, antenna upload/latency/loss
(`canteiro-relay-vigia` samples) and the mosaic's `principal_parou` count
(`/var/lib/canteiro-mosaico/eventos-*.jsonl` in LXC 105). Compare like hours: the uplink is
worse in the working day (phones, timelapse uploads) — a before/after split inside one
afternoon is a first read; the same hours on the following days settle it.

## Install / update

```bash
# files in /tmp of the host first (scp / devtool push), then:
sh instala.sh ara     # or bnu
```

`instala.sh` installs `/usr/local/bin/canteiro-quadros.py` and the template unit, enables
`canteiro-quadros@<hop>`, and carries over a hand-started record from `~/canteiro-quadros/dados`.

Tests: `python -m pytest scripts/raspberry-pi/ara-raspberrypi/canteiro-quadros/ -q`.
