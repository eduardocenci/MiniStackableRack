# mia-ups — test log

Testes de falta de energia do nobreak da mia (one file per test, newest first).
Protocol: [`../README.md`](../README.md#test-protocol--full-outage-test).

| Date | Test | Strategy | Result | File |
|---|---|---|---|---|
| 2026-12-07 | **Outage #2, NAS in Safe Mode** — unplugged, plugged back after ⚫ (before the battery was empty) | v1.1 `NAS_MODE=safemode` | NAS rebooted by itself out of Safe Mode; Safe Mode draws 38 W (saves 9 W), battery at LB in 15 min; Safe Mode began 2 s in, not 1 min | [2026-12-07-safemode-outage.md](2026-12-07-safemode-outage.md) |
| 2026-12-07 | **Full outage** — nobreak unplugged until the battery was empty, then plugged back | v1 → v1.1 | phases OK; nobreak restarted on battery after `shutdown.return`; NAS did not come back | [2026-12-07-full-outage.md](2026-12-07-full-outage.md) |
| 2026-12-07 | Dry run of a whole outage at 60× (`rack-power --simulate`, fake UPS, nothing switched) — 6 messages with the chart to Casa SmokeTests, in order | v1 | pass | report printed by the run (`~/rack-power/sim.log` on the Pi) |
| 2026-12-07 | Remote off/on of the minipc and the NAS (Wake-on-LAN from the Pi) — no outage | — | pass | [2026-12-07-wol-minipc-nas.md](2026-12-07-wol-minipc-nas.md) |
| 2026-11-26 | 5 min on battery (UPS unplugged), alerts only | before v1 | alerts sent; false 🟠 at 54 % | [2026-11-26-5min-on-battery.md](2026-11-26-5min-on-battery.md) |

Template for each test: goal · setup (strategy version, thresholds, boot ids) ·
timeline (UTC, from the Pi's evidence) · messages sent · what matched the plan ·
what did not · **lessons learned** · changes made to the strategy (link the PR).
