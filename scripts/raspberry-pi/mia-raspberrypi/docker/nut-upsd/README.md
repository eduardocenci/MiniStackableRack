# nut-upsd (mia) — NUT server for the rack nobreak

The mia rack nobreak — a **CyberPower CP1000PFCLCD** (1000 VA / 600 W) — is plugged
into the USB of `mia-raspberrypi` since 26/11/2026 (`0764:0501`, standard HID Power
Device). This container owns that USB interface (NUT 2.8.0, driver `usbhid-ups`) and
serves the readings on **`:3493`** (NUT protocol), on the LAN and on the tailnet.

**Consumers**

| Who | How |
|---|---|
| `rack-power` (same Pi, since 2026-12-06) | `LIST VAR ups` every 1 s → the phased shutdown of the rack on battery + WhatsApp with the phase chart (`../rack-power/`). Since v1.1 (2026-12-07) it sends **no** UPS command: the battery runs out with only the Pi + network on it |
| `ups-monitor` (same Pi) | `LIST VAR ups` on `127.0.0.1:3493` every 1 s → episodes + globalnet card (`MODE=log` since 2026-12-06; it sent the WhatsApp alerts until then) |
| `mia-nas-ds918plus` | DSM UPS client, type "Synology UPS server", server `192.168.2.10` — **enabled** (found live 2026-12-07; this row said "not enabled yet" until then): `upsc -c ups` lists `192.168.2.15`; DSM enters Safe Mode **1 min** into an outage (`delay_time 1` since 2026-12-07 — phase 1 of `rack-power` for the NAS; was at low battery), does not command the UPS off. Details: `scripts/synology/mia-synology/README.md` → *Power outage* |

**Accounts.** `monuser` / `secret` (the fixed pair a Synology uses — not a secret) has
no `actions` and no `instcmds`: it can only read. Since 2026-12-06 `entrypoint.sh` adds
**`rackpower`** when `nut-upsd.env` (chmod 600, not in git) sets `RACKPOWER_PASSWORD`:
it may send `shutdown.return` and `shutdown.stop` and nothing else (checked: any other
command → `ERR ACCESS-DENIED`). Nobody can change a setting or silence the beeper.
`ups.conf` sets `offdelay 60` / `ondelay 120` (were 20 / 30). **Do not use
`shutdown.return` on this UPS**: in the outage test of 2026-12-07 the CP1000PFCLCD cut
its output 60 s after the command and turned it back on 60 s later, **still on
battery** (the timer icon on its LCD). It counts `ondelay` from the command whether
or not the grid is back. The minipc and the Pi booted into an empty battery and died
4 min later (`../../../../ups/mia-ups/tests/2026-12-07-full-outage.md`). Once the
battery is empty, the UPS stays off and restores its output only when the grid returns.
`rack-power` v1.1 relies on that. Root `.env` key for that password: `MIA_UPS_NUT_RACKPOWER_PW` (live
copies: `~/nut-upsd/nut-upsd.env` and `~/rack-power/rack-power.env` on the Pi).

The UPS must stay named `ups` in `ups.conf`: a Synology asks for exactly `ups@<server>`.

**Power-outage strategy (falta de energia, desligamento em fases, religamento)
and its tests:** [`scripts/ups/mia-ups/`](../../../../ups/mia-ups/README.md) — the device's own page (loads per
outlet, lessons, phases, test protocol).

## Operate

```bash
# every variable the UPS reports
python scripts/devtool.py run mia-raspberrypi "docker exec nut-upsd upsc ups@127.0.0.1"
# driver / server log
python scripts/devtool.py run mia-raspberrypi "docker logs --tail 30 nut-upsd"
```

Readings on 26/11/2026: `ups.status OL`, input/output 118 V, load 20 % of 600 W,
battery 100 %, runtime 1560 s, `battery.runtime.low 300`, `battery.charge.low 10`,
transfer 88–139 V. Live on 2026-12-07: `battery.runtime.low` **600** (no longer 300),
`battery.charge.low` 10, runtime 1710 s at ~20 % load — LB (and the NAS's Safe Mode)
comes when runtime drops under 10 min.

## Install / update

```bash
# from the repo root, Git Bash: MSYS_NO_PATHCONV=1 so /home/... is not rewritten
for f in Dockerfile compose.yml entrypoint.sh nut.conf ups.conf upsd.conf upsd.users; do
  python scripts/devtool.py push mia-raspberrypi scripts/raspberry-pi/mia-raspberrypi/docker/nut-upsd/$f /home/eduardocenci/nut-upsd/$f
done
python scripts/devtool.py run mia-raspberrypi "cd ~/nut-upsd && docker compose up -d --build"
```

The build installs `nut-server` from Debian (needs network). The entrypoint starts the
driver, restarts it every 10 s while it is not running (UPS unplugged, USB reset) and
runs `upsd` in the foreground.

Runbook: globalnet `docs/runbooks/ups-monitor.md` (section *mia*).
