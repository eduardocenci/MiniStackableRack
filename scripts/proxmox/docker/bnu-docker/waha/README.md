# waha (WhatsApp HTTP API)

Sole WhatsApp gateway for **all regions**. Runs on bnu-proxmox → LXC 101
`docker` → container `waha`, published at **10.1.1.126:3000**. Deployed dir on
the LXC: `/opt/waha/` (compose + `.sessions` volume — the compose file there
hardcodes the credentials that the repo keeps in `.env` as `BNU_WAHA_*`).

- Engine: **NOWEB** (Baileys, no browser), image `devlikeapro/waha` (CORE) —
  `GET /api/version` said `2026.8.1` on 2026-10-03.
- WhatsApp Web client version: `WAHA_NOWEB_WA_VERSION: "auto-web"` in the
  compose env (since 2026-11-30) — at every start WAHA fetches the live version
  from web.whatsapp.com (log line `fetched the latest WhatsApp Web version`)
  and falls back to its bundled one if the fetch fails. See incident 2026-11-30.
- Session `default`, account +49 176 7239 2054, dashboard at
  `http://10.1.1.126:3000/dashboard`.
- Webhook `message.any` events → `waha-listener` (see [../waha-listener/](../waha-listener/README.md)).
- Consumer since 2026-12-05: **Perguntar** (home-ara decision 0024). A message of the obra group that
  starts with "Claudinho, …" from Eduardo or Jorge becomes a question in the listener's queue
  (`/perguntas`); the runner on mia-desktop (`python -m canteiro.perguntas loop`) answers it from the
  records and sends the 🫡 answer back through this WAHA — to Casa SmokeTests only while
  `PERGUNTAS_MODO=sombra`. Runbook: globalnet `docs/runbooks/perguntar.md`.
- Senders include `ups-monitor` on bnu-raspberrypi. It posts the rack nobreak
  alerts (*falta de energia* / *bateria < 20 %* / *energia voltou*) to Casa
  Blumenau, keeping them in its own outbox and retrying for 24 h while this
  gateway is unreachable. See
  [`scripts/raspberry-pi/bnu-raspberrypi/docker/ups-monitor/`](../../../../raspberry-pi/bnu-raspberrypi/docker/ups-monitor/README.md).
- Senders include `rack-power` on mia-raspberrypi (since 2026-12-06): the mia power-outage
  phases (*falta de energia* · *fase 1/2 concluída* · *bateria no fim* · *energia voltou* ·
  *rack de volta*) to Casa Miami, each as `sendImage` with the phase chart (base64 PNG),
  falling back to `sendText`. See
  [`scripts/raspberry-pi/mia-raspberrypi/docker/rack-power/`](../../../../raspberry-pi/mia-raspberrypi/docker/rack-power/README.md).
- Media: WAHA keeps each received file for `WHATSAPP_FILES_LIFETIME` = **180 s**
  (default, unset here) under `./files`, and advertises it as
  `http://localhost:3000/api/files/default/<key-id>.<ext>` (no `WAHA_BASE_URL`
  set). Later, `GET /api/default/chats/<jid>/messages/<id>?downloadMedia=true`
  re-downloads from WhatsApp's CDN — while the CDN keeps it (per file, up to
  ~30 days; `410`/`404`/`403` after). waha-listener archives every file at
  webhook time.

## Incident log

### 2026-11-30 — 405 client-version rejection again (RESOLVED 2026-11-30)

From 21:14 BRT the session dropped (`Stream Errored`) and every login came back
`Connection Failure`; status `STARTING` → `FAILED`, every `sendText`/`sendImage`
answered **422** ("Session status is not as expected") — the Diário de Obra
message, the truck alerts and the failure alerts themselves all went silent.
The phone still listed the device as linked (not a logout). A plain
`POST /api/sessions/default/restart` did not help. With `WAHA_LOG_LEVEL:
"debug"` the disconnect showed `"reason":"405"`: WAHA was connecting with its
bundled `2.3000.1043857760` (the same number the 2026-07-28 patch injected),
which WhatsApp no longer accepted. **Fix:** `WAHA_NOWEB_WA_VERSION: "auto-web"`
in `/opt/waha/docker-compose.yml` + `docker compose up -d` (22:16 BRT) — it
fetched `2.3000.1056616254` and the session went `WORKING` at once; no image
update, no QR; the Diário went out at 22:22. Debug log turned back off at
22:24 (`auto-web` kept). Backup of the compose before the change:
`/opt/waha/docker-compose.yml.bak-debug-20261130`. If 405 returns with
`auto-web` on, look for the warning `failed to fetch the latest WhatsApp Web
version` (fetch blocked → fell back to the bundled number); pin `x.y.z`
explicitly, or with `WAHA_NOWEB_WA_VERSION_FORCE: "true"`.

### 2026-10-03 — listener never archived a media file (RESOLVED 2026-10-03)

waha-listener's `data/media/` was empty: every download since the 2026-08-05
rebuild (519) failed `Connection refused`, because the event's `media.url`
points at `localhost:3000` — the listener's own container. Consumers had been
rescuing media straight from this gateway (`?downloadMedia=true`, host
rewritten — the 2026-08-05 recipe below), which works only inside the CDN
window. Fixed in the listener, not here: it rewrites the host to
`http://waha:3000`, falls back to the messages API with retries, and runs a
repair pass (details in [../waha-listener/](../waha-listener/README.md)).
Setting `WAHA_BASE_URL` on this container would also fix the URL, but needs a
WAHA restart and buys nothing the rewrite doesn't.

