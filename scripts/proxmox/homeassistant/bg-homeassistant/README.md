# bg-homeassistant

Home Assistant OS, VM 100 on bg-proxmox, LAN `10.1.3.21` (fixed on the UDR), tailnet `bg-homeassistant`.
Reach it as in `REMOTE_ACCESS.md` (`devtool.py ha bg …`).

## Packages (`/config/packages/`, copied from `packages/` here; md5 must match)

| File | What it does |
|---|---|
| `whatsapp.yaml` | `script.notify_whatsapp_bg` → WAHA on bnu through bg-proxmox `10.1.3.20:3001` → the **Casa BG** WhatsApp group; switch `input_boolean.notify_whatsapp` |
| `canteiro_na_tv.yaml` | ARA canteiro mosaic on the Samsung TV `10.1.3.80` (go2rtc via bg-proxmox `10.1.3.20:1984`) |
| `battery_alerts.yaml` | **Pilhas fracas / bateria baixa** (since 23/12/2026): every Zigbee battery device → Casa BG, more often the lower it gets (≤25 % Mondays, ≤15 % Mon/Wed/Fri, ≤10 % daily, ≤5 % 10:00 + 19:00, "sem resposta" daily). Porta Sala gets "~N semanas" from `sensor.porta_sala_semanas_de_pilha` (3-week drop rate) |
| `modem_religamento.yaml` | **Religamento do modem** (since 23/12/2026): `script.religar_modem` = Tuya Local plug `switch.tomada_modem` off 60 s → on, the HUMAX cable modem only; bg is offline ~4 min. Tested 23/12 (PASS). The automatic trigger is not written yet — `scripts/unifi/bg-udr/README.md` → *Modem power-cycle* |

## Other devices
- Zigbee: ZHA on the SLZB-06 (`socket://10.1.3.12:6638`, channel 20). Porta Sala (Third Reality 3RDS17BZ,
  2× AAA; last pair ~51 weeks, died 16/12/2026, replaced 23/12/2026), Válvula Registro Água Geral (Aqara).
- Tuya Local: `switch.tomada_modem` (HUMAX power-cycle plug, `10.1.3.72`) — `../TUYA_LOCAL.md`, `../../../unifi/bg-udr/README.md`.
- LG TV: `LG_TV.md`.
