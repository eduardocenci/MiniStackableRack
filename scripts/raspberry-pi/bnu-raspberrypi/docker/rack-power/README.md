# rack-power (bnu) — desligar o rack de Blumenau com segurança

Desligamento seguro do rack bnu: na falta de energia desliga o minipc aos 10 min no
nobreak e o religa quando a energia volta; para manutenção (desligar o rack inteiro,
trocar tomada, mexer na régua) desliga minipc → Raspberry Pi na ordem certa.
Container on **bnu-raspberrypi**, `:8796`, since 2026-12-15. Same strategy as mia
([`scripts/ups/mia-ups/`](../../../../ups/mia-ups/README.md)), smaller code: bnu has no
NAS, and `ups-monitor` already owns the UPS serial port and sends the WhatsApp messages.

| Situation | What it does |
|---|---|
| On battery ≥ **10 min**, or battery < 35 % / low-battery flag held 60 s (never in the first 2 min) | `systemctl poweroff` on bnu-proxmox (Home Assistant, WAHA, Frigate, Win11). The Pi, router and internet run until the battery is empty |
| Grid back for 2 min | Wake-on-LAN every 60 s until the minipc answers, up to 15 min |
| `planned-off --confirm bnu` | minipc off → no LAN answer for 30 s → the Pi powers itself off. If the minipc is still up after 5 min it stops there and the Pi stays on |
| Pi boots after either | 60 s for the minipc to start by itself, then Wake-on-LAN |

It sends **no WhatsApp**: the bnu WAHA runs on the minipc, so while the minipc is off no
site's WhatsApp alerts go out. `ups-monitor` sends its ✅ when WAHA is back. It never acts
on a missing or stale UPS reading.

## Planned shutdown (desligar o rack para manutenção)

```bash
python scripts/devtool.py run bnu-raspberrypi "docker exec rack-power python3 /app/rack_power.py planned-off --confirm bnu"
# the KVM stays up until the power is cut — confirm both are dark from there:
python scripts/devtool.py run bnu-glkvm "ping -c2 -W1 10.1.1.50; ping -c2 -W1 10.1.1.123"
```

Cut the power only after both stop answering **plus 30 s** (the Pi's SD card finishes writing).
To power up: give the rack power; the KVM and the Pi start by themselves. If the minipc is
still off 5 min after the Pi is up, press its power button.

**First planned shutdown, 2026-12-15 (BRT):** request 13:44:38 → minipc dark after ~2 min → Pi
powered off 13:47:15, dark 13:47:57 → power cut, rack strip moved behind the Tuya meter →
minipc booted 13:54:09, Pi up ~13:54:30 → Home Assistant, WAHA, Frigate and the canteiro jobs back by 13:57.
All reserved IPs kept. The minipc was already up when the Pi came back; nobody
recorded whether it started by itself or by its button.

**Wake-on-LAN tested, 2026-12-15 (BRT), mains present throughout:** minipc poweroff requested 15:14:05 → no answer
after 112 s → dark 90 s without starting by itself → packet set from the Pi at 15:17:31 (a
second one by hand at 15:17:42) → kernel started 15:17:44, answering at 15:17:55. Not tested: waking it after its **power was cut** while off, and the automatic
shutdown at 10 min on battery.
The EdgeRouter did not lose power (it is not on that strip). Meter after: 64 W, 0.9 A, 112 V.

## Check

```bash
curl -s http://bnu-raspberrypi:8796/api/status
python scripts/devtool.py run bnu-raspberrypi "docker exec rack-power python3 /app/rack_power.py check"
```

## Pieces

| Where | What |
|---|---|
| `/var/lib/rack-power/` on the Pi | `state.json`, `ssh/id_ed25519` (created on the Pi, never left it), pinned `known_hosts` |
| bnu-proxmox `/usr/local/sbin/rack-power-minipc` | forced command, `from="10.1.1.123"`: `poweroff` · `bootinfo` ([source](../../../../proxmox/bnu-proxmox/rack-power/rack-power-minipc)) |
| bnu-raspberrypi `/usr/local/bin/rack-power-host` | forced command, `from="127.0.0.1"`: `poweroff` · `bootinfo` ([source](../../rack-power-host/rack-power-host)) |
| bnu-proxmox `wol-enp2s0.service` | arms Wake-on-LAN (the NIC came up with it off) |
| Tuya plug 16A "MinistackableRack" (power meter) | between the nobreak output and the rack strip; *power-on behavior* = `power_on` since 2026-12-15 (was `last`). Switching it off in Home Assistant cuts the whole rack |

Install / update: push the four files to `~/rack-power/`, `docker compose up -d --build`
(the build runs the tests). Thresholds: `compose.yml`.

**SD card (2026-12-15):** this Pi's card (Samsung EB1QT 32 GB, 03/2021) stalled for minutes
on writes, load 18, average 0.59 s per write since boot, no kernel errors; 2.6 s per write in the first
minutes after the planned reboot, then 84 ms. **Replace it.** Copy of `/etc`, `/home` and
the service data made before the first planned shutdown:
`bnu-proxmox:/root/backups/bnu-raspberrypi-2026-12-15-pre-rack-off.tar.gz` (contains credentials, root only).
