# bg-homeassistant

Home Assistant OS, VM 100 on bg-proxmox, LAN `10.1.3.21` (fixed on the UDR), tailnet `bg-homeassistant`.
Reach it as in `REMOTE_ACCESS.md` (`devtool.py ha bg …`).

## Packages (`/config/packages/`, copied from `packages/` here; md5 must match)

| File | What it does |
|---|---|
| `whatsapp.yaml` | `script.notify_whatsapp_bg` → WAHA on bnu through bg-proxmox `10.1.3.20:3001` → the **Casa BG** WhatsApp group; switch `input_boolean.notify_whatsapp` |
| `canteiro_na_tv.yaml` | ARA canteiro mosaic on the Samsung TV `10.1.3.80` (go2rtc via bg-proxmox `10.1.3.20:1984`) |
| `ac_na_tv.yaml` | **AC na TV** (since 23/12/2026): `script.ac_na_tv` casts the tv-painel page (hall temperature + trend, 2 h graph, liga/desliga bar, bnu/ARA live cameras, Últimos Eventos) from bg-proxmox-docker `10.1.3.25:1984` to the same TV; `script.ac_na_tv_v2` casts **V2** (camera wall, since 24/12/2026); both cast at volume 6; `script.ac_na_tv_parar` stops whatever the TV is casting — container `scripts/proxmox/docker/bg-docker/tv-painel/`, runbook `tv-painel` |
| `tv_chegada.yaml` | **TV na chegada** (since 24/12/2026): `automation.tv_na_chegada_v2_cameras` — iPhones of Eduardo, Jorge and Silvana all off the Wi-Fi (`device_tracker.duda/jorge/silvana` not_home) + TV off (SmartThings `media_player.sala_de_estar_tv_sala_qn50q7faagxzd`) + one of those iPhones joins the Wi-Fi (no door check since 25/12/2026: the Porta Sala sensor went silent and the TV missed an arrival) → TV on, `script.ac_na_tv_v2` (volume 6). Power-on from standby = Wake-on-LAN (`automation.tv_sala_ligar_por_wake_on_lan`, samsungtv.turn_on trigger; `wake_on_lan:` loaded with an HA restart 24/12/2026) — works since *Ligar com dispositivo móvel* was turned ON on the TV (test 24/12/2026: off → V2 playing in ~1 min). **TV na saída**: `automation.tv_na_saida_desliga_o_tv_painel` — while the TV casts our tv-painel stream and `binary_sensor.familia_em_casa_bg` goes on → off and stays off 2 min, it stops the cast and switches the TV off (never when the TV shows anything else) |
| `avisos.yaml` | **Avisos no WhatsApp das automações** (since 25/12/2026): when the TV (`tv_chegada.yaml`) or the AC (`ac_presenca.yaml`) is switched on/off automatically, `script.aviso_whatsapp_bg` tells the Casa Bento group in the valve-warning format; one switch per notice — `input_boolean.aviso_tv_ligada`, `aviso_tv_desligada`, `aviso_ar_ligado`, `aviso_ar_desligado`, `aviso_ar_eta` (`ac_eta.yaml`) (dashboard *Automações*, under each automation) — plus the master `input_boolean.notify_whatsapp` |
| `ar_condicionado.yaml` | **Ar-condicionado** template sensors (since 23/12/2026): temperatura ambiente, modo, termostato modo + limites (faixa liga/desliga), ligado (trigger-based: keeps its state while the Reiri reconnects, so a restart is not a "partida") / compressor, BG temperatura/umidade externa (met.no); **primeiro ciclo** (minutes of the first pull-down after turning on, until the room enters the band; seed with event `ar_condicionado_ciclo_seed`); history_stats **ligado 1h / 24h** (%) and **partidas 24h** — used by the Painel and the thermal log |
| `ac_presenca.yaml` | **Ar-condicionado por presença** (since 24/12/2026): switches in dashboard *Automações*; `binary_sensor.familia_em_casa_bg` off → on with the AC off (thermostat AND unit, so a mode set from the wall remote, the Daikin or Reiri app is never overridden) → AC on in cool or heat (hall > 21.2 → cool, < 21.0 → heat, in the band → cool if lá fora is warmer than the hall); nobody home for 10 min → AC off. Only the mode changes; the v1 band/setpoints are untouched |
| `ac_eta.yaml` | **Ar-condicionado pela chegada prevista** (since 25/12/2026): GPS (Companion app, Eduardo + Jorge) → Waze Travel Time (`sensor.waze_bento_eta_*`, UI config entries, region eu) → `sensor.chegada_prevista_bg` (smallest ETA of the phones heading home, fix < 15 min) ≤ `input_number.ac_eta_antecedencia` (20 min) with nobody home and the AC off → AC on in `sensor.ac_modo_sugerido` (shared mode rule); nobody arrives within antecedência + 30 min → off; WhatsApp switch `input_boolean.aviso_ar_eta`. Silvana has no GPS on bg |
| `thermal_logging.yaml` | **Registro térmico** (since 23/12/2026): HA `influxdb:` → InfluxDB 2 on bg-proxmox-docker (`10.1.3.25:8086`, org `casa-bg`, bucket `house`, secrets `influxdb_host`/`influxdb_token`) — allow-list of AC, weather, sun, door, presence entities for the thermal model; runbook `ar-condicionado-bg` |
| `battery_alerts.yaml` | **Pilhas fracas / bateria baixa** (since 23/12/2026): every Zigbee battery device → Casa BG, more often the lower it gets (≤25 % Mondays, ≤15 % Mon/Wed/Fri, ≤10 % daily, ≤5 % 10:00 + 19:00, "sem resposta" daily). Porta Sala gets "~N semanas" from `sensor.porta_sala_semanas_de_pilha` (3-week drop rate) |
| `presenca.yaml` | **Em casa com porta** (since 23/12/2026, TEMPORARY until the Wi-Fi antenna near the bedrooms): `binary_sensor.eduardo_em_casa_bg` / `jorge_` / `silvana_` — ON when the phone joins the Wi-Fi (iphonedetect `duda`/`jorge`/`silvana`); when it drops off it stays ON (*sem_wifi_porta_fechada*: phones disconnect in the quartos) unless the **Porta Sala** opened/closed in the last 15 min (*saiu_pela_porta*); the door opening while the phone is off the Wi-Fi → OFF (*porta_abriu_sem_wifi*) until it rejoins; door sensor unavailable → follows the Wi-Fi. Attribute `motivo`. Limit: someone else opening the door turns a sleeping person OFF. **`binary_sensor.familia_em_casa_bg`** "Família em casa (bg)" = ON while any of the three is em casa (attributes `em_casa` = who, `quantos`, `todos`; same meaning as bnu `family_present`). Shown, with the Wi-Fi trackers and the GPS map, on the dashboard **Presença** (`dashboards/presenca.yaml`) |
| `modem_religamento.yaml` | **Religamento do modem** (since 23/12/2026): 5 min sem internet (`1.1.1.1` e `8.8.8.8`) com o UDR de pé → `script.religar_modem` (Tuya Local `switch.tomada_modem` off 60 s → on, só o HUMAX); 30 min entre tentativas, máx. 6/dia; um WhatsApp ao Casa BG quando a internet volta (`input_boolean.modem_avisos_em_teste` → SmokeTests). Runbook globalnet `modem-religamento` |

