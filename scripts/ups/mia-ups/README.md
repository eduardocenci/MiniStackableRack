# mia-ups — the mia rack nobreak and its power-outage strategy

Nobreak do rack da mia, estratégia de falta de energia: desligamento suave em
fases (NAS → minipc → Raspberry Pi por último), avisos no WhatsApp (Casa Miami)
e religamento automático quando a energia volta. Os testes ficam em [`tests/`](tests/).

> **Status (2026-12-07): strategy v1 = DESIGN, not implemented.** What runs
> today only alerts (see *What happens today*). The pieces to build are listed
> in *Implementation*; after that comes the full test (*Test protocol*), its
> evidence goes to `tests/`, and a lessons-learned pass tunes v1 → v2.

## The device

| | |
|---|---|
| Model | **CyberPower CP1000PFCLCD** — 1000 VA / 600 W, sine wave, 2 × 12 V lead-acid (24 V) |
| Data | USB → `mia-raspberrypi` since 2026-11-26, read by the `nut-upsd` container ([`../../raspberry-pi/mia-raspberrypi/docker/nut-upsd/`](../../raspberry-pi/mia-raspberrypi/docker/nut-upsd/README.md), NUT `usbhid-ups`, `:3493`) |
| Alerts | `ups-monitor` on the same Pi ([`../../raspberry-pi/mia-raspberrypi/docker/ups-monitor/`](../../raspberry-pi/mia-raspberrypi/docker/ups-monitor/README.md)) → WhatsApp **Casa Miami** |
| Output | feeds the Tapo P316M **Power Strip Rack** (`192.168.2.52`) — every rack load goes through that strip (strip total 124 W ≈ UPS 120 W) |
| Live values (2026-12-07) | load 20–21 % ≈ **120–125 W**; `battery.runtime` 1440–1710 s at 100 % (UPS's own estimate); `battery.runtime.low` **600**, `battery.charge.low` 10, `battery.charge.warning` 20; `ups.delay.shutdown` 20, `ups.delay.start` 30 |
| Instant commands the UPS supports | `shutdown.return` (cut the output, bring it back when the grid returns), `shutdown.stayoff`, `shutdown.stop`, `load.off(.delay)`, `load.on(.delay)`, beeper, battery test. `nut-upsd` exposes **none** of them today (read-only by design) |

## What is on it — measured 2026-12-07

Watts from the strip's per-outlet meters (HA `sensor.den_power_strip_rack_power_N`)
and from the UPS load during today's off/on tests.

| Outlet | Device(s) | Running | Off | Remote off | Remote on |
|---|---|---|---|---|---|
| 1 | Verizon 5G Home (internet) | 6.5 W | — | — | — |
| 3 | **Rack**: minipc `mia-proxmox` + network (UCG Max gateway, switches) + GL KVM | 48–52 W, of which **minipc ≈ 12 W** (UPS load 20 % → 18 % when it went off) and network + KVM ≈ 38 W | minipc ~1 W (WoL standby) | minipc: SSH `systemctl poweroff`, **59 s** to dark | minipc: WoL from the Pi, ping **+37 s**, everything **+2 min** |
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
| **2026-12-07, mia** — config found live | The NAS is already a DSM UPS client of `nut-upsd` (Safe Mode at low battery, restart automatically when power returns); the minipc has no UPS client; BIOS *Always On* on the minipc | Keep the NAS's own client as a backstop; the orchestrator does the real work |

## What happens today (before v1)

1. Grid lost → after 10 s 🔴 *Falta de energia* (Casa Miami). Nothing shuts down.
2. All loads (~125 W) run on battery until the UPS dies (UPS estimate ~24–28 min; never measured to the end at mia). The NAS may enter Safe Mode at LB.
3. Hard cut: minipc, NAS (if not in Safe Mode), Pi, network all lose power.
4. Grid back → UPS output on → minipc (Always On), NAS (auto-restart), Pi boot by themselves; `ups-monitor` sends ✅ with the dark gap.

## Strategy v1 (proposed)

**Principles.** Shed what is not needed during an outage early and by time;
keep the **Raspberry Pi + network + 5G** (the only path for WhatsApp) to the end;
the Pi turns itself off last and has the nobreak cut and restore the power, so
everything comes back by itself; Wake-on-LAN covers the case where the grid
returns before that. Every step announces itself on WhatsApp and is recorded as
evidence on the Pi.

### Shutdown — on battery

| Phase | Trigger (first that happens) | Action | Load after | Message (Casa Miami) |
|---|---|---|---|---|
| 0 · espera | on battery ≥ 10 s | nothing — blips (bnu: nine of 2–8 s) never act | ~125 W | 🔴 *Falta de energia* (exists) |
| **1 · NAS** | **3 min** on battery · or runtime < 15 min / charge < 50 % held 60 s after the first 2 min | Pi turns its monitor off (−17 W); stop VMM guest `VMwindows`, then `synopoweroff` the NAS (~3 min) | ~63 W | 🟡 *Fase 1: NAS desligado às hh:mm (levou x min). Carga 125 → 65 W.* |
| **2 · minipc** | **10 min** · or runtime < 10 min / charge < 35 % held 60 s | `systemctl poweroff` on mia-proxmox (HA, senior, runner; ~1 min) | **~51 W** (network 38 + 5G 6.5 + Pi 4.5 + standby 2) | 🟡 *Fase 2: minipc desligado às hh:mm — Home Assistant e senior fora.* |
| 3 · só o Pi | — | Pi + network keep running: Pi keeps sampling, keeps WhatsApp alive | ~51 W | — |
| **4 · fim** | runtime < 4 min · or LB / charge < 15 % held 30 s (never in the first 2 min) | ⚫ last message; Pi `upsmon` raises FSD → Pi halts → NUT sends **`shutdown.return`**: output off after `ups.delay.shutdown` 20 s, back `ups.delay.start` 30 s after the grid returns | 0 W | ⚫ *Bateria no fim: o Raspberry Pi desliga agora e o nobreak corta a saída. Internet e rack fora até a energia voltar — tudo religa sozinho.* |

If the grid returns during phases 0–3, pending phases are cancelled.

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
  A1 --> A2["WoL minipc → espera ping<br/>WoL NAS"]
  Q -->|"não — nobreak cortou a saída"| B1["nobreak religa a saída (+30 s)<br/>minipc e NAS ligam sozinhos<br/>(Always On / auto-restart)"]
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

## Implementation (to build after Eduardo's OK)

| Piece | Where | What |
|---|---|---|
| `rack-power` container (new) | mia-raspberrypi `docker/rack-power/` | state machine above, reading `nut-upsd` every 1 s; runs the phase actions, WoL (`wol.py`), confirmations by LAN ping; WhatsApp via WAHA (same creds pattern as `ups-monitor`); **evidence recorder** (below); `/api/timeline`, `/api/report` |
| NUT primary on the Pi | `nut-upsd` + host `upsmon` | add one local admin user allowed `instcmds = shutdown.return` (the `monuser` account stays read-only); Pi `upsmon` primary with `SHUTDOWNCMD`/`POWERDOWNFLAG`, so the halt ends with the UPS cutting and restoring the output |
| minipc access | mia-proxmox `authorized_keys` | a key for the Pi limited by `command="systemctl poweroff"` |
| NAS access | env file on the Pi (chmod 600, not in git) | DSM user + sudo password for `synowebapi … Guest.Action shutdown` and `synopoweroff` |
| `ups-monitor` fix | its rule | ignore % and LB in the first 2 min of an episode (the 26/11 false 🟠) |
| NAS DSM UPS client | DSM | keep as backstop; set from the test result (Safe Mode at onset or not) |
| Monitor | Pi | phase 1: `DISPLAY=:0 XAUTHORITY=/home/eduardocenci/.Xauthority xrandr --output HDMI-1 --off` (verified 2026-12-07: 21.9 → 4.5 W); back with `--auto` on power return. X has no DPMS extension; the container needs the X socket or runs it through the host |
| Registration | globalnet | `architecture.yaml` (`kind: docker` under mia-raspberrypi), runbook `rack-power`, `make fleet` clean |

WhatsApp wording above is a draft: what goes to Casa Miami is Eduardo's call.

## Test protocol — full outage test

**Before.** All green on globalnet; UPS charged (≥ 95 %, `OL`); `rack-power` in
`MODE=live`; someone on site or reachable for the end (to plug back in); the
Pi's clock synced; note boot ids of Pi, minipc and NAS.

**Run.**
1. Unplug the nobreak from the wall (not the strip). Write down the time.
2. Do nothing. Expected: 🔴 at +10 s, 🟡 fase 1 at +3 min, 🟡 fase 2 at +10 min,
   ⚫ at ~55 min, then the rack goes dark.
3. Wait ≥ 5 min dark, then plug the nobreak back in.
4. Expected: output on +30 s after the grid, minipc and NAS boot by themselves,
   Pi reports the dark gap, then ✅ *Rack de volta*.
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
