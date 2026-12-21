# canteiro-painel — live data band under the canteiro mosaic

The canteiro mosaic `[fixed lens | PT lens]` is 32:9; a TV is 16:9. This service draws the
other half — a **1920×540 PNG with five blocks, redrawn every 60 s** — shown under the
mosaic **on the office TV and on the `/live` page** (pedido Eduardo 15/11/2026).

| Block | Source | Refresh |
|---|---|---|
| NA REDE AGORA — in large type, how many distinct people's devices were seen on the site Wi-Fi in the last hour (online now or gone < 1 h ago); in small type under it, how many are on the network right now and how many distinct devices were seen over the whole day ("3 agora, 7 únicos hoje" — pedido Eduardo 18/11/2026, wording and count-only of 20/11/2026: the devices themselves are not listed on the card, only in `dados.rede.unicos` of `/painel.json` — nome, tag, ts, on); behind the text, across the whole card, the day's curve of that last-hour count over the whole day (X axis 00:00–24:00, a label every 3 h — pedido Eduardo 23/11/2026; until then only the working hours, 07:00–18:00; Y axis with a single tick — the day's peak, a dashed line labelled "máx. N" at the right; one point per 5 min kept in `STATE_DIR/rede-serie.json`; it starts when the container first reads the network that day — no backfill) (fixed gear is named only when one is down), and "Hoje:" — one pill per tag seen today, the tag being what the device nickname in netoverview carries in its last parentheses (`moto-g14 (Ariane)` → Ariane): lit (green) while one of its devices was on the network in the last hour, greyed out when it was there earlier today; devices without a tag are counted as "+ N sem tag". To tag a device, rename it in the ara netoverview. netoverview drops an offline device older than 30 days from `/api/devices`, so the panel keeps the day's sightings itself in `STATE_DIR/rede-hoje.json` (it sees every device while online, one read a minute) (top of column 1) | ara netoverview `GET /api/devices` | 60 s |
| PORTÃO — TAGS — last gate passes (bottom of column 1) | `condfy.db` (bnu docker LXC 101) through `bnu-proxmox`, paramiko — the path `canteiro-diario` uses | 1 min (the bridge itself polls Condfy every 60 s; was 3 min until 2026-11-15) |
| VENCIMENTOS — titles falling due in the next 7 days ("A VENCER"; **60 days when no payment is scheduled** — `VENC_DIAS_ABERTO` (pedido Eduardo 28/11/2026; that day it was 30 days, then no limit, then 60; `VENC_DIAS_ABERTO=0` = no limit): Jorge schedules the DDA boletos about three weeks ahead (median 22 days in the slips of 16–27/11/2026), so a 7-day window showed them already scheduled and the pay-or-not guidance came too late; a scheduled title still enters only 7 days ahead — `VENC_DIAS`; open titles beyond the week take rows after the overdue open ones). **Retention guias issued by the accountant (Fator) are not in the card** — rows whose Parcela is ISS/INSS/IRRF/PIS/COFINS/CSLL/CSRF, in every section and in the "mais antigos" total (pedido Eduardo 28/11/2026: they are paid together, in single guias that gather several debits, with no way to tell what each payment covered); `/painel.json` still counts them (`guias_fora_n`, `guias_fora_total`) and `VENC_GUIAS=1` brings them back; a public fee such as the CBMSC one is not a retention guia and stays. **A title whose payment is already scheduled is not in the card either** (pedido Eduardo 28/11/2026: already dealt with, no attention needed) — neither falling due nor overdue waiting for the statement, and not in the "mais antigos" total; `/painel.json` counts them (`agendados_fora_n`, `agendados_fora_total`) and `VENC_AGENDADOS=1` brings them back, in which case the green `agendado DD/MM` rows and the ordering described here apply again. With the default the card is the list of what still asks for a decision: open titles of the next 60 days and the overdue ones, header "sem agendamento · 60 d" and the ones overdue up to 7 days still open ("VENCIDOS SEM BAIXA"), each `agendado DD/MM` or `sem agendamento`; older open ones as one total line. **Who gets the visible rows** (pedido Eduardo 18/11/2026): first the titles FALLING DUE with no payment scheduled — item by item (vendor, due date, value, amber `sem agendamento`), soonest first, with the count on the section line ("A VENCER · 3 SEM AGENDAMENTO"); then the overdue ones with none (red), most recent first; a scheduled title (green) only in the room that is left. **PAGAR first** (pedido Eduardo 09/12/2026): inside each group of A VENCER the titles marked `PAGAR` get the room before the AGUARDANDO / A CONFERIR / NÃO PAGAR ones — that day an AGUARDANDO title (boleto still to come) took the only free row while a second PAGAR title sat in the "+ N" line; the visible titles are still drawn in date order. What does not fit is one "+ N · R$" line per section — amber/red when some of the hidden ones have no payment scheduled ("+ 7 (6 sem agend.)"), grey when all of them are scheduled. Until 18/11/2026 the overdue ones came first and took every row, leaving "A VENCER" as a single summary line. **Pay or not** (pedido Eduardo 24/11/2026): under each title FALLING DUE with no payment scheduled, a guidance line — green `PAGAR`, red `NÃO PAGAR`, blue `AGUARDANDO` (nothing to check yet: the boleto or the NF has not arrived — regra Eduardo 30/11/2026) or grey-outlined `A CONFERIR` (nobody checked it yet) — followed by what the title is about, in up to 3 lines (~105 characters); when the card is full the guidance gives up lines, one at a time, before an open title is left out. The text is the mark `[pagar: sim | não | aguardando — …]` that /atualiza writes at the start of Observações (home-ara `finance.sheets_client.set_pagar`) on every title of the card, each round — home-ara `scripts/pendencias.py` lists the ones without a mark (regra Eduardo 30/11/2026: until then the mark came only from a payment question in the group, and titles sat for days under "ainda sem conferência do /atualiza"); the panel only reads it. A title due on a Saturday or Sunday stays under "A VENCER" until the next working day (regra Eduardo 24/11/2026: paying on the next working day is fine; holidays are not known to the panel). **Approved payments with no due date yet — AGUARDANDO ENTREGA/NF** (pedido Eduardo 07/12/2026): an open row with no due date (no NF, no date in K, no `venc.` note) whose Observações carry `[pagar: aguardando — …]` or `[pagar: sim — …]` is listed in `/painel.json` → `venc.aguardando` (with `aguardando_n`, `aguardando_total`) and drawn in its own blue section AFTER the dated titles: supplier, amount (the NF value; without one, the amount of the Pix copia e cola in column T — EMV field 54 —, else the first R$ of the mark), `entrega <dia> DD/MM` or `sem data`, and the mark's text with its own date segments taken out; right side `aguardando entrega` (date still ahead, or the Diário still has the delivery open) or `aguardando NF`. **Where the date comes from — the Diário wins** (pedido Eduardo 21/12/2026): the first still-open delivery of the same contract in the last Diário (its date, or `sem data` when it says "a definir"); only when the Diário has no open delivery of that contract, the date written in the mark/note as "entrega / prevista / chega DD/MM". The mark is written once, the Diário every night: on 21/12/2026 the card showed the Tupi bricks as "entrega qua 16/12 · aguardando NF" (the mark of 07/12) while FORNECEDORES NA OBRA, from the Diário, said "remarcada 11/01" — the delivery had moved to 17/12 and then to 11/01/2027 and nobody rewrote the mark. When mark and Diário disagree, `/painel.json` → `venc.aguardando[]` carries `previsto_marca` and `previsto_conflito: true`, and home-ara `scripts/pendencias.py` lists the row (📅) for the round to rewrite the mark. Never counted as overdue nor as PAGAR. The card keeps room for the section line + ONE such title whatever the dated titles need (a dated title that does not fit goes to its section's "+ N" line); more of them than fit become "+ N aguardando · R$". A row without the mark stays out — contract parcels "por medição" with only a Pix key in T would flood the card; home-ara `scripts/pendencias.py` flags the unmarked rows that hold a real payment request in T (Pix copia e cola, boleto line or link) so the round marks them. First case: CON-092, Tupi Guarani, first load of bricks, R$ 11.745,76 by Pix, delivery 16/12 — until then the loop skipped every row without a due date and the payment showed up nowhere. | sheet tab `Financeiro` (same spreadsheet as the plan): open = Pago (U) not starting with "Sim"; scheduled = `Agend. (IA), DD/MM/YYYY` there; due date = column Data (K) on retention guias and parcels without NF, `venc. DD/MM/AAAA` in Observações on invoiced rows (none → not guessed: skipped, unless the row carries a `[pagar: aguardando|sim]` mark — then it is listed under AGUARDANDO ENTREGA/NF) | 15 min |
| FORNECEDORES NA OBRA (was ENTREGAS until 2026-11-23) · PREVISTO + CONCLUÍDO RECENTEMENTE — what the last Diário de Obra expected (hollow dot; `part` amber, `no` red; a "não esperada" label becomes the when - "semana 21" / "sem data") and what the last `DIARIO_N` (3) diaries recorded as concluded (green dot, each with its day). "Concluded" = status `ok` or a label like "entregue…", "executada…", "no canteiro" (`RECEBIDO_RE`) | Drive `Diario/<date>/diario.json` (rclone; public copy, no `equipe`) | 30 min |
| FORNECEDORES NA OBRA · PRESENTE HOJE — who came today, before tonight's Diário, **one row per happening** (pedido Eduardo 23/11/2026: a truck and the item it fulfilled used to show twice). A truck Claudinho identified with confidence ≥ 60 % (`HOJE_CONF`) gets a **checked blue box**; when its contract CON-NNN has ONE compatible expected item (`_compat`: a "retirada" truck never closes an "Entrega de…" item) that item leaves PREVISTO and the row takes its words ("… · no previsto"), otherwise "… · fora do previsto". Right side = the camera's times ("10:19 → 10:24", "no canteiro desde 08:10", "09:40 · saída não vista"). Below 60 %: empty amber box, "provável NN %", nothing moves; no answer: empty grey box, "não identificado". **Confirmed in the group** (since 2026-11-30, home-ara decision 0016, addendum of 30/11): when Ênio, Leandro, Jorge or Eduardo said in the group what the truck came to do and Claudinho's revision confirmed it, the row gets a **checked green box**, the company and what it did as its title ("Versátil — recolhimento da estrutura…") and "confirmado · Ênio 11:41 · CON-035" instead of the guess (right side shortened to "desde 11:37"); with a CON and ONE compatible expected item, that item leaves PREVISTO as with the ≥ 60 % guess. Matched by the alert's message id, else by the arrival time; `VEREDICTOS=0` turns the reading off. **One row per contract**, also when the CON only came with the group's confirmation: the rows are merged again after it (30/11/2026 — the Versátil carroceria arrived at 11:37 unidentified and its exit at 15:15 stayed a second row). A "· saindo" alert the camera could not tie to an arrival (no "chegou às") is a truck seen LEAVING: alone it shows "saiu 15:15", with an earlier row of its contract it closes that row ("11:37 → 15:15"); another arrival of the contract reopens the row ("no canteiro desde" the new one). A tag on the site Wi-Fi with no truck of that company is a row too ("N aparelhos no Wi-Fi · sem caminhão", `REDE_AVISO_FORA` never shows). **Checked = present, not done** — evidence, never state; green comes only from a Diário, which replaces the section at night | obra group through `waha-listener` `GET /messages` (`LISTENER_URL`/`LISTENER_TOKEN`/`OBRA_CHAT_JID`, already in the container's env): the 🚚/🚧 alerts of `canteiro-alertas` and the 🫡 answer of Claudinho that follows each (≤ 15 min) — `ALERTA_RE`, `CLAUD_RE`, `SAIU_RE`; plus `GET /veredictos?dia=` of the same listener for the confirmed ones (missing/404 = the guess stays; `dados.hoje.veredictos_n`/`veredictos_erro` in `/painel.json`). Test a past day: `PAINEL_HOJE=2026-11-09` | 60 s |
| PLANO DA SEMANA — planned activities, next week, status dots. When Ênio has filled the "Realizado" column it decides: a line he STRUCK THROUGH there was not executed (red ring, text struck), an unstruck one was (green), and what he added beyond the plan is listed in full under "ALÉM DO PLANO — N FEITOS" (green +), which has priority over next week's items — those only get the room that is left; the Diário's marks only fill what he left out. The strikethrough is formatting — read with `fetch_sheet_metadata(includeGridData, textFormatRuns)`, never `get_all_values()` (until 2026-11-15 every struck line read as done) | sheet `PlanejadoRealizado` (gspread) + the Diário's `plano` when it is of the same week (fuzzy match: the Diário rewrites the sheet's wording) | 30 min |