Secrets used (`/config/secrets.yaml`, live copy of the root `.env`): `waha_api_key`,
`whatsapp_group_jid` (Casa BG), `whatsapp_smoketest_jid` (= `SMOKETESTS_WHATSAPP_GROUP_JID`,
added 23/12/2026).

**Boot trap (23/12/2026):** the `smlight` integration (SLZB-06 diagnostics) can hang in setup
when the gateway's web API is slow over Wi-Fi (6–10 s answers), and HA then stays `NOT_RUNNING`
(`GET /api/config` → `state`) — automations and template entities do not start until it ends;
it took 20+ min after the boot of 23/12. A reload of the entry does not fix it
(`setup_error`); ZHA itself is unaffected.

## Other devices
- Zigbee: ZHA on the SLZB-06 (`socket://10.1.3.12:6638`, channel 20). Porta Sala (Third Reality 3RDS17BZ,
  2× AAA; last pair ~51 weeks, died 16/12/2026, replaced 23/12/2026), Válvula Registro Água Geral (Aqara; `switch.valvula_registro_agua_geral`, on = aberto — also shown on the living-room TV page, tv-painel).
- Tuya Local: `switch.tomada_modem` (HUMAX power-cycle plug, `10.1.3.72`) — `../TUYA_LOCAL.md`, `../../../unifi/bg-udr/README.md`.
- LG TV: `LG_TV.md`.
- **Ar-condicionado Daikin** (since 23/12/2026): **`climate.ar_condicionado_1_00_termostato`** (the
  termostato: mode + faixa de conforto 21.0–21.2 °C, kept by the Reiri *intertravamento* programs;
  18 / 24 °C on the unit only mean full power; **frozen as config v1, HA only switches the mode**) and `climate.ar_condicionado_1_00` (the unit) through
  the custom integration `custom_components/reiri/` (Reiri for Home controller `10.1.3.70`, local WebSocket
  `:52001`, push updates, no cloud). Deploy, protocol and tests: `custom_components/reiri/README.md`.
  On the **Painel** dashboard: section *Ar-condicionado* (slim termostato row, first cycle + % on, 2 h graph of the
  hall temperature × faixa liga/desliga, synced 2 h on/off strip) — `dashboards/README.md`. On the living-room TV:
  `script.ac_na_tv` (package `ac_na_tv.yaml`, container `tv-painel`). The temperature the Reiri reports (and the band
  acts on) is read in the **hall**, not in the Jorge e Silvana bedroom, whose wall remote shows its own reading.

