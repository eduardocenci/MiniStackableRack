# reiri — Daikin Reiri for Home in Home Assistant (local, no cloud)

Custom integration on **bg-homeassistant** (live since 23/12/2026). It controls the
**ar-condicionado / climatização Daikin** at bg through the **Reiri for Home** controller
(central de controle Daikin, model H01, firmware 1.8.1), fixed IP `10.1.3.70` on the UDR,
MAC `00:01:29:af:d2:43`.

| Entity | What |
|---|---|
| **`climate.ar_condicionado_1_00_termostato`** — *use this one* | the **termostato** the house really runs on: modo desligado / refrigeração (`cool`) / aquecimento (`heat`) and the **faixa de conforto** (target range low–high, 21.0–21.2 °C on 23/12/2026), stored in the Reiri **intertravamento** (interlock) programs, see below |
| `climate.ar_condicionado_1_00` | the indoor unit itself, Reiri point `dcpa1:1-00001` ("Ar condicionado 1-00", group "ac"): liga/desliga, modo (frio, calor, ventilar `fan_only`), temperatura ambiente; the unit setpoint is shown but locked (config v1). Diagnostics and manual override only: the interlocks overrule it (e.g. an *off* here gets switched back on when the room crosses the upper limit) |

## The termostato = four Reiri interlock programs (intertravamento)

bg does not control the AC with the unit setpoint. The Reiri app (Configurações →
**Intertravamento**) has four programs on the room temperature (*Temperatura do Ambiente*):

| Program | Condition | Action |
|---|---|---|
| `intl1` Ligar Refrigeração | rt **> 21.2** | on, modo frio, setpoint **18** |
| `intl2` Desligar Refrigeração | rt **< 21.0** | off |
| `intl3` Ligar Aquecimento | rt **< 21.0** | on, modo calor, setpoint **24** |
| `intl4` Desligar Aquecimento | rt **> 21.2** | off |

The 18 / 24 °C setpoints only mean **full power** (força máxima de refrigeração / aquecimento):
the unit is switched on and off at the band edges, so the band is the real comfort setting.
Only one pair is enabled at a time: refrigeração (`intl1`+`intl2`, on 23/12/2026) or aquecimento.

### Config v1 — frozen (decisão Eduardo 23/12/2026)

The numbers above (band 21.0 / 21.2 °C, setpoints 18 / 24) look odd but have been working well
and are realistic for the equipment: a lower band in summer or a higher one in winter would
keep the compressor running too long. They are saved as **`config_v1.json`** (this folder) and
are **not altered without significant thought and Eduardo's explicit approval**.

- HA **refuses** to change them: a band change on the Termostato or a setpoint on the unit
  raises *Locked by Reiri config v1* (`HomeAssistantError`; REST answers 500). `with_band()`
  stays in `thermostat.py` for a future approved v2, unreachable from a service call.
- **Automations may only switch the mode** (off / cool / heat), which enables or disables
  the interlock pairs without touching the numbers.
- The Termostato attribute **`config_v1`** is `true` while the controller matches the file and
  `config_v1_diffs` lists any difference (e.g. someone edited a program in the Reiri app).
  Which pair is enabled is the mode, so it is not a difference.
- A v2 needs Eduardo's yes, the edit in the Reiri app (or a `with_band` call), then
  `config_v2.json` and the code switched over to it.

The Termostato entity maps onto them (logic in `thermostat.py`, all on the controller, so it
keeps working with HA or the network down):

- **mode** `cool` / `heat` disables the other pair, then enables this one; `off` disables all
  four and switches the unit off. Right after a change, the unit gets what the newly enabled
  pair would do at the current room temperature (nothing inside the band). The integration
  does this because it is not known whether the controller re-evaluates an interlock on edit.
- **target range** low / high is shown read-only (config v1). The code that rewrites the four
  thresholds (low → `intl2`, `intl3`; high → `intl1`, `intl4`) exists for an approved v2.
- A program edited in the Reiri app shows up in HA within 60 s (the programs are re-read with
  the point list every minute; they are not pushed).
- The programs are found by shape (one `rt` condition and one action on the same unit), not by
  name. If they are deleted or reshaped, the Termostato goes `unavailable`.

Extra attributes: `cool_setpoint`, `heat_setpoint`, `thermo` (compressor asked to run),
`filter_sign` (aviso de limpar filtro), `defrost`, the three "prohibited by remote" flags.
The fan speed is not exposed: the unit reports `fanstep_cap {"S": 1}` (single speed) and no
`fanstep` value. Neither are the flaps: `flap_cap D 0`.

