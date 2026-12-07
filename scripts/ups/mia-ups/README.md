# mia-ups — the mia rack nobreak and its power-outage strategy

Nobreak do rack da mia, estratégia de falta de energia: desligamento suave em
fases (NAS → minipc → Raspberry Pi por último), avisos no WhatsApp (Casa Miami)
e religamento automático quando a energia volta. Os testes ficam em [`tests/`](tests/).

> **Status (2026-12-07): strategy v1.1 is LIVE** — `rack-power` on
> mia-raspberrypi ([`../../raspberry-pi/mia-raspberrypi/docker/rack-power/`](../../raspberry-pi/mia-raspberrypi/docker/rack-power/README.md)),
> `MODE=live` (Casa Miami), `ACTIONS=on`. v1 went live 2026-12-06 20:42 EST; the
> first full outage test (07/12, [`tests/2026-12-07-full-outage.md`](tests/2026-12-07-full-outage.md)) gave v1.1 the same night: phase 1 at
> **1 min**, **no `shutdown.return`** (the CyberPower restarts its output on battery),
> NTP-safe dark gap, recharge time. Same day, decisão Eduardo: the NAS goes into
> **DSM Safe Mode at 1 min** (its own UPS client, `ups_wait_time 1`) instead of
> `synopoweroff`, so that DSM restarts it after the power loss: `NAS_MODE=safemode`.
> Outage test #2 the same day ([`tests/2026-12-07-safemode-outage.md`](tests/2026-12-07-safemode-outage.md)):
> DSM rebooted the NAS by itself when the grid returned, but Safe Mode still draws 38 W
> (battery at LB in 15 min) → **v1.2, decisão Eduardo:** 60 s after Safe Mode is seen,
> Home Assistant switches the NAS's Tapo outlet 4 **off**, and on again when the grid
> returns (outlet 4 *power-on behavior* = `on`, so it also comes back by itself after
> the battery ran out). Not yet tested with an outage.

## The device

