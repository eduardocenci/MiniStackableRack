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

## Experiment 1 — H.264 on the fixed lens of camera 1 (2026-12-03 18:24 → 2026-12-04 12:22 BRT, ended)

The long stops of the fixed lenses (main video stops 20 s – 6,5 min while the audio and the
substream keep flowing, the session stays open, reopening does not help) are the camera's —
they show up already at the `ara` hop. On 2026-12-03 the encode config of both iM9 was read
over RPC2 (`scripts/raspberry-pi/ara-raspberrypi/im9-encode/`): identical — fixed main
H.265 2304×1296 15 fps, GOP 60, VBR 1280 kbps, SmartEncode off, ROI off; same firmware
2.800.00IB00N.0.R (2026-03-18). One variable, camera against camera:

| arm | camera | stream here | fixed-lens main |
|---|---|---|---|
| test | 1 (`192.168.1.56`, …9411) | `fixa` | **H.264 Main** (everything else unchanged) |
| control | 2 (`192.168.1.106`, …3974) | `fixa2` | H.265, as before |

Before the switch (2026-12-01 15:30 → 12-03): camera 1's fixed main had 110 stops ≥ 20 s,
camera 2's 62 — compare each camera with ITSELF before/after, and the two over the same hours.
At the switch camera 1 was in one such stop (no frame since 18:23:15; closed by the
reconnect at 18:26:12). Read after ≥ 24 h, at the `ara` hop: `ev` gaps ≥ 20 s of `fixa` and
`fixa2` per hour, before × after.

Downstream needs the codec in ONE place: the `canteiro-fixa` path of bnu `canteiro-hls`
plays `offline-h264.mp4` as its offline card (mediamtx refuses a source whose tracks differ
from the card). Revert = `im9-encode.py set 192.168.1.56 1 '{"Compression":"H.265","Profile":"Baseline"}'`
on ara, then `/offline.mp4` back in that path + `docker compose up -d --force-recreate`
on bnu. A codec change does not reach a running relay session: the relay kept announcing
H.265 until the `canteiro-alt` path was reopened (runtime
`PATCH /v3/config/paths/patch/canteiro-alt` with any changed field — `sourceOnDemandCloseAfter`
went 10s → 11s; the file is unchanged, a relay restart resets it).

**Result (17 h, `ara` hop, stops ≥ 20 s per hour):** no effect in the day — camera 1 day
3,04 → 2,60/h while camera 2 went 0,96 → 0,80/h (same ratio, P ≈ 0,6). Camera 1 improved at
night (1,02 → 0,36/h), but in the same night the untouched camera 2 doubled (1,47 → 3,12/h).
Stop lengths unchanged (44–381 s). Reverted to H.265 on 2026-12-04 12:22:26 BRT.