"Expected teams" has no structured source yet (the Diário only carries them as prose), so
the panel shows who IS on site (Wi-Fi + gate) rather than who is expected.

Evidence, never state: read-only. A failing source keeps its last good data; the header
turns amber ("dado de HH:MM") when it is stale, red ("sem dados") if it never loaded.

## Where it runs

Container `canteiro-painel` on bnu-raspberrypi — image `canteiro-jobs:local`, service in
[`../docker/canteiro-jobs/compose.yml`](../docker/canteiro-jobs/compose.yml), env
`env/canteiro-diario.env` (same sources as the Diário), state `/var/lib/canteiro-painel`
(last PNG). The script itself is **mounted read-only** from `~/canteiro-jobs/canteiro-painel.py`
(since 21/12/2026), not taken from the image: the image dates from 01/12/2026 and the later
code had been `docker cp`-ed into the container, so the recreate of 20/12 (new forwarder env
vars) quietly put the 01/12 band back on `/live` until the next day. Never `docker cp` a new
version in: push the file and recreate.

HTTP `:8557`: `/painel.png` and `/painel.json` only for `PAINEL_ALLOW`
(`127.0.0.1,10.1.1.160`); `/health` for anyone (no names — it feeds the globalnet LED).

**Consumer — the ARA cockpit's Hoje page (página Hoje do cockpit, 05/12/2026).** globalnet
(`/api/house/ara/vivo`, same Pi) reads `/painel.json` and `/veic.json` every 20 s at most and
hands the page the live channels — câmeras (caminhões e veículos do dia), rede · portão · energia
(quem está no Wi-Fi, passagens de TAG, nobreak, internet) and banco · planilha (títulos em aberto,
vencimentos). For those two paths only, callers in `VEIC_COCKPIT_ALLOW` (default `172.16.0.0/12`,
the globalnet container's docker bridge) are accepted besides `PAINEL_ALLOW`. Read-only; the
cockpit is tailnet-only. Code: home-ara `cockpit/src/shell/` + globalnet `app.py::_house_vivo`.

### Últimas detecções — the thumbnails over the `/live` video (pedido Eduardo 23/11/2026)

Same port, same `PAINEL_ALLOW`. A thread of its own asks the bnu Frigate (`FRIGATE_URL`, already
in the env) every 15 s (`DET_S`) for the review items of each lens (`DET_CAMERAS`, default
`canteiro_fixa,canteiro` = left | right of the mosaic) and keeps the last 3 (`DET_N`) ENDED ones
with Frigate's own preview GIF (`/api/review/<id>/preview`, 240×180, 8 fps) in memory. Eduardo's
rules of 23/11/2026: no filter by duration, no expiry — always the last three, however old.

| Route | What |
|---|---|
| `/det.json` | `{ts, erro, cams: {<camera>: [{id, start, end, sev, objetos}]}}`, newest first; `erro` = the last Frigate failure (the last good list stays) |
| `/det/<id>.gif` | the preview GIF of a LISTED item (anything else = 404) |
| `/det/<id>.mp4` | the recording of that stretch (`/api/<camera>/start/…/end/…/clip.mp4`, ± 2 s), fetched on the first click and kept in `STATE_DIR/det-clips/` (last 6, ≤ 120 MB each) — Frigate streams it chunked with no `Range`, so it is served from the file, with `Range` |

Check: `curl -s 127.0.0.1:8557/det.json` on the Pi.

**For the TV** (same day, phase 2): `mosaico-tv` is a video, so the thumbnails are burned in by
`canteiro-mosaico` (bnu Frigate LXC) — and drawn here, where PIL is, so the composer only copies
bytes:

| Route | What |
|---|---|
| `/det/tv.json` | `{w: 172, h: 96, fps: 8, slots: [key \| null × 6]}` — slots 0–2 = left lens (`canteiro_fixa`), 3–5 = right lens; `key` = `<id>.<crc of the age text>` |
| `/det/tv/<key>.yuv` | that item as a loop of raw I420 frames 172×96 (≤ 120, `DET_TV_MAX_FRAMES`) with everything on it: border by severity, "3m atrás", type icon (person, car, bus, bicycle, motorcycle). Fetched again only when the age text changes |

The composer polls `/det/tv.json` every 15 s. Look at one loop:
`ffmpeg -f rawvideo -pix_fmt yuv420p -video_size 172x96 -i loop.yuv -frames:v 1 x.png`.

### Veículos na obra — the day's vehicles, one photo every 5 s (pedido Eduardo 30/11/2026)

The foot of the VENCIMENTOS column (which got smaller type: three titles with their PAGAR / A
CONFERIR line still fit) is the card **VEÍCULOS NA OBRA**: each unique vehicle of the day — car,
SUV, pickup, van, truck — 5 s on screen (`VEIC_SLIDE_S`), in arrival order, new ones entering the
rotation as soon as they are known.

- **Where "unique" comes from** — nothing is decided here: cars, pickups and vans are canteiro-alertas'
  vehicle learning on the fixed lens (decision 0011), one item per `V-NNN` of the day
  (`/var/lib/canteiro-alertas/veiculos/veiculos.jsonl`, photo = `crops/<visit>.jpg`) — and, since
  2026-12-01 (pedido Eduardo), one per visit the gallery could NOT identify ("Carro branco · sem
  identificação"; the same description ≤ `VEIC_MESMO_S` 30 min from a shown item is that item), with
  "do outro lado da rua, na cerca" + "visto até HH:MM" for a car parked at the fence (canteiro-alertas
  rule `cerca`); a visit promoted to a V-NNN later shows under its id; trucks are the
  rows of the `hoje` source (alerts 🚚 + Claudinho + the group's confirmation — one row per truck,
  arrival and exit together), photo = the alert's (`caminhoes/<event>.jpg`, the exit photo once it
  left), zoomed to the truck at the point of its Frigate path when the photo was taken
  (`_foto_instantes`: the quadro that became the photo — `fonte` — and its `atraso`; until 09/12/2026 the first
  quadro tried, which left the Poter truck of 13:49 out of the frame; no time on the line = the whole frame). The whole folder is
  mounted read-only at `/alertas` (compose).
- **What a car item says** (since 2026-12-03, home-ara decision 0011 addendum 3, mockup approved by
  Eduardo): line 1 = the COMPANY in amber + the name in the cadastro ("**Superbeton** · Volkswagen
  Saveiro, branca") — never a person; the V-NNN closes line 2. A chip at the bottom right of the
  photo says how it was recognised, from the day's first visit: RECONHECIDO (gallery), NOVO,
  CONFIRMADO (promoted by Eduardo on the vehicles page), LIGADO · CONTINUAÇÃO / LETREIRO / GALERIA
  (linked on its own), PELA VAGA (canteiro-alertas `VAGA=1`, 2026-12-08: the id came from the
  parking spot — the arrival that ended there, the exit that started there or another observation
  recognised in it) or SEM IDENTIFICAÇÃO; the hour box says when it was seen, first – last
  sighting of the day ("06:35 – 08:35"; the last = the latest of the observations and of each
  visit's end) — no lens is named (Eduardo 03/12/2026). Photo = the PT2 crop accepted for any of the day's visits (whole, over a blurred
  fill of itself), else the fixed lens' crop. All of it comes from
  `/var/lib/canteiro-alertas/veiculos/painel/cadastro.json` (+ `painel/pt2/<visit>.jpg`), written by
  home-ara `python scripts/veiculos_pagina.py painel` (end of `ligar`, and every /atualiza `save` that changed the register); re-read
  when it changes; missing = the camera's description and the fixed lens' crop, as before.
- **What a truck item says** (since 2026-12-10, home-ara decision 0011 addendum 5): the company the
  site group confirmed, else the Claudinho's when it is ≥ 60 % sure, else the register's when the
  camera recognised the truck (`dom: caminhao` rows) — with its V-NNN and the RECONHECIDO / CONFIRMADO
  chip. A truck row never becomes a car item and never sends the 🚗 message (it has its own 🚚 alert).
- **Priority** — a vehicle that arrived less than 10 min ago (`VEIC_NOVO_S`) gets an amber frame and
  "CHEGOU · HÁ N MIN" ("VOLTOU" when it left and came back) and comes back every other slide. The
  **PT lens of the 2nd camera** (`canteiro2_pt`, the brita access behind the shed — in no lens of the
  mosaic) enters the rotation as **AO VIVO · PT2** (red) while Frigate sees a vehicle there, for as
  long as it does: an event of `car`/`truck`/`bus` open, or one ended less than `VEIC_PT2_HOLD_S`
  (300 s) ago — its events come in pieces with gaps of up to ~5 min — **or while `canteiro-enquadra`
  (the lens service) says there is a vehicle** (15/12/2026: a truck already parked when Frigate
  restarts has no event). That comes from `/enquadra/pt2.json` (`VEIC_PT2_LENTE`; only the folder
  `/var/lib/canteiro-enquadra/publico` is mounted — the PTZ key is in its parent), ignored when older
  than `VEIC_PT2_LENTE_S` (420 s); `pt2.fonte` in `/veic.json` = `frigate` or `lente`. The same
  file's `vazio_em` (the lens service looks ~15 s after the event ends) ends the item at once instead
  of after the 300 s when the vehicle really left (15/12/2026). Shown at one frame per second
  (`/api/canteiro2_pt/latest.jpg`), also intercalated, and held **30 s** on screen each turn
  (`VEIC_LIVE_SLIDE_S`, pedido Eduardo 01/12/2026) — the other slides keep 5 s. Frigate's `car`
  threshold on this lens is 0.6 (the model has no truck class; pump and mixer score 0.6–0.8).
- **One picture, three places** — the rotation runs here (`veic_loop`, 4 Hz) and draws the card
  (478×388 at x=1428, y=322 of the 1920×720 band, `VEIC_GEO` — under PLANO DA SEMANA, at the right of
  ENERGIA / INTERNET; until 09/12/2026 it was the foot of the VENCIMENTOS column, 440×376 and that
  morning 440×350 with the thumbnails halved to 28×16): the PNG carries the slide of its
  minute; `/live` lays `/veic/card.jpg` over the PNG (`/veic.json` every second: geometry, current
  key, items, the filmstrip's keys) and a click on the photo or a thumbnail opens that vehicle big
  (`/veic/foto/<key>.jpg`, up to 1600 px; the PT2 refreshes every second while open); the TV gets the
  same picture as raw I420 (`/veic/tv.json` → `{x, y, w, h, key}`, `/veic/tv/<key>.yuv`), burned in by
  canteiro-mosaico.
- The owner of a `V-NNN` never comes here (decision 0011): type, colour, id, times.
- `VEIC=0` = no card (ENERGIA and INTERNET take the width of the column). Test a past instant without the
  service: `VEIC_AGORA=2026-11-30T11:38` (a fake clock: nothing after it) + `PAINEL_HOJE=2026-11-30`
  in a throw-away container with `/var/lib/canteiro-alertas:/alertas:ro`, `--once out.png`.

## Consumers

- **`canteiro-mosaico`** (bnu Frigate LXC 105,
  [`../../../proxmox/frigate/bnu-frigate/canteiro-mosaico.sh`](../../../proxmox/frigate/bnu-frigate/canteiro-mosaico.sh)):
  fetches the PNG every 30 s and stacks it under the TV output → `mosaico-tv` 1920×1080.
- **`/live`** ([`../docker/go2rtc/canteiro-live.html`](../docker/go2rtc/canteiro-live.html)):
  `tailscale serve --bg --set-path=/painel http://127.0.0.1:8557` (tailnet only); the page
  shows `/painel/painel.png` under the 2560×720 video, reloaded every 30 s.
  `…/live?painel=0` = video only. Since 2026-11-23 it also lays the last three detections of
  each lens over the video, at the bottom right of that lens (`/painel/det.json` every 15 s,
  `/painel/det/<id>.gif`; red border = alert, amber = detection; a click plays
  `/painel/det/<id>.mp4`, with a "Baixar clip" button at the top right that saves that file as
  `canteiro-<fixa|pt>-AAAAMMDD-HHMMSS.mp4`). `…/live?det=0` = without them. Since 2026-11-24 the mouse over a
  title of the VENCIMENTOS card (a tap on a phone) shows the whole note of the sheet —
  `/painel/zonas.json` (fetched with each PNG) lists the rectangles of the current picture, in
  the PNG's own pixels, with the title, the full guidance and the Observações text. The TV has
  no hover: there the guidance line is all there is.
  Since 2026-11-30 the VEÍCULOS NA OBRA card is laid over its place every slide and opens a
  vehicle big on click (above).

## Deploy / test

```bash
MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi   scripts/raspberry-pi/bnu-raspberrypi/canteiro-painel/canteiro-painel.py canteiro-jobs/canteiro-painel.py
python scripts/devtool.py run bnu-raspberrypi   "cd ~/canteiro-jobs && docker compose up -d --force-recreate canteiro-painel"
# one picture without touching the service (prints which sources answered):
python scripts/devtool.py run bnu-raspberrypi   "docker exec -e STATE_DIR=/tmp/p canteiro-painel python3 /app/canteiro-painel.py --once /tmp/painel.png"
python scripts/devtool.py run bnu-raspberrypi "curl -s 127.0.0.1:8557/health"
```

First install only: `sudo install -d -o 1000 -g 1000 /var/lib/canteiro-painel`.

## Privacy

Device names, who passed the gate and what is owed to whom: home LAN (two clients) and tailnet only — never send
this picture to a WhatsApp group.

Runbook: globalnet `docs/runbooks/canteiro-painel.md`.

## Supplier-on-the-network notice (added 2026-11-15)

Besides drawing, the panel sends ONE WhatsApp message the first time a tag shows up on the site
Wi-Fi in the day (a device of that tag online now, tag not announced today):

    📶 *IBEV no canteiro* — 10:05
    _Aviso automático · 2 aparelhos da IBEV na rede Wi-Fi da obra_

- `REDE_AVISO` (compose): `off` · `teste` (to `TEST_JID`, Casa SmokeTests) · `live` (to
  `OBRA_CHAT_JID`, the obra group "Cenci Céu Azul Casa-Hangar"). `live` since 2026-11-15
  (Eduardo: "ligar sem a Ariane").
- `REDE_AVISO_FORA` (default `Eduardo,Jorge,Ênio,Ariane`): tags that never announce — owners, manager,
  and the daily crew (Ariane is on the Wi-Fi every morning at ~06:40; a notice a day is noise).
- Once per tag per day: the announced tags live in `STATE_DIR/rede-hoje.json` (`avisados`), so a
  restart does not repeat; a send that fails is retried on the next read (60 s).
- A tag is the text in the last parentheses of the device nickname in the ara netoverview —
  renaming a device there is all it takes to make it announce.
- Sent through WAHA `sendText` (`WAHA_URL`/`WAHA_KEY`/`WAHA_SESSION` from the env file).

## Supplier-VEHICLE notice (added 2026-12-03)

Pedido Eduardo 2026-12-03: when the camera recognises a supplier's vehicle, the same notice as the
Wi-Fi one, with the vehicle's photo:

    🚗 *Superbeton no canteiro* — 13:25
    _Aviso automático · veículo da Superbeton visto pela câmera da obra_

- Source: `veiculos.jsonl` of `canteiro-alertas` (a `conhecido` line, gallery ≥ `VEIC_AVISO_P`
  0.7 — the same as the card; 0.85 until 2026-12-03 19:10 —, read in the last `VEIC_AVISO_MAX_S` 15 min, not *saindo*) and
  the company of that `V-NNN` in `veiculos/painel/cadastro.json` (only companies confirmed in
  home-ara `docs/diario/veiculos.yaml`). Never a visit linked later on the page, never one without
  identification, never the snapshot of a recording hole (those stay unidentified).
- Photo = the fixed lens' crop of that visit (`crops/<visit>.jpg`), WAHA `sendImage`.
- `VEIC_AVISO`: `off` · `teste` · `live`; unset = the same as `REDE_AVISO` (live since 2026-12-03
  18:51). `VEIC_AVISO_FORA` (default `Ariane,Arquipolis,EBC,Condomínio` — the first two on site every
  day, EBC the owners, Condomínio a neighbour) never announce.
- **One notice per company per day across both channels**: it shares `avisados` in
  `rede-hoje.json` with the Wi-Fi notice (compared without case), under one lock.
- The waha-listener `caminhao` rule matches any `*… no canteiro* — HH:MM`; Claudinho discards it
  (`parse_alerta` only takes truck names) — same as the 📶 notice.

### …and the rest to SmokeTests (added 2026-12-03 19:38)

Pedido Eduardo 2026-12-03: "send to the smoketest group the vehicles that are not identified".
Every car of the VEÍCULOS NA OBRA card that the obra group never hears about goes to the Casa
SmokeTests group (`TEST_JID`), one message per card item per day, with its photo:

    🚗 *Veículo sem identificação no canteiro* — 16:33
    _SUV prata · câmera da obra · só neste grupo de teste_

- a visit without identification (`u-…`, also the car parked at the fence);
- a `V-NNN` without a confirmed company ("Veículo sem empresa confirmada", with the V-NNN);
- a `V-NNN` of a company in `VEIC_AVISO_FORA` ("Arquipolis no canteiro … não avisa no grupo da obra").

A V-NNN of any other company is the group's notice and never repeats here. State
`smoke-veic.json` (keys of the day's items); `VEIC_SMOKE=0` turns it off, `VEIC_SMOKE_MAX` (5) caps
the messages per refresh.

## `/veiculos/*` — the cockpit's Veículos view (2026-12-03)

globalnet's house cockpit (`/house/ara#registros/veiculos` — the old `#veiculos` address still lands there; globalnet#99) reads the vehicle register here:
a contact opens its vehicles, their visit dates and the evidence frames (pedido Eduardo 2026-12-03).

- `GET /veiculos/cockpit.json` — home-ara's export `veiculos/painel/cockpit.json` (pushed by
  `scripts/veiculos_pagina.py painel` with the page's photos under `veiculos/painel/img/`) plus the
  visits the fixed lens learned since, from `veiculos.jsonl` (`fora` visits left out;
  `ao_vivo: true` = not in the register yet).
- `GET /veiculos/img/<V-NNN>/<file>.jpg`, `/veiculos/crop/<visita>.jpg`, `/veiculos/quadro/<visita>.jpg`
  (Frigate's snapshot of the event, kept in `veic-quadros/` after the first ask).
- Callers: `PAINEL_ALLOW` as before, plus `VEIC_COCKPIT_ALLOW` (default `172.16.0.0/12` — the
  globalnet container's docker bridge on this Pi) for `/veiculos/*` only.

## Tall band and the ENERGIA E INTERNET card (2026-11-28)

- `PAINEL_H` (720 in the compose file; default 540): the band under the three-lens mosaic is
  1920x720. The cards fill the height by themselves; VENCIMENTOS lists the open titles older
  than its window and PLANO DA SEMANA gives an item a second line when all of them fit.
- `DET_CAMERAS=canteiro_fixa,canteiro,canteiro2_fixa`: the detection thumbnails follow the three
  lenses on screen, left to right.
- **Right-hand column** (pedido Eduardo 09/12/2026, option 1 of two mock-ups): PLANO DA SEMANA in
  smaller type (24 → 18) and 300 px tall (`PLANO_H`, ten items); under it, at the left (106 px, `EI_W`), the
  cards **ENERGIA** over **INTERNET** — in large type the **availability of the last 7 days** (ENERGIA = time
  with power from the grid, INTERNET = reached from Blumenau; green ≥ 99 %, amber ≥ 95 %, red below) ·
  state now · outages in 24 h · in small type when the last outage was and how long ("última queda / 20:09 ·
  30 s", "última 08/12 / 19:41 · 14 min", "em curso / desde 23:09" in red, or "sem quedas / desde 24/11") ·
  the last 24 h as a strip — and at the right VEÍCULOS NA OBRA. (190 px with the counts of 7 d / 30 d for
  a few hours that day; narrowed for a bigger vehicle photo.)
  The nobreak's **charge** is the thin vertical bar of ENERGIA, without a value: green, amber under 50 %,
  red under 20 % (the 🟠 alert's limit); on battery the state line reads "bat. 13 min" (pedido
  Eduardo 09/12/2026: the "98%" of the first version was the battery and read as an uptime).
  VENCIMENTOS has the whole second column: six titles with their PAGAR line plus the AGUARDANDO ENTREGA row fit. The list of the outages (time,
  duration, cause) left the panel that day; it is in `/painel.json` → `link.quedas` (35 days; the cause
  only for the last 24 h).
- **ENERGIA E INTERNET** (until 09/12/2026 one card 318 px tall): the canteiro's nobreak
  (`ARA_UPS_URL`, ups-monitor on ara-raspberrypi2), the antenna's own view (`ARA_ANT_URL`,
  canteiro-relay-vigia `:8796`) and Blumenau's view measured here - a TCP connect to
  `LINK_HOSTS` every `LINK_EVERY_S` (15 s); `LINK_DOWN_N` (2) failures in a row open an outage,
  kept 35 days in `STATE_DIR/link.json`. `link_causa()` names the cause of each outage: power,
  satellite, the canteiro's own network, or only the way to Blumenau. `ARA_UPS_URL=""` = no card.
- Do not run image builds or test renders on bnu-raspberrypi while the picture is in use (they
  stalled the three lenses of the mosaic on 2026-11-28): test a drawing at a quiet hour with
  `docker cp` into `canteiro-diario` + `PAINEL_H=720 python3 /tmp/x.py --once /tmp/x.png`.

## "Dizer o que é" — corrections from the cockpit (07/12/2026)

Every minute, with the group's truck messages and Claudinho's `/veredictos`, the panel reads
`GET /correcoes?dia=` from the waha-listener (`CORRECOES=1`, default): what Eduardo said in the
ARA cockpit (`/house/ara#fontes/cameras` → **Dizer o que é**) a vehicle of the day was. The
cockpit's word wins: `nada` (passing on the street, a neighbour, a wrong detection) moves the truck
from `dados.hoje.caminhoes` to `dados.hoje.fora` — out of PRESENTE HOJE, VEÍCULOS NA OBRA and every
count, never "no canteiro" again; `obra` confirms it (✓ "confirmado · Eduardo HH:MM", company,
CON); a car's `nada` drops it from the VEÍCULOS card; `dono` changes nothing here (the next /atualiza
round writes it to `docs/diario/veiculos.yaml`). Every truck row carries `evento` (its
alert's camera event) and `/veiculos/caminhao/<evento>.jpg` serves the alert photo to the cockpit.
A `fora: true` item from `/veredictos` (the group said "não é da obra") is applied the same way —
Claudinho publishes it only with `CLAUDINHO_REVISAO_FORA=painel`. Nothing here posts to a group.
home-ara decision 0016, addendum 07/12/2026.
