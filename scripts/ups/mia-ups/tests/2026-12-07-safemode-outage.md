# 2026-12-07 — outage test #2, NAS in DSM Safe Mode (episode #2)

**Goal.** First run of v1.1 with `NAS_MODE=safemode`: does DSM put the NAS in Safe
Mode at 1 min, what does it draw there, and does it come back by itself?

**Setup.** `rack-power` v1.1 (PR #215), `MODE=live`, `ACTIONS=on`, `P1_AFTER_S` 60,
`END_ACTION=drain`, `NAS_MODE=safemode`; DSM UPS client `ups_wait_time="1"`.
Load at the start 126 W, charge 99 %. Eduardo unplugged the nobreak and plugged it
back in after the ⚫ message, **before the battery was empty**.
Evidence: rack-power log + `GET http://mia-raspberrypi:8796/api/report?episode=2`,
the NAS's `/var/log/ups.log`, Home Assistant history of the Tapo P316M outlets
(HA runs on the minipc, so it has no data between 08:14:49 and 08:25:08).

## Timeline (Miami, UTC−5)

| Time | t | What |
|---|---|---|
| ≈ 08:05:58 | 0 | Grid lost. 126 W; charge 99 % → 60 % in 10 s (the CyberPower collapse again), estimate 14 min |
| 08:06:02 | +4 s | NAS `synoups onbatt` |
| **08:06:04** | **+6 s** | NAS **`synoups waittimeup`** → DSM starts Safe Mode. Not after 1 min: 2 s after `onbatt` |
| 08:06:10 | +12 s | 🔴 *Falta de energia* |
| 08:07:00 | +1 min | Phase 1: Pi monitor off, `vm-stop` (the VM was already being stopped by DSM) |
| 08:08:05 | +2 min | NAS SSH refused → rack-power counts it as Safe Mode; 🟡 *Fase 1* at 08:08:06 |
| 08:08:05 → 08:08:40 | | Outlet 4 (NAS) **47 W → 38 W**, and it stays at ~38 W |
| 08:14:42 | +8¾ min | Phase 2 (runtime < 10 min / 31 %): minipc `poweroff` |
| 08:15:46 | +9¾ min | Phase 3: UPS load **13 % ≈ 78 W** (Pi + network + 5G ≈ 42 W, plus the NAS in Safe Mode ≈ 38 W) |
| 08:21:02 | **+15 min** | Phase 4: the nobreak raised LB → ⚫ *Bateria no fim* (drain: no UPS command) |
| 08:21:33 | +15½ min | Grid back (plugged in), min charge 12 %; 🟢 *Energia voltou* |
| ≈ 08:22:30 | | **NAS reboots itself out of Safe Mode** (DSM `synoups online` → "UPS back to On-Line and reboot") |
| 08:23:23 | | Wake-on-LAN minipc (it had been shut down with the power on, so *Always On* did not apply); Pi monitor on |
| 08:24:02 | +2 min 39 s | minipc answering; WoL to the NAS (not needed: it was already booting) |
| 08:24:12 | +2 min 49 s | NAS SSH answering, `/volume1` mounted; DSM booted at 08:24:31 |
| 08:24:28 | | DSM logs `lowbatt` (UPS `OL CHRG LB` at 12 %) then `online`: no new Safe Mode |
| 08:24:31 | | ✅ *Rack de volta*: minipc 2 min 39 s, HA 3 min 08 s, NAS 2 min 58 s |

## What matched the plan

- DSM put the NAS in Safe Mode, rack-power confirmed it and reported it, and when the
  grid came back DSM **rebooted the NAS by itself**: no button, no WoL needed.
  This answers the open question of the first test for the grid-back-early case.
- All four phases and all six messages; the rack was back in under 3 min.

## What did not

1. **Safe Mode saves almost nothing: 47 → 38 W.** Safe Mode keeps the box powered
   (disks, fans, LEDs) — it only stops services and unmounts the volume. With it the
   phase-3 load was 78 W instead of 42 W, and the battery reached LB at **15 min**
   instead of 39 min in test #1.
2. **DSM started Safe Mode 2 s after `onbatt`**, not 1 min (`ups_wait_time="1"`).
   Consequence: any outage longer than DSM's 5-s poll puts the NAS in Safe Mode and
   costs it a reboot when the grid returns.
3. Not tested: the battery running out while the NAS is in Safe Mode (DSM should then
   restart it as after an unclean power loss).

## Lessons learned

| # | Lesson | → Rule / change |
|---|---|---|
| 1 | DSM Safe Mode = volume unmounted, box still on at ~38 W | Safe Mode is the *safe-to-cut* state, not the power saving. Proposal v2: once rack-power confirms Safe Mode, switch **outlet 4 off through Home Assistant** (HA is up until phase 2), and on again when the grid returns |
| 2 | From Safe Mode, grid back → DSM reboots by itself (`synoups` `UPSRestart`) | Keep Safe Mode as the NAS's phase 1 |
| 3 | `ups_wait_time="1"` did not delay Safe Mode | Check the DSM UI value / unit; until then a blip of a few seconds reboots the NAS |
| 4 | Tapo P316M outlets all have *power-on behavior* `previous` (HA `select.den_power_strip_rack_power_on_behavior_N`) | If outlet 4 is switched off and the battery then runs out, it stays **off** when the grid returns — v2 must turn it back on (rack-power → HA, and/or set outlet 4 to `on`) |
| 5 | DSM gives no outside signal that Safe Mode is reached: SSH goes at 08:08:00, the disk arrays at 08:08:13, then silence | Cut on a fixed wait after SSH is gone (decisão Eduardo: 60 s), not on a NAS-side hook |

## Changes made — v1.2 (same day, decisão Eduardo)

- `NAS_CUT_AFTER_S` **60**: 60 s after Safe Mode is seen, rack-power asks Home Assistant
  to switch `switch.den_power_strip_rack_switch_4` off and checks it reads `off`. The 🟡
  *Fase 1* message says "tomada desligada às hh:mm" (or ⚠ if HA failed). A grid return
  during the wait cancels the cut.
- Grid back: as soon as HA answers, outlet 4 **on** (retried every 30 s); WoL to the NAS
  only 2 min later as a fallback; the ⚠ says to switch the outlet on if HA never did.
- `select.den_power_strip_rack_power_on_behavior_4` = **`on`** (was `previous`): after the
  battery ran out, outlet 4 is on as soon as the strip has power, without HA.
- DSM *Restart automatically when power supply issue is fixed* confirmed on (`rc_power_config`).
- `HA_TOKEN` (root `.env` `MIA_HA_TOKEN`) added to the Pi's `rack-power.env`. 26 offline tests.

## Recharge (episode #1, from its report)

From 0 % to 100 % took **8 h 21 min** after the grid returned (count from the pre-NTP
04:14:39, so ≈ **8 h 13 min** from the real 04:22:50). It sat at 28 % for the first
~45 min, then ~2.5 %/15 min (≈ 10 %/h) at 126 W of load. Episode #2 (from 12 %) is
being recorded.