**Codec change = downstream consumers that never recover by themselves.** Long-lived readers
that negotiated the OLD codec stay connected with audio only and no error: Frigate's `record`
ffmpeg for `canteiro_fixa` (reads Frigate's own go2rtc in LXC 105) wrote 1 s audio-only
segments that Frigate discards ("Invalid or missing video stream … Discarding") — the likely
cause of the 2 h 48 without main recording on 2026-12-04 06:27–09:15 — and the bnu
`canteiro-quadros@bnu` reader sat 6 h at `n = 0`. After any codec change: kill the record
ffmpeg (`ps -eo pid,args | grep 'cache/canteiro_fixa@'`, Frigate restarts it) and
`sudo systemctl restart canteiro-quadros@bnu`; the mosaic feeder restarts itself.

## Experiment 2 — camera 1's own motion + human detection off on its fixed lens (since 2026-12-04, before 12:22 BRT)

Stops start with movement: 62 % of camera 1's stops have a Frigate event on `canteiro_fixa`
in the 60 s before (35 % for random instants of similar hours); camera 2 16 % × 3 %. RPC2 read
(`~/im9-encode/dump-<ip>.json` on ara): camera 1 had **MotionDetect on channel 1 (fixed)** and
off on the PT; camera 2 the opposite; SmartMotionDetect (human, high) on both channels of both;
alarm snapshots from the main (`MediaGlobal.SnapFormatAs = MainFormat`); camera 1 records the
SD card continuously (`Record` mask 393223, bit 0), camera 2 on events only (393222).
Hypothesis: the camera's own event pipeline stalls the main of that channel. The PT mains are
pulled 24/7 too and never stop, so a continuous main session alone does not explain it.

Eduardo switched off MotionDetect and SmartMotionDetect of camera 1's fixed lens in the Mibo
app; read back over RPC2 at 12:22 BRT: MotionDetect [off, off], SmartMotionDetect [PT on, fixed
off]. Codec H.265 on both cameras again, so the only difference vs. before is the detection.
Control: camera 2 unchanged. Read after ≥ 24 h at the `ara` hop, day/night split.

First 53 min (12:24–13:17): 4 stops of camera 1's fixed main (98–385 s), ~4,4/h against
3,0/h in the day before — no sign of improvement.

## Experiment 3 — camera 1's SD card on event recording instead of continuous (since 2026-12-04 13:23 BRT)

Eduardo switched camera 1's SD recording from continuous to events in the Mibo app; read back
over RPC2 at 13:23:44 BRT: `Record` mask 393222 (bit 0 off — same as camera 2), detection of
experiment 2 still off (MotionDetect [off, off], SmartMotionDetect [PT on, fixed off]), codec
H.265. Stacked on experiment 2: from here camera 1 differs from its baseline in BOTH the
detection and the SD mode — a drop now says "one of the two", and the next step separates them.
Periods for the reading: before 2026-12-01 15:30 → 12-03 18:23; experiment 2 alone
2026-12-04 12:24 → 13:22; experiment 3 since 13:24.

First 30 min of experiment 3 (13:24–13:54): camera 1 one stop (≈ 13:43, 6 min 04 s), camera 2
three. **~14:00 BRT Eduardo formatted camera 1's SD card** (Mibo app) — one more stacked change;
expect a short interruption around it, and read experiment 3 from after the format.

## Experiment 4 — post-event recording 10 s → 60 s on camera 1 (since 2026-12-04 15:01:13 BRT)

The first stall stamped by `../im9-sonda/` (14:30:56, 380 s, ended by a camera reboot) began at
the END of an event recording: human detection on the PT 14:30:11–14:30:40, both lenses recorded
14:30:06–14:30:51 (`RecordLatch` 10 s), fixed main silent from 14:30:46–56, and the fixed-lens
file of that event never appeared on the card. Eduardo approved moving the end ("muda"):
`RecordLatch` 10 → 60 s on `MotionDetect[0]` and `[1]` of camera 1 (the PT's human detection
records through that handler; `SmartMotionDetect` has no record fields). Read back 60 on both.
Tool: `python3 ~/im9-encode/im9-latch.py get|set <ip> [s]` (`../im9-encode/im9-latch.py`, one
login, backup `~/im9-encode/latch-<ip>-antes-*.json`; revert = `set 192.168.1.56 10`).

**Read the timing, not the rate:** if camera 1's stalls now start ~60 s after the event's `Stop`
(instead of ~10 s), closing the recording is the trigger. Camera 2 keeps 10 s (control).
Stacked on experiments 2 and 3 (detection off on the fixed lens, SD on events).

**Result: no effect, reverted 2026-12-04 15:10:10.** The setting read back 60 but the camera kept
closing the event files ~11 s after the human event's `Stop` (event 15:05:07–15:05:38 → files end
15:05:49): the PT's human detection does not use `MotionDetect[].EventHandler.RecordLatch` on this
firmware. Its post-event time is not reachable through the documented tables.

