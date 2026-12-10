# canteiro-diario — Diário de Obra ARA (daily site report)

Decisão Eduardo 09/09/2026 ("execute, deploy"), after the hand-made test round of
08/09/2026 (desforma dos baldrames). Every weekday the obra gets a one-page
"Diário de Obra" (PDF + JPG) and a multi-page "completo": what the plan said,
what the cameras show, who was there, what came in, what the group said.

## Pipeline — three stages, two machines and the cloud

```
 20:00  ara-pi   rclone move → Drive Timelapse/ (existing)
 20:10  bnu-pi   canteiro-sunset-compare → Dia de Trabalho montage (existing; 2×2 mosaic
                 [fixed lens | PT lens], baseline over today, since 2026-11-14)
 20:15  bnu-pi   canteiro-diario collect   → Drive CeuAzul/Diario/<D>/pack/ + manifest (public links)
 20:45  cloud    Claude Code routine "Diário de Obra ARA" (home-ara repo, skill
                 .claude/skills/diario-de-obra) reads the pack, writes docs/diario/<D>.md + .json
                 in home-ara and Drive Diario/<D>/diario.json
 20:50→ bnu-pi   canteiro-diario publish (every 10 min): render resumo/completo (Chromium),
                 upload, WhatsApp TEXT (`mensagem_texto`) → Casa SmokeTests (since 03/12/2026, pedido Eduardo; obra group until then);
                 no BNU print; marker sent.json
 21:00→ mia-pi   canteiro-diario-print: lp resumo.pdf → HP OfficeJet 6970 (MIA); marker printed-<host>.json
 Fridays         diario.json carries a `semana` block (home-ara skill §7): the renderer adds a one-page
                 "Resumo da semana" — semana.jpg goes to the group as a 2nd image, resumo.pdf becomes
                 daily + weekly (2 pages, both printed in MIA), the completo gets it as last page
```

**Short message instead of the image (decisão Eduardo 30/11/2026):** the group no longer gets
the resumo JPG. The routine writes a `mensagem` block (trabalho antes × depois in ≤ 2 sentences,
visitas, clima = rain intensity read from the cameras per period, trabalhadores per company from
the Wi-Fi devices, amanhã); home-ara `scripts/diario_mensagem.py` renders it and
`scripts/diario_public.py` stamps the text into the public `diario.json` as `mensagem_texto`.
`publish` sends that text with `sendText` (`sent.json` → `whatsapp.modo: "texto"`); a JSON without
it falls back to the resumo image (`modo: "imagem"`). The PDF is still rendered, uploaded and
printed in MIA; the Friday `semana.jpg` still goes as an image.

**Second iM9 in the pack (pedido Eduardo 30/11/2026):** the fixed lens of the 2nd camera, which
looks at the building, comes in as `frames_fixa2/` + `frames_fixa2_sheet.jpg` (from
`Timelapse/trabalho-fixa2/`, every 15 min) and `sunset_fixa2.jpg`; the detections of its PT lens
(`canteiro2_pt`, the gravel access behind the shed) come in as `events_pt2.json`,
`hist15_pt2.json`, `sheets_pt2/hour_HH.jpg`, `vehicles_sheet_pt2.jpg` and `people_sheet_pt2.jpg`,
with the snapshots in the same `snaps.zip`. Since 04/12/2026 the fixed lens of the 1st iM9
(`canteiro_fixa`, the entrance — the only lens of the vehicle alerts) comes in the same way with the
suffix `_fixa`. More lenses: `FRIGATE_EXTRA=camera:suffix,…`; empty = the main lens only.

**Vehicle sheets (pedido Eduardo 04/12/2026).** `vehicles_sheet[_sfx].jpg` (+ `_p2`, `_p3`… when
long) shows EVERY car/truck the lens identified — no minimum duration — one row per vehicle (one
Frigate event = one tracked vehicle): a frame at the first identification, one 5 s later, then one
every 20 s while it moves, with a yellow ring on the tracked vehicle (Frigate `path_data`). A vehicle
standing still (Frigate's own lifecycle: `stationary` → `active`, `/api/timeline?source_id=<event>`,
stops shorter than 60 s ignored) gets one frame when it stops (`V3 07:53:00 parado`) and then one
every 15 min; when it moves again, a frame at that instant and the 20 s cycle restarts — today's
concrete pump, parked 54 min, went from 182 frames to 11 (`VEH_PARADO_S`, `VEH_PARADO_MIN_S`). Tiles: `V3 12:44:22 car` (first, yellow), `V3 +25s 12:44:47`; `·sub` = taken
from the lens's continuous sub-stream twin `<lens>_reserva` (640×480, kept 1 day) because the main
recording has no segment at that instant; `·sem gravação` = neither. `vehicles[_sfx].json` lists
each vehicle with its event id, start/end, frames and pages. Knobs: `VEH_LABELS`, `VEH_PRIMEIRO_S`,
`VEH_CICLO_S`, `VEH_MAX_FRAMES` (safety cap per vehicle). Until 04/12/2026 the main lens kept only
car events ≥ 20 s, one snapshot each.