## Presença do Eduardo — em casa, chegando (since 23/12/2026)
- **Em casa = Wi-Fi.** `person.eduardo_cenci` = `device_tracker.duda` (iphonedetect: his iPhone on the
  bg Wi-Fi, `consider_home` 5 min) + `device_tracker.cencis_iphone_17_pro` (Companion app GPS,
  Location *Always* + *Precise*). A router tracker that says `home` wins over GPS; when it says
  `not_home`, the person follows the GPS tracker. **Jorge the same way** (since 23/12/2026):
  `person.jorge_cenci` = `device_tracker.jorge` (Wi-Fi) + `device_tracker.iphone_de_jorge`
  (Companion app, location *Always*, precise fixes). Family presence at every home is Wi-Fi only
  (Eduardo, 23/12/2026); GPS is for distance / arrival ETA (since 25/12/2026 it pre-starts the AC: `ac_eta.yaml`).
- **`zone.home` "Bento": radius 200 m** (100 m until 23/12/2026; Eduardo chose 200 so GPS noise and the
  centre offset never put a phone at home outside the zone — Settings → Areas & zones → Home, stored in
  core config, not in the repo). It **is not centred on the building** (a precise fix taken inside it on
  23/12/2026 was ~470 m from the zone centre). Eduardo chose to leave it; with the Wi-Fi as the home
  signal it does not matter. A 2 km home radius was rejected: GPS would then say `home` anywhere
  within 2 km while off the Wi-Fi.
- **Chegando em casa (approaching) = Proximity** integration, entry "Bento" (zone.home, tolerance 50 m),
  tracking the GPS trackers (not the persons: at home a person has no coordinates) of Eduardo and,
  since 23/12/2026, Jorge (`device_tracker.iphone_de_jorge`):
  `sensor.bento_distancia_de_cencis_iphone_17_pro` / `sensor.bento_distancia_de_iphone_de_jorge`
  (m to zone.home, any distance) and `sensor.bento_direcao_de_deslocamento_de_<tracker>` (`towards` /
  `away_from` / `stationary` / `arrived`). Address: `sensor.<phone>_geocoded_location` (Eduardo's
  was disabled by default; enabled 23/12/2026 — the app fills it from its next location update). It updates only when the app sends a position (significant location
  change ≈ 500 m, zone crossings), so far away the steps are coarse. The distance is to the zone's **edge**
  (radius 200 m), not its centre, and 0 once the tracker is inside the zone (in when distance to
  centre < radius + `gps_accuracy`): at home it reads 0 (23/12/2026 evening, radius still 100 m: both
  phones ~110 m from the centre → 0 and 11 m; the earlier fixes ~470 m off were from the afternoon).
