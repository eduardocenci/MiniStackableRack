# im9-sonda — the camera's own side of the fixed-lens stalls (read-only)

Request: Eduardo, 2026-12-04 ("vamos implementar as leituras"), after the research report
*Paradas da iM9 no hardware Dahua* (home-ara worktree `reports/`). The fixed-lens main of the
two canteiro iM9 stops for 20 s – 6,5 min while audio and the substream keep flowing; the
monitor `../canteiro-quadros/` measures it from the relay. This probe stamps each stall from the
**camera's** side, so the next experiment can be chosen on evidence. In production since
2026-12-04 14:18 BRT on `ara-raspberrypi2` (`im9-sonda.service`).

## What the iM9 exposes (explored 2026-12-04, firmware 2.800.00IB00N.0.R, hw 1.70, type iM9-M)

The Intelbras build answers only part of the Dahua RPC2 surface (`explora.py`, `explora2.py`,
`explora3.py` here; raw answers in `~/im9-sonda/explora*.json` on the Pi):

| Works | Not there (`InterfaceNotFound`) |
|---|---|
| `global.getCurrentTime`, `global.keepAlive` | the camera log (`log.*` under any name) |
| `eventManager.attach` + `GET /SubscribeNotify.cgi?sessionId=<session>` (event stream) | `magicBox.getUpTime` / `getCPUUsage` / `getMemoryInfo` / `getProcessInfo` / `getSystemInfo` |
| `userManager.getActiveUserInfoAll` (logged-in clients) | `netApp.getNetDataStat`, `WlanManager.getSTAInfo` |
| `Nat.getTurnStatus` (cloud P2P: `Online`, `IsTurnChannel`) | `encode.getConfigCaps` (`encode.getCaps` works) |
| `storage.getDeviceAllInfo` (SD used / total / error) | config tables `T2UServer`, `VSP_PaaS`, `Nat` |
| `mediaFileFind.*` (SD recording files per lens, start/end/bytes/events) | `system.listService`; `system.listMethod` lists only `system.*` |
| `configManager.getConfig` (Encode, Record, MediaGlobal, NetAbort, RTSP, AutoMaintain…) | |

Found on the way: **one event records BOTH lenses** — the SD files of channel 0 (PT) and 1 (fixed)
have the same start/end, flagged `VideoMotion`, even with the fixed lens' own detection off
(camera 1 since 2026-12-04). Both cameras report the cloud P2P `Online` over a TURN relay.

## What it records

`/var/lib/im9-sonda/sonda-YYYY-MM.jsonl`, one JSON line per fact, `cam` = `cam1` (192.168.1.56,
relay `canteiro-alt`) or `cam2` (192.168.1.106, relay `canteiro2-alt`):

| `tipo` | When | Fields |
|---|---|---|
| `evento` | every camera event | `code`, `action` (Start/Stop/Pulse), `index` (0 = PT, 1 = fixed), `dados` |
| `estado` | every 30 s | `rtt_ms` of an RPC2 call, camera clock, `clientes`, `turn`, `sd_usado` |
| `arquivo` | every 5 min (new files only) | `lente`, `ini`, `fim`, `dur`, `bytes`, `eventos` |
| `parada_ini` / `parada_fim` | relay inbound bytes of the fixed main < 6 KB/s for ≥ 10 s (audio only) | `desde`, `dur_s` |
| `sessao_nova` | once per stall, 20 s in (≤ 6/h per camera, TCP and UDP alternating) | `quadros` received in 8 s on a FRESH RTSP session straight to the camera's fixed main |
| `destrava` | only while `/var/lib/im9-sonda/DESTRAVA` exists: once per stall, 60 s in (≤ 4/h per camera) | the camera's `Encode` table read and written back **unchanged** on the live session (no extra login): `ok`, `aos_s`, `s`; the stall's `parada_fim` right after tells whether it un-stuck the main |
| `login`, `erro`, `sessao_expirou`, `eventos_erro`, `login_recusado` | housekeeping | |

**`destrava` (2026-12-06, deployed off).** On 2026-12-06 16:02:58 a real encode change written
during a hang of camera 1 brought its fixed main back in the same second (105 s instead of the
~6 min watchdog). `destrava` tests whether rewriting the SAME config does it too — if yes, it is
both a diagnosis (the hang is in the encoder/stream state) and a recovery. It is the only write
the probe can make, and it is off unless the file exists: `touch /var/lib/im9-sonda/DESTRAVA`
turns it on, `rm` turns it off, no restart. Eduardo asked to wait 2 h of experiment 12 first;
in those 2 h (16:03–18:05) camera 1 still stalled once (16:13:17, 55 s, 0 frames on a fresh
session), so the flag was created on **2026-12-06 18:06** — on for both cameras.

How to read a stall: `sessao_nova.quadros = 0` → the camera's encoder/buffer of that main is
stuck (any client gets nothing); `> 0` → only the relay's session is stuck. `estado.rtt_ms`
normal and events still flowing during the stall → the camera as a whole is alive, only that
main stopped. `arquivo` / `sd_usado` around the stall → was the camera writing the card then.
Compare cam1 with cam2 (control).

## Login safety

Credentials come from the relay's live `~/canteiro-relay/mediamtx.yml` (never typed). One RPC2
session per camera, kept alive; a re-login only when the session expired, ≥ 10 min apart, ≤ 12
per day. A refused login writes `login_recusado`, creates `/var/lib/im9-sonda/BLOQUEADO-<cam>`
and that camera is never tried again until a human deletes the file (rule of 2026-11-28: about
ten refused logins lock an iM9). Nothing is written to the cameras except `destrava` (below), and only while its flag file exists.

## Install / update

```bash
scp im9-sonda.py im9-sonda.service instala.sh eduardocenci@ara-raspberrypi2:/tmp/
ssh eduardocenci@ara-raspberrypi2 'sh /tmp/instala.sh'
```

## First findings (2026-12-04)

**Stall of 14:30:56 (camera 1, 380 s):** the camera's human detection on the PT ran
14:30:11–14:30:40 and its event recording (both lenses) 14:30:06–14:30:51; the fixed main stopped
at 14:30:46–56, right at the end of that recording. The fresh RTSP session 20 s in got **0
frames in 30 s** — the camera itself had no fixed-main video for any client. RPC2 stayed
healthy (≈ 120 ms) and events kept flowing: the camera was alive, only that main had stopped.
The fixed-lens SD file of that event **is missing** (the PT one exists); a 1 s / 628 KB fixed
file appeared at 14:32:14 inside the stall. At 14:37:15 the camera dropped off the network,
rejoined Wi-Fi 31 s later and the RPC2 session was invalid — **the camera rebooted**, and the
video came back with it.

**Every long stall ends in a reboot** (relay-vigia journal since 2026-12-01, camera 1): all 13
fixed-main stalls ≥ 360 s ended with the camera rejoining Wi-Fi (350–430 s long, i.e. a ~6 min
watchdog plus boot); none of the 179 stalls of 20–300 s did. The 6–7 min ceiling of the stalls is
the camera's own watchdog, not a timeout of ours. A stall that ends by itself under ~5 min is
the same hang recovering without a reboot.
