# Tuya Wi-Fi plugs on the LAN: Tuya Local (`make-all/tuya-local`)

This file explains how to move a Tuya device (a tomada, plug or smart socket) in a
site's Home Assistant from the official **`tuya`** integration (cloud) to
**Tuya Local** (local control, no nuvem at run time).

The official `tuya` integration sends every command through the Tuya cloud.
With the internet down, HA can neither switch the device nor read its real
state. On 16/12/2026 bnu HA showed the boiler plug "on" while it was off.

Tuya Local talks Tuya's own protocol straight to the device on **TCP 6668**.
The only cloud step is reading each device's `local_key` once, during setup.

## Default for every site (decisão Eduardo 21/12/2026)

This is the default for **every** Tuya plug or Wi-Fi device in **any** site's
Home Assistant (bnu, mia, bg, fln, and home builds such as ara). When a new
plug is paired in Smart Life, add it to HA with Tuya Local as described below,
not with the cloud `tuya` integration. If a site already has a cloud `tuya`
entry, move its devices over and leave the entry disabled, not deleted.

The one exception is a device with no TCP 6668 open (cloud-only). Record it and
the reason in the table below.

## Done so far

| Site | Device | IP | Tuya Local entry | Since |
|---|---|---|---|---|
| bnu | "Tomada Boiler" (sotão, feeds the boiler controller; `packages/boiler_religamento.yaml`) | `10.1.1.185` | `Tomada Boiler`, type `smartplugv2_energyv3`, protocol 3.5 | 21/12/2026 |
| bnu | Rack power meter plug (escritório, feeds the MiniStackableRack) | `10.1.1.164` | `Tomada Rack`, type `smartplugv2_energyv3`, protocol 3.5 | 21/12/2026 |
| bg | "Tomada Modem" (feeds the HUMAX cable modem only; power-on state `on`; Smart Life name "…16A 3 bg humax"; for `packages/modem_religamento.yaml`) | `10.1.3.72` | `Tomada Modem`, type `smartplugv2_energyv3`, protocol 3.5 | 22/12/2026 |

The bnu cloud entry `tuya` is **disabled, not deleted**. It is kept as a way
back, and its entities are renamed `*_nuvem`. Re-enabling it is safe: the
`*_nuvem` IDs do not collide with the local ones.

Do not retry the mia FancyLEDs (`192.168.2.63`). It has no open port, so it is
cloud-only (see `mia-homeassistant/dashboards/README.md`).

## Before you start

- Check that the device answers on **TCP 6668**: `timeout 3 bash -c '</dev/tcp/<ip>/6668'`.
  If it does not, Tuya Local cannot work.
- Read the Tuya Local README and the release notes of the version you install.
  This is the standing Marketplace rule in `REMOTE_ACCESS.md`.

## Install

Since 2026.11 the Marketplace (ex-HACS) does **not** list Tuya Local by default.
If it answers `invalid_token` ("Connect GitHub again"), Eduardo renews the GitHub
login from the repair *Autenticação expirada* in Configurações (bg, 22/12/2026).
Add it as a custom repository and install it over the websocket API, as the
admin token's user:

```
{"type": "marketplace/repositories/add", "repository": "make-all/tuya-local", "category": "integration"}
{"type": "marketplace/repositories/list", "categories": ["integration"]}   -> id of domain tuya_local (256928684)
{"type": "marketplace/repository/info", "repository_id": "<id>"}           -> installed / installed_version
{"type": "marketplace/repository/install", "repository": "<id>"}           -> files land in /config/custom_components/tuya_local
```

Then run `POST /api/services/homeassistant/restart`. The config flow exists
only after the restart.

## Read the keys once (needs Eduardo for a QR scan)

1. Eduardo, in the HA UI: Adicionar integração → **Tuya Local** → **cloud**.
   He enters the *Código de usuário* from Smart Life (Eu → ⚙ → Conta e
   segurança), scans the QR code with Smart Life, then **closes the dialog**
   at the device list.
2. HA keeps that login **in memory until the next restart**
   (`hass.data["tuya_local"]["auth_cache"]`). Do not restart HA until every
   device is added.
