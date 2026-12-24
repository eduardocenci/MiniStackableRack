# influxdb — bg-proxmox-docker (LXC 104), container `influxdb`

InfluxDB 2 that keeps the **registro térmico** (thermal log) of the bg Daikin ar-condicionado for the
thermal model and the future on/off + heat/cool automations. Live since **2026-12-23**. Same pattern as
mia: Home Assistant's `influxdb:` integration streams an allow-list of entities here, forever.

| | |
|---|---|
| Image | `influxdb:2.7` (2.7.12 at deploy) |
| Deployed to | `/opt/influxdb/` on bg-proxmox-docker: `docker-compose.yml` (this folder) + `.env` (chmod 600) + `data/`, `config/` |
| Port | `8086` — HA writes on the LAN `http://10.1.3.25:8086`; query over the tailnet `http://bg-proxmox-docker:8086` |
| Org / bucket | `casa-bg` / `house`, retention infinite (set at first start by the `DOCKER_INFLUXDB_INIT_*` vars) |
| Credentials | root `.env` BG section: `BG_INFLUXDB_INIT_PASSWORD` (UI user `admin`), `BG_INFLUXDB_TOKEN` (admin token, also HA `secrets.yaml` `influxdb_token`) |
| Writer | bg HA `packages/thermal_logging.yaml` (allow-list) |
| Runbook | globalnet `docs/runbooks/ar-condicionado-bg.md` |

The `.env` beside the compose holds only `BG_INFLUXDB_ORG`, `_BUCKET`, `_INIT_PASSWORD`, `_TOKEN`, copied
from the root `.env` (never committed). The init variables only act on the first start with an empty
`data/`; changing them later changes nothing.

```bash
python scripts/devtool.py run bg-proxmox-docker "docker exec influxdb influx ping"
python scripts/devtool.py run bg-proxmox-docker "cd /opt/influxdb && docker compose ps"
# measurements written so far
python scripts/devtool.py run bg-proxmox-docker "docker exec influxdb sh -c 'influx query --org casa-bg --token \"\$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN\" \"import \\\"influxdata/influxdb/schema\\\" schema.measurements(bucket: \\\"house\\\")\"'"
```