### 2026-07-28 — 405 client-version rejection (RESOLVED 2026-08-05)

WhatsApp raised the minimum accepted web-client version; WAHA ≤ 2026.7.1
(Baileys pinned `2.3000.1035920091`) looped `405 Connection Failure`, session
`STARTING` → `FAILED`; QR re-scan did not help. See
[WhiskeySockets/Baileys#2733](https://github.com/WhiskeySockets/Baileys/issues/2733),
[devlikeapro/waha#2191](https://github.com/devlikeapro/waha/issues/2191).
A temp compose entrypoint injected a newer Baileys version number at start.
**Patch removed 2026-08-05**: WAHA **2026.7.2** ships the dynamic-version fix.
Compose restored from `docker-compose.yml.pre405fix`; rollback artifacts on
LXC 101: patched compose `docker-compose.yml.bak-lid-20260805`, old image
tagged `devlikeapro/waha:pre-lid-2026.7.1`, sessions backups
`/root/waha-sessions-backup-20260728-2122.tgz` and `-20260805.tgz`.

### 2026-08-02 — LID addressing silently killed webhook filtering (RESOLVED 2026-08-05)

WhatsApp flipped the ARA fin/obra group to **LID addressing**
(`addressingMode: "lid"` in `GET /api/{session}/groups`). From ~17:40 (02/08)
webhook payloads stopped matching waha-listener's `@g.us` chat filter, so the
group archive AND the `casa, financeiro` wake-word rule went dark for 3 days —
while the session stayed `WORKING` and outbound sends kept working. On top,
WAHA 2026.7.2 does not emit **fromMe** messages on the plain `message` event —
and every wake word IS fromMe (the session runs Eduardo's own account).
**Fix (both halves):** compose now subscribes
`WHATSAPP_HOOK_EVENTS: "message.any"`, and waha-listener canonicalizes
lid-form chat ids back to `@g.us`/`@c.us` (via the payload's
`key.remoteJidAlt`) and **INFO-logs every rejected chat id** — the silent
drop is what hid this incident. Verified 2026-08-05: fromMe test message
archived end-to-end. The lid↔phone map of a group lives in
`GET /api/{session}/groups` → `participants[].id` / `.phoneNumber`.

### 2026-08-05 — LID sender-key decryption break (RESOLVED 2026-08-05)

Third layer of the 02/08 LID flip, found chasing messages the fixed listener
still wasn't archiving: the NOWEB session's Signal **sender-key state** for
the fin/obra group stayed keyed under the pre-LID identities, so every
**incoming** group message failed decryption —
`MessageCounterError: Key used already or never filled` in `docker logs waha`
— and was dropped **before any webhook fired** (no `message.any`, not even an
`ignored chat` line). Outbound API sends and own-device sync still worked, so
the 13:19 fromMe archive test of the addressing fix passed while contractor
messages 02–05/08 silently never arrived. WAHA Core ran with no store
(`config: {}`), so there was no history to re-read, and the listener's
`/data/media` was empty.
**Fix:** `PUT /api/sessions/default` with
`{"config":{"noweb":{"store":{"enabled":true,"fullSync":true}}}}`, then
`POST /api/sessions/default/logout` + QR re-scan (fresh pairing = fresh
sender keys). The pairing history-sync then populated the store, recovering
the blind-window messages **and media**:
`GET /api/default/chats/<jid>/messages?limit=N&downloadMedia=true` (media
URLs come back as `http://localhost:3000/api/files/…` — rewrite the host to
`10.1.1.126:3000` before downloading). Verified 15:02/15:17 phone messages
archived end-to-end. Session backup taken before surgery:
`/root/waha-sessions-backup-20260805-preQR.tgz`.
If `MessageCounterError` returns, re-pair again (logout + QR); the
structural fix is a WAHA release with LID key migration (only `dev` tags
existed as of 05/08).

## Symptom cheat-sheet (session FAILED)

1. `GET /api/sessions?all=true` (header `X-Api-Key: $BNU_WAHA_API_KEY`) —
   status `FAILED`/`STARTING` while container is `Up` ⇒ session-level issue.
2. Turn on debug to see the real disconnect reason (generic log line only says
   `Connection Failure`): add `WAHA_LOG_LEVEL: "debug"` to the compose env,
   `docker compose up -d`, then look for
   `"lastDisconnect":{"error":{"data":{"reason":"..."` in `docker logs waha`.
   - `401` → logged out ⇒ re-scan QR via dashboard.
   - `405` → client version rejected ⇒ check `WAHA_NOWEB_WA_VERSION` is
     `auto-web` (incident 2026-11-30); otherwise bump the pinned
     version number in the compose entrypoint (find the current one in the
     Baileys/WAHA issue trackers) or update WAHA.
3. Smoke test send: `POST /api/sendText` to `SMOKETESTS_WHATSAPP_GROUP_JID`.
4. **Archive silent while session WORKING** → check waha-listener logs for
   `ignored chat` lines (addressing drift, LID-style) and confirm the hook
   still subscribes `message.any` — see incident 2026-08-02 above.
