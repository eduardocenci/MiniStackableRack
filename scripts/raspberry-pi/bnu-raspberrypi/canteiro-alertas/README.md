# canteiro-alertas — truck alerts from the canteiro camera to WhatsApp

Phase 2 of home-ara **decision 0010** (`homes/ara/decisions/0010-decisions-api-canteiro.md`):
the canteiro camera asks the OpenAI **Decisions API** about every vehicle that
Frigate sees, and posts one alert per truck — snapshot + caption — to the obra
WhatsApp group **"Cenci Céu Azul Casa-Hangar"** (decisão Eduardo 13/10/2026; from
09/10 to 13/10 they went to "Casa Céu Azul", after the backtest: 0 false alerts
and 92% correct truck type in 11 camera days; ~1 in 4 trucks does not alert,
mostly because Frigate never produced a usable event).

```
Frigate (bnu LXC 105) ──/api/events──▶ canteiro-alertas (bnu-raspberrypi, container)
   cameras "canteiro" (PT)  recording      │  vehicle event ≥ 10 s (PT) / ≥ 1 s (fixed lens)
   + "canteiro_fixa" (fixed) frames        │  ONE episode per truck across both lenses
                                            ├─▶ OpenAI /v1/decisions (V2 questions, gpt-6-luna)
                                            ├─▶ canteiro.alertas.Motor (episodes, caps)
                                            └─▶ WAHA sendImage (LXC 101) ──▶ obra group / SmokeTests
```

| | |
|---|---|
| container | `canteiro-alertas` (image `canteiro-jobs:local`, see [`../docker/canteiro-jobs/`](../docker/canteiro-jobs/)) |
| logic | `homes/ara/canteiro/` (alertas, decisions, questions, metrics, datasets) — copied into the image; CI-tested in home-ara |
| state | `/var/lib/canteiro-alertas/` — `state.json` (seen event ids, open episode, counters, today's alerted trucks; a restart never re-alerts), `alertas.jsonl` (one line per decision), `heartbeat.json`, `cache/` (every Decisions answer — audit trail), `caminhoes/` (snapshot of each alerted truck, the day's gallery) |
| env | `~/canteiro-jobs/env/canteiro-alertas.env` (600) — template [`canteiro-alertas.env.example`](canteiro-alertas.env.example) |
| cost | ~US$ 0,0001 per vehicle event (~1.300 input tokens); `BUDGET_USD_DAY` caps it (default US$ 0,30) |
| consumers | **Claudinho 🫡** (home-ara decision 0016, since 30/10/2026): the waha-listener rule `caminhao` queues every truck alert this container posts in the obra group; mia-desktop (`python -m canteiro.claudinho loop`) answers it with the delivery/pickup it was, quoting the alert. It parses the caption's first line (`<emoji> *<label> no canteiro* — HH:MM (Nº do dia)`) — change that line or the labels (`canteiro.alertas.NOMES`) and `canteiro.claudinho.CLASSES` + the listener rule must follow (test `test_rotulos_batem_com_o_motor`) |

## Rules (from the backtest — details in decision 0010)

- Trigger: vehicle event (`car`/`bus`/`motorcycle`) ≥ 10 s; alert when P(truck) ≥ 0,85;
  the type is the one of the first event: caçamba · munck · poliguindaste com caçamba (para
  retirar entulho) · carroceria · prancha · **betoneira · bomba** (V3, 29/10/2026 — concrete
  trucks alert like any other truck; the pour start/end machine was retired).
- **What the API sees** (adendo 0010, 29/10/2026): up to `QUADROS` = 3 frames of the
  RECORDING (2304×1296) — the track point nearest the camera (`data.path_data`), +3 s and
  the middle of the event — best = highest P(truck); it stops early on a confident frame
  (`P_CONFIANTE`) or when the first frame is clearly a car (`P_CARRO`). The 640×480
  snapshot is used only when no recording frame exists. On the 27/10 pour day this took
  betoneira 08:33 from 0,26 to 0,99 and the bomba-lança leaving from 0,30 to 1,00; the
  poliguindaste class only works on these frames (0,71 vs ≤ 0,14 on the snapshot). The
  alert image is the classified frame, resized to `ENVIO_MAX_PX`. `alertas.jsonl` keeps
  `fonte` and `quadros` (what each frame answered).
- One episode per truck of ANY type (IoU ≥ 0,3 or ≤ 10 min since last sighting; closes
  after 20 min) — the same truck flipping munck/carroceria between events is one alert.
