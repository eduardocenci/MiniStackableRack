# canteiro-ptz — remote aiming of the iM9's PT lens (ara-raspberrypi2)

CLI for nudging the canteiro camera's motorized PT lens over ONVIF and
checking the result, from anywhere on the tailnet.

**Manual tool only.** Since 2026-11-14 (decisão Eduardo) nothing automated
calls it: the timelapse no longer moves the camera (see
[`../timelapse/README.md`](../timelapse/README.md)). The PT lens is parked
at its rest position looking right — the right half of the mosaic
`[fixed lens | PT lens]` that the grids, `/live` and the TV show — so any
manual `move` changes that framing; the firmware does not return the lens
after a manual move. Use `snap` freely (it moves nothing).

**2nd iM9 (192.168.1.106) — automated since 2026-12-01 (pedido Eduardo).** The
PT lens of the second camera (`canteiro2_pt`, the brita access behind the shed)
is aimed by `canteiro-enquadra` on bnu-raspberrypi (code: `homes/ara/canteiro/enquadra.py`).
It frames a truck, re-checks it 45 s after a move and then every 5 min (since 2026-12-15), and goes back home 2 min after
the Frigate stops seeing a vehicle (since 2026-12-03, pedido Eduardo). The camera's own auto-tracking is off in the Mibo app. That service reaches
this host over SSH with a dedicated key whose `authorized_keys` line is
`restrict,from="<bnu-raspberrypi tailnet IP>",command="/usr/local/bin/canteiro-ptz2-guard"`.
[`canteiro-ptz2-guard`](canteiro-ptz2-guard) accepts only `move <vx> <vy> <s>`
(|v| ≤ 1, 0 < s ≤ 2), `stop`, `casa` or `marca-casa`. `move`/`stop` run this CLI and
`casa`/`marca-casa` run [`canteiro-ptz-preset`](canteiro-ptz-preset.py) (preset 1, below), both with
`CANTEIRO_PTZ_ENV=/etc/canteiro-ptz2.env` (640 root:eduardocenci, `.env`
`ARA_CANTEIRO_CAM2_KEY`). Measured on 2026-12-01 on camera 2: `vx > 0` pans RIGHT, `vy > 0`
tilts UP, and 0.3 s of tilt at 0.4 moves the view by about 11 % of the frame height.
Something attached in front of this lens shows as a blurred column in every frame.

**Home = preset 1 stored in camera 2 (since 2026-12-03).** `canteiro-ptz-preset casa` logs in
once over Dahua RPC2, tilts UP for 3 s, then `GotoPreset 1`: the tilt has backlash, and arriving
from below lands ~40 px low at 640×480 (2 of 2) while arriving from above stayed within 20 px
(7 of 7). `marca-casa` stores the current position as preset 1 (`SetPreset`). The tool allows
at most 6 runs per 10 min and never retries a refused login (the camera locks the account after
about ten refused or rapid logins). A refusal prints the camera's own answer (`codigo`,
`mensagem`): **486 "Busy Here" is not a password lock** — the camera stops opening new RPC2
sessions. On 2026-12-14 it answered that to every login from 09:20 (after seven preset returns
in 46 min plus the framing moves, 19 guard commands in 10 min) until it was restarted from the
Mibo app at 20:40; ONVIF moves kept working and `im9-sonda`'s old session stayed alive. Since
then the guard caps `move` + `casa` + `marca-casa` together at **15 per 10 min** (refused there
with rc 4, the camera is never contacted; `stop` is always allowed), and `canteiro-enquadra`
returns home at most once per 15 min (`ENQ_CASA_INTERVALO_S`). If the preset fails, `canteiro-enquadra` falls back to the
hard stops (up 8 s, right 10 s, then left 2.5 s and down 1.8 s at 0.4): 12 guard commands, so right
after a busy visit they can hit the cap halfway. On 2026-12-18 that left the lens off home from 17:12
to 23:32, because the return restarted at once and used up the cap again. Since 2026-12-19 an
interrupted fallback waits 11 min (cap) or 2 min (camera or network down) before starting over, a
refused preset gets its own log line (`acao: preset_recusado`), and after a 486 the returns skip the
RPC2 login for 1 h (`ENQ_PRESET_PAUSA_S`); the manual `casa` command always tries it.
**What causes the 486 is not proven.** Checked on 2026-12-19: sessions do not pile up (`im9-sonda`'s
client list never showed more than 2 entries before or during the 12-14 and 12-17 refusals), and the
PTZ object does not either (`ptz.destroy` does not exist on this firmware, and
`ptz.factory.instance` returned the same id 2 three times in one session). Since then the tool logs
out even when the login stops halfway, prints `logout` (`true` or the error) and, on a refusal, the
rest of the camera's answer in `resposta`; `canteiro-enquadra` copies both into `enquadra.jsonl`.
To move home somewhere
else: aim the lens (app or `move`), then `python -m canteiro.enquadra marca-casa` in the
`canteiro-enquadra` container (stores preset 1 and `casa.jpg`). The preset survives a camera
restart (checked 2026-12-14 20:42: `casa` right after the restart landed on the home view).