3. Add each device over REST:
   1. `POST /api/config/config_entries/flow {"handler": "tuya_local"}`, then
      `{"setup_mode": "cloud"}`. Because the login is cached, the flow goes
      straight to `choose_device`.
   2. Send `{"device_id": "<id>", "hub_id": "None"}`, then `{}` for the
      `search` step. The `local` step comes back pre-filled (host, key,
      protocol).
   3. Submit the `local` step **without the `local_key` field**:
      `{"device_id", "host", "protocol_version", "poll_only": false}`. The
      schema default fills in the key, so it never passes through the session.
      When you print flow responses, mask the `local_key` default.
   4. Send `{"type": "<the suggested type>"}`, then `{"name": "<name>"}`.

The `local_key` lives **only** in the Tuya Local config entry. Never print, log
or commit it. Re-pairing the device in the app changes the key; then redo the
setup.

## Keep the old entity IDs

Use the websocket `config/entity_registry/update`. Rename each cloud entity to
`<id>_nuvem` first, then give its old ID to the matching local entity. Finally
disable the cloud entry with `config_entries/disable`
(`"disabled_by": "user"`).

Mapping for an energy-monitoring plug (cloud dp → Tuya Local entity):

| Cloud (`tuya`) | Tuya Local | Note |
|---|---|---|
| `switch_1` switch | `switch_outlet` | same states |
| `cur_power` sensor (W) | `sensor_power` (W) | |
| `cur_voltage` (V) | `sensor_voltage` (V) | |
| `cur_current` (**A**) | `sensor_current` (**mA**) | unit changes |
| `add_ele` (kWh) | `sensor_energy` (**Wh**) | **disabled by default**: enable it, then reload the entry |
| `relay_status` select `power_off/power_on/last` | `select_initial_state` `off/on/memory` | **option names change**: `power_on` → `on` |
| `light_mode` select (bnu read `relay`) | `select_light_mode` `state/locator/off/on` (bnu read `state`) | option names change |
| `child_lock` **switch** | `lock_child_lock` **lock** | domain changes: the ID becomes `lock.<old object id>` |

Local-only extras: `binary_sensor.*_problema`, `time.*_cronometro`, and
`*_overcharge_protection` and `*_temperatura` (both disabled by default).

## Gotchas

- **The commanded state shows for 5 s.** After a command, Tuya Local shows the
  state you asked for for up to 5 s (`_FAKE_IT_TIMEOUT`), before the device
  answers. To confirm a cut or a restore, read the entity again **10 s after**
  the command (see `boiler_religamento.yaml`). A ping to the device is the
  independent "is it reachable" signal. Do not rely on the entity going
  `unavailable` quickly.
- **One local connection per device.** Many Tuya devices accept only one local
  connection. Do not also add LocalTuya, and do not run tinytuya against a
  configured device.
- **Offline for long.** The Tuya Local README warns that many devices stop
  responding locally after a long time without reaching the Tuya servers.
  That has not been tested at bnu: only a short off → on with the cloud entry
  disabled (see *Verified*). This matters for a plug meant to power-cycle a
  **modem**: the internet is down exactly when you need it. At bg the
  "Tomada Modem" passed 9½ h with the internet blocked by a UDR firewall rule
  (22–23/12/2026) and a real power-cycle of the HUMAX, "on" sent with no
  internet (23/12/2026) — `scripts/unifi/bg-udr/README.md`. The block was then
  removed (the plug keeps its cloud link). Longer outages are still untested; the
  Zigbee plug stays the fallback.
- **Command spacing.** Fast bursts of commands can make a device reboot or drop
  off the network for a while. Put delays between commands in automations.

## Verified (bnu, 21/12/2026)

- The cloud entry was disabled. The local entities kept updating on their own
  (voltage 111.1 → 112.0 V, rack plug 52–53 W).
- Toggle test on the boiler plug (Eduardo's OK), through Tuya Local:
  1. 18:00:28: before the test, the controller `10.1.1.43` answered ping.
  2. 18:00:29: `turn_off` sent.
  3. 18:00:40: the plug read `off` and the controller **stopped answering ping**,
     so the cut was real.
  4. 18:01:05: `turn_on` sent.
  5. 18:01:17: the plug read `on` and the controller answered ping again.
  6. 18:01:37: `sensor.boiler_temperatura_boiler` reported 52.4 °C again.
- The rack plug was not toggled.
