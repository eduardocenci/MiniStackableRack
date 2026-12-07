# rack-power (mia) — the mia rack on battery

Desligamento suave do rack da mia quando falta energia, em fases (NAS e monitor →
minipc → Raspberry Pi por último), avisos no WhatsApp **com o gráfico de fases**
(Casa Miami), corte e religamento pelo nobreak, Wake-on-LAN quando a energia volta e
o registro de cada falta (evidências do teste). Estratégia, números e testes:
[`../../../../ups/mia-ups/`](../../../../ups/mia-ups/README.md).

Container on **mia-raspberrypi**, `:8796`, since 2026-12-06. Live copy
`~/rack-power/` (`docker compose up -d --build`), data `/var/lib/rack-power/`
(`rack-power.db`, `ssh/id_ed25519`).

## What it does

| Phase | Trigger (first that happens) | Action | WhatsApp |
|---|---|---|---|
| 0 · espera | on battery ≥ 10 s | — | 🔴 *Falta de energia* + plan chart |
| 1 · NAS + monitor | **3 min** · or runtime < 15 min / charge < 50 % held 60 s | Pi monitor off (`xrandr`), VMM guests off, NAS `synopoweroff`; waits for the NAS to stop answering | 🟡 *Fase 1 concluída* (NAS off at hh:mm, took x min) |
| 2 · minipc | **10 min** · or runtime < 10 min / charge < 35 % held 60 s | minipc `systemctl poweroff`; waits for dark | 🟡 *Fase 2 concluída* · agora fase 3 |
| 3 · só o Pi | — | Pi + network + 5G (~51 W) | — |
| 4 · fim | runtime < 4 min · or LB / charge < 15 % held 30 s | ⚫ message (waits until sent) → NUT `shutdown.return` → Pi powers off; the nobreak cuts its output 60 s after the command and restores it when the grid returns | ⚫ *Bateria no fim* |
| volta | grid back 10 s | pending phases cancelled; after 2 min of stable grid: monitor on, WoL minipc, then WoL NAS (again once if needed) | 🟢 *Energia voltou* → ✅ *Rack de volta* (times) or ⚠ after 15 min |

% / runtime / LB never act in the first 2 min of an outage (`HOLDOFF_S`): the
CyberPower's charge collapses 100 → 53 % in 10 s when loaded (mia, 26/11/2026). A
short outage (< 3 min) sends 🔴 and ✅ only. After the Pi itself was off (the battery
ran out, phase 4), the next boot finds the open episode, records the dark gap and
runs the power-on checks.

Every message carries a PNG from `chart.py`: one stacked bar per minute on battery
(rede + 5G + Pi · monitor · minipc · NAS), every trigger as a red dashed line with
its rule written next to it, the current phase highlighted, **AGORA** at the current
minute, measured UPS load as white ticks. Preview: `GET /api/chart.png?minute=7&phase=1`.

The WhatsApp of a mia outage comes **only from here** since 2026-12-06:
`ups-monitor` stays as the recorder for the globalnet Nobreak card, `MODE=log`.

## Evidence (for the test reports)

SQLite `/var/lib/rack-power/rack-power.db`:

- `samples` — every UPS variable each 1 s during an episode (60 s on grid): status,
  charge, runtime, load, input/output V, battery V → the discharge curve;
- `probes` — TCP every 5 s: minipc `:22`/`:8006`, HA `:8123`, docker LXC `:22`, NAS
  `:5000`/`:22`, gateway `:443`, internet `1.1.1.1:443`, WAHA (`open` · `refused` = host
  up · `down`);
- `events` — phases with their trigger, every action (command, start, end, rc,
  output), devices off/back, messages, the dark gap;
- `outbox` — every message with its PNG.

After the power-on it pulls `bootinfo` + the previous boot's journal from the minipc,
`bootinfo` + `/var/log/messages` lines from the NAS, and the Pi's own boots.

`GET /api/report?episode=N` renders all of it as markdown — paste it into
`scripts/ups/mia-ups/tests/YYYY-MM-DD-<name>.md` and add the lessons learned.

## Switches

| env | values |
|---|---|
| `MODE` | `log` (no WhatsApp) · `shadow` (Casa SmokeTests) · **`live`** (Casa Miami) |
| `ACTIONS` | `off` (watch only) · `dry` (log every command, simulate the timings) · **`on`** |

Thresholds are env vars in `compose.yml` (`P1_AFTER_S`, `P2_AFTER_S`, `END_RUNTIME_S`…);
change them there **and** in the strategy README.

## Remote actions — one key, pinned by forced commands

`/var/lib/rack-power/ssh/id_ed25519` (user 1000, created on the Pi, never left it) is
authorized in three places, each with `from=` and a `command=` that accepts a fixed
list of words and refuses anything else:

| Where | authorized_keys | Forced command (in this repo) | Words |
|---|---|---|---|
| mia-raspberrypi itself | `~eduardocenci/.ssh`, `from="127.0.0.1"` | `/usr/local/bin/rack-power-host` ← [`../../rack-power-host/`](../../rack-power-host/rack-power-host) | `monitor-off` `monitor-on` `poweroff` `bootinfo` |
| mia-proxmox (minipc) | `/root/.ssh`, `from="192.168.2.10"` | `/usr/local/sbin/rack-power-minipc` ← [`scripts/proxmox/mia-proxmox/rack-power/`](../../../../proxmox/mia-proxmox/rack-power/rack-power-minipc) | `poweroff` `bootinfo` `journal-prev` `journal-boot` |
| mia NAS | `~globalnet/.ssh`, `from="192.168.2.10"` | `~globalnet/bin/rack-power-nas.sh` ← [`scripts/synology/mia-synology/rack-power/`](../../../../synology/mia-synology/rack-power/rack-power-nas.sh) | `vm-list` `vm-running` `vm-stop` `poweroff` `bootinfo` `log` (sudo password = first stdin line) |

The NUT command uses the `rackpower` account of `nut-upsd` (`shutdown.return`,
`shutdown.stop` only); `nut-upsd` now has `offdelay 60` / `ondelay 120`.
Wake-on-LAN: magic packets to `192.168.2.255:9,7` (minipc `b0:41:6f:07:e3:42`, NAS LAN 2
`00:11:32:94:c2:48`), same as `~/wol.py`.

## Install / update

`rack-power.env` next to `compose.yml` (chmod 600, **not in git**):

```
WAHA_URL=…            # as ups-monitor.env
WAHA_KEY=…
WAHA_SESSION=…
NUT_PASSWORD=…        # = ~/nut-upsd/nut-upsd.env RACKPOWER_PASSWORD
NAS_PASSWORD=…        # root .env MIA_NAS_SSH_PW
```

```bash
# push Dockerfile compose.yml nut.py chart.py rack_power.py test_rack_power.py to ~/rack-power/ (MSYS_NO_PATHCONV=1)
python scripts/devtool.py run mia-raspberrypi "cd ~/rack-power && docker compose up -d --build"   # the build runs the tests (~2 min on the Pi)
```

Dry run of a whole outage at 60× speed (fake UPS, nothing switched, messages per `MODE`):

```bash
docker run --rm --network host -e MODE=shadow --env-file ~/rack-power/rack-power.env \
  -e TEST_JID=120363410899542847@g.us rack-power:local python3 /app/rack_power.py --simulate 60
```

Tests (offline): `python3 test_rack_power.py`.

HTTP: `/health`, `/api/status`, `/api/episodes`, `/api/timeline?episode=N`,
`/api/report?episode=N`, `/api/chart.png`, `/api/message.png?id=N`.

Runbook: globalnet `docs/runbooks/rack-power.md`.