| | |
|---|---|
| Model | **CyberPower CP1000PFCLCD** — 1000 VA / 600 W, sine wave, 2 × 12 V lead-acid (24 V) |
| Data | USB → `mia-raspberrypi` since 2026-11-26, read by the `nut-upsd` container ([`../../raspberry-pi/mia-raspberrypi/docker/nut-upsd/`](../../raspberry-pi/mia-raspberrypi/docker/nut-upsd/README.md), NUT `usbhid-ups`, `:3493`) |
| Alerts + shutdown | **`rack-power`** on the same Pi (since 2026-12-06) → phases below + WhatsApp **Casa Miami** with the phase chart. `ups-monitor` ([`../../raspberry-pi/mia-raspberrypi/docker/ups-monitor/`](../../raspberry-pi/mia-raspberrypi/docker/ups-monitor/README.md)) keeps recording the episodes for the globalnet card, `MODE=log` (it sent the alerts 26/11 → 06/12) |
| Output | feeds the Tapo P316M **Power Strip Rack** (`192.168.2.52`) — every rack load goes through that strip (strip total 124 W ≈ UPS 120 W) |
| Live values (2026-12-07) | load 20–21 % ≈ **120–125 W**; `battery.runtime` 1440–1710 s at 100 % (UPS's own estimate); `battery.runtime.low` **600**, `battery.charge.low` 10, `battery.charge.warning` 20; `ups.delay.shutdown` **60**, `ups.delay.start` **120** (`nut-upsd` `offdelay`/`ondelay` since 2026-12-06; were 20 / 30) |
| Instant commands the UPS supports | `shutdown.return` (cut the output, bring it back after `ups.delay.start` — **even on battery** on this model, test 2026-12-07: not used), `shutdown.stayoff`, `shutdown.stop`, `load.off(.delay)`, `load.on(.delay)`, beeper, battery test. Through `nut-upsd` only the **`rackpower`** account may send any, and only `shutdown.return` / `shutdown.stop` (since 2026-12-06, for `rack-power`); `monuser` stays read-only |

## What is on it — measured 2026-12-07

Watts from the strip's per-outlet meters (HA `sensor.den_power_strip_rack_power_N`)
and from the UPS load during today's off/on tests.

| Outlet | Device(s) | Running | Off | Remote off | Remote on |
|---|---|---|---|---|---|
| 1 | Verizon 5G Home (internet) | 6.5 W | — | — | — |
| 3 | **Rack**: minipc `mia-proxmox` + network (UCG Max gateway, switches) + GL KVM | 48–52 W at idle, of which **minipc ≈ 12 W idle** (UPS load 20 % → 18 % when it went off; ±6 W, the UPS reads in 1 % = 6 W steps) and network + KVM ≈ 37 W. **Under load the minipc draws ~26 W**: 11-30 03:30 → 12-04 08:45 UTC LXC 102 (`mia-proxmox-docker`, senior) held ~36 % of the host CPU (host load avg 65–75) and outlet 3 sat at **62–64 W** for 4 days (week median 62 W) | minipc ~1 W (WoL standby) | minipc: SSH `systemctl poweroff`, **59 s** to dark | minipc: WoL from the Pi, ping **+37 s**, everything **+2 min** |
| 4 | **NAS** `mia-nas-ds918plus` | 39–48 W (51 W boot peak) | **0.7 W** | stop VMM guest, then `synopoweroff`: **~3 min 10 s** | WoL from the Pi, ping **+2 min 27 s**, everything **+7 min 36 s** |
| 5 | Anker USB supply: **Raspberry Pi 4 + monitor** | 21.9 W = **Pi ≈ 4.5 W + monitor ≈ 17 W** (measured: monitor signal off → 4.2–4.7 W) | — | monitor: `xrandr --output HDMI-1 --off` from the Pi (back with `--auto`); Pi: `shutdown` | Pi boots whenever power is applied |
| 2, 6 | Milwaukee charger, empty | 0 W | | | |

The gateway, switches and KVM share outlet 3 with the minipc, and the strip is
switched only by **mia HA, which runs on the minipc** — so no outlet can be cut
during an outage. Per-device off/on procedures and full timelines:
minipc [`../../proxmox/mia-proxmox/README.md`](../../proxmox/mia-proxmox/README.md#remote-power-off--on--wake-on-lan-verified-2026-12-07),
NAS [`../../synology/mia-synology/README.md`](../../synology/mia-synology/README.md#remote-power-off--on--wake-on-lan-verified-2026-12-07).
The GL KVM has no ATX board.

## Lessons this strategy is built on

| When / where | What happened | Lesson → rule |
|---|---|---|
| **2026-11-26, mia** — 5-min test on battery (episode #1, 19:25:42–19:30:55 UTC, the day the UPS was wired) | Battery % fell **100 → 53 % in 10 s**, then wandered 53–69 %; the 🟠 "abaixo de 20 %" went out **at 54 %** after 11 s (the low rule also fires on the UPS low-battery flag); runtime estimate jumped to 11 min; ended at 59 % | **Never act on % or LB in the first minutes of an episode.** Time on battery is the primary trigger; % / runtime / LB are guards with a hold-off. The NAS, a NUT client set to "until low battery", may enter Safe Mode seconds into any outage → must be checked in the test |
| **2026-12-05, bnu** — first real outage, 43 min on battery | Battery read **100 % for 26 min**, then 98 → 1 % in 17 min; the runtime estimate averaged the whole outage and said "~10 min" 1.5 min before death; the whole rack went dark hard; everything booted by itself ~11 min later | % is not linear and estimates lie late → **shed loads early, by time**. A hard cut is survivable but unclean → finish with a controlled cut (`shutdown.return`) |
| **2026-12-07, mia** — WoL tests | minipc off in 59 s, back in ~2 min; NAS off in ~3 min (VMM guest must be stopped first — `synopoweroff` refuses silently otherwise), back in ~7½ min; tailnet status lags minutes behind reality | Orchestrate from the **Pi over the LAN**, confirm with LAN ping, never `tailscale status`. Wake order: minipc first (fast, HA), NAS second |
| **2026-12-07, mia** — full outage test, v1 ([`tests/2026-12-07-full-outage.md`](tests/2026-12-07-full-outage.md)) | Phases on time; phase 4 at **39 min** (14 %); after `shutdown.return` the nobreak cut its output and **turned it back on 1 min later, on battery** → minipc and Pi booted, battery dead 4 min later; the NAS (shut down cleanly, then without power) did not answer WoL or an outlet cycle; Pi clock wrong after the cut | **Never send `shutdown.return`**: drain to empty, the UPS restores on grid return. NAS needs another path (v2). Phase 1 at 1 min (Eduardo). Wait for NTP before timing the dark gap |
| **2026-12-07, mia** — config found live | The NAS is already a DSM UPS client of `nut-upsd` (Safe Mode at low battery, restart automatically when power returns); the minipc has no UPS client; BIOS *Always On* on the minipc | Keep the NAS's own client as a backstop; the orchestrator does the real work |

## What happened before v1 (until 2026-12-06)

1. Grid lost → after 10 s 🔴 *Falta de energia* (Casa Miami). Nothing shuts down.
2. All loads (~125 W) run on battery until the UPS dies (UPS estimate ~24–28 min; never measured to the end at mia). The NAS may enter Safe Mode at LB.
3. Hard cut: minipc, NAS (if not in Safe Mode), Pi, network all lose power.
4. Grid back → UPS output on → minipc (Always On), NAS (auto-restart), Pi boot by themselves; `ups-monitor` sends ✅ with the dark gap.

## Strategy v1 (live since 2026-12-06)

**Principles.** Shed what is not needed during an outage early and by time;
keep the **Raspberry Pi + network + 5G** (the only path for WhatsApp) to the end,
until the battery is empty: the nobreak then stays off and restores its output
when the grid returns, so everything with *Always On* comes back by itself (v1
had the Pi halt and send `shutdown.return` — the CyberPower restarted on battery,
test 07/12); Wake-on-LAN covers the case where the grid returns before that. Every step announces itself on WhatsApp and is recorded as
evidence on the Pi.

### Shutdown — on battery

| Phase | Trigger (first that happens) | Action | Load after | Message (Casa Miami) |
|---|---|---|---|---|
| 0 · espera | on battery ≥ 10 s | nothing — blips (bnu: nine of 2–8 s) never act | ~125 W | 🔴 *Falta de energia* (exists) |
| **1 · NAS** | **1 min** on battery (v1: 3 min) · or runtime < 15 min / charge < 50 % held 60 s after the first 2 min | Pi turns its monitor off (−17 W); stop VMM guest `VMwindows`; the **NAS's own DSM UPS client enters Safe Mode** 1 min after it sees the outage (`ups_wait_time 1`; at once on LB) and rack-power confirms it (SSH refused / `/volume1` unmounted); **60 s later Home Assistant switches outlet 4 off** (DSM sends no "Safe Mode reached" signal: SSH goes first, the disk arrays ~15 s later — test #2); if it is still mounted after 4 min → `synopoweroff` (v1 path: dark ~6 min after the trigger) | ~80 W until the cut (NAS in Safe Mode **38 W**, measured 07/12), then ~63 W | 🟡 *Fase 1: NAS em modo seguro às hh:mm (levou x min), tomada desligada às hh:mm.* |
| **2 · minipc** | **10 min** · or runtime < 10 min / charge < 35 % held 60 s | `systemctl poweroff` on mia-proxmox (HA, senior, runner; ~1 min) | **42 W** measured 07/12 (estimated ~51 W: network 38 + 5G 6.5 + Pi 4.5 + standby 2) | 🟡 *Fase 2: minipc desligado às hh:mm — Home Assistant e senior fora.* |
| 3 · só o Pi | — | Pi + network keep running: Pi keeps sampling, keeps WhatsApp alive | **42 W** measured | — |
| **4 · fim** | runtime < 4 min · or LB / charge < 15 % held 30 s (never in the first 2 min) | ⚫ last message; **no UPS command** (`END_ACTION=drain`): the Pi, the network and the 5G run until the battery is empty (~5 min more); the nobreak stays off and restores its output when the grid returns | 42 W → 0 | ⚫ *Bateria no fim: o Raspberry Pi, a rede e a internet seguem até a bateria acabar; aí o rack apaga. Quando a energia voltar, o nobreak religa sozinho.* |

If the grid returns during phases 0–3, pending phases are cancelled.

**Measured 2026-12-07** (v1, phase 1 at 3 min): phase 4 at **39 min** (14 %), empty at
≈ 45 min; the Pi-only phase drew 42 W ≈ 1.6 %/min. The estimate below (kept for the
record) expected ~55 min: the battery holds less than the UPS's own model.

**Energy budget** (estimate on the UPS's own model: 1710 s at 120 W ≈ 57 Wh usable).

| Window | Load | Used | Cumulative |
|---|---|---|---|
| 0–3 min | 125 W | 6.3 Wh | 11 % |
| 3–6 min (NAS stopping, monitor off) | 108 W | 5.4 Wh | 21 % |
| 6–10 min | 63 W | 4.2 Wh | 28 % |
| 10–11 min (minipc stopping) | 63 W | 1.1 Wh | 30 % |
| 11 min → end | 51 W | 40 Wh | → 100 % |

So everything but the Pi (and the network it needs) is off with **~70 % of the
battery left** — well above the "last 20 % for the Pi" goal — and the Pi phase
lasts **~47 min** (linear estimate; lead-acid gives more at low load, an aged
battery less). Expected total on battery ≈ **55 min**, against ~25 min today.
The test measures the real numbers.

### Power return

```mermaid
flowchart TD
  V["Energia volta"] --> Q{"Pi ainda ligado?"}
  Q -->|"sim — fases 1–2 rodaram"| A1["✅ Energia voltou (10 s)<br/>rede estável por 2 min"]
  A1 --> A2["WoL minipc → espera ping<br/>HA religa a tomada 4 do NAS → DSM boota<br/>WoL NAS só 2 min depois, se faltar"]
  Q -->|"não — a bateria acabou"| B1["nobreak religa a saída com a rede<br/>minipc liga sozinho (Always On)<br/>tomada 4 volta ligada (power-on behavior = on)<br/>NAS: DSM boota após a queda — a testar"]
  B1 --> B2["Pi boota, registra o apagão<br/>✅ com o tempo no escuro"]
  A2 --> C["Pi confere em até 12 min:<br/>WoL de novo no que faltar"]
  B2 --> C
  C --> D["✅ Rack de volta: minipc x min, NAS y min,<br/>serviços OK + relatório do teste"]
```

- **Flapping**: on battery again while waking → back to phase 0 of a new
  episode (the timers restart; a near-empty battery reaches phase 4 fast through
  its guards).
- **Nothing comes back** within 15 min → ⚠ *NAS / minipc não voltou* with the last
  reading.

## Implementation (built 2026-12-06)

| Piece | Where | What |
|---|---|---|
| `rack-power` container | mia-raspberrypi `docker/rack-power/` (`:8796`) | the phases above, reading `nut-upsd` every 1 s; actions over ssh with forced commands; Wake-on-LAN; WhatsApp via the bnu WAHA with the **phase chart** (`chart.py`: a bar per minute on battery by load, every trigger as a red dashed line with its rule, the current phase, **AGORA**); the evidence recorder and `/api/report`. 15 offline tests run at image build; `--simulate` runs a whole outage against a fake UPS |
| NUT | `nut-upsd` (`entrypoint.sh`, `ups.conf`) | account `rackpower` (`shutdown.return`, `shutdown.stop` only; password in `~/nut-upsd/nut-upsd.env` and `~/rack-power/rack-power.env` on the Pi); `offdelay 60`, `ondelay 120`. Checked: login OK, any other command `ERR ACCESS-DENIED`. **Unused since v1.1**: `shutdown.return` restarts the output on battery |
| Pi itself | `/usr/local/bin/rack-power-host` ← `../../raspberry-pi/mia-raspberrypi/rack-power-host/` | forced command: `monitor-off` · `monitor-on` · `poweroff` · `bootinfo` (monitor off/on checked live) |
| minipc | `/usr/local/sbin/rack-power-minipc` ← `../../proxmox/mia-proxmox/rack-power/` | forced command, `from="192.168.2.10"`: `poweroff` · `bootinfo` · `journal-prev` · `journal-boot` |
| NAS | `~globalnet/bin/rack-power-nas.sh` ← `../../synology/mia-synology/rack-power/` | forced command, `from="192.168.2.10"`: `vm-list` · `vm-running` · `vm-stop` · `poweroff` · `bootinfo` · `log` (sudo password = first stdin line, from `rack-power.env`) |
| `ups-monitor` (mia) | `docker/ups-monitor/compose.yml` | `MODE=log` (no WhatsApp — `rack-power` sends them, with the chart) and `LOW_HOLDOFF_S=120` (the 26/11 false 🟠) |
| NAS DSM UPS client | DSM | **Safe Mode at 1 min** since 2026-12-07 (`delay_time 1` = `ups_wait_time="1"` in `/usr/syno/etc/ups/synoups.conf`; was "until low battery"): this is now phase 1 for the NAS (`NAS_MODE=safemode` in rack-power). Test #2: DSM started it 2 s after `onbatt`, not at 1 min — open |
| NAS outlet | HA (Tapo P316M via Matter) | `switch.den_power_strip_rack_switch_4`, switched by rack-power with `HA_TOKEN` (`NAS_CUT_AFTER_S` 60); `select.den_power_strip_rack_power_on_behavior_4` = **`on`** since 2026-12-07 (the others stay `previous`); DSM *Restart automatically when power supply issue is fixed* = on (`rc_power_config`) |
| Registration | globalnet | `mia_rack_power` in `architecture.yaml`, runbook `rack-power`, fleet check clean for it |

Messages (wording in `rack_power.py` → `Engine.text()`; examples from the dry run):

- 🔴 *MIA — Falta de energia* às 20:41. O rack está no nobreak: carga 123 W · bateria 99 % · autonomia estimada 23 min. Plano: aos 1 min desligo o NAS e o monitor do Pi; aos 10 min o minipc (Home Assistant, senior). O Raspberry Pi, a rede e a internet ficam até o fim e avisam aqui.
- 🟡 *MIA — Fase 1 concluída* — gatilho: 1 min na bateria (20:42). NAS desligado às 20:47 (levou 3 min 10 s); monitor do Pi apagado às 20:44. Agora: carga 64 W · … Próximo: minipc aos 10 min na bateria.
- 🟡 *MIA — Fase 2 concluída* — gatilho: 10 min na bateria (20:51). minipc desligado às 20:52 — Home Assistant e senior fora. Fase 3: só o Raspberry Pi, a rede e a internet. …
- ⚫ *MIA — Bateria no fim* — autonomia 8 min · bateria 14 %, após 39 min na bateria. O Raspberry Pi, a rede e a internet seguem até a bateria acabar (poucos minutos); aí o rack apaga …
- 🟢 *MIA — Energia voltou* … → ✅ *MIA — Rack de volta*: minipc em 2 min 47 s, Home Assistant em …, NAS em … (link to the report) · or ⚠ *… não voltou* after 15 min (with the real WoL count and, for the NAS, "precisa apertar o botão dele").

The wording is Eduardo's call — change it in `Engine.text()`.

## Test protocol — full outage test

**Before.** All green on globalnet; UPS charged (≥ 95 %, `OL`); `rack-power` in
`MODE=live` + `ACTIONS=on` with every probe `open` (`curl http://mia-raspberrypi:8796/api/status`); someone on site or reachable for the end (to plug back in); the
Pi's clock synced; note boot ids of Pi, minipc and NAS.

**Run.**
1. Unplug the nobreak from the wall (not the strip). Write down the time.
2. Do nothing. Expected (v1.1): 🔴 at +10 s, 🟡 fase 1 at ~+7 min (trigger at 1 min,
   message when the NAS is dark), 🟡 fase 2 at +11 min, ⚫ at ~39 min, the rack dark
   ~5 min later when the battery is empty.
3. Wait ≥ 5 min dark, then plug the nobreak back in.
4. Expected: output on with the grid (seen ~1 min in the v1 test), minipc and Pi boot by
   themselves, Pi waits for NTP and reports the dark gap; outlet 4 comes back on by
   itself (power-on behavior `on`) and DSM boots the NAS after the power loss (first test
   of v1.2), else ⚠ *NAS não voltou* at 15 min.
5. Also check, grid back **before** the battery is empty (test #2 path, now with the cut):
   HA switches outlet 4 on ~3 min after the grid and the NAS boots by itself.
   Afterwards: the episode's *Recharge* section gives the recharge time.
5. Optional second run (case A): unplug, wait until fase 2 is confirmed, plug back
   → WoL path.

**Evidence the Pi collects** (`rack-power`, SQLite + one markdown report per episode):

- every UPS variable each 1 s while on battery (status, charge, runtime, load,
  input/output V, battery V) — the discharge curve of this battery;
- LAN reachability every 5 s: minipc `.20`, HA `.21`, docker LXC `.23`, NAS `.15`,
  gateway `.1`, internet (`1.1.1.1`) and the WAHA at bnu;
- each action: trigger, command, start, end, exit code, confirmation time;
- each WhatsApp message: queued, sent, error;
- after power-on, pulled automatically: boot ids and shutdown/boot logs of minipc
  (`journalctl -b -1`) and NAS (`/var/log/messages`), Pi's own halt and boot;
- the dark gap (last reading → boot), as `ups-monitor` already does.

While the Pi is off nothing records — the gap is inferred. Per-outlet watts are
lost once the minipc (HA) is off; the UPS load (6 W steps) is the load signal.

**Pass criteria.** No hard cut of the minipc or NAS (clean shutdown in their
logs); messages in order, none false; Pi lasted to phase 4; output restored and
all services back without a hand on the rack; report complete.

**After.** Report → `tests/YYYY-MM-DD-<name>.md`, lessons learned at the end of
it, thresholds tuned here (v2), and `tests/README.md` index updated.
