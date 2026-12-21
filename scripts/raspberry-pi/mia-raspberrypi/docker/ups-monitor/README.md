# ups-monitor (mia) — rack nobreak → WhatsApp + globalnet card

Same service as the bnu and ara `ups-monitor` (same rule, outbox and HTTP API on
`:8795`), for the mia rack nobreak — a **CyberPower CP1000PFCLCD** connected to
`mia-raspberrypi` on 26/11/2026 (pedido Eduardo). What differs: it does not touch the
USB; it reads the UPS from the **`nut-upsd`** container of the same Pi
(`../nut-upsd/`, `127.0.0.1:3493`) with `nut_client.py`, read-only (`LIST VAR`).

| | |
|---|---|
| Mode | **`log`** since 06/12/2026 — the WhatsApp of a mia outage comes from [`rack-power`](../rack-power/README.md) (phased shutdown + the phase chart); this one keeps recording the episodes for the globalnet Nobreak card. Was **`live`** to Casa Miami 26/11 → 06/12/2026 (`shadow` for its first hours) |
| Low hold-off | `LOW_HOLDOFF_S=120`: battery % and the LB flag are ignored in the first 2 min of an outage (26/11/2026: 100 → 53 % in 10 s gave a false 🟠 at 54 %). Default 0 — the bnu and ara twins are unchanged |
| Poll | `POLL_S=1` (nut-upsd itself polls the UPS every 1 s) |
| Readings | input/output V, load % and estimated watts (`load_w` = % × 600 W), battery %, runtime (the UPS's estimate), battery V. No temperature |
| Outage | `ups.status` contains `OB` and no self-test is running, or input < 80 V |
| Messages | `MIA — Falta de energia` · `Bateria do nobreak abaixo de 20 %` · `Energia voltou`; clock America/New_York. When the battery runs out and the Pi boots again inside the outage, the volta says when the rack went off and for how long (`DARK_OFF` = `o rack ficou desligado`, `DARK_IMPACT` = `internet e Home Assistant fora do ar`) — the rule of the bnu twin since 05/12/2026 |
| State | `/var/lib/ups-monitor/ups.db` on the Pi |

Not verified yet: a real outage (the UPS has only been seen `OL`).

**It does not shut anything down** (checked 2026-12-07): no graceful shutdown of
mia-proxmox on low battery and no wake-up when power returns — mia-proxmox has
no NUT client. (The NAS reacts on its own: it is a DSM UPS client of `nut-upsd`
and enters Safe Mode at low battery — `scripts/synology/mia-synology/README.md`.) The minipc can be powered off and woken remotely (Wake-on-LAN
from this Pi, `~/wol.py`), but that is manual — the proposed automatic strategy
(phases, messages, test protocol) is [`scripts/ups/mia-ups/`](../../../../ups/mia-ups/README.md); timeline and status in
`scripts/proxmox/mia-proxmox/README.md` → *Remote power off / on*.

## Operate

```bash
curl -s http://mia-raspberrypi:8795/api/status     # live state
curl -s http://mia-raspberrypi:8795/api/events     # episodes and messages
curl -s -X POST http://mia-raspberrypi:8795/api/test   # one "[teste]" to Casa SmokeTests
python scripts/devtool.py run mia-raspberrypi "docker logs --tail 30 ups-monitor"
```

## First install

`ups-monitor.env` (chmod 600, not in git) on the Pi, next to `compose.yml`:

```
WAHA_URL=http://bnu-proxmox:3001
WAHA_KEY=<root .env BNU_WAHA_API_KEY>
WAHA_SESSION=<root .env BNU_WAHA_SESSION>
```

```bash
python scripts/devtool.py run mia-raspberrypi "sudo mkdir -p /var/lib/ups-monitor && sudo chown 1000:1000 /var/lib/ups-monitor"
# push Dockerfile compose.yml nut_client.py ups_monitor.py to ~/ups-monitor/ (MSYS_NO_PATHCONV=1), then
python scripts/devtool.py run mia-raspberrypi "cd ~/ups-monitor && docker compose up -d --build"
```

Tests (offline): `python -m pytest -q test_ups_monitor.py` in this folder.

Runbook: globalnet `docs/runbooks/ups-monitor.md` (section *mia*).
