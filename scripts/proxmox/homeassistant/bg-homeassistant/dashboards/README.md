# bg-homeassistant dashboards

Storage-mode Lovelace dashboards on bg HA. HA does not read these files: they are the source of truth
and are pushed over the websocket API. After each change, open the dashboard in a browser and check it.

| file | dashboard | apply with |
|---|---|---|
| `painel-ar_condicionado.yaml` | sidebar **Painel** (`dashboard-painel`), view *Bento*, section **Ar-condicionado** (first): gauge of the room temperature (temperatura ambiente; blue below 21,0 · green in the band · orange above 21,2), a markdown line saying what the band does now and whether config v1 holds, a row of three small icon-only buttons (off · cool · heat, the active mode in colour; heading-card button badges with visibility conditions) right above the graphs, and two `custom:apexcharts-card` graphs, **últimas 2 h** and **últimas 24 h**: room temperature × faixa liga/desliga (green band), AC on-time shaded blue, outdoor temperature (temperatura externa) dashed on the right axis | `apply_section.py painel-ar_condicionado.yaml` |

```bash
python scripts/proxmox/homeassistant/bg-homeassistant/dashboards/apply_section.py \
  scripts/proxmox/homeassistant/bg-homeassistant/dashboards/painel-ar_condicionado.yaml   # --dry-run to only look
```

`apply_section.py` replaces the section whose first `heading` card matches (or inserts it first), leaves
every other section untouched, and writes a backup of the whole dashboard (`.backup-*.json`, gitignored).

Frontend cards installed from the Marketplace on bg (2026-12-23): `RomRider/apexcharts-card` v3.2.0
(used here) and `dbuezas/lovelace-plotly-graph-card` v4.0.2 (first version of the graphs, now unused).
The graphs read the Reiri climate entities' attributes (`current_temperature`, `target_temp_low/high`)
rather than the template sensors of `packages/ar_condicionado.yaml`, because those have the longer history.
