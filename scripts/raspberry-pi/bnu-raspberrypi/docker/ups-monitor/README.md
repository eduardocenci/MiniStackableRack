# ups-monitor — nobreak (UPS) do rack bnu → alertas de falta de energia no WhatsApp

The bnu rack **nobreak** (UPS) is plugged into **bnu-raspberrypi** through a
USB-serial adapter. The `ups-monitor` container reads it every 0.5 s and sends
**one message to "Casa Blumenau"** (the bnu group) in each case:

- 🔴 **falta de energia**: the UPS has been on battery for 10 s.
- 🟠 **bateria abaixo de 20 %** during the outage.
- ✅ **energia voltou**: the grid has been back for 10 s.
- ⚫ **quando a bateria acaba** (since 05/12/2026): the nobreak switches off and
  everything on it goes dark, the Pi included, so nothing can report it live.
  When the Pi boots again inside the open outage, the monitor records the gap
  (`dark_from` = last reading, `dark_to` = host boot) and the ✅ says the battery
  ran out, when, for how long the rack was off and what that took down; the power
  is back at the boot time, not when the monitor restarted. Decisão Eduardo
  05/12/2026, after the first real queda left the rack dark ~12 min with a ✅
  that only said *horário aproximado*.

Every transfer to battery (*ativação*) is counted. The **Nobreak (UPS)** card on
globalnet shows the counters for 24 h / 7 d / 30 d, the live state, and the
recent episodes and messages in its tooltip (`GET /api/ups`). Decisão Eduardo
11/11/2026. Live since **2026-11-11 13:27 BRT** in `MODE=live`.

Runbook (rule, sample messages, operate, failure modes): globalnet
`docs/runbooks/ups-monitor.md`.

**Consumer:** [`rack-power`](../rack-power/README.md) (desligamento seguro do rack) reads `/api/status`
every 2 s and powers the minipc off after 10 min on battery. Keep `state`, `comm_ok`, `read_ts` and
`reading` stable.

## The UPS

| | |
|---|---|
| UPS | **SMS Premium 1500 VA, bivolt** (SMS / Legrand). It reports model `PRM1500BiBiW`, firmware `1.3` |
| Reading the model string | `PRM` = Premium line, `1500` = 1500 VA, `BiBi` = bivolt in / out. Matches retail *Nobreak SMS Premium 1500VA, 8 tomadas, WiFi, Bivolt — cód. 0029501* (≈1050 W at PF 0.7, output selectable 115/220 V). The trailing `W` is most likely the Wi-Fi variant. This is inferred from the string, not read off the label |
| Rating (`F` reply) | `EBiS115` = *entrada* bivolt, *saída* 115 V · battery **24 V** (2 × 12 V) · **60 Hz** |
| Link to the Pi | Prolific **PL2303** USB-serial adapter (`067b:23a3`, serial `BHAFb149907`), plugged in on 2026-10-28. `/dev/ttyUSB0` = `/dev/serial/by-id/usb-Prolific_Technology_Inc._USB-Serial_Controller_BHAFb149907-if00-port0` (`root:dialout`). ModemManager 1.24 runs on this Pi but does not probe the adapter (strict filter policy), so no udev rule is needed |
| Protocol | SMS Brazil "mono" protocol, 2400 8N1, the one NUT's **`sms_ser`** driver implements. Megatec/Q1 queries get no answer |
| Second interface | SMS **"UPS Wi-Fi"** module at `10.1.1.159` (MAC `14:33:5c:1e:df:04`, web UI only). Not used: its credentials are unknown (`admin`/`admin` is refused) |

Snapshot on 2026-11-11 (on grid): input 220–223 V · output 115–116 V / 60 Hz ·
load 15 % · battery 100 % · internal 48 °C · status byte `0x39`.

## Files

| File | What |
|---|---|
| [`sms_serial.py`](sms_serial.py) | Read-only protocol: sends **only** `Q` (status), `I` (identification) and `F` (rating). Also a one-shot CLI |
| [`ups_monitor.py`](ups_monitor.py) | The rule (written out in its header), SQLite store, WhatsApp outbox and HTTP API |
| [`test_ups_monitor.py`](test_ups_monitor.py) | Offline tests: real captured frames plus simulated outages (blip, long outage, flapping grid, low battery and its recent-rate estimate, self-test, brownout, comm loss, restart mid-outage, battery ran dry + host reboot (dark), old-database migration, outbox retry/order). Run with `python -m pytest -q test_ups_monitor.py` |
| [`Dockerfile`](Dockerfile), [`compose.yml`](compose.yml) | `python:3.11-slim`, stdlib only. Host network, user 1000 + group `dialout`, `/dev` bind-mounted with cgroup rule `c 188:*` (survives a re-plug), host zoneinfo |

Live copy: `bnu-raspberrypi:~/ups-monitor/`. State: `/var/lib/ups-monitor/ups.db`
(owned by 1000), with tables `episodes`, `outbox`, and `samples` (kept 90 days).

## Configuration

