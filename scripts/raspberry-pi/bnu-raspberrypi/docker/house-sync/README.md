# house-sync — the cockpit's database and page, fetched to the cockpit host

Brings **`house.db`** (banco de dados do cockpit da obra ARA — entidades,
ligações, mensagens do grupo, busca) and the **cockpit page bundle** from the
home-ara GitHub release `house-db` to the machine that serves
`/house/ara`, so the site shows a push to home-ara within about a minute
without rebuilding or redeploying anything.

| | |
|---|---|
| Host | **bnu-raspberrypi** (the cockpit host — one setting, see below) |
| Container | `house-sync` (stock `python:3.11-slim`, the script bind-mounted; no image build, no registry) |
| Port | `8798` — `GET /health` (200, or 503 when the last good check is older than 5 min), `GET /` same body |
| Writes | named volume `globalnet_globalnet-data` → `house/ara/` (`releases/<id>/house.db`, `releases/<id>/ui/`, `current.json`, `status.json`) |
| Reads | GitHub release `house-db` of `eduardocenci/home-ara` (`manifest.json` + the pair it names) |
| Token | `HOUSE_SYNC_TOKEN` in `~/house-sync/.env` = the read-only home-ara token globalnet already has |
| Runbook | globalnet `docs/runbooks/house-sync.md` |

## Who produces, who consumes

- **Producer**: home-ara workflow `house-db` (`.github/workflows/house-db.yml`
  there) — on every push to `main` and to the open `atualiza/<date>` branch it
  builds the database (`scripts/house_db.py`) and the page (`cockpit/`) and
  uploads them, manifest last.
- **Consumer**: the `globalnet` container on the same host. It mounts the same
  volume at `/app/data`, reads `house/ara/current.json`, answers
  `/api/house/ara/db/...` from the file and serves the bundle at `/house/ara`.
  It never writes there. This is the cockpit's only source since 06/12/2026
  (cockpit plan, step 8: the whole-house payload `GET /api/house/ara` and the
  GitHub fallback were retired — it answers 410): with this container stopped
  the last release stays in place and `/api/house/ara/db` shows the age of the
  last check (`sync.age_s`).

## What one round does (every 30 s)

1. `GET /repos/<repo>/releases/tags/house-db` with `If-None-Match` — an
   unchanged release is a 304 and costs nothing against the rate limit.
2. Reads `manifest.json`. Same release as the one in place → done. A build
   older than the one in place is refused.
3. Downloads `house-<id>.db.gz` and `ui-<id>.tar.gz`, checks each sha256,
   unpacks into `releases/.tmp-<id>/`, checks the database (SQLite
   `quick_check`, the `sha` inside equals the manifest's, the `hoje` view
   exists — the landing page's; until 06/12/2026 it asked for the old `legacy` view) and refuses archive members that leave their folder.
4. Renames the folder to `releases/<id>/`, then replaces `current.json`
   atomically — a reader sees the old release or the new one, never half.
5. Keeps the 3 newest releases on disk, deletes the rest.
6. Writes `status.json` (heartbeat; `ok`, `error`, `release`, `checked_utc`, and `rodada` —
   the state of the automatic /atualiza rounds, read at the start of every round from the
   waha-listener's `GET /rodada` (home-ara decision 0023, 2026-12-05). Best-effort: a
   listener that does not answer keeps the last copy, and the copy's own `recebido_epoch`
   says how old it is. globalnet passes it through as `sync.rodada` of
   `/api/house/ara/db`, which is where the cockpit page reads "aguardando · rodada em
   andamento").

Nothing here is a source: delete `house/ara/` and it is fetched again.

## Deploy (the host is one setting)

```bash
COCKPIT_HOST=bnu-raspberrypi          # the only thing to change to move the cockpit
D=scripts/raspberry-pi/bnu-raspberrypi/docker/house-sync
python scripts/devtool.py run  $COCKPIT_HOST "mkdir -p ~/house-sync"
python scripts/devtool.py push $COCKPIT_HOST $D/compose.yml   /home/eduardocenci/house-sync/compose.yml
python scripts/devtool.py push $COCKPIT_HOST $D/house_sync.py /home/eduardocenci/house-sync/house_sync.py
# the token: copied on the host from globalnet's .env, never printed
python scripts/devtool.py run  $COCKPIT_HOST 'umask 077; sed -n "s/^HOME_ARA_GITHUB_TOKEN=/HOUSE_SYNC_TOKEN=/p" ~/globalnet/.env > ~/house-sync/.env; test -s ~/house-sync/.env && echo token ok'
python scripts/devtool.py run  $COCKPIT_HOST "cd ~/house-sync && docker compose up -d"
```

Moving the cockpit to another host = the same commands with another
`COCKPIT_HOST`, on a machine that runs the globalnet container (the volume
`globalnet_globalnet-data` must exist there). A change to `house_sync.py`
needs `docker compose restart house-sync` after the copy (the file is
bind-mounted).

## Check

```bash
python scripts/devtool.py run bnu-raspberrypi "curl -s 127.0.0.1:8798/health"
curl -s http://bnu-raspberrypi:5001/api/house/ara/db      # what globalnet has in place: sha, branch, pending, sync age
python scripts/devtool.py run bnu-raspberrypi "docker logs --tail 20 house-sync"
```

Live = main: `md5sum ~/house-sync/house_sync.py ~/house-sync/compose.yml` on
the host against `git show origin/main:<path> | md5sum`.

## Settings

| Variable | Value | Meaning |
|---|---|---|
| `HOUSE_SYNC_TOKEN` | in `.env` | GitHub token with read access to the home repo's contents (releases included) |
| `HOUSE_SYNC_REPO` | `eduardocenci/home-ara` | repository that publishes the release |
| `HOUSE_SYNC_CODE` | `ara` | house code = folder under `house/` |
| `HOUSE_SYNC_TAG` | `house-db` | release tag |
| `HOUSE_SYNC_DIR` | `/data/house` | where it writes (globalnet's `/app/data/house`) |
| `HOUSE_SYNC_INTERVAL_S` | `30` | seconds between checks |
| `HOUSE_SYNC_KEEP` | `3` | releases kept on disk (about 35 MB each) |
| `HOUSE_SYNC_PORT` | `8798` | `/health` |
| `HOUSE_SYNC_RODADA_URL` | `http://10.1.1.126:8788/rodada` in the compose file (empty = off) | waha-listener endpoint with the state of the automatic /atualiza rounds; no token |

## Tests

```bash
python -m pytest scripts/raspberry-pi/bnu-raspberrypi/docker/house-sync -q
```