- **Two lenses, one alert (adendo 0010, 04/11/2026).** The iM9's FIXED lens is a second
  Frigate camera, `canteiro_fixa` (640×480 substream, 5 fps, `FRIGATE_CAMERAS=canteiro=10,
  canteiro_fixa=1` — 1 s since 08/11/2026, 3 s until then): Eduardo aimed it at the path vehicles take in, where many only pass the
  PT lens and park out of its angle (30/10/2026: a Versátil carroceria seen only by the
  timelapse, no alert). The two streams overlap a lot, so the engine (`Motor`, rule 2c) joins
  by time across lenses (≤ 10 min since the episode's last sighting) but compares IoU only
  within the SAME lens (one box per lens in `state.json` `ep.boxes`); 10–20 min apart on the
  other lens → the day's gallery decides (its references come from both lenses and its
  context says so). Recording frames of the fixed lens are 2304×1296 since 2026-11-05 (its
  HEVC main is Frigate's record feed; on 2026-11-04 they were 640×480 — see
  `../docker/go2rtc/README.md`, "Two main streams"); short events classify at the nearest
  point, +1 s and the middle. The vehicle registry (0011) stays on the PT lens only.
- **Which frame (home-ara decision 0010, addendum 2026-11-20).** `QUADRO_CRITERIO=perto`
  (default, the behaviour until 2026-11-20): the track point with the largest y, +3 s, the
  middle; the alert photo is the frame with the highest P(class). On 2026-11-20 07:53 that
  sent only the REAR of a munck leaving the frame at the left edge ("tipo incerto: munck 34 %
  ou bomba 31 %") while the whole truck was in the recording 2–3 s earlier.
  `QUADRO_CRITERIO=enquadramento` uses home-ara `canteiro/quadros.py`: the event's
  `path_data` (base-centre of the box over time) plus the width of `data.box` tell at each
  instant whether the box fits in the frame; candidates are the track points where it fits
  with margin (nearest the camera first), the type vote weighs each frame by that score and
  the photo — also the day-gallery reference and what Claudinho gets — is the classified
  frame with the best score. An open event still cut by the edge, or one whose recording
  frames are all still 404, waits for the next round, never past `FOTO_ESPERA_S` (30 s from
  the event start). Track geometry is used only on `LENTES_TRILHA` (default: the entrance
  lens) — the PT lens moves while tracking people. `QUESTIONS=v4` adds the `inteiro`
  predicate to the same call; it is only logged (`p_inteiro`). `alertas.jsonl` frames carry
  `nota` and `p_inteiro`, and the record carries `criterio`. Backtest on that event: munck
  39 % of the truck mass → 87 %, one API call instead of two. **Rollout: shadow first**
  (a second container with `MODE=shadow`, its own `STATE_DIR`, `QUADRO_CRITERIO=enquadramento`,
  `QUESTIONS=v4`); live = set the two variables on `canteiro-alertas`, rollback = unset them.
  The shadow twin is the compose service **`canteiro-alertas-sombra`** (since 2026-11-20):
  state in `/var/lib/canteiro-alertas-sombra/` (`sudo install -d -o 1000 -g 1000` it before the
  first `up`), messages only to Casa SmokeTests with the `👁️ SOMBRA` prefix, no vehicle
  registry. Compare truck by truck:
  `python scripts/devtool.py run bnu-raspberrypi "tail -3 /var/lib/canteiro-alertas-sombra/alertas.jsonl"`
  against the live `alertas.jsonl` (same event `id`).
- **Observed departure (home-ara rule 2g, addendum 2026-11-22).** On Friday 2026-11-20 12:56
  the group got "· saindo (chegou às 07:53)" for a munck that only repositioned in front of the
  entrance lens (outriggers down at 12:58, still parked when the feed dropped at 13:05):
  Frigate had opened a second 3-point track on the same truck and its box jump read as
  "leaving". Eduardo's rule: the departure message may be late, but only goes out when the
  camera really SAW the truck leave. Every `saindo` track now goes through home-ara
  `canteiro.alertas.saida_observada`: at least `SAIDA_MIN_PTS` (5) track points, steps moving
  outward, last point in the street band (`y ≤ SAIDA_Y_RUA`, 0.30 on the fixed lens; empty =
  no band check) and no other vehicle event still OPEN and still on the same spot (Frigate
  `in_progress=1` on the entrance lens — any age, not limited by `JANELA_S`). The refusal
  reason is ALWAYS logged as `saida_veto` in `alertas.jsonl`; it only takes effect with
  `SAIDA_REGRA=v1` (the direction becomes `parado`: the truck stays on site, no message).
  `SAIDA_REGRA=atual` (default) behaves as since 2026-11-09. Backtest on the labelled set
  (home-ara `python -m canteiro.saidas backtest`): current rule 10 right / 1 false / 0 missed,
  v1 10 / 0 / 0. **Rollout: shadow first** (`SAIDA_REGRA=v1` on `canteiro-alertas-sombra`),
  **LIVE since 2026-11-22 20:06** (Eduardo's OK; set in compose.yml on both containers); rollback = remove the variable and recreate.
- **Event re-read when it ends (home-ara rule 2i, 2026-11-26).** Direction used to be read once
  per event, while it was still open. A truck event judged open as `parado` (or with no
  direction) is now re-read when Frigate closes it: if the WHOLE track reads `saindo` and passes
  the 2g vetoes, the engine opens the departure from the END of the event (a 2h candidate, photo
  = the last frame with the truck whole). Precedent: the Casas da Água flatbed left at 15:44 on
  2026-11-26 inside an event read "parado" at 15:41 — no message. `alertas.jsonl` gets a
  `rejulgado` line (`direcao`, `saida_veto`, `saindo`).
  **Arrival too (2026-12-01):** if the whole track reads `chegando` and the event had been
  folded, without an alert, into a truck of the day that was no longer the open episode (rule
  2d or the gallery), it is ANOTHER truck — the engine sends the late arrival alert (photo = the
  track frame with the truck most whole) and the service stores it as a gallery reference.
  Precedent: the 10th Superbeton mixer at 17:20 on 2026-12-01 (all their mixers look alike) was
  folded by the gallery into the 14:51 one, whose departure was never seen — no arrival message.
- **One pending departure per truck (home-ara rule 2h addendum, 2026-12-01).** The engine kept a
  single pending candidate, and any new departure track dropped it ("outra trilha de saída
  depois") — even another truck's: the mixer leaving at 17:52 was cancelled by the pump leaving at
  17:57 and only the pump reached the group. Candidates now live in `saidas_pend` (one per truck);
  only a new departure of the SAME truck replaces its own. `saida_pend` still mirrors the newest,
  so the service code reading it is unchanged; old state files migrate on load.
- **Parked at the fence (vehicle registry, 2026-12-01).** A car parked across the street, by
  the fence, on the entrance lens — the Naport hatch stayed 10:20–10:58 on 2026-12-01 and no card
  knew. Decided by the event's BOX (`canteiro.veiculos.na_cerca`: bottom ≤ `CERCA_Y_MAX` 0.30, area
  ≤ `CERCA_AREA_MAX` 0.02), not by the whole frame (with a mixer in the foreground the hatch read
  "betoneira 0.98"), and parked ≥ `CERCA_MIN_S` (180 s): the box is cropped from the main
  recording and learned as a visit in its own domain `cerca` (the gallery compares far photos
  only with far photos). The ordinary learning skips parked events in that band. `veiculos.jsonl`
  rows carry `zona: cerca`; every closed visit now writes its `tipo: fim` row, with or without an
  id. `CERCA=0` turns it off.
- **Promotion queue (vehicle registry, 2026-12-01).** `veiculos/promover.json`
  (`[{"visita", "destino"?}]`, written by home-ara during an /atualiza round)
  is read at the start of the next round: each unidentified visit becomes a new V-NNN (or joins
  `destino`), its crop becomes a gallery reference, and a `desfecho: promovido` row with the id is
  appended to `veiculos.jsonl`; the file is then deleted. First use: V-018 (Naport) and V-019
  (Superbeton VA-52), 2026-12-01. **"Not this one" (2026-12-15, home-ara decision 0011
  addendum (8))**: an order with `separar: "V-NNN"` says the camera gave that visit to the wrong
  vehicle — the visit and its photos (`visitas`, `referencias`, `vistas`) leave it, a new V-NNN is
  born (`grupo`: several visits, one new vehicle) or it joins `destino`, the `promovido` row carries
  `corrige: V-NNN`, and both vehicles keep each other in `nao_e` (`veiculos.json`): from then on
  whenever one is a gallery candidate the other is put beside it. First case: a dark-grey Ford
  Ranger read twice as the Saveiro V-016.
- **Strict question (`GALERIA_RIGOR`, on by default, 2026-12-15).** The gallery now names each candidate as
  the register does (`painel/cadastro.json`, "Volkswagen Saveiro, clara") instead of by the camera's own
  guess, and before a name is given a second question compares model → shade → details in both orders:
  "nenhum" ≥ 0.6 (`P_RIGOR`) leaves the visit without identification (`rigor` in `veiculos.jsonl`, log line
  `pergunta rigorosa`). 95 questions on real photos: wrong names 3 → 0, right ones 34 → 32.
- **Departure confirmed with a delay (home-ara rule 2h, phase 2, 2026-11-22).** Eduardo: the
  "saindo" notice may arrive late, but only when the camera really saw the truck leave. With
  `SAIDA_ESPERA_S` > 0 (seconds; 0 = off, the notice goes at once) an accepted "saindo" track is
  not sent: the engine keeps it as a pending candidate and the truck stays "on site". Any new
  sighting of that truck inside the window (a strong or weak event that joins its episode, or
  one of its events still open) cancels it. When the window expires the service looks at the
  CURRENT frame of both lenses (recording 10 s back; without one, Frigate `latest.jpg`) with the
  same questions: P(truck) ≥ `soft_p` (0.5) on either lens = still there, cancelled; otherwise
  the "· saindo" message goes out, first line with the OBSERVED exit time, footer "saída
  confirmada às HH:MM", photo = the exit frame kept in `caminhoes/saida-<event>.jpg`.
  **Infrastructure gate:** while a candidate is pending, `SAIDA_CEGO_RODADAS` (4) rounds in a
  row without image (Frigate down, a lens with `camera_fps` 0, rounds failing) mark the window
  blind — the exit is "not observed": no message, log only (precedent: the camera dropped at
  13:05 on 2026-11-20). A confirmation more than 5 min late (service stopped) is also "not
  observed". `alertas.jsonl` gets one line per step — `saida_pendente` · `saida_confirmada` ·
  `saida_cancelada` · `saida_nao_observada` (`motivo`, `quadros` of the check). Replay:
  home-ara `python -m canteiro.saidas replay 2026-11-18 --regra v1 --espera 600`.
  **LIVE since 2026-11-22 20:06** (Eduardo's OK; `SAIDA_ESPERA_S=600` on both containers) — no real
  truck had gone through the window yet when it went live. Known limit: a DIFFERENT truck in frame when the window expires also blocks the
  confirmation (silence) — to be measured in shadow.
  `alertas.jsonl` lines carry `camera`.
- **Gallery of the day's trucks** (decisão 0010 adendo 29/10/2026 — the same carroceria was
  alerted at 08:43 and 09:29 after the PT lens moved the box): before opening a new episode
  on a day that already had an alert, ONE Decisions call compares the new snapshot with the
  snapshots of the trucks alerted today (`STATE_DIR/caminhoes/<event>.jpg`, kept `CAM_DIAS`
  = 7 days). P(id) ≥ `P_MESMO_CAMINHAO` (0,8) → same truck, joins its episode silently
  (`alertas.jsonl` line: `galeria` + log "pela galeria"); anything else → normal alert.
  Since 09/11/2026 the MASS counts too: P(nenhum) ≤ 1 − `P_MESMO_CAMINHAO` = one of today's
  trucks (the most probable reference) — at 13:05 on 09/11 the answer was 0,37 + 0,37 + 0,22
  across three references of the SAME truck and "nenhum" ≈ 0,04, and the rule still said "new".
- **Arrival and departure through the ENTRANCE lens — "first and last"** (adendo 0010,
  09/11/2026: the Marcondes carroceria stayed 1h45 and went out as 4 alerts; Eduardo deleted
  them and wants the first and the last at most). For events of `ENTRADA_LENTE` (the fixed
  lens) the service reads the direction in the event's track (`data.path_data`,
  `canteiro.alertas.direcao_trilha`, `ENTRADA_SENTIDO` −1 = x decreasing is coming in) and
  passes it to the engine (rule 2d): **chegando** → the alert says "· chegando"; **saindo**
  → the episode's second and last message, "· saindo (chegou às HH:MM)" (`Mensagem.tipo`
  `saida`, with the exit frame); **parado** on the entrance lens, or any PT-lens sighting,
  while the last truck of the day came in through the entrance and has not left (≤ 60 min
  since its last sighting) = that truck, joined silently BEFORE the gallery ("sem chegada
  nova pela canteiro_fixa" in the log). A truck that left drops out of the gallery (back
  again = new visit). A departure can only be decided once the event has ENDED (a parking
  manoeuvre also drives "out": 11:20:46 on 09/11 moved +0,27 at 30 s and +0,07 at the end), so
  an open entrance-lens event without a clear direction waits up to `DIRECAO_ESPERA_S`
  (30 s) before it is evaluated. `alertas.jsonl` lines carry `direcao`.
