# waha-listener

Generic WhatsApp event platform for the shared bnu WAHA gateway. Receives WAHA
`message.any` webhook events, archives messages + media per chat, and matches
them against rules (`rules.yaml`). A matching rule queues a **pending job** and
POSTs a **notify URL** — for the `finance` rule that is the PC trigger
endpoint ([scripts/finance_trigger.py](../../../../finance_trigger.py)), which
spawns a headless Claude run of the `finance-hangar` skill.

**No LLM here** — plumbing only. Adding a WhatsApp automation = adding a rule,
not a service.

Rules and their consumers:

| Rule | Matches (obra group) | Consumer |
|---|---|---|
| `finance` | Eduardo's "Casa, financeiro" wake word | `notify_url` → `scripts/finance_trigger.py` on bnu-win11 (headless `finance-hangar`) |
| `caminhao` | every truck alert `canteiro-alertas` posts (`🚚 *… no canteiro* — HH:MM`) | **polled** by mia-desktop: `python -m canteiro.claudinho loop` (home-ara, decision 0016) answers with the Claudinho 🫡 delivery/pickup guess — no `notify_url`: the desktop **long-polls** `GET /pending?rule=caminhao&wait=50`, which returns the moment a job is queued (since 2026-12-05; a plain 30 s poll is the fallback) |
| `pergunta` | a question about the build put to the group by **Eduardo or Jorge** as "Claudinho, …" (`senders:` — anyone else, and the services posting from Eduardo's account, never match; nothing is said back) | not a job: the rule has `queue: perguntas`, so the text (without the trigger) enters the **question queue** below with `origem: whatsapp`, `audiencia: grupo` |

Besides the rules, `GET /messages` is read every minute by `canteiro-painel` (bnu-raspberrypi): the 🚚/🚧 truck alerts and Claudinho's 🫡 answers of the day become the HOJE rows of the ENTREGAS card (`scripts/raspberry-pi/bnu-raspberrypi/canteiro-painel/`). It depends on the wording of those messages.

`/veredictos` (since 2026-11-30, home-ara decision 0016, addendum of 30/11): when someone on the
obra group says what a truck came to do, Claudinho (mia-desktop) reopens the case and publishes
the day's CONFIRMED verdicts with `PUT /veredictos/<YYYY-MM-DD>` (the whole day, idempotent);
`canteiro-painel` reads `GET /veredictos?dia=` every minute and draws those trucks with a green ✓
and "confirmado · Ênio 11:41". The listener only stores what it is given — who may confirm is
decided in Claudinho.

`/rodada` and the long-poll on `/messages` (since 2026-12-05, home-ara decision 0023 — rodadas
automáticas do /atualiza): the **watcher** on mia-desktop (`python -m finance.atualiza_auto loop`,
scheduled task `AtualizaAuto`) holds `GET /messages?chat=…&since=…&wait=50` open and is answered the
moment a message of the obra group is archived — that is how a new message starts the 10-minute
quiet count without polling. It publishes what it is doing with `PUT /rodada`; `house-sync`
(bnu-raspberrypi) reads `GET /rodada` every 30 s and hands it to the cockpit `/house/ara`
("aguardando · rodada em andamento"). Plumbing only: the listener stores what it is given.

`/perguntas` — the **question queue** (perguntar · pergunta · resposta · fila; since 2026-12-05,
home-ara decision 0024, plan "Cockpit ARA" step 6): one place where questions about the build wait
and their answers land. Two ways in: the **Perguntar** box of the cockpit `/house/ara` (globalnet
`POST /api/house/ara/perguntas` → `POST /perguntas`, audience `cockpit`) and the `pergunta` rule
above (audience `grupo`). One consumer: the runner on mia-desktop, `python -m canteiro.perguntas
loop` (home-ara, logon task `ClaudinhoPerguntas`), which long-polls `GET
/perguntas?status=fila&wait=50&runner=1`, answers each question in a read-only headless session
(`claude-opus-5-5`) and writes the answer back with `PUT /perguntas/<id>` — text, cited ids, model,
cost, duration, how recent the data was. The listener only stores: it never answers, and it sends
nothing to WhatsApp (the runner does, with 🫡, to the obra group since 2026-12-05, `PERGUNTAS_MODO=live`; to Casa SmokeTests with `sombra`).
Limits live here because both doors pass through: `PERGUNTAS_MAX_HORA` (20) and `PERGUNTAS_MAX_DIA`
(60) — over them a question is stored as `recusada` and nothing runs. A second rule, `pergunta-teste`, opens the same door in **Casa
SmokeTests** for Eduardo alone (to try a question without writing in the obra group); it carries
`archive: false` — the listener matches the rule on that chat without archiving its messages or
media — and its answers always go back to Casa SmokeTests. Runbook: globalnet
`docs/runbooks/perguntar.md`.

## Where it runs

bnu-proxmox → LXC 101 `docker` → container `waha-listener`, on the
`waha_default` docker network next to `waha` (so WAHA reaches it as
`http://waha-listener:8000`). Published on the LXC at **10.1.1.126:8788**.
Deployed dir: `/opt/waha-listener/`.

## Wiring (WAHA side)

`/opt/waha/docker-compose.yml` needs (then `docker compose up -d`):

```yaml
      WHATSAPP_HOOK_URL: "http://waha-listener:8000/webhook?token=<LISTENER_TOKEN>"
      WHATSAPP_HOOK_EVENTS: "message.any"
```

**`message.any`, not `message`** (since 2026-08-05 / WAHA 2026.7.2): the plain
`message` event no longer carries **fromMe** messages, and the finance wake
word IS fromMe — the session runs Eduardo's own account. `message.any` covers
incoming + outgoing; subscribe it alone (subscribing both would duplicate
incoming events). The listener accepts either event name, canonicalizes
lid-form chat ids to `@g.us`/`@c.us` (LID rollout broke the chat filter
silently on 2026-08-02 — see ../waha/README.md incident log), records the
sender's `push_name`, and INFO-logs every rejected chat id so a filter
mismatch can never be silent again.

## Media durability

WAHA (NOWEB, `WHATSAPP_DOWNLOAD_MEDIA` default on) downloads each received
file to its own disk, puts `payload.media.url` in the event, and **deletes the
file `WHATSAPP_FILES_LIFETIME` = 180 s later** (WAHA default — the compose sets
neither). After that, only WAHA's messages API can bring it back
(`GET /api/<session>/chats/<jid>/messages/<id>?downloadMedia=true`, which
downloads it from WhatsApp's CDN again) — and only while the CDN still has it,
which varies **per file**, not by a fixed age: on 2026-10-03 the first repair
pass (30 days) saved files up to 29.7 days old, while 39 others in the same
window already answered `410 Gone` / `404 Not Found` (a probe 33 days back got
`403 Forbidden`), and 7 were missing from WAHA's own store.

So the listener persists every media itself:

1. **At webhook time** (own 3-thread pool, not FastAPI `BackgroundTasks`): try
   1 reads WAHA's copy through `media.url` **with the host rewritten to
   `WAHA_BASE_URL`** — WAHA has no `WAHA_BASE_URL` of its own, so it advertises
   `http://localhost:3000/api/files/…`, which inside this container is the
   listener itself. Tries 2–6 (after 3/10/30/60/120 s) ask the messages API
   for a fresh download. A CDN `403/404/410` stops the schedule early.
2. **Repair pass** — 30 s after startup and every `MEDIA_REPAIR_HOURS`: every
   archived media of the last `MEDIA_BACKFILL_DAYS` still missing gets two
   tries; after `MEDIA_MAX_PASSES` failed passes it is left alone (`force`
   overrides). Also on demand: `POST /media/backfill`.
3. **On demand** — `GET /media/{msg_id}` for a media not archived yet makes one
   rescue try before answering 404 (the 404 detail says why).

Each file is `data/media/<msg_id>.<ext>`; its sidecar `_meta/<msg_id>.json`
records the **served file name** — the sender's name for documents
(`2026.10.02_Biroerre (NF).pdf`), else WAHA's `<key-id>.<ext>`
(`3EB09F0E7996E1764B2A46.jpeg`, `…oga`) — the same names, and the same bytes
(sha256), that the home-ara ingest already filed through the WAHA rescue path,
so its dedupe keeps matching.

**Incident 2026-10-03:** the listener had **never** archived a media —
`data/media/` (created 2026-07-16) was empty, and the container log held 519
`media download failed … [Errno 111] Connection refused` lines: one per media
message archived since the 2026-08-05 rebuild (the `localhost` URL above).
Consumers survived on their own WAHA fallback, inside the CDN window. The
first repair pass after the fix recovered what the CDN still had.

## Deploy / update

Files land in `/opt/waha-listener/` inside LXC 101. From the repo root (Git
Bash; `MSYS_NO_PATHCONV=1` keeps it from rewriting the `/tmp`/`/opt` paths):

```bash
export MSYS_NO_PATHCONV=1
L=scripts/proxmox/docker/bnu-docker/waha-listener
python scripts/devtool.py guest bnu 101 "cd /opt/waha-listener && cp -p app.py app.py.bak-$(date +%Y%m%d) && docker tag waha-listener-waha-listener:latest waha-listener-waha-listener:rollback"
python scripts/devtool.py push bnu-proxmox $L/app.py /tmp/wl-app.py
python scripts/devtool.py run bnu-proxmox "pct push 101 /tmp/wl-app.py /opt/waha-listener/app.py && rm /tmp/wl-app.py"
python scripts/devtool.py guest bnu 101 "cd /opt/waha-listener && docker compose build -q && docker compose up -d"
```

Build first, then `up -d`: the webhook gap is just the container swap. A
changed `Dockerfile` re-runs `pip` — if the build outlives devtool's 120 s,
run it under `nohup` and poll (REMOTE_ACCESS.md §3). Dependencies are pinned
in the Dockerfile (an unpinned rebuild would pull whatever Starlette major is
current). Rollback: copy `app.py.bak-<date>` back, or retag the `rollback`
image as `latest` and `docker compose up -d`.

`/opt/waha-listener/.env` on the LXC (never committed) provides
`WAHA_API_KEY`, `LISTENER_TOKEN` (repo `.env`: `BNU_WAHA_API_KEY`,
`BNU_WAHA_LISTENER_TOKEN`) and `FINANCE_NOTIFY_URL` (the PC trigger URL,
repo `.env`: `ARA_FIN_PC_TRIGGER_URL`).

**Down since 2026-12-19: bnu-win11 is stopped**, so "Casa, financeiro" reaches nothing until the
trigger runs somewhere else (not moved to bnu-proxmox-linux — Eduardo, 2026-12-17).

`FINANCE_NOTIFY_URL` is **`http://10.1.1.127:8799/`** — the finance trigger on
bnu-win11 (set 2026-07-30, replacing a dead `10.1.1.48` that had been silently
severing the real-time trigger). It must stay a **LAN IP**: this LXC is not a
tailnet node, so MagicDNS names do not resolve inside it (`getent hosts
bnu-win11` fails). Give bnu-win11 a DHCP reservation rather than switching to a
name. Changing it requires recreating the container (env vars are read at
start): `docker compose up -d`.

Rule tweaks do **not** need a restart — `rules.yaml` is re-read per event
(it is bind-mounted, so re-push + nothing else). **Re-push IN PLACE**
(`cat > rules.yaml`, `cp new rules.yaml`), never `mv new rules.yaml`: the
compose binds the single FILE, the container keeps the old inode, and the new
rule silently never loads — seen 2026-10-30 (`caminhao`); recovering from a
`mv` takes `docker restart waha-listener`. Check with `GET /health` →
`rules`.

Media knobs (code defaults; the compose sets none): `MEDIA_BACKFILL_DAYS`
(30), `MEDIA_REPAIR_HOURS` (6; 0 = no repair thread), `MEDIA_MAX_PASSES` (3),
`WAHA_SESSION` (`default` — an event's own `session` wins).

## API (all except /health and /webhook need `X-Listener-Token`)

| Route | Purpose |
|---|---|
| `POST /webhook?token=` | WAHA events in (auth via query token) |
| `GET /health` | liveness + loaded rule names + media counters since start (`saved`, `failed`, `last_error`) |
| `GET /pending?rule=finance[&wait=N]` | queued jobs; with `wait` (seconds, capped at 55) an empty queue holds the request open until a job for that rule is queued or the time runs out (long-poll, 2026-12-05) |
| `POST /ack/{rule}/{job_id}` | mark job done (moves to processed/) |
| `GET /messages?chat=<jid>&since=<unix_ts>&limit=` | archived messages |
| `GET /veredictos?dia=YYYY-MM-DD` | the truck verdicts the group confirmed that day (`{dia, veredictos: [...], atualizado}`; empty list when none) |
| `PUT /veredictos/YYYY-MM-DD` | replace that day's list — body `{"veredictos": [{"alerta_id": …, …}]}`, ≤ 256 KB (Claudinho only) |
| `GET /correcoes?dia=YYYY-MM-DD` | what Eduardo said in the ARA cockpit the day's vehicles were (home-ara decision 0016, addendum 07/12/2026 — "Dizer o que é"): `{dia, correcoes: [the record that holds per vehicle], historico: [every record]}` — read every minute by `canteiro-painel`, and by the cockpit through globalnet |
| `POST /correcoes/YYYY-MM-DD` | a new record `{alvo: c:<alert msg id> \| v:<card key>, tipo: obra \| dono \| nada, status: confirmada \| proposta \| desfeita, motivo (nada: rua · vizinho · deteccao · outro), empresa, contrato, operacao, conteudo, contato, texto, quem…}` — append-only, the newest per `alvo` holds; globalnet stamps `quem: Eduardo (cockpit)`; `proposta` only from the CLI (`python -m canteiro.correcoes propor`) |
| `GET /rodada` | **no token** — state of the automatic /atualiza rounds as the watcher last published it: `estado` (idle · aguardando_silencio · aguardando_intervalo · fora_da_janela · ocupado · rodando · desligado), per-channel counts, `rodando_desde`, `ultima` (last round), `observador_epoch`. Counts, times and states only, never content |
| `PUT /rodada` | replace that state — body `{"estado": …, …}`, ≤ 16 KB (the watcher only) |
| `GET /perguntas?status=&limit=&wait=&runner=1` | the question queue, newest first (`status=fila` = oldest first, what waits); `wait` long-polls like `/pending`; `runner=1` marks the caller as the answering runner; with `acoes=1` it also wakes on confirmed conversation actions (`acoes_confirmadas`). Returns `{perguntas, runner: {visto_epoch}, limites}` |
| `GET /perguntas/<id>` | one question (`P-YYYYMMDD-HHMMSS-xxxx`) with its answer |
| `POST /perguntas` | queue a question from the cockpit — body `{"texto": …, "quem": …, "anexos": [{"nome", "b64"}]}`, ≤ 600 chars; files optional since 2026-12-06: images (PNG, JPEG, WebP, GIF) and PDF by their first bytes, at most 3, 8 MB each, 12 MB together, else 413 / 415; always audience `cockpit`; 429 + a `recusada` record over the hourly/daily limit |
| `GET /perguntas/<id>/anexos/<n>` | one file attached to a cockpit question (anexo, arquivo, imagem, PDF) — the runner downloads it, the cockpit shows it; 410 once it expired |
| `PUT /perguntas/<id>` | the runner's update (status `rodando` · `respondida` · `erro`, `resposta`, `citados`, `modelo`, `custo_usd`, `dur_s`, `dados`, `envio`…) — only those fields are accepted |
| `GET /conversas?entidade=&limit=` | conversations of the ARA cockpit (home-ara decision 0026), most recently active first: id, entity, title, turn count, status of the last turn, actions by status, decision recorded |
| `POST /conversas` | start a conversation on an entity — `{"entidade": "<class>:<id>", "texto", "modo"?: conversa \| decidir}`; turn 1 enters the question queue with `conversa`/`entidade`/`turno`/`modo`; turns ≤ 2000 chars, own limit 60/h · 200/day (429 + `recusada`) |
| `GET /conversas/<CV>` | one conversation with its turns (the questions), actions and decision draft |
| `POST /conversas/<CV>/turnos` | the next turn — 409 while a turn still runs or past 40 turns; empty text in `decidir` = "Rascunhe a decisão." |
| `POST /conversas/<CV>/decisao` | the cockpit's draft form = Eduardo's confirmation: `{texto (his words), status, falta?, alvo?, contratos/nodes/contatos/supera, resumo, opcoes, evidencias, quem}` → an already `confirmada` action `registrar_decisao` |
| `POST /conversas/<CV>/acoes/<n>` | the cockpit confirms or discards a `proposta` action: `{op: confirmar \| descartar, quem}` |
| `PUT /conversas/<CV>` | the runner after a turn: `{turno, titulo?, rascunho?, propor: [...]}` (proposals checked against the closed list) |
| `GET /acoes?status=confirmada` · `PUT /conversas/<CV>/acoes/<n>` | the runner's side of actions: what waits, and its progress (`rodando` · `pr` · `feita` · `falhou`, `pr`, `etapa`, `visivel`); never moves a `proposta` |
| `GET /media/{msg_id}` | the media file — `Content-Type` from WhatsApp, `Content-Disposition: attachment; filename*=UTF-8''<name>; filename="<ascii>"` (RFC 6266; the ASCII fallback comes LAST so a naive "text after the last `filename=`" parser still works); one rescue try if not archived yet, else 404 with the reason |
| `GET /media` | archive health: files stored, media not archived yet (`_failed/` records), last repair pass |
| `POST /media/backfill?days=30&force=false` | start a repair pass now (409 while one runs) |
| `GET /chats` | archived chat list |

Checking it from the LXC (curl is installed there; the token never leaves it):

```bash
python scripts/devtool.py guest bnu 101 'T=$(sed -n "s/^LISTENER_TOKEN=//p" /opt/waha-listener/.env); curl -s -H "X-Listener-Token: $T" http://127.0.0.1:8788/media | head -c 800'
python scripts/devtool.py guest bnu 101 "docker logs waha-listener 2>&1 | grep -E 'media|backfill' | tail -20"
```

The access log masks the webhook `?token=` and drops the dashboard's
20-second `GET /health` 200s — media and rule lines are readable again.

## Data (volume `./data`; LXC disk 15 GB free on 2026-10-03)

```
data/chats/<jid>/messages.jsonl    message archive
data/veredictos/<YYYY-MM-DD>.json  confirmed truck verdicts of the day (PUT /veredictos)
data/correcoes/<YYYY-MM-DD>.json   what Eduardo said a vehicle of the day was (POST /correcoes, append-only)
data/rodada.json                   state of the automatic /atualiza rounds (PUT /rodada)
data/perguntas/P-<ts>-<rnd>.json    one question and its answer (the question queue)
data/perguntas/anexos/<id>/<n>.<ext> files attached to a cockpit question, kept PERGUNTAS_ANEXOS_DIAS (30) days
data/conversas/CV-<ts>-<rnd>.json   one cockpit conversation: entity, turn ids, proposed actions and their life, decision draft (decision 0026)
data/media/<msg_id>.<ext>          media files
data/media/_meta/<msg_id>.json     sidecar: served filename, mimetype, size, sha256, source
data/media/_failed/<msg_id>.json   not archived yet: passes, last error
data/media/_tmp/                   partial downloads (cleared at startup)
data/pending/<rule>/<job>.json     waiting for a consumer
data/processed/<rule>/<job>.json   acked
```

No automatic retention — prune `data/media/` manually if it ever grows large
(the obra group runs ~250 media/month).