## How it talks

One persistent WebSocket `ws://10.1.3.70:52001/`. It is the same channel the Reiri phone app
uses on the LAN (port 80 only serves the web app). The protocol was decoded from that
web app's JS on 23/12/2026. Details are in the docstring of `protocol.py`:

1. RSA key exchange (`sys_info`) → 16-byte AES key; then AES-128-CBC (key = IV) on every
   `"enc"` frame
2. `login` with the Reiri user (`.env` `BG_REIRI_LOGIN` / `BG_REIRI_PW`, an **Admin** account)
3. `mplist` reads all points; the controller **pushes** `cos` (change of state) on its own,
   e.g. each 0.1 °C of room temperature, so HA updates without polling (`iot_class: local_push`)
4. commands: `op {<point>: {"stat": "on"|"off", "mode": "C"|"H"|"F", "csp"|"hsp": <°C>}}`
5. interlocks: `interlock ["get_program"]` → `{"program": {"intl1": {name, exec, condition, action}, …}}`;
   `["modify_program", {<id>: <full program>}]`; `["enable", {<id>: {"enable": true|false}}]`

The client re-reads `mplist` and the interlock programs every 60 s (it also keeps the socket busy) and reconnects with
backoff 5/10/30/60 s; the entity goes `unavailable` while disconnected or when the unit's
`comm_stat` is false.

The controller also keeps a link to Daikin's cloud relay (`wss://reiri-br.daikin.com.sg:52010`,
for the phone app away from home). This integration never uses it.

## Files

| File | |
|---|---|
| `protocol.py` | framing + crypto, no I/O, no HA (unit-tested in `../../tests/test_reiri_protocol.py`) |
| `api.py` | aiohttp WebSocket client: connect, login, push handling, reconnect |
| `config_v1.json` | the frozen v1 configuration (band, the four programs' thresholds and actions) |
| `thermostat.py` | the interlock thermostat as pure functions (unit-tested in `../../tests/test_reiri_thermostat.py`) |
| `climate.py` | per point of type `Ac`: the unit entity, plus the Termostato when the four interlocks exist |
| `config_flow.py` | host / username / password; unique id = controller MAC |
| `../../tools/reiri_probe.py` | stand-alone, read-only probe (stdlib + `cryptography`); runs on bg-proxmox, which has both |

## Deploy / update

```bash
D=scripts/proxmox/homeassistant/bg-homeassistant/custom_components/reiri
for f in __init__.py api.py climate.py config_flow.py const.py manifest.json protocol.py thermostat.py config_v1.json strings.json translations/en.json; do
  python scripts/devtool.py push bg-homeassistant $D/$f /config/custom_components/reiri/$f; done
python scripts/devtool.py ha bg POST /api/services/homeassistant/restart '{}'   # python changes need a restart
```

Check live = repo: `md5sum` of `/config/custom_components/reiri/*` (sudo, over
`devtool.py run bg-homeassistant`) against the files here.

The config entry "Reiri Jorge Cenci" was created over REST: `POST /api/config/config_entries/flow
{"handler":"reiri"}` → `POST …/flow/<id> {host, username, password}`.

Probe the controller without HA (it prints the full point list, sends no command):

```bash
# copy tools/reiri_probe.py to bg-proxmox:/tmp first (devtool push), then:
python scripts/devtool.py run bg-proxmox "REIRI_LOGIN=… REIRI_PW=… python3 /tmp/reiri_probe.py 10.1.3.70"
```

## Tested 23/12/2026

- `set_temperature` 18 → 18.5 → 18 from HA; the controller read back `csp` 18.5 and then 18.0
  through an independent probe session, so writes reach the unit.
- On/off and mode changes on the unit were **not** exercised live (someone may be in the room).
  They use the same `op` path with the keys the web app sends.
- Termostato: band 21.0/21.2 → 21.0/21.3 → 21.0/21.2 from HA. The controller read back 21.3 and
  then 21.2 on `intl1`/`intl4`, with no effect on the unit (room 22.3 °C, cooling either way).
  `enable` was tested with the same payload by turning `intl3` on for 2 s and off again (room
  22.2 °C, so it could not fire). `cool` was re-sent as a no-op. Heat mode and off were **not**
  exercised live.
- v1 lock (23/12/2026): band 21.0/21.5 on the Termostato and setpoint 20 on the unit were both
  refused from HA, and the controller was unchanged afterwards. `config_v1` reads true.