- **Weak sightings keep the episode alive** (rule 2e, 09/11/2026): P(truck) between 0,5 and
  the threshold never alerts, but extends the open episode — on 09/11 the truck was seen 9
  times at 0,46–0,82 between the alerts and the engine "lost" it three times.
- **Honest type** (rule 2f, 09/11/2026 — Poter 14:31: "betoneira" with 26 % of the truck
  mass, the caption said "confiança 94 %", which is P(truck)): the type is named only when
  the winning class holds ≥ 0,4 of the truck mass (`Config.tipo_min`); below that the alert
  is "🚚 *Caminhão no canteiro*" + "Tipo incerto: betoneira 28 % ou caçamba 24 %." with no
  unloading line, and the footer shows both numbers when a type is named ("confiança 95% ·
  tipo 75%"). Every frame's full class distribution is logged (`quadros[].probs`,
  `agregado.probs`/`tipo`) so V3 can be re-tuned offline.
- **Latest frame of an event still running**: an open event ≥ 20 s also classifies the frame
  at now − 10 s ("agora"), even when the first frame said "car" — on 09/11 the PT lens had the
  Poter poliguindaste for 54 s and judged it on the +3 s frame alone (P 0,04).
- Never: team van, cars, machines; below threshold. **Any hour** (horário silencioso desligado, Eduardo
  2026-12-15): trucks alert at night too, arrivals and departures; until then 19:00–06:00 was
  log only. Switch: `quiet_from`/`quiet_to` in home-ara `canteiro/alertas.py` (24/0 = off).
