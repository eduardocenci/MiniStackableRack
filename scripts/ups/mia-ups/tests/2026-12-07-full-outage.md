# 2026-12-07 — full outage test, strategy v1 (episode #1)

**Goal.** First real run of strategy v1 end to end: Eduardo unplugged the nobreak
from the wall and let the battery run out, then plugged it back in.

**Setup.** `rack-power` v1 (PR #212), `MODE=live` (Casa Miami), `ACTIONS=on`;
`P1_AFTER_S` 180 · `P2_AFTER_S` 600 · `END_RUNTIME_S` 240 · `END_CHARGE` 15 · hold-off 120 s;
`nut-upsd` `offdelay 60` / `ondelay 120`; load at the start 126 W (UPS), charge 100 %.
Evidence: `GET http://mia-raspberrypi:8796/api/report?episode=1` (SQLite on the Pi),
the minipc journal (it has an RTC), the Pi journal, and what Eduardo saw at the UPS.

## Timeline (UTC; Miami = UTC−5)

Times after 04:14:49 come from the minipc journal and the Pi's NTP-corrected boot time.
The Pi has no RTC. After each power cut it booted with the last time fake-hwclock had
saved, so the events `rack-power` wrote before NTP corrected the clock are dated too
early (see *Lessons* 4).

| UTC | t | What |
|---|---|---|
| 03:35:20 | 0 | Grid lost. 126 W, charge 100 % → **66 % within the first minute** (the CyberPower's estimate collapses under load, as on 26/11), runtime estimate 1410 s |
| 03:35:33 | +13 s | 🔴 *Falta de energia* sent |
| 03:38:21 | +3 min | **Phase 1** (3-min timer). Pi monitor off at once; `vm-stop` VMwindows |
| 03:40:23 | +5 min | VM stopped (2 min after the request) |
| 03:41:46 | +6 min 26 s | `synopoweroff` |
| 03:44:32 | +9 min 12 s | NAS dark, **6 min 11 s after the phase-1 trigger** (VM 2 min + DSM shutdown 2 min 46 s) |
| 03:44:46 | +9 min 26 s | 🟡 *Fase 1 concluída* sent (it waits for the NAS to go dark) |
| 03:45:20 | +10 min | **Phase 2**: minipc `systemctl poweroff` → dark at 03:46:22 (62 s) |
| 03:46:36 | +11 min | 🟡 *Fase 2 concluída* sent. Phase 3: **42 W** (Pi + network + 5G, monitor off) |
| 03:46 → 04:14 | 11 → 39 min | Charge 57 % → 14 % at 42 W ≈ **1.6 %/min**; the runtime estimate went 1980 s → 472 s |
| 04:14:31 | **+39 min** | **Phase 4**: charge < 15 % held 30 s (14 %, runtime 8 min) |
| 04:14:32 | | ⚫ *Bateria no fim* sent |
| 04:14:34 | | NUT `shutdown.return` → OK; Pi `poweroff` (halted at 04:14:49) |
| ≈ 04:15:34 | | Nobreak output **off** (`offdelay` 60 s) |
| ≈ 04:16:34 | | Nobreak output **back on, still on battery**. Eduardo saw the timer icon on the UPS's LCD ~1 min after the cut: `ondelay` 120 s counted from the command, **whether or not the grid was back** |
| 04:16 → 04:20 | | Second run on battery, 75–82 W, LB, 4 → 0 %: the minipc powered on by itself (BIOS *Always On*, kernel 04:17:25) and booted HA + LXCs; the Pi booted; the NAS stayed off |
| ≈ 04:20:37 | ≈ +45 min | **Battery empty**. Hard power loss for the minipc (last journal line 04:20:37) and the Pi |
| ≈ 04:22:50 | | Eduardo plugs the nobreak in. Output on with the grid; minipc kernel 04:23:36 (by itself); Pi boot 04:23:00 |
| 04:25:02 | | 🟢 *Energia voltou* sent. It had been queued right after the boot and was sent once the network was up (5 attempts) |
| 04:25:04 | | Wake-on-LAN NAS → no answer |
| ≈ 04:25 | | minipc, Proxmox, HA, docker LXC answering (~2½ min after the grid) |
| 04:29:41 | | ⚠ *NAS não voltou* sent |
| 04:33:53, 04:44:39 | | Wake-on-LAN NAS again (by hand), and outlet 4 switched off 15 s and on at 04:41:44 → **NAS still off, outlet 4 at 0.0 W** (it showed 0.7 W of WoL standby when it was shut down without losing power, 07/12 WoL test) |

## Messages (Casa Miami)

| # | Message | Sent | OK? |
|---|---|---|---|
| 1 | 🔴 Falta de energia, autonomia estimada 24 min | +13 s | ✓ |
| 2 | 🟡 Fase 1 concluída — gatilho 3 min | +9 min 26 s | ✓, but 6 min after its trigger (waits for the NAS) |
| 3 | 🟡 Fase 2 concluída — gatilho 10 min | +11 min | ✓ |
| 4 | ⚫ Bateria no fim — 14 %, após 39 min | +39 min | ✓ text, ✗ promise: "tudo religa sozinho" did not hold for the NAS |
| 5 | 🟢 Energia voltou — "o rack ficou **5 s** desligado (de 23:14 a 23:14)" | 04:25 | ✗ wrong: it was dark ~1 min + ~2 min, and on battery again in between (Pi clock) |
| 6 | ⚠ NAS não voltou "**15 min** após a energia voltar … WoL já enviado **duas vezes**" | 04:29 | ✗ it was ~7 min, and WoL had been sent once (fixed text) |

## What matched the plan

- The phases ran on their timers, in order, each confirmed on the LAN; the WhatsApp
  messages and the chart went out as designed.
- The minipc shut down in 62 s and came back by itself both times power returned.
- The 2-min hold-off was right: the charge read 66 % one minute in, with 100 % of energy left.
- The ⚫ message was sent before the Pi powered off, and the evidence report rebuilt the outage.

## What did not

1. **The CyberPower turned its output back on, on battery**, 2 min after `shutdown.return`.
   That booted the minipc and the Pi into a near-empty battery, which died 4 min later
   and cut the minipc hard: exactly the unclean end v1 was built to avoid.
2. **The NAS did not come back.** It had been shut down cleanly, then lost power: its
   network card is unpowered (0.0 W), so Wake-on-LAN cannot reach it. DSM's *Restart
   automatically when power supply issue is fixed* does not apply to a clean shutdown,
   and switching its outlet off and on did not start it either. It needs the power button.
3. The battery lasted **39 min to the end trigger** (≈ 45 min to empty), not the ~55 min
   estimated: the Pi-only phase drew 42 W, close to the estimated 51 W, but the battery
   holds less than the UPS's own model.
4. The Pi's clock after the power cut: wrong dark gap in the 🟢 message, early
   timestamps in the report.

## Lessons learned

| # | Lesson | → Rule / change |
|---|---|---|
| 1 | The CP1000PFCLCD honours `ups.delay.start` unconditionally: after `shutdown.return` the output returns when the timer ends, grid or not | **Never send `shutdown.return` on this UPS.** v1.1 `END_ACTION=drain`: no UPS command; the Pi, network and 5G run until the battery is empty. The CyberPower stays off until the grid returns and then restores its output by itself (seen at 04:22:50) |
| 2 | A Synology that was shut down cleanly and then lost power cannot be woken by Wake-on-LAN, nor by its outlet. The 07/12 WoL test passed only because the NAS kept standby power | The NAS needs a different path after a long outage. ⚠ now tells whoever reads it to press the button. v2 options below |
| 3 | The minipc's BIOS *Always On* brings it back whenever power returns; WoL is only the fallback | Keep it. It is also why a restart on battery (lesson 1) is dangerous |
| 4 | The Pi has no RTC: its clock restarts at the last saved time until NTP syncs | v1.1 waits for NTP sync (≤ 5 min, `ntp_adjtime`) before measuring the dark gap; `/proc/stat btime` is right after the sync |
| 5 | The real battery: 126 W → phase 4 at 39 min; Pi-only draw 42 W ≈ 1.6 %/min; the last 15 % goes fast (14 → 9 → 4 % in 2 min) | `END_CHARGE` 15 % stays (it only times the ⚫ in drain mode); the chart's planned end moves 55 → 40 min |
| 6 | The NAS takes ~6 min to be dark (VM 2 min + DSM 2¾ min), so phase 1 at 3 min frees its 45 W only at ~9 min | Eduardo: **phase 1 at 1 min** (`P1_AFTER_S` 60), so the NAS is dark at ~7 min |
| 7 | Messages that state numbers must compute them: "15 min" and "duas vezes" were constants | Fixed in v1.1 |

## Changes made — v1.1 (same day)

- `P1_AFTER_S` 180 → **60** (NAS + monitor at 1 min).
- `END_ACTION=drain` (default): ⚫ message, no `shutdown.return`, no Pi poweroff;
  `END_ACTION=return` keeps v1's behaviour for reference.
- The Pi waits for NTP sync before resolving a dark gap.
- ⚠ message: real elapsed time, real WoL count, and the "aperte o botão do NAS" hint.
- Chart: triggers drawn from the live thresholds (FASE 1 · 1 min), NAS planned off
  6.2 min after phase 1, planned end 40 min, labels no longer overlap.
- **Recharge**: after an episode closes, the 60-s samples stay tied to it until the
  battery is full (100 %, no `CHRG`). Event `recharged` gives the recharge time; the
  report has a *Recharge* section (one row per 15 min). Episode #1 is being recorded
  now (28 % at 04:29, still `OL CHRG`). For this episode only, the start of the count
  is the pre-NTP "grid back" of 04:14:39 instead of ≈ 04:22:50, so subtract ~8 min
  from its `recharged` time.
- 19 offline tests (`test_end_drains_without_ups_command`, `test_end_action_return_is_v1`,
  `test_recharge_is_tracked_until_full`, `test_chart_triggers_follow_config`, …) run at image build.

## Open — v2

- **NAS after a long outage — decided (Eduardo, 07/12):** the DSM UPS client puts the
  NAS in **Safe Mode at 1 min** (`delay_time 1`, set the same night) and rack-power
  only confirms it (`NAS_MODE=safemode`, falls back to `synopoweroff` if `/volume1`
  is still mounted after 4 min). To measure in the next test: the Safe Mode draw
  (outlet 4 in HA), that DSM restarts it after the power loss, and what it does when
  the grid returns before the battery is empty.
- Draining the battery to 0 % on every long outage shortens lead-acid life.
  Revisit once the recharge time is known.
- Read the recharge time from this episode's report when `recharged` appears.
