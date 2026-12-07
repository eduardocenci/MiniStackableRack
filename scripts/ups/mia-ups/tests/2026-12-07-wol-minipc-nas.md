# 2026-12-07 — remote off/on of the minipc and the NAS (no outage)

**Goal.** Prove each big load can be switched off cleanly and switched on again
only by a command from mia-raspberrypi (Wake-on-LAN) — the building blocks of
strategy v1. Grid stayed on.

**Evidence.** mia-raspberrypi pinged each device every 5 s (raw logs on the Pi:
`~/wol-test-20261207.log`, `~/wol-nas-test-20261207.log`,
`~/wol-nas-ports-20261207.log`); boot ids and logs read on the devices; per-outlet
watts from mia HA; UPS load from `ups-monitor`.

## minipc (mia-proxmox)

| UTC | Event |
|---|---|
| 00:08:49 | `systemctl poweroff` (boot id `f9021496…`) |
| 00:09:34 | all guests stopped (HA VM the slowest, +42 s) |
| 00:09:48 | no ping — off (**59 s**). UPS load 20–22 % → **18 %** |
| 00:09:48 → 00:17:44 | ~80 pings, zero answers |
| 00:17:12 | magic packet from the Pi |
| 00:17:30 | kernel up, new boot id `9a3ee05c…` (+18 s) |
| 00:17:49 | ping (**+37 s**) · 00:18:16 n8n ready · 00:19:15 HA started (**+2 min 03 s**) |

## NAS (mia-nas-ds918plus)

| UTC | Event |
|---|---|
| 00:29:28 | `synopoweroff` — **refused silently** (`Guests running 1`: VMwindows up) |
| 00:34:40 | VMM `Guest.Action shutdown VMwindows` → off by 00:36:01 |
| 00:36:14 | `synopoweroff` (boot id `55524615…`) |
| 00:38:04 | no ping — off (**1 min 50 s**). Outlet 4: 45 W → **0.7 W**; UPS load 21 % → **13 %** |
| 00:38:04 → 00:43:13 | 51 pings, zero answers |
| 00:43:14 | magic packet from the Pi (`wol.py nas`) |
| 00:43:27 | kernel up, new boot id `1c9d8ca2…` (+13 s); outlet 4 ramps 9 → 51 W |
| 00:45:41 | ping (**+2 min 27 s**) · 00:46:02 DSM boot done · 00:46:08 Plex |
| 00:50:50 | VMwindows auto-started (**+7 min 36 s**) |

## Pi monitor (outlet 5)

| UTC | Event |
|---|---|
| 01:07:15 | outlet 5 (Pi + monitor) 21.9 W |
| 01:07:20 | `xrandr --output HDMI-1 --off` on the Pi (display :0, X11/LXDE, no DPMS extension) |
| 01:08:05–01:08:14 | **4.2–4.7 W** — the monitor in standby, the Pi alone ≈ 4.5 W |
| 01:08:20 | `xrandr --output HDMI-1 --auto` → 1920×1080 back; 01:08:55 22.1 W |

## Lessons learned

- Both machines wake on WoL from the Pi; BIOS/DSM already had it armed
  (minipc now pinned by `wol-nic0.service`).
- `synopoweroff` needs the VMM guests stopped first, and should run from `/`.
- `tailscale status` showed the minipc `active` while it was off — confirm by LAN ping.
- Off draws: NAS 0.7 W, minipc ~1 W — shedding them saves ~57 W of the ~125 W;
  the Pi's monitor off saves another ~17 W.
- Wake order minipc → NAS (2 min vs 7½ min).