**But the stall of 15:03:55 (45 s) tied it to the recorder.** Human event 15:03:50–15:04:20.
Both lenses' recordings started 15:03:49 and were CUT after 1 s (files 15:03:49–15:03:50, the
fixed one 814 KB); the PT recording restarted in a new file 15:03:56–15:04:30, the fixed one never
did — and the fixed main was silent exactly from 15:03:55 until 15:04:40, i.e. ~10 s after the
event recording ended (fresh session: 0 frames). The 14:30 stall also lost its fixed-lens file.
Reading: while an event recording of the fixed channel is open but its writer has failed, the
fixed main's encoder delivers nothing to anyone; the end of the recording releases it — or, if it
does not within ~5 min, the camera reboots. Next test (needs Eduardo's OK): camera 1 with no SD
recording at all (Mibo app), camera 2 unchanged.

## Experiment 5 — camera 1 with NO SD recording (since 2026-12-04 ~15:11 BRT)

Eduardo switched off camera 1's SD recording in the Mibo app ("desligado"). Read back over RPC2 at
15:13:18: `RecordMode[0].Mode = 2` (stop; the camera has a single `Record`/`RecordMode` entry, so it
covers both lenses), `Record` mask unchanged (393222); `im9-sonda` shows the card's used bytes frozen
since 15:11:14. Camera 2 keeps recording events (control). Still in place: detection off on camera
1's fixed lens (exp. 2); codec H.265; `RecordLatch` back at 10. If the fixed main stops stalling, the
camera's own event recorder holding the channel is the cause (see experiment 4's 15:03 stall).
Copies of the tables: `~/im9-encode/Record*-192.168.1.56-sem-sd.json` on ara.

**First hour (15:12–16:12): the SD recorder is NOT the cause.** Camera 1 still stalled at 15:48:07
for 375 s and ended in a reboot (rejoined Wi-Fi 15:55:15, RPC2 session invalid), with the card's
used bytes frozen the whole time and a fresh UDP session getting 0 frames. It began 13 s after a
human event on the PT ended (15:47:24–15:47:54) — the same timing as with recording on. The three
stalls stamped so far all sit within ~15 s of a PT human event: 14:30 (Stop + 16 s), 15:03
(Start + 5 s), 15:48 (Stop + 13 s). The trigger is the camera's EVENT pipeline (alarm snapshot from
the main, cloud clip / push, or the detection itself), not writing the card. Camera 2: no events
and no stalls in that hour.

## Experiment 6 — camera 1 vehicle detection off (2026-12-04, reported ~16:47 BRT)

Eduardo switched off, in the Mibo app, camera 1's VEHICLE detection, which was on (human detection
on the PT stays on). It is not visible over RPC2: `SmartMotionDetect[0]` reads the same before and
after (`ObjectTypes: {"Human": true}`), and in 2 h 30 of `im9-sonda` the camera never pushed a
vehicle event — only `SmartMotionHuman` (camera 1 on index 0 = PT, 41; camera 2 on index 1 = its
fixed lens, 8). So vehicle detection runs in a part of the firmware (or the Imou/Mibo cloud) the
local API does not show — a candidate for the "event pipeline" trigger of experiment 5. Still in
place: no SD recording on camera 1 (exp. 5), its fixed lens' own detection off (exp. 2), H.265.
Snapshot `~/im9-encode/eventos-192.168.1.56-sem-veiculo.json`. Read like experiment 5: stalls of
camera 1's fixed main per hour and per PT human event, against camera 2.

## Experiment 7 — camera 1 app notifications off (2026-12-05, reported ~10:55 BRT)

Overnight `im9-sonda` result that led here (2026-12-04 16:47 → 2026-12-05 10:53, exp. 5 + 6 in
place): camera 1 had 5 fixed-main stalls (40–120 s; four on Saturday morning 08:21–10:04), camera 2
had 9 (15–265 s, mostly 01:21–03:13), none ended in a reboot. **All 14 have a PT human event
(`SmartMotionHuman`, `index` 0) within 60 s, and 9 of 14 start 0–5 s after the `Start` of one**
(by chance ≈ 1–2 %). Correction to experiment 6: camera 2's human events are also on the PT
(index 0: 160 of 167); the few on its fixed lens were in the first hours. The trigger is the START
of the PT human detection, not the end of the recording. SD recording (exp. 5) and vehicle
detection (exp. 6) are ruled out: camera 1 kept stalling with both off.

Eduardo keeps the PT person tracking on (it is needed), so instead he turned off, in the Mibo app,
for the whole device (both lenses) of camera 1: **push notifications with thumbnail** and the
**device-offline** notification. Hypothesis: at the start of a human event the camera grabs a
thumbnail for the push and uploads it to the cloud, and that work stalls the fixed main.