`canteiro-ptz.py` counts each `move` burst from when the request is SENT (2026-12-03): the camera
answers `ContinuousMove` in 0.1–1.2 s, and sleeping after the answer made every burst longer
by that much (the drift seen on 01–02/12/2026).

```bash
ssh eduardocenci@ara-raspberrypi2 "canteiro-ptz move -0.4 0 1"   # pan burst
ssh eduardocenci@ara-raspberrypi2 "canteiro-ptz snap"            # keyframe JPEG
ssh eduardocenci@ara-raspberrypi2 "canteiro-ptz stop"
```

| File | Live copy |
|---|---|
| [`canteiro-ptz-preset.py`](canteiro-ptz-preset.py) | `/usr/local/bin/canteiro-ptz-preset` on ara-raspberrypi2 (755), called only by the guard (`casa`/`marca-casa`, camera 2). Creds: `/etc/canteiro-ptz2.env`; login cap in `/tmp/canteiro-ptz-preset.<uid>` |
| [`canteiro-ptz2-guard`](canteiro-ptz2-guard) | `/usr/local/bin/canteiro-ptz2-guard` (755), forced command of the bnu key |
| [`canteiro-ptz.py`](canteiro-ptz.py) | baked into the `canteiro-timelapse` image as `/usr/local/bin/canteiro-ptz` (see [`../docker/canteiro-timelapse/`](../docker/canteiro-timelapse/)); a host copy stays at `/usr/local/bin/canteiro-ptz` for manual aiming (755). Creds: env in `~/canteiro-timelapse/env/canteiro-ptz.env` (container) and `/etc/canteiro-ptz.env` (host copy) |
| credentials | `/etc/canteiro-ptz.env` (640 root:eduardocenci — CAM_HOST/CAM_USER/CAM_PASS, mirror of `.env` `ARA_CANTEIRO_CAM_KEY`) |

## Why there is no ONVIF `goto <preset>` (empirical, 2026-08-24, fw 2.800.00IB00N.0.R)

> **Superseded for presets on 2026-12-03:** the iM9 is a Dahua OEM (PTZ protocol DH-SD1), and
> Dahua's **RPC2** API (`/RPC2_Login` md5 challenge → `ptz.factory.instance {channel:0}` →
> `ptz.start {code: SetPreset|GotoPreset, arg2: n}`) stores and recalls presets 1–25 in the
> camera. `ptz.moveAbsolutely` also answers true, but there is still **no position readback**
> (`ptz.listMethod` has no getStatus; the CGI `getStatus`/`getPresets` answer 400). The Mibo
> app's favorites are NOT camera presets (`GotoPreset` 0/1/2 answered false until `SetPreset`).
> The ONVIF findings below still hold.

Probed live over ONVIF (auth works — WS-UsernameToken digest, user `admin`,
device password):

| Operation | Result |
|---|---|
| `ContinuousMove` + `Stop` | **works** — physically moves the lens |
| `GetStatus` | HTTP 200 but the position is a **fake constant** (0.8, 0.8 forever) |
| `AbsoluteMove`, `RelativeMove` | `ter:ActionNotSupported/NotImplemented` fault, or accepted and inert |
| `GetPresets`/`SetPreset`/home | NotImplemented; PTZ node reports `MaximumNumberOfPresets=0` |

No position feedback + no absolute positioning = a reliable local
"goto preset" cannot be built on this firmware (dead-reckoning drifts and
cannot self-correct). The **Mibo app's favorite positions live in Imou's
cloud API only** — they are not exposed locally, which matches the wider
Imou family behavior. Recall of exact favorites therefore stays in the app;
this CLI covers scripted/remote *aiming* (nudge + look).

Also learned, and worth not re-deriving:

- **RTSP channel 1 (`canteiro`, right half of the mosaic) = the PT lens** =
  ONVIF `Profile000`/`VideoSource000`. Channel 2 (`canteiro-alt`, left
  half) = fixed lens. (DOC-2026-197's lens descriptions predate the lens having moved.)
- The camera's **auto-tracking keeps re-aiming the PT lens** whenever it
  follows someone and returns it to the rest position ~1 min after losing
  the target — any manually set framing is transient while tracking is
  enabled in the Mibo app.
- SOAP faults arrive with **HTTP 200**; parse the body.
- Snapshots must be **keyframe-only** (`ffmpeg -skip_frame nokey`) — HEVC
  mid-GOP grabs from the relay produce gray garbage.
