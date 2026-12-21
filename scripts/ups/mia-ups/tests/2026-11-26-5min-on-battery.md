# 2026-11-26 — 5 min on battery (alerts only)

Recorded retroactively on 2026-12-07 from `ups-monitor`'s SQLite on
mia-raspberrypi (`/var/lib/ups-monitor/ups.db`, episode #1, samples every ~10 s).

**Goal.** First transfer to battery after the UPS was wired to the Pi (same day).
**Setup.** `ups-monitor` live → Casa Miami; no shutdown automation; NAS not yet a
UPS client (per the docs of the time).

## Timeline (UTC)

| Time | Reading / event |
|---|---|
| 19:25:32 | `OL`, input 119 V, load 21 %, battery 100 % |
| 19:25:42 | `OB DISCHRG` — on battery |
| 19:25:52 | input 0 V, battery **53 %** (100 → 53 in ≤ 10 s), load 20 % |
| 19:25:53 | 🔴 *MIA — Falta de energia* queued: "Bateria 53 % · carga 20 % (~120 W) · autonomia estimada 11 min" |
| 19:25:54 | 🟠 *Bateria do nobreak abaixo de 20 %* queued — at **54 %**, 11 s into the outage |
| 19:26 → 19:30 | battery wandered 53 → 69 → 56 %, load 20–21 % |
| 19:30:55 | `OL CHRG` — grid back; battery 59 % |
| 19:31:09 | ✅ *Energia voltou* "o nobreak ficou 5 min na bateria … chegou a 50 %" |

## Lessons learned

- The CyberPower's charge % collapses as soon as it is loaded and recovers a little
  — useless as a trigger in the first minutes.
- The 🟠 rule (`battery < 20 %` **or** the UPS low-battery flag) fired at 54 %:
  a false alert. → v1: ignore % and LB in the first 2 min of an episode.
- 5 min at ~120 W did not drain the battery; the real runtime is still unknown.
- Messages went out on battery: network + 5G were on the UPS and WAHA (at bnu)
  was reachable.
