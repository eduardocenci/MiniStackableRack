# reiri — Daikin Reiri for Home in Home Assistant (local, no cloud)

Custom integration on **bg-homeassistant** (live since 23/12/2026). It controls the
**ar-condicionado / climatização Daikin** at bg through the **Reiri for Home** controller
(central de controle Daikin, model H01, firmware 1.8.1), fixed IP `10.1.3.70` on the UDR,
MAC `00:01:29:af:d2:43`.

| Entity | Unit | What |
|---|---|---|
| `climate.ar_condicionado_1_00` | Reiri point `dcpa1:1-00001` ("Ar condicionado 1-00", group "ac") | liga/desliga, modo (frio `cool`, calor `heat`, ventilar `fan_only`), temperatura alvo 16–32 °C in 0.5 steps, temperatura ambiente |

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

The client re-reads `mplist` every 5 min (it also keeps the socket busy) and reconnects with
backoff 5/10/30/60 s; the entity goes `unavailable` while disconnected or when the unit's
`comm_stat` is false.

The controller also keeps a link to Daikin's cloud relay (`wss://reiri-br.daikin.com.sg:52010`,
for the phone app away from home). This integration never uses it.

## Files

| File | |
|---|---|
| `protocol.py` | framing + crypto, no I/O, no HA (unit-tested in `../../tests/test_reiri_protocol.py`) |
| `api.py` | aiohttp WebSocket client: connect, login, push handling, reconnect |
| `climate.py` | one `climate` entity per point of type `Ac` |
| `config_flow.py` | host / username / password; unique id = controller MAC |
| `../../tools/reiri_probe.py` | stand-alone, read-only probe (stdlib + `cryptography`); runs on bg-proxmox, which has both |

## Deploy / update

```bash
D=scripts/proxmox/homeassistant/bg-homeassistant/custom_components/reiri
for f in __init__.py api.py climate.py config_flow.py const.py manifest.json protocol.py strings.json translations/en.json; do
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
- On/off and mode changes were **not** exercised live (someone may be in the room). They use
  the same `op` path with the keys the web app sends.