- Caps: 6/hour, 15/day — one "alertas pausados" note to SmokeTests.
- OpenAI failure (key, IP, credits, network) = no alert, only a log line.
- Concrete pours (start + end summary): **retired 29/10/2026** — the pour happens out of
  frame; betoneira and bomba are per-vehicle alerts (daily cap raised to `CAP_DAY` = 25).

- **Track × recording, and what stands in front of the road (home-ara decision 0011, addendum
  2026-12-08).** Two flaws hit every frame picked from the track on the fixed lens: (1) the
  Frigate `path_data` comes from the detect stream and lags the recorded main-stream frame by a
  VARYING amount — ~0–0.5 s on 30/11–03/12, 1 s on 07/12, 1.25–2.25 s on 08/12/2026 — so a crop
  centred on the track shows empty road behind the vehicle; (2) "whole in the frame" only looks
  at the frame borders, and on the fixed lens the point nearest the camera is the vehicle going
  behind the barracão wall and the BANHEIRO door. `QUADRO_ALINHADO=1` (trucks: classified
  frames, the alert photo, the exit photo and the re-read arrival photo) and
  `RECORTE_TRAVESSIA=v2` (cars/vans crossing the fixed lens) fix both: candidates are track
  points outside the occlusion zones (`canteiro.quadros.ZONAS_OCLUSAO`, ≤ 10 % of the box behind
  them) and each frame is fetched at `ts − delay`, the delay measured per event by comparing
  recording frames (ts − 0…3 s, step 0.25 s, 288 px grey) against the empty lens 2.5 s before the
  start and 3 s after the end, inside the track box (`canteiro.quadros.atraso_por_diferenca`).
  v2 also describes the next candidate (up to 3) when a crossing crop is not usable for matching
  (`canteiro.veiculos.recorte_bom`: no vehicle, type "outro", neither sharp nor recognisable) and
  keeps the best crop seen; `veiculos.jsonl` lines carry `tentativas` (instant, delay, sharpness,
  recognisable). `alertas.jsonl` frames carry `atraso`. Both default off (= as until 08/12/2026); **on in the compose since 08/12/2026 22:40** (Eduardo's OK) — the code was put into the recreated container by `docker cp` over the saved `/app` (the `canteiro-jobs:local` image of 01/12 does not have it yet: a recreate without a build drops it).
  Backtest on 28 fixed-lens crossings (30/11–08/12/2026): 12 → 21 known, 7 → 1 ignored.
  Replay of this code inside the container (throwaway register, nothing sent): 12 → 17 known;
  three Saveiro crossings with good crops stay undecided because the gallery splits its vote
  between V-016 and V-021 (one car, two ids). Trucks: no type changed, measured delay 0–1.75 s.

- **The camera clock corrects a recording that drifted (home-ara decision 0011, addendum
  2026-12-21).** On 21/12/2026 the record ffmpeg of the first camera (`canteiro`,
  `canteiro_fixa`), running since 19/12, had not restarted through the canteiro-forwarder
  switch of 20/12 (mediamtx `alwaysAvailable` keeps readers connected) and stamped each
  segment ~9 s after what it shows: the carroceria truck of 08:17/08:32 was judged on frames of
  the empty road ("nenhum" 0.6) and the obra group got no alert (only the PT2 shadow saw it).
  The fine search above only looks 0–3 s back. Now `quadro_gravacao` reads the
  `DD-MM-AAAA HH:MM:SS` the camera burns into the frame (`canteiro.relogio`); when the frame
  shows ≥ 4 s off the requested instant the lens gets a correction (`relogio.CORRECAO`, also
  used by `canteiro.veiculos` crops) and the frame is fetched again — log line
  `relógio de <lens>: a gravação mostra …`. The correction follows the last reading and drops
  back to 0 by itself (a 404 at the corrected instant → the uncorrected one is read). `RELOGIO=0`
  = as before. The `canteiro-watchdog` alarms SmokeTests when a lens drifts.
- **Viewpoint references and parking spots (`VISTAS`, `VAGA`; home-ara decision 0011, addendum
  2026-12-08 (2)).** The Saveiro parked beside the barracão on 08/12 (07:12–10:07, seen from
  behind, half hidden by the BANHEIRO door) became three "sem identificação" items: the gallery
  only showed each candidate's 2 latest sharp references — all of them passing views — and each
  Frigate event of the parked car after a 20 min gap opened a new visit. `VISTAS=1`: every
  identified observation becomes a *view* of its vehicle — `chegando` (front), `saindo` (rear) or
  `parado` (with its box, i.e. the spot), the latest 2/2/4 (`vistas` in `veiculos.json`, photo in
  `refs/`; seeded on first start from the recognised visits in `veiculos.jsonl` that still have a
  crop) — and the gallery shows each candidate 1 view from the SAME viewpoint as the new photo
  (parked: the same spot first) + 1 from the opposite one. `VAGA=1`: a parked observation opens a
  spot that does not close after 20 min — the parked car stays the same car until the camera sees
  an exit that starts there, another car's arrival ends there, 6 h without a sighting, or the
  day turns (`canteiro.veiculos.VisitasAbertas(vaga=True)`; `abertas.json` becomes
  `{abertas, chegadas}`, the old list still loads). The id flows between the arrival that ended
  in the spot (even when read later), any parked observation recognised there (up to
  `VAGA_TENTATIVAS` tries, never creating a vehicle) and the exit that starts there; an exit with
  a DIFFERENT id closes the spot without taking its name. An observation that gets its id from
  the spot gets a new `veiculos.jsonl` line for the same visit with `desfecho: vaga` and
  `vaga: {por, evento}`; spot `fim` lines carry `vaga: saida | chegada`. Backtest: parked Saveiro
  0/4 → 4/4 recognised; 24 parked observations 27/11–08/12, 15 without id → 1, none wrong.
  Replay of 08/12 in the container (nothing sent): 1 → 7 of 7 observations identified, the card
  goes from 4 items (three unidentified) to 2. Both default off (= as until 08/12/2026); **on in
  the compose since 08/12/2026 23:40** (Eduardo's OK) — code by `docker cp` over the saved `/app`,
  backup in `/tmp/app-alertas-20261208g`.
- **The spot at the fence** (`FIO_CERCA`, on by default with `VAGA`; home-ara decision 0011 addendum
  15/12/2026 (7)): on 2026-12-15 V-020 was read at 06:34:17 (12 s in, "arriving"), manoeuvred and
  parked at the fence at 06:35:35; at 06:51 the same car became V-041 "new". The fence only compared
  itself with the fence, the two short detections in between (6 s, 55 s) fell under `CERCA_MIN_S`, and
  nobody re-read where the first trail ended. Now, before the gallery, `_fio_da_cerca` asks Frigate for
  the lens's events of the day and `canteiro.veiculos.fio_do_lugar` walks the spot backwards: parked ←
  parked at the same point (≤ 0.02 of the frame) ← … ← the trail that ENDED there (≤ 0.04, up to 3 min
  before). It breaks when a trail starts there and leaves, after 6 h, or when spot and arrival carry
  different ids. A photo that clearly contradicts it (van × car, light × dark, both ≥ 0.6) wins: the
  visit stays without id and never creates a vehicle. Row: `desfecho: vaga`, `zona: cerca`,
  `vaga: {por: trilha, evento}` (chip PELA VAGA). The far photo becomes a view with `zona: cerca` of that
  vehicle, used only by the fence gallery. Replay of 15/12 in the container: V-020 · V-041 new · V-041 →
  V-020 three times, the other observations unchanged. Of the 7 fence visits with a trail (09–15/12):
  3 named, 4 left to the gallery, none wrong. No extra API call (it saves the gallery question). Do not
  copy `refs/`+`crops/` inside the Pi for a replay while the service runs: on 2026-12-15 it took the load
  to 14 and two rounds failed on DNS (caught up by themselves).
- **Gallery in both orders** (`GALERIA_DUPLA=1`, home-ara decision 0011 addendum 08/12/2026 (3)): the
  car/van gallery question is asked twice — candidates in descriptor order and reversed — and the
  average decides (P ≥ 0.7). The API's answer depends on the order: the silver hatch of 03/12 06:35
  (V-020) got "V-013 0.97" in one order and "none 0.68" in the other. Backtest on the 21 fixed-lens
  matches: one question 18 right · 1 wrong · 2 undecided; averaged 19 · 0 · 2. If the second answer
  is refused the visit stays undecided. Log line: `galeria nas duas ordens — … | inversa …`. One extra
  question per car (~US$ 0.001). Trucks (`mesmo_caminhao`) unchanged. **On since 09/12/2026
  01:44** (Eduardo's OK); backup of the previous `/app` in `/tmp/app-alertas-20261209a`.

## Vehicle registry (home-ara decision 0011, since 09/10/2026)

**Only the fixed lens learns** (`VEICULOS_LENTE`, default = `ENTRADA_LENTE` = `canteiro_fixa`;
regra Eduardo 26/11/2026 — until then it was the PT lens, and only cars parked ≥ 20 s: a car
that parks out of the PT frame was never seen). On the entrance lens every car/van (not a
truck, P(car) ≥ 0.5) whose track reads **chegando** or **saindo** is an observation — no
20 s wait, the car crosses the frame in 5–16 s and may park out of sight; with no clear
direction (parado / passando) the event must last `VEICULOS_MIN_DUR_S` (5 s), less than that
is street traffic. The service crops the vehicle from the Frigate **recording** frame
(2304×1296) at the instant it is whole in the frame (track position, `canteiro.quadros`),
retrying up to `VEICULOS_REVER_MAX` rounds while the recording is not there yet, asks the
Decisions API for descriptors (type, colour, make, sharpness) and "is it the SAME vehicle?"
against the reference crops, and files it under a stable `V-NNN`. Fixed-lens vehicles are
their own domain (`camera: fixa`): never compared with the ids learned on the PT lens
(`nova`), same `V-NNN` sequence. Two events in the same direction ≤ `TRAVESSIA_GAP_S` (30 s)
apart are one crossing.

Since 03/12/2026 17:29 (home-ara decision 0011, addendum 3): when the recording has a hole in the
crossing (the iM9 drops the fixed lens's main video — 07:09 that day, 21 s), the crop falls back to
the event's own clean Frigate snapshot (`snapshot-clean.webp`, cropped here around the event box —
`crop=1` does not crop a finished event), `recorte: snapshot` in the line. 640×480 tells THAT a car
came, not WHICH: a snapshot crop never matches nor creates a vehicle, it stays `indeterminado`. A car **cut by the frame edge**
but recognisable (descriptor trait `reconhecivel`) goes to the gallery and may be recognised —
it never creates a `V-NNN` nor becomes a reference; a crop with no vehicle (`ha_veiculo`) ends
`sem_veiculo`. A second observation of the same event (the fence rule re-reads it after 3 min)
never overwrites a good `crops/<event>.jpg` — only a bad one (ignorado / sem veículo); on
`promover.json` the visit's first good line is the one promoted. The gallery recognises at
`P_CONHECIDO` = 0.7 (0.8 until 03/12/2026).

**Trucks (caminhões) are in the registry too** since 10/12/2026 00:33 (pedido Eduardo, home-ara
decision 0011 addendum 5; `canteiro/caminhoes.py`). After the alert went out, the truck of the
entrance lens is compared with EVERY registered truck (domain `caminhao` of `veiculos.json`,
never with cars) in one Decisions question: the recording crop against up to two photos of each
(P ≥ `P_CAMINHAO` 0.6 = recognised, else `indeterminado`). It only records — alert text, time and
recipients are unchanged — and **never creates a truck**: a new one enters through home-ara
`veiculos_diario.py confirmar`. Rows: `dom: caminhao`, `desfecho: caminhao | indeterminado`,
`galeria` (top 3); the exit closes the arrival's visit (`tipo: fim`, `saida`). A photo becomes a
reference only at P ≥ 0.85. Any error is logged (`cadastro de caminhões falhou`) and swallowed.
`CAMINHOES_CADASTRO: "0"` turns it off; on by default when the service learns vehicles. Deployed by
`docker cp` (previous `/app` in `/tmp/app-alertas-20261210`). `promover.json` also takes a visit from
before the registry (`desc`, `inicio`, `fim`, `dom`, `grupo`, `so_foto`).

| file (`/var/lib/canteiro-alertas/veiculos/`) | |
|---|---|
| `veiculos.json` | operational registry — descriptors + reference ids, **no identity** (seeded from the home-ara backfill, same `V-NNN` sequence) |
| `refs/<event>.jpg` | high-res reference crops |
| `veiculos.jsonl` | one line per new visit/observation (`veiculo`, `novo`, descriptors; on the fixed lens also `lente`, `dom`, `direcao`, `fim`) |
| `abertas.json` | visits in progress |

Who a vehicle belongs to lives only in home-ara `docs/diario/veiculos.yaml`
(internal; gate tags, Wi-Fi, WhatsApp and diário context; owner only with Eduardo's
confirmation). `DESCONHECIDOS=1` turns on the "veículo não visto antes" alert —
off during the two-week learning window (decisão Eduardo 09/10/2026). When on, it
goes to `INTERNO_JID` ("Casa Céu Azul"), **never** to the obra group: the registry
is internal (an empty `INTERNO_JID` fails that send, it does not fall back).

## Deploy — the code is mounted, never `docker cp` (since 21/12/2026)

`canteiro-alertas.py` and the home-ara `canteiro/` package are bind-mounted read-only from
`~/canteiro-jobs/` (`canteiro-alertas.py`, `canteiro/`; the same folder `canteiro-diario` mounts).
The `canteiro-jobs:local` image dates from 01/12/2026. Until 21/12 every later change was
`docker cp`-ed into the container, which a recreate throws away. On 20/12 that is how
`canteiro-painel` lost three weeks of code; the `docker cp` notes above describe that old
practice. To deploy:

```bash
MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi scripts/raspberry-pi/bnu-raspberrypi/canteiro-alertas/canteiro-alertas.py canteiro-jobs/canteiro-alertas.py
# a changed engine file: push it from home-ara main, e.g. homes/ara/canteiro/veiculos.py → canteiro-jobs/canteiro/veiculos.py
python scripts/devtool.py run bnu-raspberrypi "cd ~/canteiro-jobs && docker compose up -d --force-recreate --no-deps canteiro-alertas"
```

`canteiro-alertas-sombra2` mounts the same two paths, so it runs the live container's code (until
21/12 it ran the 03/12 version it was created with). After a deploy, recreate it too:
`… up -d --force-recreate --no-deps canteiro-alertas canteiro-alertas-sombra2`.
`canteiro-betoneiras` (paused, compose profile `concretagem`) mounts the whole `canteiro/` folder
as well. Its pour list `concretagens.yaml` is the home-ara copy: a new pour is written there and
pushed to `~/canteiro-jobs/canteiro/`. Do not edit it on the Pi: on 21/12 the Pi's copy lacked
the 04/12 and 10/12 pours.

## Modes — each step only with Eduardo's OK

| `MODE` | sends to |
|---|---|
| `log` | nothing — decisions in `alertas.jsonl` (first deploy) |
| `shadow` | Casa SmokeTests, caption prefixed "👁️ SOMBRA (iria ao grupo da obra)" |
| `live` | trucks (and pours, when on) → obra group "Cenci Céu Azul Casa-Hangar" (`GROUP_JID` = `ARA_FIN_GROUP_JID`, since 13/10/2026); unknown vehicle → "Casa Céu Azul" (`INTERNO_JID` = `ARA_ALERTAS_GROUP_JID`) |

Live posts in the obra group are transcribed by waha-listener like any other
message; home-ara `scripts/whatsapp.py` tags the `🚚` captions as `rotina`
(topic `#pi-canteiro`).

Change the mode: edit `MODE=` in the env file, then
`python scripts/devtool.py run bnu-raspberrypi "cd ~/canteiro-jobs && docker compose up -d canteiro-alertas"`.

## Checks

```bash
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-alertas python3 /app/canteiro-alertas.py --selftest"
python scripts/devtool.py run bnu-raspberrypi "docker logs --tail 50 canteiro-alertas"
python scripts/devtool.py run bnu-raspberrypi "tail -5 /var/lib/canteiro-alertas/alertas.jsonl"
# sample alert with the latest vehicle snapshot — ALWAYS pass the SmokeTests JID explicitly
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-alertas python3 /app/canteiro-alertas.py --test-alert <SMOKETESTS_JID>"
```

**One loop per `STATE_DIR` (since 2026-12-18).** The script accepts only
`--selftest`, `--test-alert <JID>` and `--once`; `-h`/`--help` prints the usage and
any other argument exits with an error — none of them starts the loop. The loop
itself holds an exclusive `flock` on `STATE_DIR/lock` and a second one refuses to
start ("já há um canteiro-alertas rodando"). Why: until then an unknown argument
was ignored, so a `docker exec canteiro-alertas python3 /app/canteiro-alertas.py --help`
on 16/12/2026 became a SECOND live loop inside the container (invisible in
`docker logs` — its output went to the exec's terminal) and the Poter truck of
18/12 got every alert twice in the obra group (mensagem dobrada / duplicada /
alerta em dobro). Diagnosis of a doubled alert: `docker top canteiro-alertas`
must show exactly one `python3 /app/canteiro-alertas.py`, and
`alertas.jsonl` shows two lines with `mensagens` for the same event.

`--selftest` failing with `401 ip_not_authorized` = the Pi left bnu's allowlisted IP;
`429 insufficient_quota` = the OpenAI account (shared with bnu HA) is out of credits.

Replay of a past day through the same engine (on the PC, from the diário packs):
`cd homes/ara && python -m canteiro.alertas --replay 2026-09-09 [--to smoketests]`.

## Second shadow twin: the PT lens of the second camera (2026-11-28)

`canteiro-alertas-sombra2` (compose file in `../docker/canteiro-jobs/`) = the live container's
code, env file and rules + `canteiro2_pt=1` in `FRIGATE_CAMERAS`, `MODE=shadow`,
`SOMBRA_MARCA="SOMBRA PT2"` (so SmokeTests tells the two twins apart), state in
`/var/lib/canteiro-alertas-sombra2/`. Compare with the live `alertas.jsonl` truck by truck:
what only this lens saw, and what it would alert twice. Going live (Eduardo's OK) = add the
lens to `env/canteiro-alertas.env` and remove the service.