Not visible over RPC2 (one read-only login at 11:00, `~/im9-encode/push-192.168.1.56-*.json` vs
`eventos-192.168.1.56-sem-veiculo.json`): the `MotionDetect` / `SmartMotionDetect` handlers are
unchanged and no push table exists (`MobilePushNotification`, `PushNotification` → null) — the
setting lives in the Imou/Mibo cloud. Still on in the camera: `MotionDetect[*].EventHandler.
SnapshotEnable = true`, `SnapshotChannels [0]`, `MediaGlobal.SnapFormatAs = MainFormat` (an event
snapshot of the PT taken from the MAIN stream). If the stalls persist, that local snapshot is the
next single variable (`SnapshotEnable=false` or `SnapFormatAs=ExtraFormat` over RPC2 — reversible,
does not touch tracking). Read like experiment 5: stalls of camera 1 per PT human event and the gap
event `Start` → stall, against camera 2.

**Result (2026-12-05 14:26): no effect.** Camera 1 stalled at 11:55 (55 s, 5 s after a PT human
`Start`) and 12:01 (375 s, 11 s after a `Stop`, ended in a reboot at 12:08); fresh RTSP session 0
frames in both. Camera 2 had 0 stalls but only 2 events — no comparison for this window.

## Experiment 8 — camera 1 event snapshot from the substream (since 2026-12-05 14:27:15 BRT)

OK Eduardo ("Sim, aplica A"). `MediaGlobal.SnapFormatAs` `MainFormat` → **`ExtraFormat`** on camera 1
only (one RPC2 login, `../im9-encode/im9-snapfmt.py set 192.168.1.56 ExtraFormat`; backup
`~/im9-encode/mediaglobal-192.168.1.56-antes-20261205-142714.json`; revert = `set … MainFormat`).
Nothing else changed; the PT human tracking and its event snapshot stay on — only the stream the
snapshot is grabbed from moves from the 2304×1296 main to the substream. Camera 2 stays on
`MainFormat` (control). Relay `canteiro-alt` kept flowing through the change (~170 KB/s, H.265).
Hypothesis: grabbing the event JPEG from the main at the start of a human event (the moment 9 of
14 stalls began) stalls the fixed main. Read like experiment 5: camera 1 stalls per 100 PT human
events and the gap event → stall, against camera 2; a day with traffic (Monday) decides.

**First 6 h (2026-12-05 14:27 → 20:28): no visible effect.** Camera 1: 5 stalls (15–385 s; the
20:03:55 one ended in a reboot at 20:11) for 25 PT human events = 20 per 100; camera 2 (still
`MainFormat`): 5 stalls (15–385 s, reboot 19:32) for 33 events = 15 per 100. Every stall again
sits next to a human event; camera 2's afternoon stalls followed human events on its **fixed** lens
(`index` 1, `Start` 1–5 s before), so the trigger is a human detection on either lens, not
specifically the PT.

## Experiment 9 — camera 1 event snapshot OFF (since 2026-12-05 20:29:32 BRT)

OK Eduardo ("Sim, aplica B"). `MotionDetect[0]` and `[1]` `EventHandler.SnapshotEnable` true →
**false** on camera 1 (one RPC2 login, `../im9-encode/im9-snapshot.py set 192.168.1.56 off`; backup
`~/im9-encode/snapshot-192.168.1.56-antes-20261205-202930.json`; revert = `set … on`). Stacked on
experiment 8 (`SnapFormatAs = ExtraFormat`, kept). PT human tracking stays on. Camera 2 unchanged
(control). Relay `canteiro-alt` kept flowing (~170 KB/s, H.265). If camera 1 keeps stalling at
human-event starts at camera 2's rate, the local event chain is exhausted: what is left is the AI
human detection itself on this firmware → firmware update / Intelbras ticket with these data.

## Experiment 10 — camera 1 with NO detection at all (since 2026-12-05 ~20:31 BRT)