**Vehicle photo archive (pedido Eduardo 10/12/2026) — `veiculos`, every day 00:40, weekends too.**
Frigate forgets a vehicle after ~10 days and the pack only keeps 320×180 tiles, so the photos of every
car/bus/truck of the day just ended go to Drive in **full resolution (2304×1296)**: lenses `fixa1`
(entrance), `pt1`, `pt2` (PTZ lens of the 2nd iM9, behind the shed) and `fixa2`, at most 12 photos per
vehicle — the instants in which it shows whole (home-ara `canteiro.quadros`, with the measured
track × recording offset) plus the instants of the vehicles sheet. Folder
`CeuAzulInterno/Veiculos/<YYYY-MM>/<D>/` in Eduardo's Drive: `HHMMSS_<lens>[_V-NNN]_<event>.jpg` +
`indice.json` (every event, its photos and the source of each: `rec` full resolution · `sub` 640×480 twin
when the main recording has no segment · `snap` Frigate's own picture). `cadastro/cadastro-<YYYY-MM>.tar` beside it, rewritten
every night, is the only backup of the vehicle register's photos (`/var/lib/canteiro-alertas/veiculos/{refs,crops,painel}`).
**Private on purpose**: `CeuAzul/` is shared with the family and with Arquipolis, and these frames show
plates and faces — never move this folder into it, never `rclone link` it, nothing goes to a group. A day
is done when its `indice.json` is in Drive; without `--date` the job makes up for the last `ARQ_DIAS` (8)
days. Deleting is by hand (~40–80 MB a day). Knobs: `ARQ_REMOTE`, `ARQ_CAMERAS`, `ARQ_MAX`, `ARQ_DIAS`.

The Diário itself runs on weekdays only (`1-5` in its crontab lines). A weekday holiday still produces a page;
the routine marks it "sem atividade" and `publish` skips WhatsApp/print when the
day has no person events.

Rules that came out of the review (baked into the routine skill, repeated here):
never infer lodging from Wi-Fi presence (the presence API clamps `last_seen` to
the window edge — the pack carries a strict 20:00→05:00 window for that); no
group commentary on the one-pager; the one-pager is exactly one A4 page.

## Files

| File | Role |
|---|---|
| `canteiro-diario.py` | `collect` / `publish` / `print` / `veiculos` sub-commands (see module docstring) |
| `diario_render.py` | diario.json + pack → resumo.html/pdf/jpg, completo.html/pdf (Chromium + poppler); Fridays also semana.html/pdf/jpg (`semana` block) |
| `canteiro-diario.env.example` | env template (live: `~/canteiro-jobs/env/canteiro-diario.env`) |
| `../docker/canteiro-jobs/{Dockerfile,compose.yml,crontab-diario}` | container packaging (bnu) |
| `../../mia-raspberrypi/docker/canteiro-diario-print/` | print-only container (mia) |

## Deploy / update (bnu)

```bash
cd MiniStackableRack
for f in canteiro-diario/canteiro-diario.py canteiro-diario/diario_render.py \
         docker/canteiro-jobs/Dockerfile docker/canteiro-jobs/compose.yml docker/canteiro-jobs/crontab-diario; do
  MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi "scripts/raspberry-pi/bnu-raspberrypi/$f" "canteiro-jobs/$(basename $f)"
done
python scripts/devtool.py run bnu-raspberrypi "cd ~/canteiro-jobs && docker compose build && docker compose up -d canteiro-diario"
```

**Run the build detached** (03/10/2026): a rebuild that misses the apt cache takes ~15 min on the Pi, `devtool.py run` times out and the SSH drop can kill `compose up` mid-recreate — the old container is left renamed `<hash>_canteiro-diario` and every later `up` fails with a name conflict (fix: `docker rm -f` that container, then `up` again). Use:

```bash
python scripts/devtool.py run bnu-raspberrypi "cd ~/canteiro-jobs && nohup sh -c 'docker compose build && docker compose up -d canteiro-diario' > /tmp/canteiro-build.log 2>&1 &"
python scripts/devtool.py run bnu-raspberrypi "tail -3 /tmp/canteiro-build.log; docker ps --filter name=canteiro-diario --format '{{.Status}}'"
```

One-time: `env/canteiro-diario.env` (from the example + root `.env`), `env/gsa.json`
(the Sheets service-account key, `ARA_FIN_GSA_KEYFILE`), `sudo mkdir -p
/var/lib/canteiro-diario && sudo chown 1000:1000 /var/lib/canteiro-diario`.

## Manual runs (SmokeTests only)

```bash
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-diario python3 /app/canteiro-diario.py collect --date 2026-09-08 --force"
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-diario python3 /app/canteiro-diario.py publish --date 2026-09-08 --test --force"
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-diario python3 /app/canteiro-diario.py alerttest"
python scripts/devtool.py run bnu-raspberrypi "docker exec -d canteiro-diario python3 /app/canteiro-diario.py veiculos --date 2026-12-09 --force"
```

`--test` sends the message (or image) to `TEST_JID`; `--force` ignores weekday/marker checks.
Logs: `docker logs canteiro-diario`. Local state: `/var/lib/canteiro-diario/collect-<D>.json`
(manifest links). Failures → SmokeTests (`ALERT_JID`) with the reason, rc≠0.

## Drive layout (`CeuAzul/Diario/`)

```
manifest-latest.json          stable file (overwritten daily) — the routine's entry point
<D>/manifest.json             counts + file index with public download links
<D>/pack/…                    evidence (see module docstring). Camera stills: `montage.jpg` (the
                              Dia de Trabalho grid) or, when it is missing, its fallback
                              `sunset_fixa.jpg` + `sunset_pt.jpg` — the two halves of the sunset
                              mosaic, `lentefixa/por-do-sol` and `posicao1/por-do-sol` (since
                              2026-11-14; `sunset_pos2.jpg`/`sunset_pos3.jpg` before). The
                              `frames/` of the day are the PT lens (`trabalho/`); `frames_fixa/` + `frames_fixa_sheet.jpg` carry the fixed lens at the same instants (`trabalho-fixa/`, since 2026-11-14)
<D>/diario.json               written by the cloud routine (Drive connector)
<D>/resumo.{html,pdf,jpg}  <D>/completo.{html,pdf}
<D>/sent.json  <D>/printed-<host>.json   idempotency markers
```

## Troubleshooting (what already broke)

- **`chromium rc=1: Failed to create headless user data directory container`** (1st automatic
  publish, 09/09/2026 21:13): the container runs as uid 1000, which has no passwd entry in the
  image, so Docker sets `HOME=/` — not writable — and Chromium's new headless mode cannot create
  its temporary profile under `~/.config/chromium`. Fixed twice over: `HOME: /tmp` in
  `compose.yml` and an explicit, throw-away `--user-data-dir` in `diario_render.chromium_pdf`
  (plus a writable HOME for the subprocess). Reproduce/verify inside the container:
  `docker exec canteiro-diario chromium --headless=new --no-sandbox --print-to-pdf=/tmp/t.pdf about:blank`.
- **Cron tick vs manual run**: `publish` and `print` take a per-day `flock` in `STATE_DIR`
  (`publish-<D>.lock` / `print-<D>.lock`); a second run of the same day and role logs "outro
  publish|print em andamento" and exits 0 instead of sending/printing twice. Safe to
  `docker exec … publish|print` at any time (print lock added 10/09/2026 — before it, a manual
  `print` overlapping the */10 tick would have printed twice, both runs spend ~1½ min in rclone
  before `lp`).
- **`lp: Error - The printer or class does not exist.` on every tick while the host queue is
  fine** (mia, 10/09/2026 — first unattended day): the container held a dead
  `/run/cups/cups.sock`. Debian's logrotate restarts cupsd every midnight
  (`/etc/logrotate.d/cups-daemon`) and the socket is re-created; a bind mount of the socket
  **file** keeps the old inode. `lp -d X` says "does not exist" for any lookup failure, including
  no scheduler at all — `lpstat -r` inside the container is the real test. Both compose files now
  mount the **directory** `/run/cups`; `do_print` appends the `lpstat -r` verdict to the alert.
- **Failure alerts**: every rc≠0 posts to `ALERT_JID` (Casa SmokeTests) — check there first;
  WAHA's request log on LXC 101 (`docker logs waha | grep sendText`) is the proof of delivery.
- **Cloud routine cannot `curl` the pack**: the routine's egress proxy blocks
  `drive.google.com` (CONNECT 403); it reads the pack through the Google Drive connector
  instead (recipe in the home-ara skill `diario-de-obra` §1). The public links are still the
  right thing for humans and for the Pi.

## Printers (recorded 09/09/2026)

- **Only MIA prints the Diário** (decisão Eduardo 09/09/2026, from 10/09): `PRINTER=` is empty in
  the bnu env, so `publish` skips `lp` (`sent.json` shows `"print": {"skipped": …}`). The BNU
  queues below stay for manual `lp`.
- BNU: HP Smart Tank 580-590 (10.1.1.143) — CUPS queue `HP_Smart_Tank_580_590_series_ACD97F`
  on bnu-raspberrypi (cups-browsed, driverless). Native formats PCLm/URF/JPEG only — PDFs
  must go through CUPS (`lp`), never raw to :9100.
- MIA: HP OfficeJet Pro 6970 (192.168.2.74) — direct IPP queue `HP_OfficeJet_IPP` on
  mia-raspberrypi (the browsed class `HP_OfficeJet_Pro_6970_03F83E_` exists but is not used);
  default media Letter (A4 page printed fit-to-page). Printed by `canteiro-diario-print`
  (`../../mia-raspberrypi/docker/canteiro-diario-print/`), whose failure alerts reach SmokeTests
  through the tailnet relay `bnu-proxmox:3001 → WAHA` (filled 10/09/2026; empty before = silent).
