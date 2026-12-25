# bg-homeassistant dashboards

Storage-mode Lovelace dashboards on bg HA. HA does not read these files: they are the source of truth
and are pushed over the websocket API. After each change, open the dashboard in a browser and check it.

| file | dashboard | apply with |
|---|---|---|
| `painel-ar_condicionado.yaml` | sidebar **Painel** (`dashboard-painel`), view *Bento*, section **Ar-condicionado** (first), built to fit a phone: one tile row (Faixa 21,0–21,2 °C · mode · room temperature, with the large off / cool / heat buttons inline — one card, so it never wraps on the phone's 12-column section); a warning card only when the Reiri programs drift from config v1; a markdown card with the **primeiro ciclo** in large text (how long the first cool-down / heat-up after turning on took, or ⏳ while running) and the duty cycle (ligado % na última hora / em 24 h, partidas em 24 h); one `custom:apexcharts-card` graph, **últimas 2 h**: room temperature × faixa liga/desliga (green band), AC on-time shaded blue, outdoor temperature (temperatura externa) dashed on the right axis; below it a slim **on/off strip** over the same 2 h, synced with the graph (`sync` group: hover / zoom move both; padding lines the time axes up) — timeline of `climate.ar_condicionado_1_00`: refrigerando blue, aquecendo orange, desligado grey | `apply_section.py painel-ar_condicionado.yaml` |
| `automacoes.yaml` | sidebar **Automações** (`dashboard-automacoes`, whole dashboard, since 24/12/2026): every bg automation with its on/off switch and when it last ran, grouped — Ar-condicionado · TV da sala · Água · Modem · Alertas e segurança; under each AC/TV automation its "↳ aviso no WhatsApp" switch (`avisos.yaml`), the GPS pre-start (`ac_eta.yaml`) with its antecedência slider and the live chegada prevista, and the master WhatsApp switch in Alertas; a **Fora desta lista** card names any automation not yet in a group (add it to the yaml) | `apply_dashboard.py automacoes.yaml` |
| `presenca.yaml` | sidebar **Presença** (`dashboard-presenca`, whole dashboard, since 23/12/2026), view *Bento*: **Em casa** (**Família** on top = `binary_sensor.familia_em_casa_bg`, anyone home; the three `binary_sensor.<pessoa>_em_casa_bg` of `packages/presenca.yaml` with their `motivo`, the Porta Sala, a table of what each motivo means) · **Wi-Fi** (the iphonedetect trackers duda / jorge / silvana and the persons) · **GPS** (Eduardo's and Jorge's Companion app trackers with accuracy, address, distance and direction to home from Proximity "Bento"; Silvana has no app on bg) · **Mapa** 24 h trail · **Histórico** 24 h (em casa × Wi-Fi × porta timeline, distance graph of both, logbook). Presence is Wi-Fi only; GPS is for distance / ETA | `apply_dashboard.py presenca.yaml` |

```bash
python scripts/proxmox/homeassistant/bg-homeassistant/dashboards/apply_section.py \
  scripts/proxmox/homeassistant/bg-homeassistant/dashboards/painel-ar_condicionado.yaml   # --dry-run to only look
```

`apply_dashboard.py` creates the dashboard when it is missing and replaces its whole config (for dashboards that live
entirely in the repo); `apply_section.py` replaces the section whose first `heading` card matches (or inserts it first), leaves
every other section untouched, and writes a backup of the whole dashboard (`.backup-*.json`, gitignored).

Frontend cards installed from the Marketplace on bg (2026-12-23): `RomRider/apexcharts-card` v3.2.0
(used here) and `dbuezas/lovelace-plotly-graph-card` v4.0.2 (first version of the graphs, now unused).
The graphs read the Reiri climate entities' attributes (`current_temperature`, `target_temp_low/high`)
rather than the template sensors of `packages/ar_condicionado.yaml`, because those have the longer history.