Two minutes into experiment 9, Eduardo also turned off in the Mibo app **all detection on camera 1's
PT lens**. Read back over RPC2 at 20:32:23: `MotionDetect[0]`/`[1]` `Enable=false`,
`SmartMotionDetect[0]`/`[1]` `Enable=false`, `SnapshotEnable=false` — camera 1 now runs no
detection on either lens, no event snapshot (exp. 9, kept), snapshot source `ExtraFormat` (exp. 8,
kept), no SD recording (exp. 5), no push (exp. 7). Experiment 9 alone lasted ~2 min and cannot be
read separately. Camera 2 unchanged (control: detection on both lenses, SD by event).

This is the decisive test of the "event pipeline" hypothesis: camera 1 can no longer emit events,
so stalls are read per hour against camera 2 by time band (day / dusk / night), not per event. If
camera 1's fixed-main stalls disappear while camera 2 keeps stalling at its human events, the
camera's own human detection is the trigger; then turning detection back on with the snapshot
still off separates "detection" from "snapshot". If camera 1 keeps stalling with no detection,
the hypothesis is wrong and what is left is firmware/hardware of the camera.

**First 16.5 h (read 2026-12-06 13:04 BRT, im9-sonda):** camera 1 emitted **0 events** and still
stalled **3 times, all by day**: 08:06 (380 s → reboot), 09:16 (380 s → reboot), 11:15 (135 s),
every one with 0 frames on a fresh RTSP session — the camera itself had no fixed-main video, and
no event of any kind preceded it. Night clean, apart from a reboot with no stall at 05/12 22:33
(RPC2 timed out, session invalid). Camera 2 (control) in the same window: 158 human events, **20
stalls** (16 by day, 07:00–13:04), no reboot. So detection is **not required** for the hang —
the "event pipeline" hypothesis as the only trigger is refuted. But the ratio flipped: camera 1,
which stalled ~3× more than camera 2 before, now stalls ~5× less by day. Reading: detection (or
whatever runs with it) raises the rate, on top of a residual hang that is the camera's own —
firmware/hardware. Keep running through Monday (street traffic) before deciding.

## Experiment 11 — camera 1 HDR (WDR) off (since 2026-12-06 ~13:30 BRT)

Eduardo turned off "HDR" in the Mibo app for camera 1, on top of everything of experiment 10.
Read back over RPC2 at 13:35:59 (one read-only login, `~/im9-encode/videoin-192.168.1.56-*.json`):
`VideoInOptions[0]` and `[1]` (both lenses, day/night/normal profiles) `WideDynamicRangeMode=0`,
`WideDynamicRange=0`; `VideoInBacklight` `Mode=Off`. Camera 2 (control, read at 13:36:09) still has
**WDR on on both lenses** (`WideDynamicRangeMode=1`, `WideDynamicRange=50`) — so HDR was the app
default and camera 1 had it on until now (no earlier dump of these tables to prove it).

Why it can matter: on these sensors WDR is a multi-exposure mode (two readouts per frame merged by
the ISP), roughly doubling sensor and ISP load per lens, and it works hardest on a backlit scene by
day — camera 1 looks at the bright street from under the roof, and the stalls are a daytime thing.
Read as before: stalls per hour by time band, camera 1 against camera 2. Camera 1 now differs from
its "before" in detection AND HDR; if its daytime stalls go to zero, re-enable one of them to
separate.

**First reading (2026-12-06 15:40 BRT):** camera 1 hung **three times** with HDR off and no
detection: 13:42:37 (70 s) and 13:45:32 (370 s → reboot 13:52) — maybe before the ISP took the
change — and **15:33:16 (380 s → reboot 15:39:33)**, well after the reboot. So HDR is not needed
for the hang either. The iM9+ datasheet calls its WDR "digital automático", i.e. probably a single
exposure tone-mapping, not a two-exposure mode; the "double sensor load" reading above is weakened.