| Env (compose.yml) | Value |
|---|---|
| `MODE` | `live`. `shadow` = Casa SmokeTests with a `[sombra]` prefix; `log` = send nothing |
| `ALERT_JID` | Casa Blumenau `120363428209351902@g.us` (= root `.env` `BNU_WHATSAPP_GROUP_JID`) |
| `TEST_JID` | Casa SmokeTests `120363410899542847@g.us` (= `SMOKETESTS_WHATSAPP_GROUP_JID`), only for `POST /api/test` |
| `WAHA_URL/KEY/SESSION` | from `env_file` = `~/canteiro-jobs/env/canteiro-watchdog.env`, the bnu WAHA credentials already on this Pi (mirror of `.env` `BNU_WAHA_*`). That file's other keys are ignored. To decouple, copy the three keys to `~/ups-monitor/ups-monitor.env` and repoint `env_file` |
| `POLL_S` · `ALERT_AFTER_S` · `RESTORE_CONFIRM_S` · `LOW_BATTERY_PCT` | 0.5 (2 until 2026-11-23; a Q round trip measures ~147 ms) · 10 · 10 · 20. `INPUT_MIN_V` defaults to 80 |

**Polling interval and short blips (microquedas).** Detection is by sampling: the
serial protocol has no event log and no latched "was on battery" bit, so a transfer
to battery that starts and ends between two polls is **not recorded**. Episodes
before 2026-11-23 have a 2 s resolution, and their count is a floor. Measured on
2026-11-23 with the container stopped: a `Q` round trip takes 144–152 ms, 0 failures
in 250 reads, including 80 reads at a 0.25 s cadence. The loop never sleeps less
than 0.2 s between reads, so about 0.35 s is the practical minimum. The UPS's own
event log is the *Eventos* page of the Wi-Fi module
(`http://10.1.1.159/protect/eventos.htm`), behind the login whose credentials are
unknown.
| `DARK_OFF` · `DARK_IMPACT` | `o rack ficou desligado` · `internet, Home Assistant e câmeras fora do ar` — the words of the ✅ after a dark period. bnu-proxmox (HA, WAHA, Frigate) and the router are on this nobreak: on 05/12/2026 they booted with the Pi at 15:20 |
| `TZ` | `America/Sao_Paulo` (the Pi itself runs Europe/London) |

## Deploy / update

```bash
# from the repo root (Git Bash: MSYS_NO_PATHCONV=1, or /home/... gets rewritten)
for f in sms_serial.py ups_monitor.py Dockerfile compose.yml; do
  MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi \
    scripts/raspberry-pi/bnu-raspberrypi/docker/ups-monitor/$f /home/eduardocenci/ups-monitor/$f
done
python scripts/devtool.py run bnu-raspberrypi "cd ~/ups-monitor && docker compose up -d --build"
```

First install only: `sudo mkdir -p /var/lib/ups-monitor && sudo chown 1000:1000 /var/lib/ups-monitor`.

## Check

```bash
curl -s http://bnu-raspberrypi:8795/api/status     # state grid|battery|returning|no_comm + reading
curl -s http://bnu-raspberrypi:8795/api/stats      # ativações 24h/7d/30d/all, recent episodes, messages
curl -s -X POST http://bnu-raspberrypi:8795/api/test   # one "[teste]" message to Casa SmokeTests
python scripts/devtool.py run bnu-raspberrypi "docker logs --tail 50 ups-monitor"
```

The port takes one reader at a time. To use the CLI (`python3 sms_serial.py
--raw`), stop the container first, or just read `/api/status`. The protocol also
has `T`/`L` (battery test), `M` (beeper), `S`/`R` (shutdown / restore) and
`C`/`D` (cancel). They change the UPS state and are deliberately not
implemented.

## First real outage — 05/12/2026

From 2026-11-11 to 2026-11-23 the monitor recorded **9 short episodes** (2–8 s,
battery always 100 %, none messaged); six had the input at ~220 V, opened by the
*on battery* bit alone. On grid the status byte is `0x39` (*ups_ok · boost ·
bypass · beep*).

The first long **queda de energia** (episode #13), as the UPS reported it:

| BRT | What |
|---|---|
| 14:24:49 | Grid lost: input 0 V, status **`0xb9`** (`0x39` + *on battery* `0x80`), output ~115 V, load ~18 % (≈ 190 W). 🔴 sent 14:24:59 |
| 14:24 → 14:50 | Battery reported **100 % for 26 min**, then 98 % |
| 14:50 → 15:08 | 98 → 1 % in 17 min. 🟠 sent 15:06:36 at 19 %, with "~10 min até esgotar" — the estimate then averaged the whole outage; it died 1.5 min later. The estimate now uses the last 5 min |
| 15:07:44 | Status **`0xf9`** (+ `0x40`, low battery) at 9 %, then 6 %, 1 % |
| 15:08:06 | Last reading. The nobreak's output went off: **the whole rack went dark** — this Pi, bnu-proxmox (HA, WAHA, Frigate), the router |
| ~15:20 | Grid back: the Pi booted 15:19:57, bnu-proxmox 15:20:07. The monitor was up at 15:22:56: input 216 V, battery 4 %, status `0x29` (charging) |

Runtime at this load: **~43 min** to empty, far below what a 1500 VA unit should
give at 18 % — the two 12 V batteries are probably worn. The netoverview WAN
probe of this Pi showed the internet **up the whole time on battery** (so the
router is on the nobreak) and logged the 15:08–15:23 gap as *unmonitored*; the
other sites' Pis now record such gaps (netoverview *peer watch*, globalnet).
The ✅ of that day said only *"Energia voltou às 15:22 (horário aproximado: o
monitor reiniciou durante a falta)"*; with the dark rule it would have read:

> ✅ *BNU — Energia voltou* por volta de 15:19. A bateria do nobreak acabou às
> 15:08 e o rack ficou desligado por ~11 min (internet, Home Assistant e câmeras
> fora do ar). Antes disso o nobreak segurou 43 min na bateria (desde 14:24).
> Recarregando.