Side readings the same day: the encode profiles normal / motion / alarm (`MainFormat[0..3]`,
`ExtraFormat[0..2]` of channel 2) are **identical** on both cameras (H.265 2304×1296 15 fps GOP 60
VBR 1280; sub H.264 640×480 15 fps VBR 512), so an event cannot switch the encoder to another
profile. The CGI `magicBox.cgi?action=getSystemInfo` answers (`deviceType=iM9-M`, no `processor`
field): the SoC is still unknown; the next CGI call in the same digest session got 401, so the CGI
route was not pushed further.

## Experiment 12 — camera 1 fixed main 10 fps + CBR (since 2026-12-06 16:02:58 BRT)

Request Eduardo ("baixar 15 → 10 fps" + "VBR → CBR", both at once). One login,
`im9-encode/im9-fixa-video.py set 192.168.1.56 10 40 CBR`: channel 2 (index 1) `MainFormat[0..3]`
(all profiles, so they stay identical) FPS 15 → **10**, GOP 60 → **40** (keyframe still every 4 s),
`BitRateControl` VBR → **CBR**, 1280 kbps, H.265 2304×1296 unchanged. Read back at 16:02:58.
Backup `~/im9-encode/encode-192.168.1.56-antes-20261206-160257.json`. Revert:
`python3 im9-fixa-video.py set 192.168.1.56 15 60 VBR` (in `~/im9-encode` on ara). Still on top
of experiments 10 (no detection) and 11 (no HDR); camera 2 unchanged.

**Finding at the switch:** camera 1 was in a hang when the change was written — fixed main mute
since 16:01:17 (fresh RTSP session at 16:02:07: 0 frames in 30 s). The video came back at
**16:02:58.4, the same second `setConfig` returned** (stall 105 s instead of running into the
~6 min watchdog). One case, but it suggests that **rewriting the encode config un-sticks the hung
encoder** — a candidate recovery (the sonda already holds an RPC2 session, no extra login) and a
clue that the hang lives in the encoder/stream state, not in the sensor. To confirm: at the next
hang, rewrite the SAME config (no value change) and see whether the video returns at once.

## Install / update

```bash
# files in /tmp of the host first (scp / devtool push), then:
sh instala.sh ara     # or bnu
```

`instala.sh` installs `/usr/local/bin/canteiro-quadros.py` and the template unit, enables
`canteiro-quadros@<hop>`, and carries over a hand-started record from `~/canteiro-quadros/dados`.

Tests: `python -m pytest scripts/raspberry-pi/ara-raspberrypi/canteiro-quadros/ -q`.

**Experiment 12, first 2 h (16:03–18:05, Sunday, empty site):** camera 1 one stall
(16:13:17, 55 s, `sessao_nova` 0 frames, no camera event); camera 2 none (and no events either).
10 fps + CBR did not remove the hang. `destrava` (im9-sonda) turned on 18:06 for both cameras.

**Result of `destrava` at 2 s (night 2026-12-06 21:00 → 12-07 11:00) and switch-off:** it made
camera 2 worse — stalls ≥ 20 s 32 (vs 8 and 10 the two previous nights, same window), ≥ 60 s 19
(vs 7 and 7), total ~51 min (vs ~17–18), and **3 reboots** (00:09, 01:47, 08:01; 0 before), two of
them after stalls of only 211 s and 252 s. None of the 60 rewrites un-stuck the main at once (the
2026-12-06 20:40 case stayed alone); many short glitches turned into ~40 s stalls ending ~38 s
after the 2 s rewrite. Camera 1 (exp 12): no stall ≥ 60 s and no reboot that night, but two
stall → rewrite → ~40 s → stall again pairs at 10:29 and 10:37. `/var/lib/im9-sonda/DESTRAVA`
removed on **2026-12-07 11:06:35** at Eduardo's OK.

## Experiment 13 — BOTH cameras' fixed main at 10 fps + CBR (since 2026-12-07 11:06:45 BRT)

Request Eduardo ("define 10 fps e taxa fixa em ambas câmeras"). Camera 1 already so since
experiment 12; camera 2 now too, one login: `im9-fixa-video.py set 192.168.1.106 10 40 CBR` →
`MainFormat[0..3]` FPS 15 → **10**, GOP 60 → **40**, VBR → **CBR**, 1280 kbps, H.265 2304×1296,
read back 11:06:45. Backup `~/im9-encode/encode-192.168.1.106-antes-20261207-110643.json`.
Revert: `python3 im9-fixa-video.py set 192.168.1.106 15 60 VBR`. **There is no control camera
any more** for the fixed main: compare camera 2 with its own nights/days before (e.g. 12-04/05,
12-05/06 — HDR still on, detection on), and camera 1 with experiment 12. `destrava` off.

**Experiment 13, first 10 h (2026-12-07 11:07–21:07, Monday).** Camera 2's fixed main was really
at 10 fps from the 11:12 minute on (the open relay session switched by itself, ~5 min after the
write). Relay gaps ≥ 20 s / ≥ 60 s in the same 11:07–21:07 window, days 12-01 → 12-07:
camera 2 9, 12, 6, 11, 5, 9 → **1** (99 s at 11:12:53, at the switch itself; none after it), ≥ 60 s
3–6 → 1, no relay drop, no reboot — with its HDR and detection still on. Camera 1 (10 fps + CBR
since yesterday, plus no HDR, no detection) 20, 21, 29, 14, 6, 7 → **8** (6 ≥ 60 s, longest 156 s),
no reboot, no stall ≥ 300 s: still hanging. One day only; read again after a full weekday.

**Experiment 13, first full weekday (2026-12-08, Tuesday, 07:00–20:25 vs the same window of
12-01 → 12-07).** Relay gaps ≥ 20 s: camera 2 8, 14, 11, 14, 4, 16, 12 → **0** (none ≥ 20 s all
day, no reboot since the switch); camera 1 19, 30, 48, 24, 10, 9, 11 → **3** (sonda: 97 s 07:34,
100 s 14:33, 36 s 15:58, **321 s 16:04 → reboot 16:05:33**, the first since experiment 12).
Night 12-07 21:07 → 12-08 07:00 clean on both. 10 fps + CBR all but cured camera 2; camera 1
much better but not cured, with identical settings.

## Experiment 14 — BOTH cameras' fixed main at 8 fps + CBR (since 2026-12-08 21:57 BRT)

Request Eduardo ("baixe ambas câmeras para 8 fps agora"). One login per camera:
`im9-fixa-video.py set 192.168.1.56 8 32 CBR` (21:57:06) and `… set 192.168.1.106 8 32 CBR`
(21:57:08) → `MainFormat[0..3]` FPS 10 → **8**, GOP 40 → **32** (keyframe every 4 s), CBR
1280 kbps, H.265 2304×1296, read back. Backups `~/im9-encode/encode-192.168.1.56-antes-20261208-215707.json`
and `encode-192.168.1.106-antes-20261208-215710.json`. Revert to experiment 13:
`python3 im9-fixa-video.py set <ip> 10 40 CBR`. Why fps and not bitrate: CBR already removed the
motion-driven bitrate spike, and the 1 h test at 1024 kbps (2026-11-28) showed no clear effect;
fewer frames is less work for sensor, ISP and encoder. Read after 3 weekdays (camera 1 now has
3–4 long stalls a day, one day is noise). If 8 fps does not cure camera 1, the next lever is the
main's resolution (2304×1296 → 1920×1080, ~30 % fewer pixels) — more side effects (mosaic,
recordings, alert crops).

**Experiment 14, first full day (2026-12-09, Wednesday, 07:00–23:06).** Relay gaps ≥ 20 s: camera 2
**0** (no reboot; none since 2026-12-07 11:13); camera 1 **9** (7 without the site-network drop of
20:09–20:12, which hit both cameras), against 3 the day before at 10 fps; longest 388 s at 20:00 →
reboot 20:00:52. 8 fps on the fixed main alone did not improve camera 1.

## Experiment 15 — camera 1: EVERY stream at 8 fps (since 2026-12-09 23:24:11 BRT)

Request Eduardo ("mude todos fps para 8, streams principais e secundários, ambas lentes"). Camera 1
only; camera 2 stays at experiment 14 (PT main and both subs at 15 fps) as the comparison.
`im9-encode/im9-fps.py set 192.168.1.56 8 32` (one login): PT main 15 → **8**, PT sub and fixed sub
15 → **8**, GOP 60 → **32** (keyframe every 4 s); the fixed main was already 8/32. Rate control and
bitrate untouched (PT main and the subs stay VBR). Frames/s across the two mains: 23 → 16; across
all four streams: 53 → 32. At the relay all four at 8.0 fps from the 23:26 minute on (~1 min after
the write this time); mosaic lenses live and Frigate at its usual detect rates right after.
Backup `~/im9-encode/encode-192.168.1.56-antes-20261209-232411.json`; revert:
`python3 im9-fps.py restore 192.168.1.56 encode-192.168.1.56-antes-20261209-232411.json`.

**Experiment 15, days 2026-12-10 → 12-13 (07:00–19:00, site-network drops excluded).** Gaps ≥ 20 s
per day: camera 1 (every stream at 8 fps) **2, 2, 2, 2** (was 24–45 on 12-02 → 12-04, 3–6 on
12-08/09), one reboot (12-12 17:02, after a 383 s stall). Camera 2 (only the fixed main at 8 fps)
was clean from 2026-12-07 11:13 until it rebooted on its own at **2026-12-10 14:01:28** (no stall
before, ~50 s off the network, encode settings intact afterwards); from then on 6, 7, 2, 7 a day,
now also at night with the site empty (22:35–04:33), and 6 reboots by 12-13 00:28. With identical
fixed-main settings the camera with every stream at 8 fps is the stable one: the load that matters
is the camera's total frame load, not the fixed lens alone. (Open alternative: the encoder comes up
badly at boot and a config write re-initialises it — camera 2's clean streak started with a write
and ended with a reboot.)

## Experiment 16 — camera 2: EVERY stream at 8 fps too (since 2026-12-13 18:36:18 BRT)

Request Eduardo ("passe a câmera 2 toda para 8 fps"). `im9-fps.py set 192.168.1.106 8 32` (one
login): PT main, PT sub and fixed sub 15 → **8**, GOP 60 → **32**; fixed main already 8/32 CBR.
Rate control and bitrate untouched. Both cameras are now identical: every stream 8 fps, GOP 32,
fixed main CBR 1280, the rest VBR. At the relay all four camera 2 streams at 8.0 fps from the 18:38
minute; mosaic lenses live, Frigate `canteiro2_pt` detect 5 fps and `canteiro2_fixa` 2 fps as before.
Backup `~/im9-encode/encode-192.168.1.106-antes-20261213-183618.json`; revert:
`python3 im9-fps.py restore 192.168.1.106 encode-192.168.1.106-antes-20261213-183618.json`.
No control camera: read each against its own days above.

**Experiment 16, days 2026-12-14 → 12-21 morning (site-network drops excluded).** Gaps ≥ 20 s per
day 07:00–19:00, weekdays 12-14 → 12-18: camera 1 **0, 1, 0, 1, 1** (whole day 0, 4, 1, 1, 1),
Saturday 0, and 0 on 12-21 until 11:12; one reboot (12-17 11:19, after three stalls of 66, 160
and 129 s from 11:13). Camera 2 **4, 4, 4, 4, 0** (whole day 4, 7, 7, 9, 3), Saturday 1, and 4
on 12-21 by 11:12 (09:19–09:57); stalls still also at night (12-16 → 12-18, 21:14–03:32);
spontaneous reboots 12-14 20:41 and 12-19 22:31, with the 8 fps settings intact after each.
**No data 2026-12-20 03:15 → 12-21 03:32**: the Pi's Wi-Fi link was dead (the 27 h outage that
`wifi-guard/` now repairs), so the relay saw no camera; Sunday does not count, and the
`sessao_expirou` at 12-21 03:31 is the reconnection, not a camera reboot. Camera 1 is practically cured: from 24–45 stalls a day to 0–1. Camera 2 went from 6–7 a day
after its 12-10 reboot to about 4, still with the long night stalls and a reboot every 2–3 days, so
the same settings do not cure it. It was clean on 12-08/09 with a much heavier load (PT and subs at
15 fps), which points to a difference in the unit or its state after a boot rather than load alone.
