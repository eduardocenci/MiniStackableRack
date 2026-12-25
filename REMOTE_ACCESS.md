# REMOTE_ACCESS.md — how to reach every device

**Single source of truth for reaching and managing anything in the fleet.**
If you are an LLM: read this file, then use `scripts/devtool.py`. Do not try
several methods until one works — every working method is recorded here, and
every method *not* listed here has already been tried and failed.

Last run: **2026-12-19, from `bnu-proxmox-linux`** → **13/29**. Everything that is
powered on at bnu and mia passed. The 16 fails: bg (7) and fln (6) are offline sites,
`bnu-win11` and `mia-win11` are stopped VMs, and `bnu-proxmox-linux` refuses its own key
(it was testing itself). OK means "key **or** password": most devices took the
password — §3 *Which key opens what*.

Previous end-to-end run: **2026-08-31** (post ply→mia rename, `.env` renamed)
— `python scripts/devtool.py test all` → **21/25**, identical to the
pre-migration baseline: the only fails are the 4 win11 nodes (known fleet-wide
key-auth breakage). Full 25/25 baseline: 2026-07-30.

---

## 1. The one rule

```bash
python scripts/devtool.py test all
```

`scripts/devtool.py` encodes every credential lookup, username, and per-device
quirk below. Prefer it over hand-rolled `ssh`/`curl`. It is safe to run from any
directory.

| Need | Command |
|---|---|
| Check everything is reachable | `devtool.py test all` (or `test bnu`, `test bg-win11`) |
| Run a command on a device | `devtool.py run bnu-proxmox "qm list"` |
| Copy a file to a device | `devtool.py push bg-win11 ./x.ps1 C:\temp\x.ps1` |
| Copy a file from a device | `devtool.py pull mia-raspberrypi /etc/hostname ./h.txt` |
| Home Assistant REST call | `devtool.py ha bnu GET /api/states/sun.sun` |
| Inventory a rack's VMs/LXCs/containers | `devtool.py list bnu` |
| Run a command **inside** a VM or LXC | `devtool.py guest bnu 101 "docker ps"` |
| Reach a **LAN-only** device (§2) | `devtool.py lan bnu 10.1.1.132 "curl -sS http://10.1.1.132/"` |

## 2. Network layer — and what is *not* on it

Tailscale is the primary network. Tailnet nodes are named exactly
`<region>-<component>`, and this machine is itself a node, so **those devices are
reachable by bare name** (MagicDNS) with no VPN or port forwarding.
A site's Docker LXC on the Proxmox mini PC joins as **`<region>-proxmox-docker`**
(Eduardo, 2026-12-05 — the name says it is inside Proxmox, not the Pi):
`bnu-proxmox-docker` (bnu LXC 101), `mia-proxmox-docker` (mia LXC 102) and
`bg-proxmox-docker` (bg LXC 104), all joined 2026-12-05. Shell:
`devtool.py run <site>-proxmox-docker "docker ps"` (root, key; when the tailnet SSH
cannot connect, `run`/`push`/`pull` fall back by themselves to `pct exec <vmid>` on
the site's Proxmox host and say so on stderr — `test` reports the failure instead,
since 2026-12-05). Docker's
published ports listen on every interface, so `http://<site>-proxmox-docker:<port>/`
reaches any container port from a tailnet machine. They join with
`--accept-dns=false`, so tailnet **names** do not resolve inside them or their
containers (`100.x` addresses do route) — a container that must call a tailnet
name pins `dns: [100.100.100.100]` + `dns_search: [woodpecker-shark.ts.net]`.

**Private image registries and the image builder (since 2026-12-05, decisão
Eduardo — the DockerHub images `cenci/globalnet` and `cenci/netoverview` were
public).** Two of the docker LXCs also serve a container registry over
**Tailscale Serve** (HTTPS with a valid certificate, tailnet only):

- `https://mia-proxmox-docker.woodpecker-shark.ts.net/` and
  `https://bnu-proxmox-docker.woodpecker-shark.ts.net/` — container `registry`
  (`/opt/registry`, loopback `:5000`), images `globalnet:latest` and
  `netoverview:latest`. No login: anyone on the tailnet pulls and pushes.
  `curl -s https://<site>-proxmox-docker.woodpecker-shark.ts.net/v2/_catalog`;
  `python scripts/devtool.py run <site>-proxmox-docker "tailscale serve status"`.
  Folders `scripts/proxmox/docker/{mia,bnu}-docker/registry/`.
- **`mia-proxmox-runner`** (mia LXC 103, `192.168.2.24`) — the GitHub Actions
  self-hosted runner that builds both images and pushes them to both
  registries. Shell: `python scripts/devtool.py guest mia 103 "<cmd>"` (or
  `ssh root@mia-proxmox-runner`, key). Folder `scripts/proxmox/runner/mia-runner/`.
- Consumers: every host that runs those images — the four Pis and
  `bnu-proxmox-docker` (`netoverview-agent`) — through
  `/usr/local/bin/fleet-image-update` (cron, 5 min; log
  `/var/log/fleet-image-update.log`; `scripts/fleet-image/`). The docker LXCs
  and the runner do not resolve tailnet names (`--accept-dns=false`): the two
  registry names are pinned in their `/etc/hosts`.
- Runbook: globalnet `docs/runbooks/image-registry.md`.

- Rack sites: **bnu, mia, bg, fln** (four — docs listing only three are stale).
  Home builds use the same naming (`ara-raspberrypi`) but are not rack sites.
  Personal clients (`cenci-surface9`, `cenci-macbook`, `iphone-…`) don't follow
  the pattern.
- `tailscale status` lists nodes and their `100.x` IPs. **A name resolving does
  not mean the device is up** — offline nodes still resolve.
- **Exit nodes:** `bnu-raspberrypi` (since 2026-10-18;
  `scripts/raspberry-pi/bnu-raspberrypi/tailscale-exit-node/`) and
  `mia-homeassistant` (HA add-on). `tailscale set --advertise-exit-node` on
  the device is not enough — there is no Tailscale API key in `.env`, so each
  one is approved by hand in the admin console (Machines → ⋯ → *Edit route
  settings*). Never switch **this** machine to an exit node from a Claude
  session to test one — all its traffic, the session included, then depends
  on it; test from a Linux node with `--exit-node-allow-lan-access`.
- **Docker containers on the Pis do NOT automatically get MagicDNS.** Docker
  snapshots the host's `/etc/resolv.conf` when a container is *created*; after
  a Pi reboot `docker.service` starts the containers ~2 s **before** `tailscaled`
  rewrites resolv.conf, so a container that came up at boot inherits the
  router (`10.1.1.2` at bnu) and tailnet names fail with
  `Name or service not known` while `google.com` still resolves. Seen on
  bnu-raspberrypi after the 2026-09-03 reboot: globalnet showed every
  tailnet-probed node offline and the WAN panel null for all sites while the
  LAN-IP-probed bnu nodes stayed green. Fix: pin `dns: [100.100.100.100]` +
  `dns_search: [woodpecker-shark.ts.net]` in the compose file (done for
  globalnet, 2026-09-04; go2rtc, canteiro-hls and canteiro-vigia, 2026-12-16 — after
  a power cut at bnu they lost `ara-raspberrypi2` and every canteiro lens stayed down) and
  `docker compose up -d` to recreate. Only MagicDNS in the list: with the router as
  a second nameserver its "no such host" can win. Diagnose with
  `docker exec <c> cat /etc/resolv.conf` — look at the `ExtServers:` line.
  **Alpine/musl images: use the full name.** With `dns:` pinned, Docker writes
  `ndots:0`, and musl then never applies `dns_search` — bare `bnu-frigate` fails
  ("bad address") while `nslookup` works. **And on a host without MagicDNS
  (`--accept-dns=false`, e.g. bg-proxmox-docker) `100.100.100.100` answers only
  tailnet names: public names get SERVFAIL.** bg `tv-painel` (2026-12-23) therefore
  pins no `dns:` and maps `bnu-frigate:100.116.190.49` in `extra_hosts` instead.

### ⚠ Not every device is on the tailnet

This is the single most common cause of wasted attempts. **The devices below
are LAN-only and their bare names do not resolve at all.** Do not try
`curl http://bnu-zigbee` — that name does not exist. (The Docker LXCs left this
list on 2026-12-05: they are `<site>-proxmox-docker` now. `bnu-docker` and
`mia-docker` are folder names, never hostnames.)

| LAN-only device | Address | What it is |
|---|---|---|
| `bnu_ollama` | `10.1.1.50:11434` | `ollama-proxy.service` (socat) on bnu-proxmox → Ollama on **mia-desktop** (`100.119.15.101:11434`); the local Ollama LXC 106 was **removed 2026-12-23** (its 44 GB went to Frigate). The port opens even when mia-desktop's Ollama is down (no HTTP answer on 2026-12-19) |
| `bnu_frigate` | `10.1.1.160` | Frigate LXC 105 — *also* a tailnet node (`bnu-frigate`), so either route works. **REST API without auth at `http://bnu-frigate:5000/api`** (Frigate 0.17.1, used 2026-09-08 to find who held a tablet at the ARA canteiro): `/api/events?camera=canteiro&after=<epoch>&before=<epoch>&label=person` → `/api/events/<id>/snapshot.jpg?bbox=1&crop=0` (640×480, the *detect* substream); `/api/canteiro/recordings/<epoch, fractional ok>/snapshot.jpg` → **full-res 2304×1296** frame from the *record* stream (404 where nothing was recorded — recordings only exist around motion/alerts; `/api/canteiro/recordings?after&before` lists the 10 s segments); `/api/review?cameras=canteiro&after&before` (GenAI `metadata` was null). Fetch frames every 2–15 s in a 4-thread loop, tile them with PIL and read the sheet — the 15-min Drive timelapse almost never catches the moment **Consumers of the canteiro events (2026-10-29)** — who to read before concluding from Frigate alone: `canteiro-alertas` on bnu-raspberrypi decides the truck TYPE (caçamba · munck · poliguindaste com caçamba (para retirar entulho) · carroceria · prancha · betoneira · bomba — V3 on recording frames since 29/10/2026 18:56) with the OpenAI Decisions API and posts one WhatsApp alert per truck — verdicts: `python scripts/devtool.py run bnu-raspberrypi "tail -5 /var/lib/canteiro-alertas/alertas.jsonl"`, runbook globalnet `docs/runbooks/canteiro-alertas.md` (globalnet#57, open); `canteiro-diario` (which also archives full-resolution vehicle photos every night → private Drive folder `CeuAzulInterno/Veiculos`), `canteiro-vigia` and HA `frigate_whatsapp.py` also read these events. **Recording lag (2026-12-21)**: a recorded frame can show another instant than the one asked — the record ffmpeg of `canteiro`/`canteiro_fixa` kept running through the 20/12 source switch and stamped segments ~9 s late. Measure it from any tailnet machine with the camera's burned clock: `cd homes/ara && python -m canteiro.relogio canteiro_fixa` (desvio ≈ 0 ± 1 s is normal; the `canteiro-watchdog` checks the four lenses every 10 min and warns SmokeTests ⏱️). Remedy: `python scripts/devtool.py guest bnu 105 "pgrep -af 'ffmpeg.*8554/<lens>'"` → `kill` the one with `-f segment` (record); Frigate respawns it and the lag is gone (no docker in LXC 105 — Frigate runs natively, logs `/dev/shm/logs/frigate/current`) **Consumer since 2026-12-23: bg `tv-painel`** (bg-proxmox-docker) reads its go2rtc RTSP `:8554` and `/api/events` + `preview.gif` over the tailnet while the bg TV casts *AC na TV* — `scripts/proxmox/docker/bg-docker/tv-painel/README.md`. |
| `bnu_zb` | `10.1.1.132` | SLZB-06 Zigbee gateway (same pattern at other sites) |
| `bnu_nvr` | `192.168.0.22` | Hikvision NVR + 8 cameras, on non-default ports: **admin portal (web) `http://192.168.0.22:7999/`**, **video (RTSP) `:5554`**. The usual 80, 443, 554 and 8000 are closed, so probing those looks like a dead NVR. Also open, purpose not identified: 7000, 7681, 9010, 9020. **Never port-scan it**: right after a full TCP scan on 2026-12-19 it refused every connection for about a minute and Frigate lost its 7 cameras. Routed through `10.1.1.2` |
| `bnu_doorbell` | `10.1.1.65` | Hikvision doorbell (ISAPI) |
| `bnu_gw` | `10.1.1.2` | EdgeRouter X (EdgeOS 3.0.1) — SSH `BNU_EDGEROUTERX_USER`/`_PASSWORD`, see *bnu EdgeRouter* below |
| `bg_gw` | `10.1.3.1` | **UniFi Dream Router** (since 22/12/2026). Read it and set fixed IPs with **`python scripts/unifi/unifi_api.py bg health\|clients\|fixed <tsv> [--apply]`**: an SSH tunnel through bg-proxmox, login with the *local* admin `claude-bg` from `.env` (`BG_UNIFI_URL`/`_USER`/`_PW`). A UI (SSO) account fails with `499 MFA_AUTH_REQUIRED`. (A `BG_UNIFI_USER` set in the shell overrides the `.env` one.) Reservations: `scripts/unifi/bg-udr/fixed-ips.tsv` |
| bg modem | `192.168.100.1` (through the UDR) | Claro HUMAX **HGB10R-02** in **bridge** since 22/12/2026. Whether its UPnP IGD (`:5431`) still answers in bridge was not checked. As a router, before the cutover: the web UI logs in through CryptoJS (AES/PBKDF2), so it is not scriptable with plain `curl`; the RF/event log sits behind that login. **Uptime and WAN state need no login over UPnP IGD** (checked 2026-12-21 from bg-proxmox): the device URL `http://192.168.0.1:5431/dyndev/uuid:<uuid>` (the uuid changes on every router boot, so take the latest from `journalctl -u tailscaled \| grep portmapper` on bg-proxmox) → SOAP `WANIPConnection:1#GetStatusInfo` at its `controlURL` → `NewConnectionStatus`, `NewUptime` (s since the WAN came up). A uuid change in that log marks a router reboot |

**From `bnu-proxmox-linux` (`10.1.1.23`) the bnu devices above answer directly** — no
hop, use the address as is (`curl http://10.1.1.132/`). Checked 2026-12-19: Frigate,
Zigbee gateway, doorbell, EdgeRouter and the NVR, same result as from bnu-proxmox.
This holds for bnu only: the mia LAN does not answer from there.

**From anywhere else** (mia-desktop, the Mac, another site's LAN), hop through the
site's Proxmox host, which sits on both networks — `devtool.py lan` does exactly that:

```bash
python scripts/devtool.py lan bnu 10.1.1.132 "curl -sS --max-time 10 http://10.1.1.132/"
```

Because these are LAN-addressed, their IPs are load-bearing and *do* appear in
config. Everywhere else, prefer tailnet names over IPs — names are stable, LAN
IPs are not.

**LAN-only devices cannot use tailnet names to reach each other.** MagicDNS
resolves only on tailnet nodes that accept tailnet DNS, so inside LXC 101
(`--accept-dns=false`) `getent hosts bnu-win11` fails. When configuring one LAN-only service to call another host, use the LAN
IP and add a DHCP reservation — do not "improve" it to a tailnet name.

**Reaching LXC 101's HTTP services off-LAN (finance-hangar wa-sweep off-site).**
**Since 2026-12-05 the tailnet is the primary route; the forwarder below is the
fallback (Eduardo).** LXC 101 is the tailnet node `bnu-proxmox-docker`, and the
root `.env` now says `BNU_WAHA_LISTENER_URL=http://bnu-proxmox-docker:8788` and
`BNU_WAHA_API_URL=http://bnu-proxmox-docker:3000`. home-ara
`finance/bnu_transport.py` picks the route for the /atualiza pre-flight, the
Claudinho runner and `pedidos-mensais`, first that answers `/health`:
**1.** the `.env`/env URLs → **2.** `bnu-proxmox-docker` → **3.** LAN
`10.1.1.126` → **4.** the forwarder on `127.0.0.1:18788`/`:13000`, started
detached when nothing else answers. It exports the winner, and a loop starts
from the top on every pass, so it goes back to the tailnet by itself. From a
shell: `python -m finance.bnu_transport` (home-ara root) prints the route and
the `export` line. The rest of this section is the fallback, unchanged:
`devtool.py lan` is one-shot; a client that makes MANY HTTP calls
(`finance.listener_client` pulling a WhatsApp archive + media) needs a real
port-forward through `bnu-proxmox`. Plain `ssh -L` may fail (key auth — see
Tooling constraints), so use a **paramiko forwarder** (SSHClient with
`PROXMOX_PW` fallback + `transport.open_channel("direct-tcpip", …)` behind a
ThreadingTCPServer) forwarding BOTH ports — `18788 → 10.1.1.126:8788`
(waha-listener) **and** `13000 → 10.1.1.126:3000` (WAHA gateway: the
reactions/replies enrichment, `waha_send` group replies and the client's
last-resort media rescue all hit it) — then run the pipeline
with `BNU_WAHA_LISTENER_URL=http://127.0.0.1:18788
BNU_WAHA_API_URL=http://127.0.0.1:13000` (`finance.config.cfg` lets env vars
override `.env`). Media come **from the listener** since 2026-10-03 — it
archives each file at webhook time and rescues misses from WAHA server-side
(waha-listener README); before that every media fell through to the client's
WAHA fallback, and forwarding only 8788 made each fetch hang ~2 min before
failing (seen 2026-08-26 from mia-desktop). Google
Sheets/Drive APIs need no tunnel. Note the Drive-for-Desktop mount and the
ms365 MCP are NOT available on every machine — a run without them files
sheet+local archive and leaves Drive uploads/share links as checklist items
(see the finance-hangar/ingest skills' degraded modes).

**Ready-made forwarder (2026-09-07): `python scripts/bnu_lan_forward.py`** — opens both
forwards (18788 + 13000) through `bnu-proxmox` and keeps them alive; start it in a
background shell (`nohup … &`), export the two `BNU_WAHA_*_URL` env vars and run the
pipeline as usual. Verified end-to-end on 2026-09-07 (wa-sweep off the bnu LAN: 45
messages + 18 media pulled, group send path reachable). Note: paramiko key auth to
`root@bnu-proxmox` is refused from this machine (`Authentication failed`) — the script
falls back to `PROXMOX_PW` automatically; plain `ssh` in Git Bash is unaffected.

**A standing consumer on mia-desktop (2026-10-30): the Claudinho runner**
(`python -m canteiro.claudinho loop`, home-ara decision 0016, started at logon)
waits on the listener's `GET /pending?rule=caminhao&wait=50` — a **long-poll**
(2026-12-05): the listener holds the request until a truck alert is queued, so the
answer starts at once; when the listener answers immediately (older listener, a job
already seen) or fails, the runner falls back to the old 30 s poll — over the tailnet
since 2026-12-05, through `finance.bnu_transport` (above); it falls back to this
same forwarder and starts it itself (`gitignore/claudinho/forwarder.log`) only
when neither the tailnet nor the LAN answers. That is the pattern for any
listener rule whose consumer is off the bnu LAN: **long-poll, don't `notify_url`**
(no inbound port on the consumer) — LXC 101 could not reach mia-desktop (until 2026-12-05 it was not a tailnet node;
now it can reach mia-desktop's `100.x` address, but not its name). Its answers go out
through the same route's WAHA URL (`bnu-proxmox-docker:3000`; `127.0.0.1:13000` on the fallback) (WAHA `sendText` with `reply_to` = the listener's
message id `true_<chat>_<key-id>`, verified 2026-10-30 in Casa SmokeTests).
It runs as the Windows scheduled task **`Claudinho`** (at logon, registered
2026-11-01 with Eduardo's OK): `pythonw.exe C:\Users\eduar\wt\claudinho-loop.pyw`,
a local launcher that pins the code clone (`C:\Users\eduar\wt\ara-claudinho`) and
`MSR_PARENT_REPO`. Is it alive? `gitignore/claudinho/heartbeat.json` (`ts` within
~60 s since the long-poll — one beat per pass —, `ok: true`, `pid`) and `Get-ScheduledTask Claudinho` (state `Running`). Restart
with `Stop-ScheduledTask Claudinho; Start-ScheduledTask Claudinho`. Only one instance
can run (it binds `127.0.0.1:18790`; a second one exits silently). The launcher
sets `CLAUDINHO_MODO=live`: answers go straight to the obra group as a quoted
reply from the first truck (Eduardo, 2026-11-01; the code default `sombra` sends
to Casa SmokeTests). After changing the launcher or the clone, restart the task
and check that the heartbeat `pid` changed: a Start right after a Stop can still
find the lock held and exit, leaving the task `Ready` with nothing running.

**A second standing consumer on mia-desktop (2026-12-05): the /atualiza watcher**
(`python -m finance.atualiza_auto loop`, home-ara decision 0023 — *rodadas
automáticas do /atualiza*: a mensagem do grupo da obra ou o e-mail do ebc.hangar entra
nos registros sem ninguém digitar `/atualiza`). It holds `GET /messages?chat=<obra
group>&since=…&wait=50` open on the listener (long-poll, same pattern), checks the
ebc.hangar inbox with one Graph call every 2 min, and — 10 quiet minutes after the
newest item, 30 min after the previous round, 06:00–21:00 Brasília, one round at a
time — starts a headless `claude-opus-5-5` session that runs stage 1 of the
`atualiza` skill. It publishes what it is doing with `PUT /rodada` on the listener;
`house-sync` on bnu-raspberrypi reads `GET /rodada` and the cockpit `/house/ara`
shows "aguardando · rodada em andamento". Scheduled task **`AtualizaAuto`** (at
logon): `pythonw.exe C:\Users\eduar\wt\atualiza-auto.pyw`, a local launcher (copy
of home-ara `scripts/atualiza_auto_launcher.pyw`) that pins the code clone
`C:\Users\eduar\wt\ara-codigo` (kept on `origin/main`; the watcher exits when
`main` moved and the launcher pulls and restarts it) and `MSR_PARENT_REPO`, and
hands the same long-lived token to the sessions. Is it alive?
`gitignore/atualiza-auto/heartbeat.json` (`observador_epoch` within ~60 s) or, from
the code clone, `python -m finance.atualiza_auto status`; rounds and decisions:
`python -m finance.atualiza_auto log -n 10` (`gitignore/atualiza-auto/rodadas.jsonl`).
**Stop it: `python -m finance.atualiza_auto modo off`** (one setting in
`gitignore/atualiza-auto/config.json`, read every turn; `seco` = log only, `live` =
back on) — or `Stop-ScheduledTask AtualizaAuto` to stop the process itself. One
instance only (it binds `127.0.0.1:18791`). Rounds — automatic, manual, the 19:36
one — share the lock `C:\Users\eduar\wt\ara-atualiza.lock`
(`python -m finance.atualiza_lock status`). An automatic round cannot send to the
obra group or answer e-mail (refused in `finance.waha_send` / `finance.hangar_mail`
under `ATUALIZA_AUTO=1`); the watcher itself writes only to Casa SmokeTests (a
failed round, or what waits for Eduardo). Runbook: globalnet
`docs/runbooks/atualiza-auto.md`.

**A third standing consumer on mia-desktop (2026-12-05): the question runner**
(`python -m canteiro.perguntas loop`, home-ara decision 0024 — *Perguntar*: uma
pergunta sobre a obra feita na caixa Perguntar do cockpit `/house/ara` ou no grupo da
obra com "Claudinho, …" recebe uma resposta tirada dos registros). It long-polls the
listener's **question queue** (`GET /perguntas?status=fila&wait=50&runner=1`), answers
each question in a **read-only** headless `claude-opus-5-5` session confined to a
view of the registries (`~/wt/ara-perguntas/views/<commit>/<audience>/`; `--restricted`,
no shell, no write) and writes the answer back with `PUT /perguntas/<id>`. Scheduled
task **`ClaudinhoPerguntas`** (at logon): `pythonw.exe ~/wt/perguntas-loop.pyw`, a
local launcher (copy of home-ara `scripts/perguntas_launcher.pyw`) with the same
code clone, `MSR_PARENT_REPO` and long-lived token as the two above. Is it alive?
`gitignore/perguntas/heartbeat.json`, or from the code clone
`python -m canteiro.perguntas status`; questions and answers:
`python -m canteiro.perguntas log -n 10` (`gitignore/perguntas/perguntas.jsonl`);
from the cockpit side `curl -s http://bnu-raspberrypi:5001/api/house/ara/perguntas`
(`runner.ativo`). One instance only (it binds `127.0.0.1:18792`). **Group answers
are live since 2026-12-05** (Eduardo's OK): `PERGUNTAS_MODO` in this repo's `.env` (`sombra`, the default = the
🫡 answer to a group question goes to Casa SmokeTests only; `live` = posted in the
obra group, quoting the question — what is set now; read again for every
question, no restart). Stop it: `Stop-ScheduledTask ClaudinhoPerguntas` (questions
then wait in the queue and the cockpit box says so). Runbook: globalnet
`docs/runbooks/perguntar.md`.

**Auth of the headless sessions (2026-11-23):** the launcher reads
`ARA_CLAUDE_CODE_OAUTH_TOKEN` from the root `.env` and exports it as
`CLAUDE_CODE_OAUTH_TOKEN` — a long-lived token from `claude setup-token` (bundled CLI:
`%APPDATA%\Claude\claude-code\<ver>\<hash>\claude.exe`; `claude` is not on PATH), valid
about a year. The interactive login (`~/.claude/.credentials.json`) expires and cannot
renew itself: on 2026-11-23 it had ended and the 10:19 truck alert got no answer. Symptom:
`⚠️ claudinho: desisti do alerta … Failed to authenticate` in Casa SmokeTests. Fix: run
`setup-token` again, replace the `.env` line (one line, no spaces), restart the task.

### Cockpit database (house.db) — house-sync on bnu-raspberrypi (since 2026-12-05)

The ARA cockpit (`http://bnu-raspberrypi:5001/house/ara`) answers from a derived SQLite file,
**`house.db`** (banco de dados do cockpit: entidades, ligações, mensagens do grupo, busca), that
home-ara CI builds on every push and publishes on the GitHub release `house-db`. The
**`house-sync` container** on bnu-raspberrypi fetches the newest database + page bundle every
30 s into globalnet's data volume (`globalnet_globalnet-data` → `house/ara/`); globalnet only
reads it. Nothing to reach by hand — to see what is in place:

```bash
curl -s http://bnu-raspberrypi:5001/api/house/ara/db          # sha, branch, pending, counts, sync age
python scripts/devtool.py run bnu-raspberrypi "curl -s 127.0.0.1:8798/health"
python scripts/devtool.py run bnu-raspberrypi "docker logs --tail 20 house-sync"
```

Query it without a browser: `/api/house/ara/db/search?q=superbeton`,
`/api/house/ara/db/entity/contrato:CON-014`, `/api/house/ara/db/events?ref=contrato:CON-014`,
`/api/house/ara/db/view/dinheiro/contratos` (the views a page reads; the list is in
`/api/house/ara/db`). The whole-house payload `GET /api/house/ara` was retired on 2026-12-06
(cockpit plan, step 8) and answers 410 — nothing reads GitHub for the cockpit's data any more.
Token: `~/house-sync/.env` on the Pi holds
`HOUSE_SYNC_TOKEN`, a copy of `HOME_ARA_GITHUB_TOKEN` from `~/globalnet/.env` (no new key in the
root `.env`). The host is one setting (`COCKPIT_HOST` in the deploy commands). Details:
`scripts/raspberry-pi/bnu-raspberrypi/docker/house-sync/README.md`. Runbook: globalnet
`docs/runbooks/house-sync.md`. Producer: home-ara `.github/workflows/house-db.yml`.

### bnu EdgeRouter X — DHCP reservations (IPs fixos, 2026-12-15)

SSH to `10.1.1.2:22` through a `direct-tcpip` channel on bnu-proxmox (it is LAN-only), password
auth with `BNU_EDGEROUTERX_USER` / `BNU_EDGEROUTERX_PASSWORD`. Non-interactive changes go through
`/opt/vyatta/sbin/vyatta-cfg-cmd-wrapper` (`begin` · `set …` · `commit` · `save` · `end`) fed to
`/bin/vbash -s`; reads through `cli-shell-api showCfg <path>` and `vyatta-op-cmd-wrapper show …`.
After `save`, restore the file mode: `sudo chown root:vyattacfg /config/config.boot; sudo chmod 660 …`.
A DHCP commit also restarts dnsmasq (the house DNS) for ~1 s.

Until 2026-12-15 the router had **no reservation at all** and the pool `.38–.243` covered every rack
address; on 10–11/12/2026 LXC 101 and 105 drifted through dozens of addresses (static since).
Each address below is a `static-mapping` **and** an `exclude` of the pool:

| Device | IP | MAC |
|---|---|---|
| bnu-proxmox (static on the host) | `10.1.1.50` | `78:55:36:03:fb:ed` |
| bnu-glkvm | `10.1.1.122` | `94:83:c4:b1:e1:29` |
| bnu-raspberrypi | `10.1.1.123` | `d8:3a:dd:cb:5a:ad` |
| bnu-homeassistant (VM 100) | `10.1.1.124` | `bc:24:11:7e:84:3d` |
| bnu-proxmox-docker (LXC 101, static) | `10.1.1.126` | `bc:24:11:55:f1:b1` |
| bnu-win11 (VM 103, **stopped since 2026-12-19**) | `10.1.1.127` | `bc:24:11:b3:ea:0c` |
| bnu-proxmox-linux (VM 107; mapping only — `.23` is outside the pool, no exclude needed; 2026-12-17) | `10.1.1.23` | `bc:24:11:6e:ae:1d` |
| SLZB-06 Zigbee gateway | `10.1.1.132` | `6c:c8:40:32:9d:ff` |
| UPS Wi-Fi module | `10.1.1.159` | `14:33:5c:1e:df:04` |
| bnu-frigate (LXC 105, static) | `10.1.1.160` | `bc:24:11:71:1b:c5` |
| Tuya plug 16A (rack power meter), HA `switch.escritorio_tomada_c_monitoramento_de_energia_16a_ministackablerack_socket_1` — **local** through Tuya Local since 21/12/2026 (TCP 6668; `scripts/proxmox/homeassistant/TUYA_LOCAL.md`); it feeds the rack itself, never toggle it | `10.1.1.164` | `20:f1:b2:82:c9:4a` |
| Tholz TLZ Smart — boiler controller (Sotão), polled by HA on `:4000` | `10.1.1.43` | `10:06:1c:e9:1f:a4` |
| Tuya plug 16A "Tomada Boiler" (Sotão), HA `switch.tomada_boiler` — feeds ONLY the boiler controller; HA cuts it on its own when the controller goes offline (`packages/boiler_religamento.yaml`, WhatsApp Casa Blumenau), so never plug a modem, router or AP into it. **Local** since 21/12/2026: HA reaches it through Tuya Local on TCP 6668, no cloud at run time (the cloud `tuya` entry is disabled, entities `*_nuvem`; method and key handling in `scripts/proxmox/homeassistant/TUYA_LOCAL.md`); its meter reads 0 W with the controller running | `10.1.1.185` | `30:48:7d:46:c0:e1` |
| Eduardo's iPhone 17 Pro Max — HA presence `device_tracker.duda` | `10.1.1.112` | private Wi-Fi MAC, see the router (`bnu-iphone-cenci`) |
| Jorge's iPhone — HA presence `device_tracker.jorge` | `10.1.1.113` | private Wi-Fi MAC, see the router (`bnu-iphone-jorge`) |
| Silvana's iPhone — HA presence `device_tracker.silvana` (2026-12-21; netoverview nickname `iPhone (Silvana)`, DHCP hostname `iPhone`) | `10.1.1.134` | private Wi-Fi MAC `9a:ed:39:58:f4:00` (`bnu-iphone-silvana`) |
| Ivani's phone — **Android, not an iPhone** (no lockdown port 62078, no mDNS, no DHCP hostname); HA presence `device_tracker.ivani` (2026-12-21; netoverview `Celular Android (Ivani)`) | `10.1.1.140` | private Wi-Fi MAC `a2:c9:e9:04:69:02` (`bnu-phone-ivani`) |
| Sueli's phone — another employee; HA presence `device_tracker.sueli` + "Sueli chegou/saiu" (`packages/sueli_presence.yaml`, 2026-12-21; DHCP hostname `Sueli`, netoverview `Celular (Sueli)`; drops off the Wi-Fi for 30 s–2.5 min every few minutes while idle, inside `consider_home` 300 s) | `10.1.1.130` | private Wi-Fi MAC `c6:88:c0:b7:9f:ab` (`bnu-phone-sueli`) |

Config before each change, on the router: `/config/config.boot.pre-reservas-20261215` (rack),
`…pre-tomada-boiler-20261215` (boiler plug), `…pre-boiler-20261215` (boiler controller),
`…pre-silvana-20261221` (Silvana's iPhone), `…pre-ivani-sueli-20261221` (Ivani's and Sueli's phones).

### bnu rack — safe power off / on (desligar o rack)

`rack-power` on bnu-raspberrypi (`:8796/api/status`): minipc off after 10 min on battery and
Wake-on-LAN when the grid returns; planned shutdown with
`docker exec rack-power python3 /app/rack_power.py planned-off --confirm bnu`. Full procedure:
`scripts/raspberry-pi/bnu-raspberrypi/docker/rack-power/README.md`.

### bnu UPS (nobreak) — read it through ups-monitor on bnu-raspberrypi (found 2026-11-11)

The bnu rack UPS is an **SMS Premium 1500 VA bivolt** (reports `PRM1500BiBiW`, fw
`1.3`). It is wired to **bnu-raspberrypi** through a Prolific PL2303 USB-serial adapter
(`/dev/ttyUSB0`, by-id `…Prolific…BHAFb149907…`, since 2026-10-28) and answers the SMS
protocol at 2400 8N1, the same one NUT's `sms_ser` driver speaks. Since 2026-11-11 the
**`ups-monitor` container owns that port**. It WhatsApps Casa Blumenau on *falta de
energia* / *bateria < 20 %* / *energia voltou* and feeds the globalnet nobreak card.
When the battery runs out the whole rack goes dark (Pi, bnu-proxmox, router — seen
05/12/2026); the *energia voltou* then says when it went off and for how long
(`dark_from`/`dark_to` on the episode).
Read the UPS through its API, not the port:

- `curl -s http://bnu-raspberrypi:8795/api/status`: live reading and state
- `curl -s http://bnu-raspberrypi:8795/api/stats`: *ativações* and recent episodes and
  messages
- `curl -s -X POST http://bnu-raspberrypi:8795/api/test`: one test message to Casa
  SmokeTests

To read the raw port (`python3 sms_serial.py --raw`, sends only `Q`/`I`/`F`), stop the
container first. The UPS's SMS "UPS Wi-Fi" module (`10.1.1.159`, LAN-only web UI) still
answers, but its credentials are unknown (`admin`/`admin` is refused). Don't probe it for
SNMP/Modbus/NUT: only HTTP is open. It holds the UPS's own event log (*Eventos*,
`/protect/eventos.htm`; every `/protect/*` page answers 302 to the login without a
session, checked 2026-11-23), which the serial protocol does not offer: ups-monitor
only sees what a poll catches. Code, protocol and deploy:
`scripts/raspberry-pi/bnu-raspberrypi/docker/ups-monitor/README.md`. Runbook: globalnet
`docs/runbooks/ups-monitor.md`.

### ara UPS (nobreak) — EcoFlow RIVER 3 Plus, read through ups-monitor on ara-raspberrypi2 (found 2026-11-24)

The canteiro nobreak is an **EcoFlow RIVER 3 Plus** (286 Wh) whose USB port is plugged
into **ara-raspberrypi2** since 2026-11-24. It enumerates as `3746:ffff`
"EF-UPS-RIVER 3 Plus": a HID Power Device plus a CDC-ACM port (`/dev/ttyACM0`, unused).
The kernel rejects its HID report descriptor, so there is **no `/dev/hidraw`**, and
Debian 13's NUT (2.8.1) has no EcoFlow subdriver: don't try `usbhid-ups`. The
**`ups-monitor` container** reads it from usbfs with HID `GET_REPORT` only, WhatsApps
Casa Céu Azul on *falta de energia* / *bateria < 20 %* / *energia voltou* (`MODE=live`
since 2026-11-24) and exposes the same API as the bnu one:

- `curl -s "http://ara-raspberrypi2:8796/antena?hours=24"`: what the Starlink antenna said minute by minute
  (loss, latency, uptime) and its outage / restart events — served by `canteiro-relay-vigia` (systemd on the Pi,
  read-only, since 2026-11-28); `/estado` = the watchdog's state file. Consumer: canteiro-painel on bnu.
- `curl -s http://ara-raspberrypi2:8795/api/status`: live reading and state (battery %,
  runtime, AC present; this station reports no input voltage, load or temperature)
- `curl -s http://ara-raspberrypi2:8795/api/stats`: *ativações* and recent episodes and
  messages
- `curl -s -X POST http://ara-raspberrypi2:8795/api/test`: one test message to Casa
  SmokeTests

To read the raw reports (`python3 ecoflow_hid.py --raw` in `~/ups-monitor/`), stop the
container first: the HID interface has one owner. Code, reports and deploy:
`scripts/raspberry-pi/ara-raspberrypi/docker/ups-monitor/README.md`. Runbook: globalnet
`docs/runbooks/ups-monitor.md`.

### Was a site down? — the other sites saw it (netoverview peer watch, since 2026-12-05)

A site's own Pi cannot log a period when it was off: its netoverview WAN probe
calls that time *unmonitored*. Every Pi's netoverview also pings the **other
sites' Pis over the tailnet** every 10 s and keeps the transitions:

- `curl -s http://<site>-raspberrypi:5000/api/peers?hours=24` (ara:
  `ara-raspberrypi2`) → per peer `state`, `since`, `rtt_ms`, `outages[]`,
  `down_s`, `unmonitored_s`, plus `wan_is_up` of the watcher itself.
- A site that **every** watcher lost at the same time was dark (power, internet
  or Pi); one watcher that lost everyone had its own problem. Ask at least two
  watchers outside the site in question (for bnu: mia and bg).
- globalnet does that cross-check for the dashboard and the back-online message
  (`/api/site-dark`).

### ARA (home build — dashboard site `home: true`, still not in devtool.py)

`ara-raspberrypi2` is a tailnet node (the "computadorzinho" in the canteiro
shed): reach it with plain `ssh eduardocenci@ara-raspberrypi2`.

**"Connected" but dark — the dead Wi-Fi link (20–21/12/2026, 27 h).** The obra went offline at
03:14 while the Starlink app listed `ara-raspberrypi2` as connected and the Pi never rebooted: on
the 2.4 GHz BSSID it rejoined after the router's nightly restart, only ping and DHCP got through —
no TCP or UDP to the router, the cameras or the internet. A "Reboot Router" from the app did
nothing on the Pi; the next nightly router restart healed it. Signature: every watcher loses it,
the app shows it connected, no photos reach Drive. Since 2026-12-21 **`wifi-guard`** (systemd timer,
2 min) tests TCP to the router and the internet and re-associates after ~6 min of silence; its
record survives reboots: `ssh eduardocenci@ara-raspberrypi2 'sudo wifi-guard --check; tail
/var/lib/wifi-guard/eventos.jsonl'`. Details: `scripts/raspberry-pi/ara-raspberrypi/wifi-guard/`.
Its journal is in RAM: read it over SSH before anyone power-cycles the Pi. SSH by **name** — the
`100.65.218.33` IP is not in the known_hosts of `bnu-proxmox-linux`.

**canteiro-forwarder (since 2026-12-20).** The bnu consumers reach the canteiro Pi
through haproxy on `bnu-raspberrypi` (`:15000` netoverview, `127.0.0.1:18554` streams,
`:18795` nobreak, `:18796` antenna; who answers: `http://bnu-raspberrypi:18404/stats`),
which uses `ara-raspberrypi2` or, when it is down, the standby. Table:
`scripts/raspberry-pi/bnu-raspberrypi/docker/canteiro-forwarder/README.md`.

**Replacement unit since 2026-09-28.** The original `ara-raspberrypi`
(`100.66.255.82`) went offline around 2026-09-21 and was declared dead, wrongly: its hardware
tested healthy on 2026-12-20, and a restart had left its Wi-Fi profiles with 0 bytes. It
is now the **spare** (Pi reserva): dormant while the main one works
(`ssh eduardocenci@ara-raspberrypi "sudo ara-standby --check"`; password login
`RASPBERRYPI_PW` works there; folders `standby/`, `wifi-guard/`, `cable-rescue/` under
`scripts/raspberry-pi/ara-raspberrypi/`). Until it goes to the obra it is at bnu, on the
Wi-Fi `CENCI`. The successor joined as its own
node, **`ara-raspberrypi2` (`100.65.218.33`)**, and every consumer was
repointed the same day (since 2026-12-20 they go through canteiro-forwarder instead):
- bnu go2rtc (since 2026-10-29 only `canteiro-sub`, plus `canteiro-alt-sub`
  since 2026-11-04; the two main streams, `canteiro` and — since 2026-11-14 —
  `canteiro-alt`, are pulled by bnu `canteiro-hls`, see below);
- the bnu canteiro-jobs env: `ARA_NTO_URL` and the watchdog's `ARA_HOST`;
- globalnet `ARA_STARLINK_GRPC`, `architecture.yaml` and `app.py`;
- HA `frigate_whatsapp.py`.

**Shed power cuts (seen 2026-10-27 ~18:27 and 2026-10-28 ~07:21).** The
Pi's journal is **volatile** (`/var/log/journal` exists but is empty,
`journalctl --list-boots` lists only the current boot), so a reboot leaves
no trace on the Pi beyond `uptime -s`. Signature in the container logs: an
rclone `NOTICE: Time may be set wrong - time from "oauth2.googleapis.com"
is -Nm… different` right after the restart (fake-hwclock restores the last
hourly save, so the clock is minutes behind until NTP corrects it — the
`canteiro-timelapse-clock-resync` unit then restarts the container). To tell
a power cut from a Pi crash, read the Starlink dish and router uptimes
through the relays, from the bnu vigia container (it has `grpcurl`):
`docker exec canteiro-vigia grpcurl -plaintext -max-time 15 -d
'{"get_status":{}}' ara-raspberrypi2:9200 SpaceX.API.Device.Device/Handle |
grep uptimeS` (dish; `:9000` = router) — Pi, dish and router with the same
uptime = the whole shed lost power (both dates above). A cut inside a
sunrise/sunset sequence used to kill the day's photos and the next day's
Dia de Trabalho grid; since 2026-10-29 the `canteiro-timelapse` container
resumes the sequence on restart and the bnu grid falls back to an earlier
baseline (see `scripts/raspberry-pi/ara-raspberrypi/timelapse/README.md`).

**Nothing moves the camera any more (2026-11-14, decisão Eduardo).** The two
lenses were re-aimed to give an "almost 180°" view side by side — fixed lens
(channel 2, relay `canteiro-alt`) looking left to the street, PT lens
(channel 1, relay `canteiro`) parked at its rest position looking right —
and the mosaic `[fixed | PT]` is the view everywhere (timelapse folders
`lentefixa` + `posicao1`, the bnu 2×2 before/after grids, `/live`, the TV).
`timelapse-capture` sends no PTZ command; only the firmware's auto-tracking
moves the PT lens (back to rest ~1 min after losing the target), and
`canteiro-ptz` is a manual tool (a manual move changes the mosaic's right
half and is not undone by the firmware). History: until 2026-11-13 the
timelapse walked the PT lens through `posicao2`/`posicao3` in every solar
window, and the camera dropped its RTSP stream at the start of most of
those excursions (relay log `[path canteiro] [RTSP source] EOF`, reopened
5 s later with a new RTP timestamp base). Until 2026-10-29 that timestamp
jump crash-looped the `/live` HLS muxer behind go2rtc (1–3 `🔧 Auto-heal do
/live` pairs per sequence in Casa SmokeTests); since then the single puller
of the mains at bnu is `canteiro-hls` (mediamtx, `alwaysAvailable` with a
"sem sinal" card) and go2rtc reads it from `127.0.0.1:8555` — that design
stays, it also covers camera/Starlink dropouts. Do **not** add a second
reader of either main stream from bnu: 1.4 Mbps per copy, and two copies of
one main stalled the Starlink upload on 2026-08-26. Details:
`scripts/raspberry-pi/bnu-raspberrypi/docker/canteiro-hls/README.md`.

**The live mosaic is a systemd unit in the bnu Frigate LXC 105**
(`canteiro-mosaico.service` + `/usr/local/bin/canteiro-mosaico.sh`, since
2026-11-14): ffmpeg/VAAPI reads both mains from Frigate's own go2rtc and
publishes H.264 2560×720 to `canteiro-hls` on bnu-raspberrypi
(`rtsp://10.1.1.123:8555/mosaico` — that RTSP listener is LAN-exposed for
this; publish allowed only from localhost and from `10.1.1.160` on path
`mosaico`). Reach it through the Proxmox host:
Since 2026-11-15 the TV output `mosaico-tv` is 1920×1080: mosaic + the data band of `canteiro-painel`
(bnu-raspberrypi `:8557`, `/painel.png` only for `127.0.0.1` and `10.1.1.160`; `/health` open; tailnet:
`https://bnu-raspberrypi…ts.net/painel/painel.png`). The composer exits by itself when its two publisher
connections to mediamtx are gone for 30 s (it used to stay alive publishing nothing).
Same LXC, since 2026-11-14: `canteiro-clipe.service` — 60 min rolling buffer of the mosaic +
`http://10.1.1.160:8556/clip.mp4?start=&end=` (LAN, only `10.1.1.123`), consumed by `canteiro-vigia`.
`python scripts/devtool.py run bnu-proxmox "pct exec 105 -- systemctl status canteiro-mosaico"`
(logs: `… "pct exec 105 -- journalctl -u canteiro-mosaico -n 30 --no-pager"`;
rollback: `systemctl disable --now canteiro-mosaico`). Consumers:
`https://<bnu-pi-fqdn>.ts.net/live` (plays `/hls/mosaico`; `?src=canteiro`
or `?src=canteiro-fixa` = one lens alone) and
**bnu has two TVs for it (since 2026-12-13):** `script.canteiro_na_tv` / `script.canteiro_na_tv_parar` = the **office** 55" Neo QLED (Cast, HLS below) and `script.canteiro_na_tv_sala` / `script.canteiro_na_tv_sala_parar` = the **living-room** 60" AU8000 (`media_player.samsung_au8000_60_tv`, DLNA — no Cast receiver; it plays only go2rtc's MPEG-TS `http://10.1.1.123:1984/api/stream.ts?src=canteiro_mosaico_tv`, content type `video/mp2t`; MP4 drops to idle in 5 s and HLS answers HTTP 500). Repo copy: `scripts/proxmox/homeassistant/bnu-homeassistant/canteiro_na_tv.scripts.yaml`. `http://10.1.1.123:8888/mosaico-tv/index.m3u8?cookieCheck=1` (bnu TV cast, HLS — the
same mosaic at 1920x540, path `mosaico-tv`: the Neo QLED's Cast receiver refuses
the 2560 px wide one and rebuffers on the progressive `stream.mp4?src=canteiro_mosaico_tv`,
which bg still uses; **mia casts the same HLS** through `mia-proxmox` `canteiro-tv-proxy.socket` —
`http://192.168.2.20:8888/mosaico-tv/index.m3u8?cookieCheck=1`, mia HA `script.canteiro_na_tv` /
`script.canteiro_na_tv_parar`, since 2026-11-28 — and, for the **Apple TV**, mia HA `camera.canteiro`
(`rtsp://192.168.2.20:8555/mosaico-tv` through `canteiro-rtsp-proxy.socket`) exposed as the HomeKit
accessory "Canteiro ARA (HomeKit)"; see `scripts/proxmox/mia-proxmox/README.md`;
`/api/frame.jpeg?src=canteiro_mosaico` for a still — the HEVC
`src=canteiro` frame endpoint was answering HTTP 500). Details:
`scripts/proxmox/frigate/bnu-frigate/README.md`.
**A NUL line in a json-file log blinds every forward read of it**, on any
Pi that loses power or is hard-reset: `docker logs`, `docker logs --since …`
and the Engine API `GET /containers/<name>/logs?since=…` stop at the first
NUL-filled line (often silently returning nothing), while a small
`--tail N` reads backwards from the end and works. Checked 2026-10-29 on
the ara relay: 3 NUL lines (lines 7444, 12140, 74277 — the shed power
cuts), forward reads stop at 2026-10-09 14:46, `--since 10m` → 0 lines,
`--tail 50` → 50. On bnu, `docker logs canteiro-hls` had the same symptom
from 2026-09-03 to 2026-10-29 (86 MB file still growing; the recreate of
that day deleted it, so the NULs could not be confirmed). The
canteiro-watchdog's crash counter reads that API with `since=`, so it was
blind all that time; its heals came from the playlist test only. For
history, `sudo grep -a` the file `/var/lib/docker/containers/<id>/<id>-json.log`
(`<id>` from `docker inspect -f '{{.Id}}' <name>`); test a log with
`sudo grep -a -c -P '\x00' <file>`. Recreating the container
(`docker compose up -d --force-recreate`) starts a clean file.
`docker logs go2rtc` on bnu reads normally.

It was staged on the mia LAN (`ara-raspberrypi2.local` over mDNS there).
- **SSH is key only.** Imager's public-key mode writes
  `/etc/ssh/sshd_config.d/50-cloud-init.conf` = `PasswordAuthentication
  no`, so the COMMON `RASPBERRYPI_PW` works for local/console login and
  sudo, but not over SSH. Sudo is NOPASSWD.
- **VNC (human) works** since 2026-09-30: `wayvnc` on `:5900` (enabled via
  `raspi-config nonint do_vnc 0`), attached to the autologin `rpd-labwc`
  desktop. RealVNC Viewer → `ara-raspberrypi2`, user `eduardocenci` +
  `RASPBERRYPI_PW` (PAM, so the password works here though not over SSH).
- **Patched 2026-09-30** (85 pkgs, Debian 13.7 + RPi stable, rebooted clean).
  Held for wave 2 (≥ 2026-10-14): `docker-ce*` 29.8.2 and `rpi-eeprom`
  (bootloader flash). `smartmontools` + `openipmi` disabled — no SMART on an
  SD card, no IPMI on a Pi; they only ever showed as failed units.
- **The containers start only on the ara LAN**
  (`scripts/raspberry-pi/ara-raspberrypi/site-gate/`). `sudo ara-site-gate
  --check` shows the decision.
- **Hostname filters match both units.** The presence report's
  `EXCLUDE_HOSTNAMES`, HA's `ARA_FIXED_HOSTS` and the diário's `startswith`
  match on the `ara-raspberrypi` prefix, so the Pi's own row is excluded
  either way.

`devtool.py` does **not** know ara — `devtool.py lan` cannot hop
here; hop manually through the Pi for the ara LAN-only devices. The Pi runs
the standard netoverview container (since 2026-08-26): what is on the house
LAN is visible at `http://ara-raspberrypi2:5000` without SSH. Same day, ara
became a **dashboard site** in `globalnet/architecture.yaml` (`home: true` —
nodes `ara_rpi`/`ara_nto`, camera + Starlink router via `netoverview_probe`;
audited by `make fleet`), and the ara netoverview's `/api/presence` feeds
the daily 20:00 obra-presence WhatsApp report (`canteiro-presenca` container
on bnu-raspberrypi). `/api/presence?from=<ISO UTC>&to=<ISO UTC>` accepts **short windows** (5 min) — slice the day to pin a device's join/leave minute; `/api/events` only returns the last 10 rows, the full `device_events` table is in the container's SQLite (`docker exec -i netoverview python3 -`). **Plain `ssh eduardocenci@ara-raspberrypi` hung twice on 2026-09-08** (BatchMode, no banner within 90 s) while HTTP `:5000` answered instantly — prefer the APIs, and treat a hang as the Starlink path, not a key problem (plain `ssh` with `-o BatchMode=yes -o ConnectTimeout=25` answered in ~1 s all through 2026-09-10). **`docker logs` on `canteiro-relay` is half-broken (seen 2026-09-10)**: its json-file log (`/var/lib/docker/containers/<id>/<id>-json.log`, ~6.7 MB) carries a NUL byte from a shed power cut, so `docker logs --since …` silently returns **nothing** and a full/large-`--tail` read stops at 2026-08-30 15:45 — only a small `--tail N` (≤ a few hundred) reads the current end. For history, grep the raw file as root: `ID=$(docker inspect -f '{{.Id}}' canteiro-relay); sudo grep -a "no route to host" /var/lib/docker/containers/$ID/$ID-json.log` (`sudo -n` is passwordless on ara; timestamps are UTC). That is also where camera dropouts show: `[path canteiro] [RTSP source] dial tcp 192.168.1.56:554: connect: no route to host` = the camera left the LAN (ARP failure, ~40 s at a time, several times a day since 2026-08-31) — a `canteiro-timelapse` grab that lands on one fails with `DESCRIBE failed: 404` (relay has no source); the ffmpeg `Non full-range YUV` / `Could not open encoder before EOF` lines that can precede it are a side effect of the stream ending before a keyframe, not an encoder problem. `docker logs --since` works normally on the other ara containers. Who-was-there questions: cross netoverview presence with the condfy-bridge gate tags (LXC 101, `/data/condfy.db`) and the Frigate recordings above (visitor devices are the ones never seen before; Ênio Faqueti = `192.168.1.109`, own gate tag; Jorge Cenci = `192.168.1.213` / `22:17:94:50:d1:b3`, nickname `iPhone (Jorge)`, NO gate tag of his own — confirmed by Eduardo 2026-09-16, iOS private MAC so it may rotate). Naming a device by hand: `POST http://ara-raspberrypi2:5000/api/nickname` with JSON `{"mac":"<mac>","nickname":"<name>"}` (persists in the container's SQLite; `starlink-names` never overwrites it):

| ARA LAN-only device | Address | What it is |
|---|---|---|
| Intelbras iM9+ Full Color camera | `192.168.1.56` | dual-lens canteiro camera — RTSP `:554` (Digest, `admin` + `ARA_CANTEIRO_CAM_KEY`), ONVIF/CGI `:80`, relayed to the tailnet by the `canteiro-relay` container on the Pi (`rtsp://ara-raspberrypi2:8554/canteiro`). Each lens also has a 640×480 H264 substream (`subtype=1`; channel 1's is relayed as `canteiro-sub` — the bnu Frigate detect feed since 2026-08-26; channel 2's as `canteiro-alt-sub` → bnu go2rtc `canteiro_fixa_sub` → **Frigate camera `canteiro_fixa`** (detect 5 fps, since 2026-11-04 — the FIXED lens, aimed at the path vehicles take in; re-aimed 2026-11-14 to look left to the street, the left half of the live mosaic; its HEVC main, relayed as `canteiro-alt` → bnu `canteiro-hls` path `canteiro-fixa` → bnu go2rtc `canteiro_fixa`, is that camera's **record** feed since 2026-11-05 — the second 24/7 main stream over the uplink, see "Canteiro uplink" below). No third stream (`subtype=2` → 404, probed 2026-11-04); ONVIF `GetVideoEncoderConfigurationOptions` caps the substreams at 640×480 and lists 1280×720/1920×1080/2304×1296 for the mains (`BitrateLimit` 1280 kbps), so a higher-res fixed feed means the main stream, not a bigger substream. ONVIF **events work** (PullPoint, probed 2026-08-26): topics are motion/tamper/scene-change only — **no person/vehicle classification locally** (that stays in the Imou cloud/Mibo app; CGI remains 401) |
| Intelbras iM9 camera 2 (since 2026-11-28) | `192.168.1.106` (DHCP, no reservation yet — it was `.108` on 2026-11-24) | second dual-lens canteiro camera — same interfaces as the first (RTSP `:554` Digest, ONVIF `:80`), `admin` + `ARA_CANTEIRO_CAM2_KEY`. **The key is the one set in the Mibo app, not the "security code" on the sticker** (401); about ten refused logins lock the camera (403) for a while — test a key with ONE connection, never a loop. ONVIF encoder settings go through **Media2** (`/onvif/media2_service`; tokens `VideoEncoder000` = PT main, `VideoEncoder100` = fixed main) — Media1 describes the HEVC mains as H264 and must not be written to. Relayed by `canteiro-relay` as `rtsp://ara-raspberrypi2:8554/canteiro2` (PT), `canteiro2-alt` (fixed) and their `-sub` twins. **PTZ presets: Dahua RPC2, not ONVIF** (probed 2026-12-03 — the iM9 is a Dahua OEM, protocol DH-SD1): `POST /RPC2_Login` `global.login` (md5 challenge) → `ptz.factory.instance {channel:0}` → `ptz.start {code: SetPreset/GotoPreset, arg2: n}` stores/recalls presets 1–25 in the camera (preset 1 = the PT lens's home since 2026-12-03, used by `canteiro-ptz-preset` behind `canteiro-ptz2-guard`). No position readback anywhere (RPC2 has no getStatus; CGI `getStatus`/`getPresets` → 400; ONVIF `GetStatus` is a fake constant). **Do every RPC2 call in ONE login session**: ~15 logins in 10 min (one per call) made the camera refuse logins (`random` empty in the challenge) for ~30 min on 2026-12-03 — video kept flowing. **Read the refusal's `error.code`** (a first-step `global.login` with an empty password costs no password attempt): **486 "Busy Here" is not a password lock** — on 2026-12-14 the camera answered it to every RPC2 login from 09:20 until it was **restarted from the Mibo app** (20:40), after the framing service's preset returns + moves (19 guard commands in 10 min); ONVIF moves and existing RPC2 sessions kept working, and preset 1 survived the restart. A normal first step answers `268632079 "login challenge"` with a `random` |
| Starlink router | `192.168.1.1` | house LAN gateway (DHCP for the whole `192.168.1.0/24`). **Local gRPC API works** (`192.168.1.1:9000`, reflection on): `grpcurl -plaintext -d '{"wifi_get_clients":{}}' 192.168.1.1:9000 SpaceX.API.Device.Device/Handle` → associated clients with **name+MAC+IP** (what the app shows; `wifi_set_client_given_name` also exists). No local roster of DISCONNECTED clients (that list lives in the Starlink cloud — probed 2026-08-26). `grpcurl` v1.9.1 installed at `/usr/local/bin` on the Pi; the `starlink-names` container syncs these names into netoverview nicknames every 5 min. **Relayed onto the tailnet as `ara-raspberrypi2:9000`** by the `router-proxy` socat container (since 2026-10-22, twin of `starlink-proxy`): every `CLIENT` entry carries **`associatedTimeS`** (seconds since it joined the Wi-Fi, firmware apiVersion 132), so `now − associatedTimeS` pins the second a phone connected — the signal `canteiro-vigia` on bnu-raspberrypi uses to arm itself (Wi-Fi empty of people) and to judge each detection; the 5-min netoverview ARP scan is only its fallback |
| Starlink dish | `192.168.100.1` | behind the router (any LAN client reaches it). **Local gRPC API works** (`192.168.100.1:9200`, plaintext, no auth, reflection on — probed 2026-08-30): `get_status` = instantaneous down/uplink throughput, pop latency, obstruction, alerts; `get_history` = 900 s of 1 Hz ring buffers (throughput, latency, drop rate, **`powerIn` watts**) + outage event log. **Relayed onto the tailnet as `ara-raspberrypi2:9200`** by the `starlink-proxy` socat container (since 2026-08-30) — globalnet reads the ARA live WAN ▼▲ + dish ⚡ from it. Same `Device/Handle` service as the router, different RPCs |

> **Presence-report phantom (learned 2026-08-31, FIXED same day):** a
> `docker build`/first run on the Pi briefly attaches a container to Docker's
> default bridge — docker0 comes UP and netoverview logged `172.17.0.1` +
> `172.17.0.2` (random MAC → the 20:00 WhatsApp report rendered it
> `aparelho …<mac-suffix>`, e.g. `…c4:b4:79` on 31/08) for one 5-min scan
> cycle, then both vanished. Any `172.17.0.x` row is the Pi's own Docker,
> never a person on site — all production containers are `network_mode: host`.
> Fixed at the root in netoverview `d7f312a` (IPv4 scan now skips
> docker0/veth/br-*/VPN interfaces, all sites) plus a `LAN_CIDR`
> (192.168.1.0/24) filter in canteiro-presenca.py as defense in depth; the
> ghost rows were deleted from the ara netoverview DB (`devices` +
> `device_events`, via `docker exec -i netoverview python3 -` + sqlite3 —
> the `DELETE /api/device/<ip>` endpoint leaves events behind). Same pair
> wiped from the bnu DB (29/08 canteiro-jobs build blip); bg/fln were
> clean; mia was offline 31/08 — if its dashboard ever shows `172.17.0.x`,
> delete the rows the same way.

#### Canteiro uplink — what it really carries and how to measure it (2026-11-05)

Everything the obra sends to bnu rides **Tailscale via DERP São Paulo**: `tailscale
ping bnu-raspberrypi` from ara (and the reverse) ends in "direct connection not
established" although both `tailscale netcheck`s say UDP ok, `MappingVariesByDestIP:
false`, no PortMapping (no UPnP on either router). So the camera streams are TCP
(RTSP) inside WireGuard inside the DERP TCP/TLS connection, over Starlink — stalls
of a few seconds are normal (~2 EOF/online pairs per hour in `docker logs
canteiro-hls` on bnu, 0.8–2.2 % TCP retransmits on the relay's reader sockets) and
the relay used to discard frames on them ("reader is too slow" — 224 lines on
2026-11-04 with ONE main stream, peaks at 05h and 12h UTC; `writeQueueSize: 2048`
since 2026-11-05 rides out ~13 s). Measured 2026-11-05 ~00:00 BRT, streams running:

| What | How | Result |
|---|---|---|
| Dish raw upload | on ara: `head -c 60000000 /dev/urandom > /tmp/up.bin; curl -s -o /dev/null --max-time 12 -w '%{speed_upload}' -T /tmp/up.bin https://speed.cloudflare.com/__up` | 0.99 MB/s ≈ **8 Mbps** on top of the streams |
| Path to bnu (DERP) | sink on bnu `python3 /tmp/listener.py` (accept + count bytes on :5299), 10 s `socket.send` loop from ara | **3.4–3.7 Mbps** spare on top of the 1.9 Mbps the streams used |
| Per-reader TCP health | on ara: `ss -tin state established '( sport = :8554 )'` (rtt, `retrans:x/total`, `unacked`, `cwnd`, `delivery_rate`) | rtt 50–55 ms, retrans 0.8–2.2 % |
| Dish telemetry | `grpcurl -plaintext -d '{"get_status":{}}' localhost:9200 SpaceX.API.Device.Device/Handle` (`uplinkThroughputBps`, `popPingLatencyMs`, `popPingDropRate`, `alerts` — `lowerSignalThanPredicted` has been on); `get_history` = 900 s of 1 Hz ring buffers | uplink 1–6 Mbps samples, ping 20–37 ms, drop 0 |
| Stream bitrates | bnu: `curl -s http://127.0.0.1:1984/api/streams` twice, Δ`bytes_recv` per producer | PT main 1.28, fixed main 1.40, subs 0.16–0.17 Mbps |
| Continuous sampler | ara `~/uplink-monitor/uplink_monitor.py` (nohup, 10 s rows → `uplink.csv`: dish up/down/ping/drop/alerts, `tailscale0`/`wlan0` Mbps, load, relay discards since last row, per-reader rtt/retrans/unacked); `uplink_report.py <csv> <split ISO UTC>` = before/after stats | tunnel 1.9 → 3.2 Mbps mean (p95 3.8) in the first hour after the second main (03:03 UTC), 0 relay discards; 13 unstable min after the restarts, then clean |

Levers, in order, if two mains prove too much for the DERP path: a direct tailnet path
(fixed `tailscaled --port` on bnu-raspberrypi + UDP port-forward on the bnu router —
the dish has ~2× the headroom the DERP path shows); lower the fixed lens' main
bitrate via ONVIF (`SetVideoEncoderConfiguration`, both channels sit at the 1280 kbps
cap); a Starlink plan with more **upload** (download is irrelevant: 0.3 Mbps used).
`speed.cloudflare.com` and the TCP sink test saturate the uplink for ~10 s — run
them at night.

### BG site specifics (learned 2026-10-29)

- **bg HA can hang in `NOT_RUNNING` after a boot** waiting for the `smlight` integration
  (SLZB-06 over Wi-Fi, slow web API) — seen 23/12/2026 for 20+ min; automations (incl. the
  modem religamento) do not run meanwhile. Check `devtool.py ha bg GET /api/config` → `state`;
  the system log says `Waiting for integrations to complete setup: smlight`.
- **Daikin Reiri for Home (ar-condicionado) at `10.1.3.70`** (learned 2026-12-23): port 80
  serves only the web app; control is a local WebSocket `ws://10.1.3.70:52001/` with an RSA →
  AES-128-CBC handshake and a login (`.env` `BG_REIRI_HOST/_LOGIN/_PW`, Admin account).
  bg HA uses it through `custom_components/reiri`. The comfort band is NOT the unit setpoint
  (18 °C = full cooling, 24 °C = full heating) but four **interlock** programs (intertravamento,
  rt > 21.2 on / < 21.0 off). **Frozen as config v1** (decisão Eduardo 23/12/2026, `config_v1.json`):
  HA refuses band/setpoint changes; automations only switch the mode of
  `climate.ar_condicionado_1_00_termostato`.
  To read it without HA, run the read-only probe
  `scripts/proxmox/homeassistant/bg-homeassistant/tools/reiri_probe.py` **on bg-proxmox**
  (it has python3 + `cryptography`; this machine cannot reach the bg LAN directly). Protocol:
  `custom_components/reiri/protocol.py`.
- **bg-proxmox is the bg LAN's door to the tailnet** (`10.1.3.20`
  static since the UDR cutover of 22/12/2026, before `192.168.0.120`; firewall off): bg HA and the TV cannot originate to the tailnet,
  so bg-proxmox re-serves bnu services on its LAN IP — `waha-proxy.service`
  (socat `:3001` → bnu WAHA) and `canteiro-tv-proxy.socket`
  (`systemd-socket-proxyd` `:1984` → bnu-raspberrypi go2rtc). Unit files and
  deploy steps: `scripts/proxmox/bg-proxmox/`.
- **Living-room TV** = Samsung QN50Q7FAAGXZD (2025 Tizen, Wi-Fi, MAC
  `28:07:08:02:db:c1`) at fixed `10.1.3.80` on the UDR (before 22/12/2026:
  `192.168.0.111`, `scripts/unifi/bg-udr/`).
  Identify it with `devtool.py run bg-proxmox "curl -s
  http://10.1.3.80:8001/api/v2/"` (`modelName`, `PowerState`). It has a
  **native Google Cast receiver** (`:8008/:8009`, HA
  `media_player.50_qled`, cast model "Q70F"); the samsungtv entity is
  `media_player.tv_sala_qn50q7faagxzd`, DLNA `media_player.50_qled_2`.
- **Cast "timed out after 30 s" on a Samsung = a pending on-screen
  authorization**, not a network problem. The receiver answers `LAUNCH` with
  `LAUNCH_STATUS: USER_PENDING_AUTHORIZATION` and waits for someone to press
  *Permitir/Allow* with the remote (once per sender; HA's cast integration is
  one sender). HA only logs `CastMediaPlayerEntity._quick_play Failed …
  timed out`. To see the real status, run pychromecast inside the HA Core
  container through the guest agent — pipe a script on stdin (`docker cp`
  into the container did not work):
  `echo <base64> | base64 -d | docker exec -i homeassistant python3 -` via
  `devtool.py guest bg 100 "…"`, with `pychromecast.socket_client` logging at
  DEBUG and `cast.start_app("CC1AD845")`. Do not answer the prompt blind with
  `remote.send_command` — landing on *Negar* puts HA on the TV's block list
  (Settings → Connection → Device Connection Manager).
- **HA webhook bookmarks use the full MagicDNS name over plain http**
  (`http://bg-homeassistant.woodpecker-shark.ts.net:8123/api/webhook/<id>`)
  so the link says which device it talks to (decisão Eduardo 2026-10-29).
  bg HA has no `tailscale serve` (`:443` refused), but desktop Chrome loads
  `http://…ts.net:8123` without upgrading it to https (checked 2026-10-29),
  so the HSTS problem described in the bnu go2rtc README does not hit it;
  iPhone Safari not tested yet.
- **Finding a webhook id in the HA UI:** Automações → the automation → the
  *Webhook* trigger card under *Quando* shows *ID do webhook* with a copy
  button (or ⋮ → *Editar em YAML* → `webhook_id`).
- Bare `curl` from this machine to a tailnet host is refused by the
  permission rules — reach the HTTP APIs through `devtool.py run <host>
  "curl -s http://127.0.0.1:…"`.

### MIA site specifics (learned 2026-08-26 as PLY; site renamed 2026-08-31)

**mia LXC 102 (docker, stack senior) — memória 4096 MB since 2026-11-28** (was 3072 MB; swap 1024 MB
unchanged; `pct set 102 --memory 4096`, decisão Eduardo). At 3072 MB the container sat at its
limit with swap full (`mcp_server.py` ≈ 1,4 GB, `agente.py` ≈ 0,8 GB) and thrashed: host load ≈ 65,
`dpkg`/`fsync` stalled for minutes, SSH resets. Check with
`devtool.py run mia-proxmox "cat /sys/fs/cgroup/lxc/102/memory.pressure"` (`full avg10` near 0 = healthy).

**⚠ mia-proxmox Tailscale DNS (`100.100.100.100`) was not answering on 2026-11-28** — `apt-get` and any
name lookup on the host time out. Not fixed. Workaround used: resolve via the router
(`dig +short <name> @192.168.2.1`) and `curl --resolve`.

- **mia is the former ply** (rack migrated Plymouth → Miami, renamed 2026-08-31).
  The `<site>-*` tailnet names at this site are **admin-console name pins**, not
  OS hostnames (OS hostnames are generic: `desktop`, `raspberrypi`,
  `NAS_DS918plus`, `glkvm`, `DESKTOP-82PM8U0`) — renaming was done in the
  Tailscale admin console, plus `tailscale set --hostname mia-*` on each device
  so the advertised hostname matches. **Exception: mia-proxmox's OS/PVE node
  name is still `ply-proxmox`** (its tailnet name was never pinned, so the CLI
  rename flipped MagicDNS instantly; the /etc/pve node rename was deliberately
  deferred — cosmetic in the PVE UI only, procedure in
  `updateCycles/20260831_ply-to-mia-rename.md`).

- **mia LAN is `192.168.2.0/24` since the 2026-09-04 IP-plan cutover** (was
  `192.168.0.0/24`): UCG Max `.1`, mia-proxmox `.20` (static), HA VM `.21`,
  win11 `.22`, Pi `.10`, glkvm `.11`, SLZB-06 `.12`, NAS `.15`, mia-desktop
  wired `.30` — every permanent device has a UCG DHCP reservation in its block,
  see *Fleet IP plan* below. The desktop reaches every rack device directly.
  The ISP side behind the UCG is still `192.168.1.0/24` (`192.168.1.1` answers
  HTTP; routed via `.2.1`).
- **Switching the mia minipc (mia-proxmox) off and on remotely — Wake-on-LAN
  from mia-raspberrypi (verified 2026-12-07; ligar / desligar / religar o
  minipc à distância).**
  - **Off:** `python scripts/devtool.py run mia-proxmox "setsid nohup sh -c 'sleep 5; systemctl poweroff' >/dev/null 2>&1 </dev/null &"`.
    Takes HA (VM 100), `mia-proxmox-docker` (senior + registry) and the runner
    down with it; all three have `onboot: 1` and come back by themselves.
  - **On:** `python scripts/devtool.py run mia-raspberrypi "python3 ~/wol.py"` —
    magic packet to `b0:41:6f:07:e3:42` (nic0, Realtek r8169) via
    `192.168.2.255` (repo: `scripts/raspberry-pi/mia-raspberrypi/wol.py`,
    stdlib only). The Pi is on its own outlet (Tapo strip outlet 5, with its monitor) and stays up.
    WoL is armed by `wol-nic0.service` on the host
    (`scripts/proxmox/mia-proxmox/systemd/`); the BIOS needs nothing extra.
  - **Proof it was a real cold start, not a self-restart:** poweroff 00:08:49Z,
    journal of the old boot ends 00:09:42Z; the Pi pinged `.20` every 5 s and saw
    **DOWN without a single UP from 00:09:48Z to 00:17:44Z (~8 min, ARP
    `FAILED`)**; magic packet 00:17:12Z → new kernel up 00:17:30Z (new
    `boot_id`) → ping UP 00:17:49Z, guests and the proxy sockets `active`.
    Expect ~1 min from poweroff to dark, ~40 s from packet to ping and ~2 min
    until Home Assistant is back — full timeline per guest/service in
    `scripts/proxmox/mia-proxmox/README.md` → *Typical timeline*.
    **Part of the power-outage (falta de energia) automation since 2026-12-06:**
    `rack-power` on the Pi powers the minipc off at 10 min on battery and wakes it
    when the grid returns.
  - **The mia NAS too** (verified 2026-12-07): off with `synopoweroff` after
    stopping the VMM guest VMwindows (~3 min 10 s in all), on with
    `python3 ~/wol.py nas` on the Pi (ping +2 min 27 s, DSM +2 min 48 s,
    VMwindows back by itself +7 min 36 s). Unlike the minipc, the NAS IS a
    NUT client of the Pi's `nut-upsd` (DSM UPS: Safe Mode **1 min** into an outage since
    2026-12-07, was at low battery — `ups_wait_time` in `/usr/syno/etc/ups/synoups.conf`).
    **WoL does NOT work once the NAS has lost power while off** (outage test
    2026-12-07: outlet 4 at 0.0 W instead of 0.7 W, three magic packets and an
    outlet off/on cycle did nothing): after a long outage it needs its power
    button. *Restart automatically when power supply issue is fixed* covers only
    an unclean power loss, not a NAS that was shut down first.
    **In DSM Safe Mode it is unreachable but still on** (ping only, 38 W) and
    reboots by itself when the grid returns; since v1.2 rack-power cuts its
    Tapo outlet 4 via Home Assistant 60 s after Safe Mode (power-on behavior
    `on`). Everything in `scripts/synology/mia-synology/README.md`.
  - **Power-outage strategy for the whole mia rack** (who shuts down when, the
    WhatsApp messages, how it comes back, the test log): `scripts/ups/mia-ups/`.
    Run by **`rack-power`** on mia-raspberrypi (`:8796`, `/api/status`,
    `/api/report?episode=N`). It reaches the Pi itself, the minipc and the NAS with
    ONE key (`/var/lib/rack-power/ssh/id_ed25519` on the Pi) pinned by `from=` +
    forced commands — `/usr/local/bin/rack-power-host`, `/usr/local/sbin/rack-power-minipc`,
    `~globalnet/bin/rack-power-nas.sh` — that accept a fixed word list (`bootinfo`,
    `vm-list`, `poweroff`…) and refuse anything else. To use them by hand from the Pi:
    `ssh -i /var/lib/rack-power/ssh/id_ed25519 root@192.168.2.20 bootinfo`. The UPS
    command goes through the NUT account `rackpower` (`shutdown.return` /
    `shutdown.stop` only) — **not sent since v1.1 (2026-12-07)**: the CP1000PFCLCD
    turns its output back on after `ondelay` even on battery. The tailnet showed `mia-proxmox` as
    `active` the whole time it was off (stale control-plane state, rx counter
    frozen) — trust the LAN ping, not `tailscale status`.
  - `devtool.py run` does **not** forward stdin: `… "python3 -" < wol.py` sends
    nothing and hangs to the 120 s timeout.
  - **The mia GL KVM has no ATX power board / no connection to the minipc's
    power button** (decisão Eduardo 2026-12-07) — it cannot press power; WoL is
    the only remote power-on. Fallback without the Pi: cut and restore Tapo
    outlet 4 "Rack (excl. NAS & Pi)" (BIOS *Ac Loss Control = Always On*) —
    but that strip is driven by the Matter server in mia HA, which runs on
    this same minipc, so with the minipc off only the Tapo app could do it,
    and outlet 4 also feeds the rest of the rack.
- **Presence at bnu** (presença, quem está em casa; 2026-12-15): `iphonedetect` entries
  Duda `.112`, Jorge `.113` and Silvana `.134` (all three reserved on the EdgeRouter; Silvana's
  since 2026-12-21 — identified by netoverview's nickname on MAC `9a:ed:39:58:f4:00` and by her
  tracker going `not_home` with the family's that morning) and Ivani `.140` (reserved 2026-12-21;
  until then the entry sat on a parked `.250`) and Sueli `.130` (entry and reservation
  2026-12-21). Ivani and Sueli are employees: `packages/ivani_presence.yaml` and its twin
  `sueli_presence.yaml` post "<nome> chegou/saiu" to the Casa Blumenau group, each behind its own
  `input_boolean.notify_<nome>_presence` (on) and `…_family_away_only` (off for both since
  2026-12-21, decisão Eduardo: every arrival and departure is posted, family home or not);
  neither counts toward `binary_sensor.family_present`. **Ivani's phone is an Android**: `iphonedetect`
  still works for it (it only reads the router's ARP table after a UDP probe), and the phone
  answered every 30-s ARP ping from 12:03 on 2026-12-21 without a drop. To find a person's phone, list the weekday-only
  devices in netoverview's `device_events` (`docker exec -i netoverview python3 -` on
  bnu-raspberrypi, `/data/devices.db`) and probe TCP 62078 — open on an iPhone, closed on Android.
  Simultaneous `offline` rows for several devices there are scanner misses, not departures.
  **Before repointing an entry while the person is home, turn its notify toggle off**
  (`input_boolean.notify_<nome>_presence`; a new package's toggles start off): the not_home→home edge would post a late
  "chegou" to the group. Change an address with the entry's
  **Reconfigure** (the options form only has `consider_home`); two entries cannot share one.
  A reservation holds only while the phone keeps its per-network MAC (iPhone: *Private Wi-Fi
  Address* Fixed or Off; Android: *Randomized MAC* per network, not per connection).
- **Presence at mia** (2026-09-05): HACS **`mudape/iphonedetect` 2.5.0** ("iPhone
  Device Tracker", the same integration bnu/bg/fln use — polls a fixed LAN IP with
  UDP-5353 probes + the ARP table) with one entry **Duda** = Eduardo's iPhone 17 Pro
  Max at its UCG reservation `192.168.2.40` (`consider_home: 300`, entity
  `device_tracker.duda`, `source_type: router` — went `home` within 5 s of the
  entry being created while the phone sat on SSID `Cenci`). `person.eduardo_cenci`
  = `device_tracker.duda` + the Companion-app tracker
  `device_tracker.cencis_iphone_17_pro`. **Eduardo's Companion app (23/12/2026)**:
  the phone (model `iPhone18,2`) is named "Cenci's iPhone 17 Pro" in the app and is
  registered on bg, bnu and mia (bg only since 23/12/2026: the app had no bg server
  until Eduardo pressed *Sync* on the "Bento" server). On all three its entities were
  renamed `*.cencis_iphone_17_pro*` (device_tracker, notify, sensors; before:
  `…_15_pro_2`, and `…_17_pro_max_cencis_iphone_15_pro_*` on mia), and
  `person.eduardo_cenci` follows `device_tracker.cencis_iphone_17_pro` (bg and mia: plus
  `device_tracker.duda`, Eduardo's phone on the LAN — on bg confirmed by Eduardo 23/12/2026). Entity renames do **not** update the person — re-save its
  `device_trackers` with websocket `person/update`. The older `…_15_pro` registrations
  (model iPhone16,1, idle since 2026-04-21) were deleted on bg, bnu and mia on 23/12/2026
  (Eduardo: the 17 Pro is his phone now). fln
  (whole rack offline on the tailnet for 86 days) was not checked or renamed. Location is sent
  "Always"; on 23/12/2026 the first bg fix came with *Precise Location* off (±4.7 km,
  which HA adds to the zone radius → `home` anywhere within ~4.8 km), then Eduardo
  turned Precise on. LAN presence via iphonedetect stays the reliable home signal.
- **mia-proxmox cannot resolve public DNS names** (2026-09-05): its
  `/etc/resolv.conf` is Tailscale-managed and lists only `100.100.100.100`
  (MagicDNS); `getent hosts updates.smlight.tech` fails while `ping 8.8.8.8`
  works. Any `curl https://…` from the host times out on "Resolving". Until
  fixed (`tailscale set --accept-dns=false` + a real nameserver, or a global
  nameserver in the tailnet DNS settings), download on **mia-raspberrypi**
  (same LAN, DNS fine) and push from there.
- **mia-docker = LXC 102, `192.168.2.23` (created 2026-10-29), tailnet node
  `mia-proxmox-docker` since 2026-12-05.**
  It is the Docker host for the `senior-*` containers (compose project
  `/opt/senior`, folder `scripts/proxmox/docker/mia-docker/`). Ways in:
  - shell: `python scripts/devtool.py run mia-proxmox-docker "docker ps"` (root,
    key); fallback `python scripts/devtool.py guest mia 102 "docker ps"`
    (`pct exec` through mia-proxmox; detach anything slower than about 1 min);
  - HTTP from anywhere on the tailnet: `curl -sS http://mia-proxmox-docker:3000/ping`
    → `200` (before 2026-12-05: `devtool.py lan mia 192.168.2.23 "curl …"`);
  - HTTP from the mia LAN: mia-desktop reaches `http://192.168.2.23:3000/`
    directly. The WAHA dashboard is at `/dashboard` (Basic auth `admin` /
    `MIA_SENIOR_WAHA_DASHBOARD_PASSWORD`; `/api/*` needs `X-Api-Key:
    MIA_SENIOR_WAHA_API_KEY`).
  - Files in or out: stage through mia-proxmox (`devtool.py push
    mia-proxmox …`, then `pct push 102 …`).

  **bnu-raspberrypi, and therefore the central globalnet, cannot reach
  `192.168.2.23`:** `ip route get 192.168.2.23` goes via the bnu EdgeRouter to
  the WAN. Since 2026-12-05 the dashboard probes the tailnet name instead
  (`host: mia-proxmox-docker`, `check_url`s on `:3000/ping` and `:5678/healthz`)
  plus the PVE API (vmid 102). The static `.23` is set in the LXC config and sits outside the
  UCG pool, but has **no UCG reservation yet** (to do). Inside the LXC,
  tailnet names do not resolve (`--accept-dns=false`), the same as on bnu LXC 101.
- **mia HA cannot originate connections to the tailnet** (Tailscale add-on is
  inbound-only): `curl http://100.x…` from inside HA times out. When mia HA
  must consume a tailnet service, forward it onto the rack LAN from
  mia-proxmox — pattern: socket-activated `systemd-socket-proxyd` units, see
  `scripts/proxmox/mia-proxmox/` (`192.168.2.20:8554/:1984` → `bnu-frigate`,
  feeds `camera.frigate_birdseye`).
- **mia Kasa HS300 power strips** — TWO, both on SSID `Cenci-IoT` (= the
  rack `192.168.2.0/24`), both **cloud-free since 2026-09-01** (factory reset
  + local provisioning, no Kasa account; discovery `owner` empty, default
  creds `kasa@tp-link.net`/`kasaSetup`): **Power Strip Desk** `192.168.2.50`
  (reserved, UCG client still named `hs300-rack`; MAC `E0-D3-62-D0-F8-45`,
  fw 1.1.2 → **KLAP v2** on :80, port 9999 closed; it feeds the WORK DESK,
  not the rack — outlets Fully Stand-Up Desk / Anker USB Charger / Desktop /
  Sonos Era 100 / LED Strip / Monitor, renamed on the strip 2026-09-04 via
  `hs300_local.py names`; entity ids still carry the old `minirack_*`
  suffixes; HA entry `01KMXYA5Z7D3JHRXFN52RQ177P` "Power Strip Desk HS300") and
  **Power Strip Living Room** `192.168.2.51` (reserved, UCG client `hs300-2`;
  MAC `…FD-B8`, fw 1.0.11 → legacy :9999; TV cabinet — outlets LED Strip
  Bottom Cabinet / Empty / LED Strip Ambient Light TV / Apple TV / Sonos Arc
  Ultra / TV 75, named 2026-09-04; HA entry `01M1FS8A0MBCHZPN7M8MPES6FN`). **python-kasa 0.10.2 (= what HA 2026.8 pins)
  cannot talk to fw 1.1.2**: it maps `IOT.KLAP` to the v1 transport and
  builds an `IotPlug` (no outlets) — upstream python-kasa#1604 open. mia HA
  runs the `klap2_patch` custom integration (repo
  `scripts/proxmox/homeassistant/mia-homeassistant/custom_components/klap2_patch/`)
  that fixes both in-process; desktop tooling with the same workaround is
  `scripts/kasa/mia-hs300/` (`hs300_local.py probe|verify|names`, from any
  tailnet machine). Provisioning a reset strip runs from **mia-raspberrypi's
  wlan0** (`~/pi_ap.sh up <suffix>` / `down`, then python-kasa 0.10.2 inside
  an arm64 container: `docker run --rm --network host --security-opt
  seccomp=unconfined --platform linux/arm64 -v ~/kasa310:/venv
  python:3.12-slim-bookworm /venv/bin/python /venv/join_v2.py SSID PSK 4`) —
  the Pi is 64-bit kernel / 32-bit OS (Python 3.9), plain `pip` there gets
  python-kasa 0.7.7 at most, and Docker there silently reuses an arm/v7
  image unless the tag is new (+ needs `seccomp=unconfined` or SIGSYS 159).
  The strip sits at `192.168.0.1` on its setup AP; since the rack LAN moved
  to `192.168.2.0/24` that no longer collides with the Pi's gateway/DNS.
  DHCP reservations done 2026-09-04 (`.50`/`.51`); still open: block both
  MACs from WAN on the UCG.
- **mia HA runs the Matter Server add-on** (`core_matter_server` 9.2.0,
  installed 2026-09-04 via `ha addons install/start`; HA `matter` entry
  created through the config-flow REST API — `POST
  /api/config/config_entries/flow {"handler":"matter"}` then
  `{"use_addon": true}`). HA host IPv6 is on (ULA + link-local on
  `enp6s18`), which Matter needs. First Matter node: **Tapo P316M** 6-outlet
  strip "Power Strip Rack" at **`192.168.2.52`** (UCG reservation, IoT power
  block; MAC `58-D8-12-37-0C-DA`, fw 1.3.0, serial `58D812370CDA`), per-outlet
  power/energy — Matter endpoint N = outlet N (`switch.den_power_strip_rack_switch_N`,
  `sensor.den_power_strip_rack_power_N`; the meters sat on endpoints 7–12 for
  one day, moved to 1–6 on 2026-09-05 and the `_7..12` sensors stayed
  unavailable until removed 2026-11-24 — an 'offline' rack strip on the Power
  dashboard or a dead Power row on globalnet means the entity ids moved, not
  the strip: compare `unique_id` endpoints in `config/entity_registry/list`);
  names + dashboard in `scripts/proxmox/homeassistant/mia-homeassistant/dashboards/`
  (`power_panel.py`, README → Power). Tapo
  Matter devices pair over **Bluetooth** (BLE name `P316M_xxxxxxxx`, seen from
  mia-raspberrypi's `bluetoothctl scan on`), they do NOT open a Wi-Fi setup
  AP, so the python-kasa/`pi_ap.sh` route does not apply — commissioned from
  the HA Companion app on the iPhone (phone BLE); the HA VM has no Bluetooth
  adapter. Never touched by the Tapo app → no TP-Link account (`owner=no`).
  Moving a Wi-Fi client into its block after the fact: set the reservation
  (`PUT /rest/user/<_id>`), then `POST /cmd/stamgr {"cmd":"kick-sta","mac":…}`
  — the P316M renewed to `.52` in ~25 s and HA's Matter link followed via
  mDNS without any reload. The UCG login file `/root/.ipcut.env` on
  mia-proxmox is **not kept** — stage it from `.env` (`MIA_UNIFI_USER/PASSWORD`
  as `USER=`/`PASSWORD=`) for the run and delete it after; run API scripts
  there detached (`setsid nohup … &` + log), the SSH channel times out on
  anything that polls for more than ~60 s.
- **Pi Wi-Fi radios as scanners** (seen 2026-09-04, `iw dev wlan0 scan`):
  mia and bnu Pis scan fine (wlan0 down by default, `sudo ip link set wlan0
  up` first). **bg-raspberrypi wlan0 is RF-killed** (`Operation not possible
  due to RF-kill` — needs `sudo rfkill unblock wifi`, not done yet).
  **fln-raspberrypi has no passwordless sudo** for `eduardocenci` (`sudo: a
  password is required`) — use `RASPBERRYPI_PW` via `sudo -S`, or fix
  sudoers; every other Pi is NOPASSWD. A fresh Imager/cloud-init user
  (Trixie, 2026-09) is **not** NOPASSWD either: the replacement ara Pi
  needed `/etc/sudoers.d/010_eduardocenci-nopasswd`.
- **Never put the password and a script on the same `sudo -S` stdin**
  (`printf 'pw\nscript' | sudo -S bash -s`). Raspberry Pi OS ships
  `/etc/sudoers.d/010_global-tty`, which sets `Defaults
  timestamp_type=global`. Within 15 min of one successful sudo, **from any
  session**, the next sudo reads nothing from stdin. The password then
  becomes line 1 of the script and is echoed back as
  `<password>: command not found`. This leaked `RASPBERRYPI_PW` into a
  session transcript on 2026-09-28. Instead, send only the password
  (`sudo -S -p '' true`), or install NOPASSWD first and use `sudo -n`.
- **Anything slower than ~1 min over `devtool.py run` must be detached.**
  Use `nohup bash script.sh > /tmp/x.log 2>&1 < /dev/null &`, then poll the
  log. Otherwise paramiko's read timeout kills the client
  (`TimeoutError`). The remote script keeps running, but it dies of SIGPIPE
  at its next write to the closed channel. On 2026-09-29 this left a bnu
  deploy half-done: image built, containers not yet recreated.
- **A `docker compose build` on bnu-raspberrypi (4 GB) is a heavy
  operation.** On 2026-09-29 the canteiro-jobs layer cache missed, apt
  reinstalled everything, and containerd then spent 10+ min unpacking the
  new layers (`unpigz`). Swap went 0.4 → 1.1 GB, load reached 29, and SSH
  banners timed out (`Error reading SSH protocol banner`) for ~30 min, while
  globalnet, go2rtc and the kiosk share the same box. Build off-hours, or
  build elsewhere and `docker save | docker load`.
- **Rack-LAN media devices** (not in HA `.env`, discovered via pyatv scan +
  HA): Apple TV 4K "Entertainment Room" `192.168.2.80` (tvOS 26.6, AirPlay
  pairing mandatory; paired with mia HA — credential lives in HA
  `core.config_entries`, pyatv protocol key `3`); Samsung QN90F 75"
  `192.168.2.81` (**has a Google Cast receiver**, HA
  `media_player.qn90f9745`; cast targets: `script.cast_frigate_birdseye` and, since 2026-11-28,
  `script.canteiro_na_tv` = the ARA canteiro mosaic. When the TV is off it is OFF the network and the
  entity is `unavailable` — casting does not wake it; on 2026-11-28 it was powered on yet absent from
  UniFi since 2026-09-02, i.e. its Wi-Fi needs rejoining to `Cenci`); Sonos
  Arc Ultra `.212` + Era 100 `.236` (AirPlay, no pairing needed, audio only).
- **Venstar Explorer Mini T2000 thermostat** `192.168.2.70` (hostname
  `THERMOSTAT`, MAC `1c:63:49:6d:a3:69`, TI Wi-Fi module; DHCP — reserve it on
  the UCG). Local API = plain HTTP, no auth, port 80, cloud-free:
  `devtool.py lan mia 192.168.2.70 http://192.168.2.70/query/info`. The API
  is **off by default** and the switch is *Setup step 27* on the unit (hold
  MODE+FAN 5 s, MODE ×26, WARMER → ON, MODE+FAN 5 s to exit); the "API
  STATUS" line under FAN-5 s → MODE is read-only and fooled us on 2026-09-04
  (port 80 "connection refused" until step 27 was set). In HA as
  `climate.thermostat` (integration `venstar`, added 2026-09-04); package
  `packages/thermostat_sen55.yaml` makes it regulate on the Apollo AIR-1 SEN55
  via `input_number.room_target_temperature` — set the target there, not on
  the climate card. Not in `architecture.yaml` (end device, like the HS300s).
- **HA home location was still Plymouth, MI (42.431, −83.471, "Plymouth") until
  2026-09-06** — sun, zones and the Met.no `weather.forecast_casa` were computed
  for Michigan. Moved to Brickell 33130 (25.7617, −80.1918, elev 2 m, "Casa MIA")
  over the websocket (`config/core/update`; REST has no endpoint for it). Met.no
  tracks home and followed automatically; `zone.home` state = number of persons
  home. Check `GET /api/config` → `latitude/longitude` before trusting any
  sun-angle or weather-based logic at a relocated site.
- **InfluxDB 2 on mia-nas** (`influxdb:2.7`, deployed 2026-09-07) is the
  never-purged thermal-model store — org `casa-mia`, bucket `house`, infinite
  retention, admin token `MIA_INFLUXDB_TOKEN`. It **binds the NAS rack-LAN IP
  `192.168.2.15:8086`, not the tailnet**: verified the HA Core container reaches
  `192.168.2.15` (LAN) but NOT the NAS tailnet IP `100.110.80.51` nor a
  `127.0.0.1` bind (copyparty's loopback bind is NAS-local only). Reach it via
  the site Pi/Proxmox hop — `devtool.py lan mia 192.168.2.15
  "curl -s http://192.168.2.15:8086/health"` — or on the NAS itself
  `docker exec influxdb influx query '...' --org casa-mia` (admin token baked
  into the container's active influx CLI config, named `thermo`). The admin token was ROTATED 2026-09-07 (the first one leaked into a process listing); it is all-access, the sole token, and lives in `.env`/`secrets.yaml`/the NAS compose `.env`. `influx config set` needs `--config-name`; to repoint the CLI use `influx config create --config-name thermo --host-url http://localhost:8086 --org casa-mia --token <tok> --active`. **CRITICAL rotation gotcha (2026-09-07):** HA 2026.8's `influxdb:` integration is imported into a CONFIG ENTRY (`.storage/core.config_entries`, domain influxdb, source import) that CACHES the token — editing the YAML/`secrets.yaml` does NOT update it (imported entries keep their token), so HA kept sending the deleted token and every write 401'd silently (InfluxDB `docker logs` showed `Unauthorized: authorization not found`; HA logged nothing). Fix: `DELETE /api/config/config_entries/entry/<id>` then restart so HA re-imports the YAML with the new token. Quote the token in secrets.yaml (base64 with `=`/`_`). Diagnose a dead HA→influx write path with `docker logs influxdb | grep Unauthorized` and a tcpdump of `:8086` to see the actual token sent. HA streams an allow-list to it via
  `packages/influxdb_stream.yaml` (host/token in `secrets.yaml`:
  `influxdb_host`/`influxdb_token`). Source + deploy notes:
  `scripts/synology/mia-synology/docker/influxdb/`. Like copyparty, it is a NAS
  Docker service documented in its folder, **not** an `architecture.yaml` node
  (central GlobalNet on bnu can't reach a MIA LAN IP, so a `check_url` would
  read red). The recorder on HA is now a 60-day cache with per-outlet
  voltage/current and AIR-1 housekeeping excluded (`packages/recorder_prune.yaml`).
- **Roborock robot vacuum at mia is a Saros 10R** (`roborock.vacuum.a144`,
  fw 02.52.32, MAC `24:9e:7d:47:5c:f7`) at **`192.168.2.73`** — UCG client
  `roborock-saros-10r` (renamed from `roborock-s8-pro-ultra` 2026-09-05 via
  `PUT /rest/user/<_id>` run from mia-raspberrypi, which reaches
  `https://192.168.2.1` fine when mia-proxmox SSH is flaky).
  Local API = Roborock V1 protocol, TCP `58867` (+ UDP `58866`), AES with the
  per-device `localKey` that only the Roborock cloud hands out — no HTTP, no
  auth-less endpoint. HA 2026.8.2 (`roborock` entry
  `01KMXE08Y11YZTVE9N50DYF8WS`, python-roborock) holds an ESTABLISHED session
  to `.73:58867` for commands/status AND an MQTT session to
  `mqtt-us-3.roborock.com:8883` — maps, routines and the initial
  login/`localKey` fetch stay cloud-side; the robot blocks its local API when
  it cannot reach Roborock, so do not WAN-block it. Reachability check:
  `devtool.py run mia-proxmox "bash -c '</dev/tcp/192.168.2.73/58867'"`.
  Fully cloud-free options: Valetudo does NOT support any S8/Saros (list is
  exhaustive); `Python-roborock/local_roborock_server` (HA add-on that
  impersonates the Roborock cloud after a one-time account snapshot) lists
  Saros 10R fw 02.52.32 as confirmed working — not deployed. **Known stall:**
  all Saros entities flip to `unavailable` while the entry stays `loaded` and
  the `.73:58867` session stays ESTABLISHED (2026-09-06 01:03 UTC, mid-clean;
  home-assistant/core#152159) — reload the entry, back in <10 s:
  `devtool.py ha mia POST /api/config/config_entries/entry/01KMXE08Y11YZTVE9N50DYF8WS/reload`.
  Room clean = `vacuum.send_command` `app_segment_clean` `[{"segments":[8],"repeat":1}]`
  (segment ids via `roborock.get_maps`; map "MIA" = 1 Living room · 2 Kitchen · 3 Hall ·
  4 Master bedroom · 5 Bathroom_Master · 6 Guest bedroom · 7 Bathroom_Guest · 8 Study —
  Room 9 merged into 6 on 2026-09-06). Map edits are raw commands too: `merge_segment`
  `[6, 9]`, then `name_segment` `[{"miRoomId":"<cloud iot id>","robotRoomId":<seg>},…]`
  for every segment (a merge blanks the survivor's name); cloud room ids from
  `POST /api/services/shell_command/roborock_rooms?return_response` (package
  `roborock_tools.yaml` + `/config/scripts/roborock_rooms.py`, python-roborock inside
  the core container — first package needing `shell_command` required an HA restart,
  ~30 s). `get_maps` is cached: reload the entry to see edits.
  **Read-only robot/dock settings and clean records** (2026-09-06):
  `POST /api/services/shell_command/roborock_query?return_response`
  `{"args": "get_status get_smart_wash_params get_wash_towel_mode app_get_dryer_setting get_clean_record:5"}`
  — `/config/scripts/roborock_query.py` (same package) runs python-roborock **5.31.1**
  (HA 2026.8.2; the `roborock.devices.*` trait/channel layout — no `version_1_apis`,
  no `cloud_api`) inside the core container over the **local L01 protocol only**
  (`LocalChannel` + `RpcChannel`, localKey from the cloud home data), so it never opens a
  second cloud MQTT session with HA's client id. Any `get_*` RPC works
  (`method=<json params>` for params; `get_clean_record:N` = last N records with
  `wash_count`/`extra_time`). Zero-connection alternative for what HA already holds
  (full status, clean summary, rooms, device features, but not per-clean records):
  `GET /api/diagnostics/config_entry/01KMXE08Y11YZTVE9N50DYF8WS`. `shell_command`
  entries reload without a restart: `POST /api/services/shell_command/reload`.
  Map PNG = `GET /api/image_proxy/image.living_room_saros_10r_mia`
  with the HA bearer token. Dashboard: sidebar *Vacuum* (`robot-vacuum`),
  source `scripts/proxmox/homeassistant/mia-homeassistant/dashboards/dashboard-vacuum.yaml`.
- **Identifying a Samsung Tizen device — ask the TV, not the router.** Any
  Tizen set answers an unauthenticated `GET http://<ip>:8001/api/v2/` with
  `modelName`, `name`, `resolution`, `networkType`, `wifiMac`, `PowerState`.
  For `.228` (verified 2026-09-01): `modelName QN75QN90FAFXZA`, `25_RSM_QTV`,
  `75" Neo QLED`, `3840x2160`, `networkType wireless`, wifiMac
  `80:0D:3F:8C:2F:1C`. `curl` to LAN IPs may be permission-blocked on the Mac
  — `python3 -c "import urllib.request;…"` goes through.
  ⚠ **UniFi mislabels this TV as a monitor.** Its fingerprint DB matches MAC
  `80:0d:3f:8c:2f:1c` to `dev_id 5424` = *"Samsung Odyssey G7 Monitor"*
  (confidence 89), so the UniFi app/console shows an Odyssey **monitor** that
  does not exist on this network. There has never been an Odyssey attached to
  mia — 60 known clients, exactly one Samsung. Trust `:8001/api/v2/`.
  The real **57" Odyssey Neo G9 is mia-desktop's monitor**, driven over
  DisplayPort — it is not a network client and never will be. (It is why
  `updateCycles/fleet-update.SKILL.md` builds a 32:9 / 7680×2160 wallboard
  artifact.) `.228` is confirmed the QN90F independently by
  `scripts/proxmox/mia-proxmox/README.md`.
- **mia UniFi controller API works from any tailnet/LAN machine** (`MIA_UNIFI_URL`
  `/USER`/`/PASSWORD`, self-signed → `verify=False`): `POST /api/auth/login`,
  reuse the session cookie + `X-CSRF-Token` from the login response, then
  `GET /proxy/network/api/s/default/stat/sta` (active clients: `is_wired`,
  `essid`, `ap_mac`, `signal`, `radio`), `/rest/user` (all 60 ever seen,
  `first_seen`/`last_seen`), `/stat/device` (APs + `vap_table` BSSID→SSID map),
  and `/proxy/network/v2/api/fingerprint_devices/0` (resolves `dev_id`/
  `vendor_id`/`family_id` to names). This is the only source that answers
  wired-vs-wireless, which SSID, and which AP. APs: **U7 Pro**
  `a8:9c:6c:72:f7:50` is the only radio — SSIDs `Cenci` (ng `…f7:51`, na
  `…f7:52`, 6e `…f7:53`), `Cenci-IoT` (`b6:9c:6c:72:f7:51`), `Cenci-guest`
  (`b2:9c:6c:72:f7:51`); switches USW Flex 2.5G 8 PoE + USW Ultra; UCG Max `.1`.
  Note the QN90F and the Apple TV sit on **`Cenci`**, not `Cenci-IoT` (where
  Sonos + both HS300 strips live), and the QN90F associates at **2.4 GHz
  802.11n** (`radio ng`, −49 dBm) despite 5/6 GHz being available on the same
  SSID — worth pinning to `na` before casting 4K to it.
- **pyatv `play_url` is broken vs tvOS 26.6** (AirPlay /play accepted, no
  playback session, `/playback-info` → 500 — fails even with Apple's reference
  HLS). HA's `apple_tv` integration uses the same library AND hard-routes any
  `media-source://` id down the RAOP *audio* path (`media_type = MUSIC` in
  `async_play_media`), so **video to the Apple TV is currently impossible**;
  cast video to the QN90F receiver instead (`script.cast_frigate_birdseye`). Re-tested 2026-11-28
  (pyatv 0.18.0, tvOS 26.6, canteiro HLS): same 500. **To show a camera on the Apple TV use HomeKit** —
  mia HA runs a HomeKit accessory per camera (`camera.canteiro` = the ARA canteiro mosaic, entry
  "Canteiro ARA (HomeKit)", port 21064, since 2026-11-28); the Apple TV shows it in Control Center →
  Home. Config entries are created/edited through `devtool.py ha mia POST /api/config/config_entries/flow`
  (`generic`, `homekit`) and `/options/flow`; entity renames and the pairing notification need the
  websocket (`config/entity_registry/update`, `persistent_notification/get`) — REST has no endpoint.
  ⚠ mia-proxmox could not resolve `pypi.org` on 2026-11-28 (`Temporary failure in name resolution`),
  so `pip install -U pyatv` in `/opt/pyatv-venv` was not possible from the host.

- **Bambu Lab P2S 3D printer at mia** (2026-09-05): `192.168.2.72` (UCG
  reservation renamed `bambu-x1c` → **`bambu-p2s`**, MAC `60:32:3b:9f:fc:f8`, SSID
  Cenci-IoT). The UniFi fingerprint and the older docs said "X1C"; SSDP says
  **P2S**: model code `N7`, serial `22E8AJ581301903`, fw 01.02.00.00, hw AP02,
  one **AMS 2 Pro** (hw N3F05). Identify any Bambu printer from **mia-proxmox**
  with SSDP: bind UDP 2021 (join `239.255.255.250`), send `M-SEARCH … ST:
  urn:bambulab-com:device:3dprinter:1` to `239.255.255.250:1990` — the reply
  carries `USN` (= serial), `DevModel.bambu.com`, `DevName`, `DevConnect`
  (`cloud`/`lan`) and `DevVersion` (ship the script as `echo <base64> | base64 -d
  > /tmp/x.py && python3 /tmp/x.py` through `devtool.py run`). Open ports:
  **8883** MQTT/TLS, **990** FTPS, **6000** chamber camera; **322 (RTSPS) closed**
  = *LAN Mode Liveview* off on the printer. **Local MQTT works with the LAN access
  code while the printer stays cloud-bound and Developer Mode is OFF** — user
  `bblp`, password `MIA_BAMBU_P2S_ACCESS_CODE` (root `.env`, serial in
  `MIA_BAMBU_P2S_SERIAL`), topics `device/<serial>/report|request`, self-signed
  cert (`CERT_NONE`); `{"pushing":{"command":"pushall","sequence_id":"0"}}`
  returns the full state. HA: HACS **`greghesp/ha-bambulab` 2.2.25**
  (`bambu_lab`, entry `01M1T7HD30E09JP6FGS1H2FR2M`; entry title and device names
  `P2S` / `P2S External Spool` / `P2S AMS 2 Pro`, entity ids shortened to
  `*.p2s_*`) added over REST: `{"printer_mode":"lan"}`, then the `Lan` step with
  `host`, `serial`, `access_code`, the numeric fields **as strings**
  (`"print_cache_count":"100","timelapse_cache_count":"1","usage_hours":"0"` —
  ints are rejected `expected str`) and the expandable section as a dict
  (`"advanced":{"disable_ssl_verify":false,"enable_firmware_update":false}`).
  The first setup created only the printer + External Spool devices (the full
  MQTT state was not in yet); **reloading the entry created the AMS 2 Pro device**
  (13 entities). Gaps: (1) **no pause/resume/stop buttons, fan or speed
  controls** — this firmware wants *signed* MQTT commands
  (`print_fun.mqtt_signature_required`, `binary_sensor.p2s_developer_lan_mode`
  off); only **Developer Mode** on the printer screen unlocks control entities,
  monitoring needs nothing. (2) **`camera.p2s_camera` fails to load while *LAN Mode Liveview* is off**
  (`camera.py:115` `urlparse(rtsp_url).netloc.split(':')` → `TypeError bytes/str`
  because the printer reports `ipcam.rtsp_url = "disable"`/None — upstream bug).
  Liveview was switched on at the printer screen on 2026-09-05: it then reports
  `rtsps://192.168.2.72:322/streaming/live/1`, port 322 opens, and after
  `POST /api/config/config_entries/entry/<id>/reload` the camera loads —
  `GET /api/camera_proxy/camera.p2s_camera` returns a 1080p JPEG (~110 KB in 2 s);
  HA's MJPEG proxy (`/api/camera_proxy_stream/…`, what the bundled minimal card's
  camera pane uses) returns the integration's black "!" placeholder (`camera_image()`
  is hard-coded to it) — use stills (`picture-entity` `camera_view: auto`, ~1 s 1080p frames
  through go2rtc) or the WebRTC live view (`camera_view: live`, go2rtc). **The printer accepts ONE RTSPS client**: when
  the frontend falls back to HLS (legacy `stream` worker) it and go2rtc alternate
  `i/o timeout` / `Error demuxing stream` log lines until the HLS player is gone — a `live`
  dashboard card re-triggered that on every reload, so the mia dashboard uses `auto`;
  Bambu Studio's LAN liveview competes for the same slot. **Bundled Lovelace cards** (resource `/bambu_lab/ha-bambulab-cards.js?v=0.6.53`,
  auto-registered by the integration; the docs only say "use the card editor", the
  keys below were read from the JS): `custom:ha-bambulab-print_status-card`
  (`printer:` device id, `style: simple|minimal|graphic`; minimal adds
  `show_printer_name`, `show_cover`, `cover_position`, `show_camera_feed`,
  `camera_position`; simple adds `custom_camera`; all take
  `custom_humidity/temperature/light/power`), `custom:ha-bambulab-ams-card` (`ams:`
  device id, `style: vector|graphic`, `show_info_bar`, `subtitle`, `show_type`,
  `spool_anim_reflection/wiggle`), `custom:ha-bambulab-spool-card` (`spool:` device
  id, `tray` 1–4, `show_info_bar`, `show_type`, `subtitle`),
  `custom:ha-bambulab-print_control-card` and `custom:ha-bambulab-skipobject-card`
  (`printer:`) — the control card drives the pause/resume/stop buttons, i.e. needs
  Developer Mode, so it is not on the dashboard. HACS has exactly one Bambu card, `drkpxl/printwatch-card`
  1.2.0 (2025-02-03, P1S-era entity names) — installed on mia 2026-09-05 for
  comparison, verdict in the dashboards README. Dashboard: sidebar **Printer** (`3d-printer`),
  source `scripts/proxmox/homeassistant/mia-homeassistant/dashboards/dashboard-printer.yaml`.

### Fleet IP plan (decided 2026-09-04)

Every site keeps its own /24 (no two sites overlap, so subnet routes can be
advertised on the tailnet later), and **the last octet means the same thing
at every site** — `.20` is always the Proxmox host, `.21` always the HA VM.

| Site | LAN | Gateway | Status |
|---|---|---|---|
| bnu | `10.1.1.0/24` | `.2` EdgeRouter (`.1` unused) | stays; rack devices **reserved at their current addresses** 2026-12-15, not moved into the blocks |
| mia | `192.168.2.0/24` | `.1` UCG Max | **cut over 2026-09-04** — reservations on the UCG |
| bg | **`10.1.3.0/24`** (was `192.168.0.0/24`) | `.1` UniFi Dream Router (HUMAX in bridge) | **cut over 2026-12-22** — reservations on the UDR, list in `scripts/unifi/bg-udr/fixed-ips.tsv` |
| fln | `192.168.0.0/24` → **`10.1.4.0/24`** (was planned `192.168.3.0/24`) | `.1` Claro HUMAX → `.1` UniFi Dream Router (bought 2026-12-21) | to do, same plan as bg; site offline since 2026-09-28 |
| ara | `192.168.1.0/24` | `.1` Starlink | fixed (Starlink subnet not configurable) |

**Fleet range for tailnet subnet routes (decided, Eduardo 2026-12-21, over `192.168.3`/`.4`):** `10.1.0.0/16`, third octet =
site number in the usual order (bnu 1, mia 2, bg 3, fln 4; ara 5 if it ever gets its own router).
Each site's LAN must be unique **and** unlikely on networks a laptop roams onto. `192.168.0.x`/`1.x`
fail both: bnu's modem side (NVR `192.168.0.22`), bg and fln all use `192.168.0.0/24`, and ara and
mia's ISP side use `192.168.1.0/24`. `10.1.x` was chosen over `192.168.3`/`.4` because one `/16` covers the
whole fleet in a single ACL or route, `192.168.4.1` is the setup hotspot of every ESP device (WLED,
Tasmota, ESPHome), and `192.168.3.1` is a common consumer-router default. UniFi Teleport per site = `192.168.20<n>.0/24` (mia `.202`). Full
table of ranges in use: `scripts/unifi/bg-udr/README.md` → *Fleet IP ranges*.

| Block | Category | Fixed slots |
|---|---|---|
| `.1` | Gateway | |
| `.2–.9` | Network gear | switches, APs (static in the device config) |
| `.10–.19` | Rack | `.10` Pi · `.11` GL KVM · `.12` Zigbee gateway · `.15` NAS · `.16` NAS VM |
| `.20–.29` | Proxmox | `.20` host (static) · `.21` HA VM · `.22` win11 VM · `.23+` LXCs |
| `.30–.39` | Computers | desktops, laptops (`.30` desktop wired, `.31` its Wi-Fi NIC) |
| `.40–.49` | Cellphones | phones, watches, e-readers — reserve the SSID's *private* (per-network) MAC; it is stable unless the phone's *Rotate Wi-Fi Address* is on (mia `.40`–`.44` are reserved this way). HA presence (`iphonedetect`, every site) targets these fixed IPs: mia Duda `.40`; bnu Jorge `.113`, Duda `.112`, Silvana `.134`, Ivani `.140` (Android), Sueli `.130` (all five reserved on the EdgeRouter); bg Duda `.40`, Jorge `.41`, Silvana `.42` (UDR reservations since the 22/12/2026 cutover; Jorge's and Silvana's phones still had a hand-typed `192.168.0.x` on 23/12 — `scripts/unifi/bg-udr/README.md`); fln Duda `.142` (`device_tracker.my_iphone`) — the bnu/fln ones are pre-plan pool addresses to move into this block when each site is renumbered (reconfigure flow: `POST /api/config/config_entries/flow {"handler":"iphonedetect","entry_id":…}` → `{"ip_address":…}`) |
| `.50–.59` | IoT power control | HS300s, Tapo P316M |
| `.60–.69` | IoT lights | WLED, bulbs, LED strips |
| `.70–.79` | IoT other | thermostat, sensors, printer, robot, 3D printer |
| `.80–.89` | Media | Apple TV, TVs, Sonos, Cast |
| `.90–.99` | Spare | |
| `.100–.199` | DHCP pool | guests, unreserved phones, anything new |
| `.200–.254` | Retired | outside the pool — a device still here has not renewed |

Rules: a device that gets an HA integration, a script or a doc reference by
IP gets a **name and a reservation in its block first**; reservations live on
the site router (single source of truth), devices stay DHCP (exceptions: the
Proxmox host and the UniFi switches/AP, static). New devices land in the pool
and are visible as "DHCP pool" in netoverview's Category column (`IP_PLAN`
env in the Pi compose) until sorted. mia's full device→IP table:
`scripts/raspberry-pi/mia-raspberrypi/docker/netoverview/README.md`.

**How mia was applied** (reusable for fln): `gitignore/ipcut.py` (local-only
copy; also `/root/ipcut.py` on mia-proxmox, log `/root/ipcut.log`) — UniFi
API from the Proxmox host: `PUT /rest/user/<_id>` `{name, use_fixedip,
fixed_ip, network_id}` per client, `PUT /rest/networkconf/<_id>` for the
subnet + pool, then the host re-addresses itself, VM NICs get a
`link_down` flap (`qm set … link_down=1`) so HAOS/Windows renew at once, and
`POST /cmd/devmgr {cmd: restart}` on the switches/AP flaps every other client
link. Wi-Fi phones with private (randomized) MACs *can* be reserved after all — the
private MAC is fixed per SSID unless the phone rotates it (by 2026-09-05 mia had
`.40`–`.44` reserved that way, and `.40` drives HA presence).

Lessons from the mia run (2026-09-04): (1) the `MIA_UNIFI_USER` local admin
was **view-only** — every write is `403 api.err.NoPermission` until the role
is raised to full admin in the console (done); (2) UniFi **Teleport** ships
enabled with `192.168.2.1/24` and refuses any LAN on that range
(`api.err.SettingSubnetOverlapped`, key `teleport`) — moved to
`192.168.202.1/24` via `PUT /rest/setting/teleport/<_id>`; (3) **HAOS ignores
a virtio `link_down` flap** (keeps its lease) — renew it with the QEMU guest
agent, which works on HAOS: `qm guest exec 100 -- sh -c 'nmcli con down
"Supervisor enp6s18"; nmcli con up "Supervisor enp6s18"'`; Windows renews with
`qm guest exec 101 -- cmd /c "ipconfig /release Ethernet & ipconfig /renew
Ethernet"`; (4) the switches/AP reconnect on their own after the subnet change
(pool addresses), then take a static `config_network` via `PUT
/rest/device/<_id>` one at a time, ~30 s each; (5) HA integrations pinned by
host: `generic` camera = options flow (the `advanced` section is required:
`{"framerate":2,"verify_ssl":true,"rtsp_transport":"tcp"}`; **still open on
2026-09-04**: the flow's stream probe times out on `rtsp://192.168.2.20:8554/birdseye`
although go2rtc answers through the same proxy — bnu-frigate is on a relayed
tailscale path — so `camera.frigate_birdseye` still points at the dead
`192.168.0.21`; retry from the UI when bnu-frigate has a direct connection), `tplink` and
`smlight` = reconfigure flow (`POST /api/config/config_entries/flow
{"handler":…,"entry_id":…}` → `{"host":…}`), `venstar` has neither → delete
the entry and re-add (`{"host":…,"ssl":false}`, entity id survives).

### ⚠ mia UCG Max leaks the ISP's DHCP to the LAN while it boots (found 2026-09-04)

Symptom: after a gateway power-cycle, **mia-desktop** (wired, USW Flex port 6,
Intel I225-V at 2.5 GbE) has no LAN and no internet until the cable is
re-seated or the PC rebooted. Windows' DHCP client log explains it: while the
UCG is still booting its switch ports are not yet isolated, so the desktop's
DHCP request (its link comes back the moment the Flex, powered with the
gateway, is up) reaches the **ISP's DHCP server `10.53.15.4`** through the WAN
port, which NAKs the `192.168.2.30` renewal and hands out a **public address
`146.113.253.155`** with the ISP's gateway. Once the UCG finishes booting the
ports are separated again and the desktop is stranded on that lease until
DHCP restarts (link flap / reboot → `192.168.2.1` NAKs the public lease and
the reservation returns). Seen 14:35 and 17:32 on 2026-09-04. Rack devices
escape it only because they boot slower than the gateway. Note the exposure:
for a few minutes the desktop sat on the internet with a public IP and only
Windows Firewall in front of it.
Mitigations: **DHCP Guarding enabled** on the Default network (trusted server
`192.168.2.1` only, 2026-09-04, `dhcpguard_enabled`/`dhcpd_ip_1` on
`rest/networkconf`); UniFi OS is current (5.1.31, the newest release as of
2026-08-24; switches 2.1.8, U7 Pro 8.7.11 — nothing upgradable). The robust
fix for the desktop is still a **static `192.168.2.30`** on its adapter (the
UCG reservation stays as the record). **DHCP Guarding did not prevent a repeat
on 2026-09-05 14:37** (same NAK from `10.53.15.4`, same public lease) — the
Flex is not filtering in time. **Root cause found 2026-09-05: the primary
internet feed is on UCG port 4 (`eth3`), a LAN port re-purposed as "Internet 2"
(WAN2, public IP `146.113.252.53`, priority 1), while the dedicated WAN port 5
(`eth4`, "Internet 1") carries a secondary link into the Verizon router's LAN
(`192.168.1.157`, failover-only).** Ports 1–4 are one switch fabric; until
UniFi OS has applied the WAN2 role during boot, port 4 is just another LAN
port, so the ONT's DHCP is bridged straight to every client. Sonos and other
Wi-Fi clients were hit the same way, not only the desktop. Fix is on the
Ubiquiti side. **Done 2026-09-05 16:20: cables swapped** — ONT now on port 5
(`eth4`, Internet 1, primary, public IP `146.113.252.21`), Verizon router LAN on
port 4 (`eth3`, Internet 2, failover-only, `192.168.1.151`). **Confirmed by the
next power cycle (16:31):** the desktop was no longer offered a public address;
instead port 4 leaked the Verizon router's DHCP (`192.168.1.1` NAK'd
`192.168.2.30`, handed `192.168.1.152`). So the diagnosis holds exactly: any
link on ports 1–4 is LAN during boot; only the dedicated WAN port is safe. What
remains is the port-4 link itself: unplug it (same FiOS line = no real
redundancy) or keep it with the Verizon router's DHCP server OFF and Internet 2
set static. **Decision 2026-09-05: it is a separate ISP service → kept as
failover.** Internet 2 is now static `192.168.1.151/24`, gw `192.168.1.1`, DNS
`192.168.1.1`/`8.8.8.8` (`wan_type: static` on `rest/networkconf`, verified up).
Verizon router admin: `MIA_VERIZON_ROUTER_URL` / `MIA_VERIZON_ROUTER_ADMIN_PASSWORD`
in `.env`. **Its DHCP server is OFF since 2026-09-05** (Advanced → Network
Settings → IPv4 Address Distribution → *Disabled*; done in the already-logged-in
browser session — never log in with the password). Its lease table had shown
the desktop, proxmox, Pi, Surface and all three Sonos on `192.168.1.15x`, i.e.
every earlier leak. Nothing on that segment hands out addresses any more.
**Its Wi-Fi is OFF since 2026-09-05 as well** (Basic → Wi-Fi → Primary Network →
*Wi-Fi Enabled* master toggle → *Apply Changes* → two OK confirmations → ~30 s
"Applying Settings"; Guest and IoT networks were already disabled). Reached the
same way: a new tab in the mia desktop's Chrome profile at
`https://192.168.1.1/#/basic/…` inherits the logged-in session (Claude in
Chrome works; from `192.168.2.30` the segment is routed via the UCG). The box
is a **Verizon Internet Gateway on 5G Ultra Wide-Band** (5G Home Internet, not
FiOS — the "same FiOS line" remark above is wrong), which is why it counts as
a separate ISP service.
After the 16:30 power cycle two wired rack devices came up with **no address
at all** (asked during the boot window, got nothing, never retried): the
SLZB-06 recovered with a PoE cycle of its Flex port (`POST /cmd/devmgr
{"cmd":"power-cycle","mac":<switch>,"port_idx":3}`); mia-glkvm (USW Ultra port
7, own USB-C PSU, not PoE) rejected the PoE cycle (`InvalidTargetPort`) and a
`port_overrides` `forward: disabled` was accepted but never applied — it needs
a physical power cycle. Its tailnet node shows `offline` while in that state.
**Verified 2026-09-05 17:03 (third power cycle):** no foreign DHCP server
answered any client; the desktop logged only a benign "could not renew (0x79)"
while the UCG was still booting, kept `192.168.2.30`, and every one of the 23
online reservations came up on its planned address. The Sonos players (all
three) have not associated with the AP since the cutover and are `unavailable`
in HA — they need a local power cycle, not a network change.

### Re-authentication
Key expiry is disabled on every node, and every Windows node runs Tailscale in
**unattended mode** so the tunnel survives reboot without a desktop login
(`tailscale set --unattended`; verify with `tailscale debug prefs` →
`"ForceDaemon": true`). Without it a Windows node comes back `Logged out`. See §6.

## 3. Access matrix

Credentials are key names from the repo-root `.env` (gitignored) — never values.
"Key" in the Auth column means the device accepts keys; **whether it accepts yours
depends on the machine you are on** — see the next table. `devtool.py` offers the key
and the `.env` password on one connection, so it works either way; plain `ssh` works
only where the key is authorized.

#### Which key opens what (read from each `authorized_keys`, 2026-12-19)

| Device | `bnu-proxmox-linux` key | `mia-desktop` key | `cenci-surface9` key |
|---|---|---|---|
| `bnu-proxmox`, `mia-proxmox` | no → password | no → password | yes |
| `bnu-raspberrypi`, `mia-raspberrypi` | no → password | no → password | yes |
| `bnu-glkvm`, `mia-glkvm` | no → password | no → password | yes |
| `mia-nas-ds918plus` | no → password | no → password | yes |
| `bnu-proxmox-docker`, `mia-proxmox-docker` | **yes** | **yes** | no |
| `ara-raspberrypi2` | **yes** | **yes** | no |
| `bnu-proxmox-linux` | no (itself) | **yes** | no (Eduardo's Mac: yes) |
| `mia-proxmox-runner` | no → `devtool.py guest mia 103` | no → same | yes |
| `bnu-frigate` | no → `devtool.py guest bnu 105` | no → same | no (no `authorized_keys`) |
| `bg-proxmox-docker` | not checked | **no** — key rejected (2026-12-21, `devtool.py test bg`); reach it with `devtool.py guest bg 104` | no |
| bg (other devices) | not checked | `devtool.py test bg` OK on 2026-12-21 for bg-proxmox, -raspberrypi, -glkvm, -homeassistant (key or password, not told apart); bg-win11 key rejected | — |
| fln (all devices) | not checked: site offline | not checked | not checked |

Keys: `bnu-proxmox-linux` = `SHA256:TE2BOfJN…`; mia-desktop = `SHA256:6XWdkUVx…`
(comment `netoverview-deploy`); cenci-surface9 = `SHA256:3K+ZE532…`. The
`bnu-proxmox-linux` column was also confirmed by a key-only login to each device.

Restricted keys on `ara-raspberrypi2` (2026-12-21), besides the two above:
`cable-rescue@ara-raspberrypi` = `SHA256:JFgbtfrL…`, the spare Pi's rescue key (private half only
on the spare, `/etc/ara-cable-rescue/id_ed25519`). It is limited to `from="10.42.77.1"`, the spare's
side of a cable plugged straight between the two Pis, with no forwarding. It is a full login of
`eduardocenci` (passwordless sudo), approved by Eduardo on 2026-12-20, so the cable rescue can
install wifi-guard and the Wi-Fi settings ([`cable-rescue/`](scripts/raspberry-pi/ara-raspberrypi/cable-rescue/)).
And `canteiro-enquadra@bnu` = `SHA256:aYENr6+p…`: `restrict`, only from bnu-raspberrypi, forced
command `canteiro-ptz2-guard`. Backup before the 2026-12-21 change:
`~/.ssh/authorized_keys.bak-20261221`.

| Device | Host name | LLM interface (in priority order) | User | Auth | Notes |
|---|---|---|---|---|---|
| Proxmox | `<region>-proxmox` | SSH → web `https://<host>:8006` | `root` | `PROXMOX_PW` (key only from cenci-surface9 at bnu/mia) | SFTP OK. Gateway to all guests (§4). `prometheus-node-exporter` on `:9100` (bnu, bg, mia since 2026-11-28; fln not yet — offline that day) — `curl http://<host>:9100/metrics`, `node_hwmon_temp_celsius` = cpu/nvme/gpu/nic temperatura do MiniPC; consumer: globalnet `/api/node-stats` `temps` |
| Home Assistant | `<region>-homeassistant` | **REST API** → SSH add-on → web `:8123` | `hassio` | REST: `<REGION>_HA_TOKEN`; SSH: `HA_SSH_PW` **password only** | Add-on SSH has **no key auth** and **no SFTP**; `/config` needs `sudo` → `push` uses `base64 -d \| sudo tee`. **MagicDNS names do NOT resolve inside HA containers** (add-on shell and core alike, seen 2026-08-26: `ara-raspberrypi` → HTTP 000 while `100.66.255.82` → 200) — scripts under `/config` must use tailnet `100.x` IPs. The add-on shell also lacks `requests`; the core container (where `shell_command` runs) has it — test scripts via `shell_command` + `?return_response`, **or run `sudo /config/scripts/venv/bin/python`**: that venv has requests+yaml, so a `/config/scripts/*.py` module can be imported and unit-tested straight from the add-on shell (`sudo` because the scripts and their logs are root-owned — `rm` under `/config/scripts` needs it too; `devtool push` already sudo-tees). The add-on has **no ffmpeg** and **no docker** (protection mode ON), so image ops and `docker ps` exist only inside the core container (2026-09-01). **`ha core check` over devtool SSH fails** (`unauthorized: missing or invalid API token` — the non-login shell has no `SUPERVISOR_TOKEN`); validate and reload through REST instead: `devtool.py ha <site> POST /api/config/core/check_config` → `{"result":"valid"}`, then `POST /api/services/homeassistant/reload_all` (picks up new `packages/` files and helpers without a restart; a brand-new `input_number` starts at its `min`, so set it right after the reload — seen 2026-09-04 on mia). **`reload_all` cannot load an integration that was not loaded yet** — the first `template:` block on mia needed `POST /api/services/homeassistant/restart` (the call itself times out because the API goes down; poll `/api/states/<new entity>` until it answers, ~1 min). **Storage-mode dashboards** (`/config/.storage/lovelace.<id>`) are not editable through REST and are cached in memory, so do not edit the file: use the websocket API (`lovelace/config` → `lovelace/config/save`, url_path from `.storage/lovelace_dashboards`) — `python scripts/ha_lovelace_add_entities.py <site> <url_path> <entity…>` does it for a history-graph card (2026-09-04). **HACS plugins install over the same websocket** (`hacs/repositories/list` → `hacs/repository/download`, resource auto-registered under `/hacsfiles/…`): `python scripts/ha_hacs_install.py <site> <owner/repo>` — used for `dbuezas/lovelace-plotly-graph-card` and `punxaphil/custom-sonos-card` on mia (2026-09-04). **HACS integrations** use the same script with a third argument — `python scripts/ha_hacs_install.py <site> <owner/repo> integration` — then `POST /api/services/homeassistant/restart` (a freshly downloaded custom component has **no config flow until the restart**; mia was back in ~40 s, `GET /api/config/config_entries/flow_handlers` lists the domain once it is loadable) and the entry via `POST /api/config/config_entries/flow {"handler": "<domain>"}` → `POST …/flow/<flow_id> {fields}` — used for `mudape/iphonedetect` on mia (2026-09-05). **Person entities** are storage-based: edit over the websocket with `person/list` → `person/update {person_id, name, user_id, device_trackers}`; device/entry renames with `config/device_registry/update {device_id, name_by_user}` and `config_entries/update {entry_id, title}` (entity ids untouched). **Whole dashboards** (create + config) are applied from yaml by `scripts/proxmox/homeassistant/mia-homeassistant/dashboards/apply_dashboard.py <file.yaml>` (`dashboard:` + `config:` blocks; see that folder's README). **Reload an integration** with REST `POST /api/config/config_entries/entry/<entry_id>/reload` (entry ids from websocket `config_entries/get`; there is no websocket `config_entries/reload`) — needed e.g. for Sonos to re-read favorites added in the Sonos app (2026-09-04). Sonos speakers answer UPnP directly on the LAN (`http://<ip>:1400`, SOAP `ContentDirectory#Browse` of `FV:2` = favorites) via `devtool.py lan mia <ip> "curl …"`; IPs are in the HA device registry `configuration_url` (mia: living room .82 Arc Ultra, study .83 Era 100 — zone renamed Den → Study on the speaker 2026-09-06, kitchen .84 Era 100; the **Sub 4** bonded to the Arc Ultra is invisible to HA — `ZoneGroupTopology#GetZoneGroupState` on the Arc lists it as a `Satellite`, `RINCON_F85C240023E0…`, MAC `f8:5c:24:00:23:e0` — reserved `.85` `sonos-sub-4` on the UCG 2026-09-06). **WLED** controllers (mia `.60/.61/.64/.65/.66`, Gledopto, WLED 16.0.1; `.66` = guest bedroom, 24 LEDs, MAC `68:fe:71:81:49:b0`, UCG reservation `wled-WLED-Gledopto`, added to HA + `light.all_wled` 2026-09-08; `.64` (MAC `88:57:21:bb:db:84`) has been offline since 2026-09-08 18:08Z) answer `http://<ip>/json/info` (and `/presets.json`, `/json/state`) on the LAN; in HA they are `wled_60/61/64/65` (renamed 2026-09-05/06). `.65` (127 RGBW LEDs: rack 0–68 = *Front of Rack* 0–38 + *Side of Rack* 38–68, tail 68–127 whose cap/plate light is 77–117; MAC `88:57:21:bc:01:9c`; presets 3 "Print Issue" / 4 "Default (Day-Night blend)" (three layers: 0 *Day (Flow Stripe)* 0–68, 1 *Night (Colorwaves)* 0–68 with `bm` 2 additive since 2026-09-08, 2 *Cap/Plate* 77–117; stored as pure day) / 5 "Door Open" / 7 "Discrete (Colorwaves)" = the pure night look / 9 "Default + Cap/Plate" = the pure day look / 8 "Selective Cap/Plate" obsolete) is driven by the P2S through `packages/p2s_led.yaml` on mia HA — door open → 5, print issue → 3, else 4 with its three layers dialled by the shared sun dial `sensor.sun_night_mix` (`packages/sun_night_mix.yaml`: 0 % above `input_number.sun_day_elevation` 0°, 100 % below `input_number.sun_night_elevation` −6°, 1 % steps every 20 s from `custom_templates/sun_model.jinja`, which interpolates the elevation between HA's sunset/dusk timestamps because `sun.sun` only samples every 2 min in twilight; `sensor.p2s_led_layers` → `rest_command.wled_65_mix`, 20 s crossfade per step); the same dial drives the guest strip `.66` brightness (`packages/guest_led.yaml`, `rest_command.wled_66_brightness`, only while the strip is on); the decision is `sensor.p2s_led_preset`, applied **by preset id** with a `rest_command` to `/json/state` `{"ps": id}` (HA's WLED `select` only takes preset *names* and a rename broke the first version), names read back with a `rest` sensor on `/presets.json`; see the mia dashboards README. Note `rest_command`/`rest` are start-up-only domains — a package that introduces them needs `POST /api/services/homeassistant/restart`, `reload_all` is not enough (same as the first `template:` block). Once they are loaded, `reload_all` does pick up a **new** `rest_command` and new `json_attributes` on a `rest` sensor (2026-09-07: `rest_command.wled_65_mix` and attribute `7` appeared without a restart). A zeroconf WLED discovery can carry a stale host (the `.65` entry landed in `setup_retry`); the fix is the same as for `.64`: user flow with the right `host` → `already_configured` repoints it → reload. **WLED preset mechanics (learned on `.65`, 2026-09-06)**: a preset holding a per-LED pixel map (`"i":[start,stop,"RRGGBB",…]`, what preset 8 is) can only be stored as a raw API command — POST the object to `/json/state` with `"psave":<id>,"o":true,"n":"<name>"` (`"o"` = save the object as sent; a plain `psave` serialises the current state and drops the map; presets can be read back from `/presets.json`). The map only sticks on a segment that already exists: when the same request creates or re-bounds the segment, `setGeometry` marks it for reset and the next frame clears its pixel buffer — preset 8 works on top of 4, but a merged copy applied after 3 or 5 (both delete segment 3) came up black every time. For a static area use a plain solid segment instead: preset 9 = preset 4 + segment 3 `77–117`, fx 0, col `[255,227,125,0]` — verified lit from 3, 4 and 5 and it survives boot. `{"ps":N}` is a no-op while N is already the current preset (`presetCycCurr != currentPreset` in json.cpp) — POST the state itself to re-apply. `transition` is in 100 ms units (preset 4's 50 = 5 s), so read pixels ≥ 6 s after a switch or you see the crossfade. **Segment blending (measured 2026-09-07 with solid colours)**: overlapping segments composite in id order; `bm` = 0 top (alpha over), 1 bottom, 2 add, 3 subtract, 4 difference, 5 average, 6 multiply, 7 divide, 8 lighten, 9 darken, 10 screen, 11 overlay, 12 hardlight, 13 softlight, 14 dodge, 15 burn, 16 stencil (order from the `blendMode` comment in FX.h). Segment opacity is applied in gamma space — a layer at `bri` renders raw = colour × (bri/255)^(1/2.8) (colour gamma 2.8 is on in `/json/cfg` `light.gc.col`), so `bri` 128 reads 199 in the buffer and the light output is linear in `bri`; with `bm` 0 the result is top×α + below×(1−α), α = (bri/255)^(1/2.8). A linear dissolve between two full-length layers: do NOT use `bm` 0 with only the top layer dialled — its smallest non-zero opacity (`bri` 1 → α 0.14) already cuts the layer below by 40 %, the harsh step seen at dusk 2026-09-07; use `bm` 2 (add) on the upper layer and dial both, lower `bri` = 255·(1−m)^2.8, upper 255·m^2.8 (raw factors sum to one, no clipping, and the integer steps sit where a layer is physically negligible); `bri` 0 turns a segment off (and `bri` > 0 back on, both transitioned); dialling opacities clears `ps` to −1 (HA's preset select goes blank). **A WLED strip can silently ignore a `/json/state` command**: on 2026-09-08 `.66` answered `{"success":true}` to brightness increases for ~10 min while keeping its old value (decreases and, later, everything went through; ARP/MAC consistent, no nightlight/sync/live, nothing in the firmware refuses a value — cause unknown), so the LED executors read the strip back (`rest_command` **GET** `/json/state` with `response_variable`, `after.content.bri` / `after.content.seg[i]`) 3 s after each command and re-send once, counting it (`counter.p2s_led_resends`, `counter.guest_led_resends` on the dashboards) — and they check on/off the same way, because **HA's mirror of a WLED entity can go stale**: `light.wled_66` showed `off`/no brightness for minutes while the strip was on at 255 (2026-09-08; an HA restart or a reload of the WLED config entry refreshes it). `counter:` was a new integration on mia HA, so its first appearance needed a restart (26 s), like the first `template:`/`rest_command:` blocks. Commands sent *during* a running fade are fine (tested: global `bri` and segment `bri` with `tt`). The UniFi controller's client list is readable with the `.env` view-only account through the socat relay: from mia-proxmox `POST https://127.0.0.1:8443/api/auth/login` (cookie + `X-CSRF-Token`), then `GET /proxy/network/api/s/default/stat/sta` (connected) and `rest/user` (known; `use_fixedip`/`fixed_ip` = the reservations) — how the WLED reservations were confirmed 2026-09-08. `GET /json/live` is gone in WLED 16 (501): `python scripts/wled_live.py <site> <ip>` reads the live pixels over the websocket peek (`{"lv":true}` → binary `L` frames of RGB triplets) through the site's Proxmox host and prints lit ranges per segment. **Config flows over REST**: `POST /api/config/config_entries/flow {handler}` → `POST …/flow/<flow_id> {step data}` (confirm a zeroconf discovery with `{}`), options with `POST /api/config/config_entries/options/flow {handler: <entry_id>}`; reload with `POST /api/config/config_entries/entry/<id>/reload`. **`192.168.2.63` FancyLEDs (Tuya chip) has no open port and no LAN broadcasts — cloud-only, do not retry local control** (probed 2026-09-05 from mia-proxmox). **`/api/error_log` is gone in HA 2026.8** (404) — read the log over the websocket (`system_log/list`; entries carry the `exception` traceback). **Integration diagnostics**: `GET /api/diagnostics/config_entry/<entry_id>` returns the JSON download (full device state + feature table — how the P2S facts were read, 2026-09-05). `GET /api/config/config_entries/flow` is 405 and websocket `config_entries/flow/progress` lists only *discovery* flows — a user-started flow whose `flow_id` you dropped is invisible; it expires harmlessly, start another. **HA config flows over REST**: fields with a `number` text selector still expect **strings**, and an `expandable` section is submitted as a **dict** under its name (seen on `bambu_lab`, 2026-09-05) **The SSH app cannot update itself** (2026-12-04): `ha apps update a0d7b954_ssh` → "App a0d7b954_ssh can't update itself!" (the `ha` CLI runs inside it). Update it over REST instead: `devtool.py ha <site> POST /api/services/update/install '{"entity_id":"update.advanced_ssh_web_terminal_update","backup":true}'` (admin token). Its shell is **zsh**: quote globs (`'--include=*.yaml'`) or zsh aborts with "no matches found"; `ha addons` still works but `ha apps` is the current name. **HACS is gone since HA 2026.11** (bnu/bg/mia on 2026.11.3 since 2026-12-05): it became the built-in **`marketplace`** integration (`custom_components/hacs` removed, `.storage/marketplace.*`; update entities keep their `update.<name>_update` ids). `update.install` refuses with "Open the Marketplace and read the warning first…" until the **calling user** has accepted the first-run warning — websocket `{"type": "marketplace/warning/accept"}` (admin; what the UI's Continue button sends): `python scripts/ha_marketplace_accept.py <site>…`. **Standing rule (Eduardo 2026-12-05): always accept this warning, never ask — and read each item's README + release notes yourself before installing/updating it.** Accepted for Eduardo's user on bnu, bg, mia 2026-12-05. The `hacs/*` websocket commands above and `scripts/ha_hacs_install.py` predate this and no longer exist on 2026.11 (`hacs/repositories/list` → `unknown_command`, bnu 2026-12-21). The `marketplace/*` equivalents that work (bnu 2026-12-21): `marketplace/repositories/list {categories}`, `marketplace/repositories/add {repository: owner/name, category}` (custom repository), `marketplace/repository/info {repository_id}`, `marketplace/repository/install {repository: <id>}` — then restart for an integration. **Tuya devices go local with Tuya Local** (not in the default list; added as custom repo): `scripts/proxmox/homeassistant/TUYA_LOCAL.md` |
| Windows 11 VM | `<region>-win11` | ~~SSH~~ → guest agent (§4) → RDP | `eduardocenci` | ~~key~~ **broken** | **None of the four is reachable (2026-12-19)**: bnu VM 103 and mia VM 101 are stopped (onboot off), bg and fln are offline sites. When one is running, use the QEMU guest agent (`devtool.py guest <site> <vmid>`) — it needs the VM on. SSH key auth was REJECTED on all four since ≤2026-08-28 (paramiko AuthenticationException; no password fallback). Default shell is **PowerShell**. No SFTP — `push`/`pull` go through base64 |
| Raspberry Pi | `<region>-raspberrypi` | SSH | `eduardocenci` | `RASPBERRYPI_PW` (key only from cenci-surface9 at bnu/mia) | SFTP OK. `sudo` is passwordless on bnu/mia/bg but **asks a password on fln** (seen 2026-08-26, mia confirmed 2026-08-29) — plain `docker` works everywhere (user in `docker` group); for root-only cmds on fln pipe the password: `devtool.ssh_run(dev, "sudo -S <cmd>", input_bytes=(ENV["RASPBERRYPI_PW"]+"\n").encode())`. **Plain OpenSSH from this machine is NOT reliable on the rack Pis** (2026-09-01): bnu/bg answered `Permission denied (publickey)` to the key, mia/fln had no known host key — `devtool.py run` (paramiko, key → `RASPBERRYPI_PW` fallback) worked on all four; ara-raspberrypi accepts plain `ssh` with the key. **Git Bash rewrites POSIX-looking arguments before Python sees them (MSYS path conversion)**: `devtool.py pull bnu-proxmox /tmp/x.tgz out.tgz` was asked for `C:/Users/eduar/AppData/Local/Temp/x.tgz` (remote `/tmp` → Windows temp, 2026-10-29) and long local `/c/Users/.../AppData/Local/Temp/claude/...` paths come out truncated — prefix the call with `MSYS_NO_PATHCONV=1` (or run it from PowerShell) and `push`/`pull` work as designed (SFTP, a 57 KB file OK). The `echo <base64> \| base64 -d > /tmp/x.sh` trick through `run` is capped by the Windows command line (`Argument list too long` at ~75 KB of base64) — bigger files go `push` → `/tmp` on the Proxmox host → `pct push 101 /tmp/x <path in the LXC>`. `run`/`guest` read the channel with a 120 s timeout (`ssh_run(timeout=120)`): a longer remote job dies with `PipeTimeout` while the job itself may keep running — launch anything slow with `nohup … > log 2>&1 &` and poll (psvis `render_test.py`, 2026-10-29). **Line endings (2026-09-10)**: this checkout has `core.autocrlf=true` — the index is LF but working-tree text files are CRLF (`git ls-files --eol <path>` → `i/lf w/crlf`), so anything shipped verbatim from the tree (`cat f \| ssh … 'cat > f'`, scp, base64) lands with `\r`; a `#!/usr/bin/env python3` shebang then dies with `env: 'python3\r': No such file or directory` (the rebuilt `canteiro-timelapse` on ara lost the 16:00 grab that way). Ship the raw blob — `git cat-file -p HEAD:<path>` (NOT `git show HEAD:<path>`, which applies the CRLF conversion here) — or run `sed -i 's/\r$//' <file>` on the target before building. **WAN speedtest on demand**: `curl -X POST "http://<site>-raspberrypi:5000/api/speedtest/run?wait=1"` (~20 s, returns the stored row; Ookla CLI → Cloudflare fallback), history at `GET /api/speedtest?limit=N` — see globalnet `docs/runbooks/monitoring.md` → *WAN speedtest* |
| GL-KVM | `<region>-glkvm` | SSH → web `http://<host>` | `root` | `GLKVM_PW` (key only from cenci-surface9 at bnu/mia) | **mia: no ATX power board** — the KVM cannot press the minipc's power button; power-on is Wake-on-LAN from the Pi (MIA site specifics). Runs **dropbear**: the authorized key is in `/root/.ssh/authorized_keys`; `/etc/dropbear/authorized_keys` is empty on bnu and mia (2026-12-19). SFTP may fail → devtool falls back to base64 |
| Claude's Linux VM (bnu only, VM 107) | `bnu-proxmox-linux` | Claude Remote Control (cloud session, `_host`) → SSH → Proxmox noVNC console | `claude` | Remote Control: account-bound; SSH: **key only** — Eduardo's Mac key and this machine's (`netoverview-deploy`, via cloud-init) | Ubuntu 24.04 desktop VM; `~/repos` clones, `~/GoogleDrive` mount, `~/OneDrive` download-only copy. Since 2026-12-17 — see §4 *bnu-proxmox-linux* |
| Synology NAS | `mia-nas-ds918plus` (alias `mia-nas`) | SSH → DSM web `:5000` | `MIA_NAS_SSH_LOGIN` | `MIA_NAS_SSH_PW` (key only from cenci-surface9) | Only at mia. Power off/on remotely: `synopoweroff` (stop VMM guests first — it refuses silently while one runs) + WoL `python3 ~/wol.py nas` on mia-raspberrypi (not after the NAS lost power while off — press its button); see `scripts/synology/mia-synology/README.md`. Docker still needs root: `echo $PW \| sudo -S docker …`; compose is v1 at `/usr/local/bin/docker-compose` |

**Rule:** use the highest-priority interface that works, and fall back down the
list. Never open a browser unless every CLI/API option is exhausted.

### Tooling constraints on this machine
- **Verifying HA dashboards visually (2026-09-05):** the in-app Browser pane
  refuses LAN/tailnet URLs (`http://mia-homeassistant:8123` and
  `http://192.168.2.21:8123` both "denied or failed"). **Claude in Chrome**
  (`mcp__claude-in-chrome__*`, the desktop Chrome with its HA login) opens them
  fine: `navigate` → `computer` screenshot/zoom → `read_console_messages` →
  `javascript_tool` walking shadow roots (`hui-error-card`, `ha-web-rtc-player`
  `video.readyState`, custom-card fields). Strip `?token=` query strings from
  anything the JS returns or the tool blocks the whole result ("Cookie/query
  string data"). Sections-view geometry: a `column_span: 3` section has a
  **36-column grid** (`columns: 4` tiles clamp to their 6-column minimum) — size
  cards there in 36ths, `columns: full` is the safe choice for wide cards.
- `plink` and `sshpass` are **not installed** — do not use them.
- OpenSSH (`ssh`, via Git Bash) works for key auth; **paramiko** (installed) is
  the only way to do non-interactive password auth. `devtool.py` handles both.
- **Key auth to the Proxmox hosts, Pis, KVMs and NAS FAILS from mia-desktop and
  from `bnu-proxmox-linux`** (bnu and mia checked 2026-12-19; bg-raspberrypi
  refused mia-desktop on 2026-08-31): plain `ssh` →
  "Permission denied (publickey,password)" — neither key is in their
  authorized_keys (table *Which key opens what* above).
  `devtool.py` still reports OK because paramiko silently falls back to
  `PROXMOX_PW`/`RASPBERRYPI_PW`. Re-authorize the key or keep using the
  password path; `ssh -L` tunnels need the paramiko forwarder (§2).
- Finance-pipeline Python deps (`gspread`, `google-api-python-client`, `msal`,
  `faster-whisper`) installed on mia-desktop 2026-08-26 — local finance/ingest
  runs work here, but this machine has NO Drive-for-Desktop mount (no `G:`)
  and no ms365 MCP: Drive uploads and OneDrive share links defer to a
  mounted/Graph-capable run.
- Plain `ssh`/`scp` fail with "Host key verification failed" for hosts not yet
  in Git Bash's `known_hosts` (seen 2026-08-24 with `bnu-proxmox`); `devtool.py`
  is immune (paramiko `AutoAddPolicy`). Use `devtool.py pull`, not `scp`, to
  copy files off a device.
- Git Bash mangles remote paths starting with `/` — prefix with
  `MSYS_NO_PATHCONV=1` when passing them to a remote command.
- `push` (paramiko SFTP) can stall or drop mid-batch on a loaded host — seen
  2026-08-09 on bnu-proxmox at load ~22, where three files landed and the
  fourth hung until timeout. Reliable fallback for text files: base64 the
  content into a `run` command (`echo <b64> | base64 -d > /path`), which goes
  over the already-open exec channel instead of opening an SFTP subsystem.
- `devtool.py run` has a hardcoded **120 s timeout**, and when it fires the
  REMOTE command is killed mid-flight too (channel close → SIGHUP) — a
  `docker compose up` interrupted this way left the go2rtc container
  **Created but never Started** while the systemd unit was already stopped
  (2026-08-29: ~4 min camera-stack outage). For anything long (image builds,
  pulls): `nohup cmd > /tmp/x.log 2>&1 &` in one short call, poll the log in
  later calls. For service cutovers: pre-stage everything, keep the
  stop→start call short, and ALWAYS re-check state after a timed-out call.
- `devtool.py ha` has a hardcoded **15 s timeout** — too short for HA
  config-flow steps that validate a stream (generic camera flow probes RTSP
  server-side). Pattern that works: import `devtool` for `ENV` and do the
  request with `urllib` and a 120 s timeout (see the flow driven 2026-08-26
  for `camera.frigate_birdseye`). A flow answering
  `"errors":{"stream_source":"timeout"}` is **HA's own probe** timing out
  (readable signal), distinct from the client timeout (traceback).
- `pkill -f <name>` through `devtool.py run` **matches the SSH session's own
  command line** and kills the remote shell (session dies with no output,
  exit 127). Use the bracket trick: `pkill -f '[a]tvremote'`.
- **`devtool.py ha` tokens cannot reach `/api/hassio/*`** (Supervisor proxy →
  HTTP 401). For Supervisor operations (backups, add-on info, core/os update)
  SSH into the HA add-on and use the `ha` CLI **inside a login shell** —
  non-interactive sessions lack `SUPERVISOR_TOKEN`:
  `devtool.py run <site>-homeassistant "bash -lc 'ha supervisor info --raw-json'"`.
  The CLI's `--raw-json` output may have trailing shell noise — parse with
  `json.JSONDecoder().raw_decode`, not `json.loads` (seen 2026-08-28).
- **Parallel devtool SSH to the same Proxmox host** can throw paramiko
  "Error reading SSH protocol banner" — serialize connections per host and
  retry (seen 2026-08-28 on bnu/bg-proxmox). **Sequential bursts trigger it
  too** (2026-10-03, bnu-proxmox: `push` → `run` → `guest` back to back, ~5
  sessions in a few seconds → banner errors / `WinError 10054` for ~1 min,
  while `tailscale status` showed the node healthy). Recovers by itself; the
  robust pattern for multi-step work is **one** paramiko session —
  `devtool.ssh_client("bnu-proxmox")`, then `open_sftp().putfo(...)` +
  `exec_command("pct push 101 … && pct exec 101 -- bash -c '…' && pct pull 101 …")`
  + `sftp.getfo(...)` — with a retry/backoff around the connect.
  `devtool.py guest` alone costs 2 sessions (`pct list` lookup + the command).
- `mia-raspberrypi` and `mia-nas-ds918plus` were powered off earlier on
  2026-08-28 (SSH timeouts); Eduardo turned them back on the same evening and
  both are reachable again — a mia timeout means power/network at the site,
  not a method regression.
- **Long-running `ha` CLI ops (core/OS update) outlive the SSH channel** — the
  channel recv-times-out after ~2 min while the Supervisor keeps working.
  Fire-and-poll: launch the op, then poll `ha core info` / Supervisor issues
  from fresh connections. For HAOS specifically, never `ha host reboot` until
  the Supervisor raises its `reboot_required` issue (slow WANs stage the OTA
  late — seen at mia 2026-08-28). After any HA host reboot the Supervisor
  blocks add-on/OS ops for ~5 min ("system is not running - startup").
- **apt on hosts/Pis: always a detached `systemd-run --unit=...`** so SSH drops
  or an upgraded sshd can't kill dpkg mid-run; monitors must use piped
  `sudo -S -p ''` (apt can upgrade `sudo` itself and break passwordless sudo
  mid-run — seen on bg Pi 2026-08-28) and catch `BaseException`, because
  `devtool.py` calls `sys.exit()` (SystemExit) on connect timeouts during
  reboot windows.
- **Backup order on HA VMs: `ha backups new` BEFORE `qm snapshot`** — the
  snapshot's fsfreeze hook can freeze the Supervisor and block backups
  ("system is not running - freeze"); recovery is `ha backups thaw`
  (seen at bg 2026-08-28).
- Non-ASCII in remote output (accents, emoji) used to crash `devtool.py` on
  this machine's cp1252 stdout. Fixed 2026-08-09: `main()` reconfigures
  stdout/stderr to UTF-8 with `errors="replace"`, so no `PYTHONIOENCODING`
  prefix is needed. Undrawable glyphs render as `?` instead of losing the
  command's whole output.
- **HA Core DEBUG logs on HAOS: read them through the Proxmox guest agent.**
  On HA 2026.8 there is no `/config/home-assistant.log` any more (only an
  empty `.log.fault`), the SSH add-on's `ha core logs` answers
  `401: Unauthorized` and the add-on has no `docker`. What works (mia,
  2026-09-05): `MSYS_NO_PATHCONV=1 python scripts/devtool.py guest mia 100
  "docker logs --since 30m homeassistant 2>&1 | grep -a zigpy_znp"` — HAOS
  answers `qm guest exec`, and the Core container is named `homeassistant`.
  `GET /api/error_log` only carries WARNING and above, so raise levels first
  with `POST /api/services/logger/set_level {"zigpy_znp":"debug"}`.
- **Git Bash mangles absolute-path ARGUMENTS before devtool ever sees them**
  (MSYS path conversion): `/api/states` becomes `C:/Program Files/Git/api/...`
  (ha → InvalidURL) and a remote `/tmp/x` becomes the Windows `%TEMP%` path
  (push writes to the wrong remote file). Prefix every `devtool.py` call whose
  arguments carry absolute paths (`ha`, `push`, `pull`, and `run`/`guest`
  command strings starting with `/`) with `MSYS_NO_PATHCONV=1` when running
  from Git Bash (seen 2026-08-29). Same story for local tar: `tar -f C:\…`
  reads `C:` as a remote host — add `--force-local`.

### Zigbee gateways (SLZB-06 / SLZB-06U) — HTTP API (learned 2026-09-01)

LAN-only at every site (§2), so everything goes through
`devtool.py lan <site> <ip> "curl …"`. Two quirks first: the UI serves
**gzip** (always `curl --compressed`, or you get binary noise), and the web
UI is **unauthenticated fleet-wide** (`auth.enabled: false`, login/pass still
`admin`/`admin`) — no credential needed, and none exists in `.env`.

| Need | Endpoint |
|---|---|
| Device identity, versions, **channel** | `GET /ha_info` |
| Live sensors (temps, uptime, `auto_zigbee`) | `GET /ha_sensors` — `socket_uptime` (s) resets every time ZHA's TCP connection drops: the cheapest drop counter (bg, 25/12/2026). The settings pages' `uptime` reads `[U_time]^ D^HH^MM` (days, hours, **minutes**), not seconds |
| Settings page HTML | `GET /api2?action=0&page=<n>` |
| **Current values of that page** | the `respValuesArr` **response header** of the same call (`curl -D -`) |
| Single param | `GET /api2?action=1&param=<espRev\|zbRev\|coordMode\|locale\|crash_info\|inetState>` |
| Device log | `GET /api2?action=5` |
| Core OTA from a URL | `GET /api2?action=8&fwUrl=<url>` |
| **Config backup (`.smbk`)** | `GET /api2?action=20` — ⚠ answered `UNKNOWN ACTION` on mia v3.3.1 (2026-09-05); `20` is not in the UI's action enum below, so treat the backup route as unverified |
| Save a settings form | `POST /settings/saveParams` (form fields + `pageId=<n>`) |
| **Push a core firmware file** | `POST /esp32update`, multipart field `update` |
| **Zigbee radio flash from a URL** | `GET /api2?action=6&fwUrl=<url>&fwVer=<rev>&fwType=0&baud=115200&fwCh=-1` (`fwType` 0 = coordinator) |
| **Zigbee radio flash from a file** | `POST /fileUpload?customName=/fw.bin` (multipart field `update`), then `GET /api2?action=6&local=1&fwVer=-1&fwType=0&baud=0&fwCh=2` |

The action numbers come from the UI's `/js/httpApi.js` (`api2.actions`,
read 2026-09-05 on v3.3.1): 0 page · 1 param · 2 wifi scan · 3 send hex ·
4 cmd · 5 log · **6 flash Zigbee** · 7 wifi connect status · **8 flash core** ·
9 zHub · 10 dev · 11 script · 12 IR · 13 buzzer · 18 AI. The radio firmware
index for the plain SLZB-06 (CC2652P, `hw_version` 170) is key **`"0"`** of
`…/slzb-06x-ota.php?type=ZB&format=slzb`; its 20240710 coordinator build is
`https://updates.smlight.tech/firmware/slzb06x/zigbee/slzb06/CC1352P2_CC2652P_other_coordinator_20240710.bin`
(180 140 bytes, md5 `b4d3720b31be2154079458ed93d4eda2`, "SLZB" header).
Keys 16/17 are the SLZB-06**U**/P7 builds — the P7 `.bin` is a different chip,
never push it to a CC2652P. `zb_channel` in `/ha_info` is `0` even on bnu with
a live ZHA session — it is not a "no network" signal.

Page numbers worth knowing: **7** = firmware update (`fw_ch`, `enabled`,
`chkHour`, `chkInterval`), 2 = network, 4 = auth, 8 = LEDs, 9 = time,
31 = backup/restore. English UI strings come from `GET /getLocale`.

**The `fw_channel` trap.** `/ha_info` returns two different things:
`sel_fw_channel` (the channel you *selected*) and `fw_channel` (the channel of
the firmware actually *installed*). **Everything downstream follows
`fw_channel`, not `sel_fw_channel`** — the web UI's update list and the Home
Assistant SMLIGHT integration alike. So a box running a `.dev` build keeps
being offered dev builds no matter what the selector says; selecting "Release"
is inert until the device is flashed onto a release build. Seen at fln on
2026-09-01: `sel_fw_channel: release` + `fw_channel: dev` on `v3.3.3.dev4`,
while HA offered `v3.3.8.dev3`. Verified against bnu/bg as controls
(both `v3.3.1`, `firmware_channel: release`, no dev offered).

**Automatic updates cover the Zigbee radio only.** The config key is literally
`zbSelfOta` (`{enabled, startHour, intervalD}`) and the locale strings are
"*Zigbee* firmware automatic update". **Core/ESP firmware has no auto-update in
SLZB-OS** — it is a manual flash, or an HA automation on
`update.<dev>_core_firmware`. Do not read the generic "Firmware updates check"
labels on page 7 as covering core; those fields live inside the Zigbee form.

**Core OTA: push from the LAN, don't pull from the vendor.**
`action=8&fwUrl=https://updates.smlight.tech/…` **failed at fln** (WiFi-attached
gateway): the device logged `[CORE OTA] | max retry count, connection to server
is lost` after ~110 s and stayed on the old image — harmless, but it never
flashes. What works is downloading the `.bin` onto the site's Proxmox host and
pushing it into the device:

```bash
# on <site>-proxmox: fetch the official release binary
curl -sS -o /tmp/fw.bin https://updates.smlight.tech/firmware/slzb06x/core/slzb-os-u-v3.3.1-ota.bin
# then push it — completes in ~30 s, device reboots itself
curl -sS --max-time 900 -F "update=@/tmp/fw.bin" http://<gw-ip>/esp32update
```

Do **not** try to serve the file over HTTP from the Proxmox host instead — the
auto-mode classifier blocks starting a listener, and the push above is simpler.
Take `GET /api2?action=20` first: it is the only rollback, **and it contains the
WiFi PSK in cleartext** — keep it out of the repo. Settings (including
`zbSelfOta`) survived a `v3.3.3.dev4` → `v3.3.1` downgrade.

Firmware index (used by the browser, not the device — fetch it from a host with
internet): `https://updates.smlight.tech/services/api/slzb-06x-ota.php?type=ESPs3`
for SLZB-06**U**, `type=ESP` for SLZB-06, `type=ZB&format=slzb` for the radio
(keyed by `hw_version`). Only entries with `prod: true` count as Release.

**`crash_info` is the ESP reset reason, not a crash counter** — only **4**
(panic) and **7** (watchdog) mean a crash. `1` = power-on (bnu/bg's normal
steady state), `3` = software reset, i.e. a reboot you just caused.

**Writing settings: `--form-string`, never `-F`.** Values are POSTed as
multipart to `/settings/saveParams` with the page's `pageId`. curl's `-F`
treats a leading `<` as "read this value from a file", which silently breaks
every Brazilian timezone (`<-03>3`) with `curl: (26) Failed to open/read local
data`. Use `--form-string` for every field:

```bash
curl -sS -X POST http://<gw-ip>/settings/saveParams \
  --form-string 'tz=<-03>3' --form-string 'server1=pool.ntp.org' \
  --form-string 'server2=time.google.com' --form-string 'use12h=off' \
  --form-string 'pageId=9'
```

The JSON reply echoes a `changes` object, but **do not trust its field
mapping** — saving `chkHour=3&chkInterval=5` on page 7 echoed
`{"enabled":true,"chkHour":5}` while the values that actually persisted were
`chkHour: 3, chkInterval: 5`. Always read back via the `respValuesArr` header.
Likewise `needReboot: true` on page 7 overstates it: `auto_zigbee` flipped live
with no reboot.

State at 2026-09-01, after flashing fln back onto the release track and
normalising clocks + auto-update across the fleet:

| Site | Address | Model | Core | Zigbee radio | `zbSelfOta` | Clock |
|---|---|---|---|---|---|---|
| bnu | `10.1.1.132` | SLZB-06 | v3.3.1 | 20240710 | on 03:00 / 5 d | `<-03>3` |
| bg | **`10.1.3.12`** (reserved; Wi-Fi since 2026-12-22, was `192.168.0.116`) | SLZB-06 | v3.3.1 | 20240710 | on 03:00 / 5 d | `<-03>3` |
| fln | `192.168.0.188` | SLZB-06U | v3.3.1 (was v3.3.3.dev4) | 20260311 | on 03:00 / 5 d | `<-03>3` |
| mia | **`192.168.2.12`** (reserved) | **SLZB-06U** (replaced 2026-09-06; old SLZB-06 radio dead) | `v3.2.6.dev3` (dev; flashed to v3.3.1 on 2026-09-06, **reverted 2026-09-09** while chasing the join failure — the revert was not the fix, re-flash to v3.3.1 at leisure) | **20240710** (flashed 2026-09-09; shipped 20221226) | on 03:00 / 5 d (set 2026-09-06) | `EST5EDT,…` (set 2026-09-06) |

All four were shipped on `EET-2EEST` (the vendor default) until 2026-09-01 —
their "03:00" update window was really 22:00 the previous day. Site timezones
come from each site's own HA (`GET /api/config`): bnu Blumenau, bg Bento
Gonçalves, fln Florianópolis (all `America/Sao_Paulo` → `<-03>3`), mia Eastern
(`EST5EDT,M3.2.0/2:00:00,M11.1.0/2:00:00`).

> ⚠ **mia's gateway drifted twice on DHCP** (`.251` → `.254` in Aug 2026,
> and an earlier ply/mia IP conflict) because the whole rack sat inside a
> 55-address DHCP pool. Since the 2026-09-04 cutover it has a UCG reservation
> at **`192.168.2.12`**. `192.168.0.251` was the USW Ultra
> (`28:70:4e:ee:80:ab`, SSH only, no HTTP) — that is what made it look like
> "the gateway is down". **2026-09-06: the dead SLZB-06 (`88:57:21:6a:53:ef`)
> was replaced by an SLZB-06U** — Ethernet MAC **`9e:13:9e:37:1a:58`** (what
> UniFi/ARP and `architecture.yaml`'s `netoverview_probe` see; the device's
> own `/ha_info` and HA's `smlight` unique id report the base MAC
> `9c:13:9e:37:1a:58`), coordinator IEEE `00:12:4b:00:3e:49:b8:e7`. The
> `.12` reservation was moved to the new MAC (UniFi refuses a second client
> on the same `fixed_ip` — `api.err.FixedIpAlreadyUsedByClient` — even with
> `use_fixedip: false`, so the dead unit's record was first parked on
> `192.168.2.254`, name `mia-zigbee-slzb06-dead`), then an ESP reset
> (`GET /api2?action=4&cmd=3&idx=0`) made the new unit renew onto `.12` in
> ~9 s. mia HA now has a **ZHA** entry on `socket://192.168.2.12:6638`
> (znp, 115200, formed 2026-09-06: PAN `F1D1`, channel 20, random keys) and
> a fresh **`smlight`** entry `SLZB-06U` (old `SLZB-06` entry deleted).
> ZHA config is done through the flow, never by hand-editing `.storage`.

**ZHA setup attempt 2026-09-05 (mia) — blocked by the radio, not by HA.**
The ZHA config flow can be driven entirely over REST
(`POST /api/config/config_entries/flow {"handler":"zha"}`, then
`path: "Enter Manually"` → `radio_type: "ZNP = Texas Instruments …"` →
`{path: "socket://192.168.2.12:6638", baudrate: 115200, flow_control: "none"}`
→ `setup_strategy_advanced` → `form_initial_network`, then re-`POST {}` while
the step is `progress`); the bnu entry it mirrors is `radio_type: znp`,
`socket://10.1.1.132:6638`, 115200, `flow_control: null`. mia HA has no
`zigbee.db` and the coordinator NVRAM holds no network (the flow only offers
*form new* / *upload backup*, not *reuse*). The probe succeeds, but
**formation aborts with `cannot_form_network` ("too much RF interference")**.
That text is zigpy-znp's label for *any* timeout: the debug log shows
`BDBStartCommissioning(NwkFormation)` → `StateChangeInd(StartingAsCoordinator)`
and then nothing for 60 s — the CC2652P never reports formation success or
failure. It happens already on the ephemeral "form quickly" network on
channel 11, i.e. before any energy scan, so it is not a channel choice. mia's
radio is the only one still on **20221226**; bnu/bg (identical SLZB-06,
`hw_version` 170) run **20240710**. With Eduardo's go the radio **was flashed
to 20240710 via the file route above** (upload from mia-raspberrypi, `ok`,
log: `zb ota task | Starting OTA … Serial speed changed to: 115200` ~7 s
later; `/ha_info` then reports `zb_version: -1` because that field is the
*configured* `fwVer`, not read from the chip) — and **formation still hangs
identically**, also after `CMD_ZB_RST` (`GET /api2?action=4&cmd=1&idx=0`,
log `api | Radiomodule reset: CC2652P`). So it is not firmware, not NVRAM
(zigpy-znp clears NV before forming) and not channel choice.

**The gateway's own energy scan hangs too.** SLZB-OS exposes one:
`GET /api2?action=4&cmd=5&idx=0` answers `ok` and the result arrives as an
SSE event `ZB_ENERGY_SCAN_DONE` (`{"energy": …}` or an error) on
`GET /events` (`curl -sN`). At mia nothing but `: PING` and one `WHTNW`
event arrived in 75 s — twice. Every RF operation on this CC2652P (formation,
ED scan) never completes while MT/NVRAM traffic is fine — the signature of
an RF core that does not answer (hardware), possibly thermal:
`/ha_sensors` reads **`esp32_temp` 95.0 °C / `zb_temp` 91.4 °C** at mia vs
43.9 / 41.0 °C at bnu (HA's SMLIGHT entities show the same as 202 °F /
197 °F; room is 22 °C). PoE draw is normal-low — **0.86 W on USW Flex 2.5G
8 PoE `a8:9c:6c:0a:a3:5e` port 3** (UniFi `stat/device` `port_table`; the
SLZB is *not* on the USW Ultra). **The temperature is a sensor lie**: Eduardo
felt the case (not hot) and the unit still read 96 °C 35 s after a cold
boot. Cold PoE power-cycle done 2026-09-05 with his approval
(`POST /proxy/network/api/s/default/cmd/devmgr
{"cmd":"power-cycle","mac":"a8:9c:6c:0a:a3:5e","port_idx":3}` → `rc: ok`,
gateway back in ~25 s) — **formation still hangs identically**.
**Verdict: the mia SLZB-06's CC2652P radio is dead (RF core unresponsive) —
replace the unit.** Nothing remote is left to try; a replacement SLZB-06/06U
goes on the same `.12` reservation and the ZHA flow above then applies
unchanged. The other SLZB-OS `CMD` codes (all
`GET /api2?action=4&cmd=<n>&idx=0`): 0 router reconnect · **1 radio reset** ·
2 radio BSL · 3 ESP reset · 4 clear log · **5 energy scan** · 9 hard reset ·
10 temp calibration · 11/12/14 IEEE write / read factory / read current.
Debug logging for `zigpy`, `zigpy_znp` and `zha` was raised to `debug` on mia
HA for this and could not be lowered again from this session (classifier);
`logger.set_level` back to `warning`, or a HA restart, clears it.

**Resolved 2026-09-06 with a new SLZB-06U** — the flow above worked first
time on the new radio, which confirms the old unit was hardware. Two things
the replacement taught: (1) a factory-fresh SLZB already holds a formed
network in NVRAM, so `choose_formation_strategy` offers **`reuse_settings`**
(plus `upload_manual_backup` / `form_new_network`) — and that reused network
carried the well-known Z-Stack default key
`01:03:05:07:09:0b:0d:0f:00:02:04:06:08:0a:0c:0d`; **always pick
`form_new_network`** (the entry from `reuse_settings` was deleted and
re-formed with random keys, ~35 s in `progress`). (2) HA's zeroconf
`smlight` discovery keeps the *pool* address the box was first seen on;
confirming it after the reservation moved the box to `.12` aborts with
`cannot_connect` — use the user flow (`{"handler":"smlight"}` →
`{"host":"192.168.2.12"}`) instead, then delete the stale `zha` zeroconf
flows (`DELETE /api/config/config_entries/flow/<id>`). Fleet settings were
applied to the new box the same day (page 9 `tz=EST5EDT,…`, page 7
`enabled=on&chkHour=3&chkInterval=5` — the checkbox needs **`on`**, a literal
`true` is ignored). It shipped on `v3.2.6.dev3` (dev channel) and was **flashed
to v3.3.1 the same day** with the LAN push route — from **mia-raspberrypi**, not
mia-proxmox: the Proxmox host cannot resolve `updates.smlight.tech` at all
(`curl: (6) Could not resolve host`, 20 s DNS timeout), while the Pi downloads
the 3.8 MB image in seconds. Push took ~10 s to reboot; `fw_channel` flipped to
`release`, tz / auto-update / the `.12` lease and both HA entries (ZHA, smlight)
survived untouched, ZHA devices stayed available. Two caveats: **`api2?action=20`
(config backup) answers `UNKNOWN ACTION` on this SLZB-06U** on both the dev build
and v3.3.1 (so there was no rollback file — the only settings were re-applied by
hand anyway), and the vendor OTA index JSON is not a flat `prod` list on the
`ESPs3` feed (parse it before trusting it).

**Radio firmware 20221226 on the SLZB-06U cannot admit new devices (found
2026-09-09).** Symptoms over three days: permit-join acknowledged by the radio
(`MgmtPermitJoinReq.Rsp SUCCESS`) yet a second SNZB-01P and a second 3RDS17BZ
never produced a single frame at the coordinator, even held next to it; ZHA
reload, radio reset (`cmd=1`) and reverting the core to `v3.2.6.dev3` changed
nothing, except that on the old core the 3RDS17BZ became *visible* as a
**join loop**: `TCDevInd` → interview OK → `device_left` → re-associate with a
new NWK every 10–30 s, `Cancelling previous initialization task` ×10, never in
the device list. The two devices paired on 2026-09-06 kept working throughout.
**Fix: flash the radio to 20240710** (vendor index key **16** = SLZB-06U:
`https://updates.smlight.tech/firmware/slzb06x/zigbee/slzb06u/CC1352P2_CC2652P_launchpad_coordinator_20240710.bin`,
file route from mia-raspberrypi: `POST /fileUpload?customName=/fw.bin` then
`GET /api2?action=6&local=1&fwVer=20240710&fwType=0&baud=0&fwCh=2`; log `zb ota
task | Starting OTA … Serial speed changed to: 115200` 7 s later = done). The
network (PAN `F1D1`, ch 20, keys, both children) **survived the radio flash
untouched** — no ZHA restore needed, `zha/network/settings` reports
`Z-Stack 20240710` — and the looping sensor completed its join within a minute.
Take `zha/network/settings` (full backup incl. keys) before any radio flash
anyway. Lesson for the fleet: a new SLZB unit on 20221226 must be flashed to
20240710 *before* pairing anything, not after two devices are on it.

**Automating core updates.** Since SLZB-OS will not do it, fln HA carries
`automation.slzb_06u_atualizar_firmware_core_automaticamente_canal_release`
(created 2026-09-01): triggers on `update.slzb_06u_core_firmware` being `on`
for 1 h, refuses anything whose `latest_version` contains `.dev`, calls
`update.install`, and raises a persistent notification with the result 10 min
later. Note `update.install` drives the **device-side** download — the same
path that failed over WiFi at fln — so treat a still-`on` entity after the
automation runs as the signal to fall back to the LAN push above.

## 4. Guests: VMs, LXCs and containers

**Several guests of one host offline together, host itself up → check the disk pool first** (disco cheio; bnu
2026-12-10): `devtool.py run <site>-proxmox "lvs pve/data; qm status 100 --verbose | grep qmpstatus"`. At 100 %
every guest's writes fail; `qm list` still says `running` while HA is paused (`io-error`). Do **not** restart
guests before making room — steps in globalnet `docs/runbooks/disk-pool.md`. globalnet warns Casa SmokeTests at
85 % / 95 % (`/api/fleet-alerts`, since 2026-12-11).
Then check that guests restarted on their **old LAN address**: before 2026-12-11 bnu LXC 101 (`10.1.1.126`) and
105 (`10.1.1.160`) were DHCP leases with no reservation and came back as `.130`/`.135` — now static in `pct config`
and reserved on the EdgeRouter (see *bnu EdgeRouter X* above).

Guests other than the Win11 VMs (and `bnu-frigate` and the three `<site>-proxmox-docker` LXCs) have **no tailnet name of

**Host DNS trap (found 2026-12-05, mia):** tailscaled forwards every non-tailnet lookup to `/etc/resolv.pre-tailscale-backup.conf`. mia-proxmox's still pointed at `192.168.0.1` (the router before the 2026-09-04 IP-plan cutover; now `192.168.2.1`), so all public DNS failed and apt had been stale since 2026-09-03. Fixed: backup conf → `192.168.2.1` (old copy `/root/…bak-w2b`) + `systemctl restart tailscaled` (detached). After any router/IP change, check `getent hosts deb.debian.org` on the host.

**LXC DNS trap (found 2026-12-04):** an LXC with no `nameserver` in `pct config` inherits the host's
`/etc/resolv.conf`, which on every Proxmox host is Tailscale-managed (`100.100.100.100` only) — the
container cannot reach that resolver, so `apt-get update` silently fails and the guest rots (bg LXC 102
Plex: lists stale since 2026-08-18). Fix: `pct set <id> --nameserver '1.1.1.1 8.8.8.8'` (persists, applied
on next start) + write the same into the guest's `/etc/resolv.conf` for immediate effect. **The old bg router
(HUMAX `192.168.0.1`, until 2026-12-22) did not answer DNS**; the UDR (`10.1.3.1`) does. bnu LXC 101/105 resolve fine.
**The same trap applies to mia-proxmox itself** (see *MIA site specifics*): its apt lists are stale since
2026-09-03 — fix before its next host upgrade.
their own** — reach them through their Proxmox host.

```bash
python scripts/devtool.py list bnu              # VMs + LXCs + docker in each LXC
python scripts/devtool.py guest bnu 101 "docker ps"      # LXC  -> pct exec
python scripts/devtool.py guest bnu 107 "uptime"         # VM   -> QEMU guest agent (VM must be running)
```

- **LXC** → `pct exec <vmid> -- …` from the host.
- **VM** → **QEMU guest agent**, enabled fleet-wide on 2026-07-30; it answers only
  while the VM is running (all four Win11 VMs are off or offline, §3). `devtool.py
  guest` picks PowerShell for Windows guests and `/bin/sh` for Linux ones, and
  polls `qm guest exec-status` for commands that outlive `qm`'s wait window.
- LXCs do **not** use the QEMU agent — Proxmox talks to containers directly.
- **Files in/out of an LXC**: stage through the Proxmox host —
  `devtool.py run bnu-proxmox "pct pull 105 /config/config.yml /tmp/f.yml"`
  then `devtool.py pull bnu-proxmox /tmp/f.yml ./f.yml` (reverse: `devtool.py
  push` + `pct push`). Used for the bnu Frigate config — see
  `scripts/proxmox/frigate/bnu-frigate/README.md`.
- Docker containers live inside LXC 101 on bnu (`bnu-proxmox-docker`: `waha`,
  `waha-listener`, `condfy-bridge`, `netoverview-agent`, `psvis-tracker`,
  `weather-fusion`, `registry`), inside LXC 102 on mia (`mia-proxmox-docker`: the `senior-*`
  stack, since 2026-10-29, and `registry`), inside LXC 104 on bg (`bg-proxmox-docker`, empty
  since 2026-12-05) — `devtool.py run <site>-proxmox-docker "docker ps"` for any
  of the three — and on each Raspberry Pi.

Current guest inventory (2026-07-30; mia 102 added 2026-10-29, bg 104 added 2026-12-05):

| Rack | VMs | LXCs |
|---|---|---|
| bnu | 100 homeassistant, 102 ubuntu (stopped), 103 Win11 (**stopped since 2026-12-19, onboot off** — disks kept, deletion not decided; the "Casa, financeiro" trigger it ran is down), 107 bnu-proxmox-linux (Claude's Ubuntu desktop VM, since 2026-12-17) | 101 bnu-proxmox-docker (hostname `docker` until 2026-12-05), 104 watchyourlan (stopped), 105 frigate (rootfs 144 GB since 2026-12-23) — 106 ollama **removed 2026-12-23** |
| mia | 100 mia-homeassistant, 101 Win11 (**stopped since 2026-12-05, onboot off** — Eduardo freed its 4 GB for LXC 102; `mia-win11` is offline on the tailnet until someone starts the VM) | 102 mia-proxmox-docker (added 2026-10-29; hostname `mia-docker` until 2026-12-05; 8 GB + 2 GB swap since 2026-12-05; also runs the private image `registry`), 103 mia-proxmox-runner (added 2026-12-05; GitHub Actions runner / image builder) |
| bg | 100 haos, 101 ubuntu, 103 Win11 | 102 plex, 104 bg-proxmox-docker (added 2026-12-05; Docker host on the tailnet, no containers yet — `scripts/proxmox/docker/bg-docker/`) |
| fln | 100 haos, 103 Win11 | — |

### bnu-proxmox-linux — Claude's Linux VM, Remote Control + rclone drives (added 2026-12-17)

Ubuntu 24.04 desktop VM (XFCE on `:0`, Firefox) on bnu-proxmox: 2 vCPU, 4 GB, user `claude` with
passwordless `sudo`; **8 GB + 2 GB swap since 2026-12-19** (was 4 GB, no swap), 48 GB disk. LAN `10.1.1.23` (EdgeRouter reservation since 2026-12-17, MAC `bc:24:11:6e:ae:1d`; gateway `10.1.1.2` — ping
0.5 ms avg, 0 % loss, 2026-12-17), tailnet node `bnu-proxmox-linux` (`100.120.152.88`). **VM 107** —
read from globalnet's live `/api/node-stats` (the one running QEMU guest of 2 vCPU / 4 GB with a `/`
filesystem; VM 102 "ubuntu" is a different, stopped VM). Registered in `devtool.py` as
`bnu-proxmox-linux`, in `globalnet/architecture.yaml` as `bnu_linux`, and nicknamed
`bnu-proxmox-linux (VM 107)` on the bnu netoverview (by MAC).

**1. Claude Remote Control (how a cloud Claude Code session works on it — verified 2026-12-17).**
The VM's Claude app serves two folders, `claude-workspace` (`~/claude-workspace`) and `repos` (`~/repos`).
From a claude.ai/code session: `list_computer_folders` → `request_computer_folder` (bnu-proxmox-linux,
`claude-workspace`) → Bash/Read/Write/Edit with `_host: bnu-proxmox-linux`. What it took:
- **Update the Claude app on the VM first** — before the update both folders were listed as
  `not_available` ("that computer does not offer it to cloud sessions").
- The session owner must confirm, once per session, that they trust what is attached to it (an
  in-app card), or `list_computer_folders` refuses with `repository_trust_required`. Attaching a computer
  limits that session to trusted devices for good.
- The VM refuses cloud sessions any read or write of `~/.ssh/**` and `~/.claude.json`. A cloud session
  cannot add an SSH key — the person does it on the console (below).
- A background command started with `_host` never notifies the session — read its output file with
  `Read` + `_host`, stop it with `TaskStop` + `_host` (not `ps`/`pkill`: sandboxed, they see nothing).

**2. SSH — key only.** `ssh claude@bnu-proxmox-linux` works from `cenci-macbook`
(`SHA256:3YtLzijV394q7iTnkp3P5jZfQfu8uOkbPMUO4WupMD4`) and from mia-desktop (`~/.ssh/id_ed25519`, comment
`netoverview-deploy`, `SHA256:6XWdkUVxjTE0NDIY56ZJFuC/ehIPYd6VaMRaYgvByU8`, put there by cloud-init), so
`devtool.py run bnu-proxmox-linux …` works. Password auth is refused (`Permission denied (publickey)`). **To add a key** — the Proxmox noVNC console has no clipboard
paste, so carry the key through OneDrive: drop the `.pub` in the OneDrive root, run
`rclone copyto onedrive:id_ed25519.pub ~/mac_id_ed25519.pub` on the VM, and on the console type
`cat ~/mac_id_ed25519.pub >> ~/.ssh/authorized_keys`.

**3. Proxmox web console** (`https://bnu-proxmox:8006` → the VM → Console): the desktop, for OAuth
sign-ins that need the VM's own browser. No paste.

**Cloud drives — rclone v1.76.1** (official `.deb` from downloads.rclone.org; Ubuntu's apt package is 1.60).
Config `~/.config/rclone/rclone.conf` (OAuth tokens — never copy it into the repo). Both remotes passed
`about` / `lsd` / `rcat` / `cat` / `moveto` / `deletefile` on 2026-12-17:

| Remote | What | OAuth client | Notes |
|---|---|---|---|
| `gdrive:` | Eduardo's Google Drive, `scope=drive`, **whole Drive** (no `root_folder_id` — unlike the Pis' `ceuazul:`, rooted at `CeuAzul`) | **own client**: Google Cloud project *PersonalAssistant*, type *Desktop app*, app published *In production* (in *Testing* the token dies after 7 days) | **rclone's built-in client is unusable** — Google answered `Error 403: rate_limit_exceeded` ("This app has reached its sign-in rate limit") on 2026-12-17 |
| `onedrive:` | Eduardo's personal OneDrive (`drive_type personal`, 1 TiB) | rclone's built-in client | After the sign-in, `rclone config create onedrive onedrive` looped on `Failed to query root for drive "b!…": ObjectHandle is Invalid` — but it had already saved the right personal drive. Stop it and check with `rclone config dump` (redact `token`) |

OAuth redirects to `http://127.0.0.1:53682/` **on the VM**, so sign in either on the VM desktop
(`DISPLAY=:0 rclone config create …` opens Firefox there) or from the Mac through a tunnel:
`ssh -t -L 53682:127.0.0.1:53682 claude@bnu-proxmox-linux 'rclone config create gdrive drive scope=drive client_id=… client_secret=…'`,
then open the printed link in the Mac's browser.

**Not the same as the claude.ai connectors.** The *Google Drive* connector (connected 2026-12-17) reads the
whole Drive but can change only files it created itself (`canEdit: false` on everything else). The
*Microsoft 365* connector (OneDrive) was still `connect_incomplete` that day. For full read/write, use
rclone on this VM.

**Repos, drives and credentials on the VM (since 2026-12-19).** Config files in
`scripts/proxmox/linux/bnu-proxmox-linux/`.
- `~/repos/MiniStackableRack` (with its submodules) and `~/repos/Senior`, cloned over SSH with the VM's
  own GitHub key (`bnu-proxmox-linux`, on Eduardo's account). Same Git identity as mia-desktop. Remote
  Control serves `~/repos/MiniStackableRack` and `~/repos/Senior` as separate folders with **Worktree on**
  (each session gets its own worktree; the main clones stay on `main`) — since 2026-12-19.
- `~/OneDrive/Documents/Scripts`: **download only** — rclone `sync` every 15 min (user timer
  `onedrive-scripts.timer`) of only what Git does not hold: the `.env` files, `gitignore/`, home-ara `inbox/`,
  Senior `inbox/ originais/ site/` (~660 MB). Nothing is uploaded; edits there are overwritten.
  `~/repos/MiniStackableRack/.env` and `globalnet/.env` are symlinks into it.
- `~/GoogleDrive`: `gdrive:` mounted **read-write** (user service `rclone-gdrive.service`, VFS cache 10 GB).
- **Google Sheets — the ARA Financeiro sheet (planilha Financeiro), since 2026-12-21.** The rclone mount
  is NOT a way to edit a sheet: a native Google Sheet shows up there only as an exported file, and writing
  it would replace the live sheet. The home-ara sheet scripts (`scripts/pendencias.py`,
  `finance.sheets_client` — `set_pagar`, `write_nf`…) go through the Sheets API with the service-account
  key. The parent `.env` gives `ARA_FIN_GSA_KEYFILE` as a path on mia-desktop (`C:/Users/eduar/…`), so on
  this VM they said "planilha Financeiro inacessível" until two things were added:
  - `gspread` 6.2.1 in the user site: `pip install --user --break-system-packages gspread` (Ubuntu 24.04
    has no `python3-gspread`; the scripts run with the system `python`, so a venv would not be picked up).
  - at the TOP of `~/.bashrc`, above the "not running interactively" guard so scripts and
    non-interactive shells get them too: `export ARA_FIN_GSA_KEYFILE=$HOME/OneDrive/Documents/Scripts/20260329_MiniStackableRack/gitignore/finance/gsa-key.json`
    (the same key, in the download-only copy) and `export MSR_PARENT_REPO=$HOME/repos/MiniStackableRack`
    (finds the parent `.env` from a home-ara worktree outside `homes/ara`). Backup `~/.bashrc.bak-20261221`.
  Check: `cd ~/repos/MiniStackableRack/homes/ara && python scripts/pendencias.py` — no "inacessível" line.
  First write from here: `set_pagar` of CON-092 (Tupi Guarani), 21/12/2026. A write to the sheet changes
  what Jorge pays from: Claude asks Eduardo first.
- Snapshot on VM 107: `repos-ready` (2026-12-19) only — `base-desktop` and `claude-ready` deleted
  2026-12-23 on Eduardo's ok (bnu pool at 82 %; a snapshot keeps every block the VM overwrites).

## 5. Credentials

All values live in the repo-root `.env` (gitignored); `.env.example` mirrors its
structure with placeholders and must be kept in sync.

- **Shared-by-device-type keys are unprefixed** and sit in a `COMMON` section:
  `PROXMOX_LOGIN/PW`, `RASPBERRYPI_LOGIN/PW`, `GLKVM_LOGIN/PW`, `HA_SSH_LOGIN/PW`.
  The same credential works on that device type at every site.
- **Site-specific keys are region-prefixed**: `BNU_`, `MIA_`, `BG_`, `FLN_`
  (e.g. `BNU_HA_TOKEN`). ARA (the house build) has its own section.
- Do not guess key names from the region convention alone — the most basic
  logins are in the unprefixed COMMON section.

**Credential mirrors** (drift points — the root `.env` is authoritative, but
these hold live copies): `bnu-raspberrypi:~/globalnet/.env` (since 2026-12-05 also `BNU_WAHA_LISTENER_TOKEN`, for the cockpit's Perguntar box; since 2026-12-06 also the `<SITE>_WHATSAPP_GROUP_JID` of BNU, MIA, BG, ARA and `SMOKETESTS_WHATSAPP_GROUP_JID` — until then they were missing, so globalnet's fleet alerts had never sent anything. MIA's (Casa Miami, the mia ups-monitor `ALERT_JID`) is not in the root `.env` yet; FLN has no group, its alerts go to SmokeTests), HA `secrets.yaml`,
the NAS compose `.env` + `copyparty.local.conf`, on LXC 101
`/opt/waha/docker-compose.yml` (hardcoded), `/opt/waha-listener/.env`,
`/opt/condfy-bridge/.env`, `/opt/psvis-tracker/.env`, `/opt/weather-fusion/.env`,
on bg LXC 104 `/opt/influxdb/.env` (`BG_INFLUXDB_*`) and `/opt/tv-painel/.env` (`INFLUX_TOKEN` = `BG_INFLUXDB_TOKEN`, `BOILER_HA_TOKEN` = `BNU_HA_TOKEN`, `VALVE_HA_TOKEN` = `BG_HA_TOKEN`),
on mia LXC 102 `/opt/senior/.env` (the same `MIA_SENIOR_*` names as the
root `.env`; the WAHA and Postgres values were generated on the LXC, so on
drift the LXC wins — `scripts/proxmox/docker/mia-docker/senior/README.md`),
`mia-raspberrypi:~/rack-power/rack-power.env` (WAHA creds, `MIA_NAS_SSH_PW` as
`NAS_PASSWORD`, the NUT `rackpower` password) and `~/nut-upsd/nut-upsd.env` (same NUT
password — generated on the Pi 2026-12-06; root `.env` key
`MIA_UPS_NUT_RACKPOWER_PW`),
`bnu-raspberrypi:~/canteiro-jobs/env/canteiro-{watchdog,presenca,sunset-compare}.env`
(WAHA creds + group JIDs for the canteiro job containers — moved from
`/etc/canteiro-*.env` on 2026-08-29; the `/etc` copies linger only as
rollback for one wave; `ups-monitor` also reads its WAHA creds from
`canteiro-watchdog.env` via `env_file`, so rotating `BNU_WAHA_API_KEY` there covers it), `ara-raspberrypi2:~/canteiro-relay/mediamtx.yml`
(camera `ARA_CANTEIRO_CAM_KEY` embedded in the source URLs — moved from
`/etc/mediamtx/mediamtx.yml` on 2026-08-29, same one-wave lingering), and
`ara-raspberrypi2:~/canteiro-timelapse/env/canteiro-ptz.env` (same camera
key for ONVIF PTZ — `canteiro-ptz` is a manual tool only since 2026-11-14;
moved from `/etc/canteiro-ptz.env`, which stays for the host-side copy),
`ara-raspberrypi2:~/canteiro-timelapse/env/alerts.env` (`ALERT_WAHA_KEY` =
`BNU_WAHA_API_KEY`, plus `ALERT_WAHA_URL=http://bnu-proxmox:3001` — the
socat relay to WAHA — and the Casa SmokeTests JID; the timelapse script's
rc≠0 failure alerts, 2026-09-04),
`bnu-raspberrypi:~/canteiro-jobs/env/canteiro-alertas.env` (WAHA creds, the
obra-group JID `GROUP_JID` = `ARA_FIN_GROUP_JID` (truck alerts, since
2026-10-13), the "Casa Céu Azul" JID `INTERNO_JID` = `ARA_ALERTAS_GROUP_JID`,
the SmokeTests JID and
**`OPENAI_API_KEY` = `BNU_HA_FRIGATE_OPENAI_API_KEY`** — the same OpenAI key as
bnu HA, IP-allowlisted to bnu, so it only works from bnu hosts; rotating it
means HA `secrets.yaml` + this file; 2026-10-09, home-ara decision 0010).

## 6. Tailscale: preventing re-authentication

Two independent things can force a re-login. Both are now handled:

1. **Node key expiry** — a node's key expires (default 180 days) and the node
   drops off until someone re-authenticates. Fixed by disabling key expiry
   per-machine in the admin console (Machines → ⋯ → *Disable key expiry*).
   It is a **per-node** setting: the account-level default does not retroactively
   apply, so check new nodes as you add them.
2. **Windows user-session binding** *(this is what hit fln-win11)* — on Windows,
   Tailscale runs in the interactive user's session by default, so after a
   reboot with nobody logged into the desktop, `tailscaled` comes up profileless
   and reports `Logged out` **even with expiry disabled**. Fixed with unattended
   mode, set on all four Win11 VMs on 2026-07-30:

```bash
ssh eduardocenci@bnu-win11 "& 'C:\Program Files\Tailscale\tailscale.exe' set --unattended"
```

Verify: `tailscale debug prefs` → `"ForceDaemon": true`.
Linux nodes run `tailscaled` as a system service and are unaffected.

Audit expiry across the fleet:

```bash
tailscale status --json | python -c "import json,sys; d=json.load(sys.stdin); [print(p.get('HostName'), p.get('KeyExpiry') or 'disabled') for p in d['Peer'].values()]"
```

**For new nodes:** join with a reusable, non-expiring auth key
(`tailscale up --auth-key …`) and disable key expiry on the machine immediately,
before it is relied upon.

### Exit nodes (sair para a internet por outro site)

| Exit node | Public IP seen from outside | State (2026-12-22) |
|---|---|---|
| `bnu-raspberrypi` | bnu's | on |
| `mia-raspberrypi` | mia's (IPv4 only: the mia uplink has no IPv6) | on since 2026-12-22 (Eduardo); tested from `bg-proxmox-docker` |

A node is an exit node only when **both** hold: it advertises
(`sudo tailscale set --advertise-exit-node`, and IP forwarding is on) and it is
approved in the admin console (Machines → ⋯ → *Edit route settings* → *Use as exit
node*). `mia-raspberrypi` was missing from the list because it did not advertise.

- Who offers one: `tailscale status | grep "exit node"`. On the node itself,
  `tailscale debug prefs` → `AdvertiseRoutes` must hold `0.0.0.0/0` and `::/0`.
- Testing from a client whose DNS servers are its own ISP's: names can stop
  resolving while the exit node is fine, because those servers may not answer from
  another network (seen on `bg-proxmox-docker` through bnu and mia alike).
  Test by IP: `curl --resolve <name>:443:<ip> …`.

## 7. Known gaps

- **fln has been offline since 2026-09-28** (still dark 2026-12-04: all five fln tailnet nodes "last seen
  67d ago"; `devtool.py test all` aborts on the first unreachable fln host — test sites one at a time with
  `test <region>`). Needs a Claro-app modem reboot or an on-site power-cycle; excluded from fleet waves.
- **bg was offline from 18/12/2026 10:20 to 21/12/2026 ~14:38 (BRT), about 3 days 4 h.** Nothing at
  bg rebooted (Pi and bg-proxmox up 16 days). bg-proxmox (static `.120`) kept its link and kept
  seeing the router's UPnP the whole time. Its traffic first timed out, then the router answered
  "network is unreachable", so **the Claro WAN (cable) side died while the router stayed up on the
  LAN**. The Pi (DHCP) also lost its IPv4 lease for part of the outage (`Rebind; defIf=""`), so the
  router's DHCP was not answering either. Recovery: the router's UPnP uuid changed at 14:27 and again
  at 14:37 (two router boots). The Pi got 60 s leases at 14:27–14:30 and then a normal one, and
  `GetStatusInfo` reported WAN uptime from ~14:38. **Both boots were Jorge power-cycling the modem by
  hand** because the house had no internet (Eduardo, 21/12). The modem did not recover on its own in
  3 days. This is why a locally controlled plug on the modem is planned, see `scripts/unifi/bg-udr/`. The router's own RF log was not read (behind its login, see the bg router row in §2).
  The Pi's journal then held only ~14 h, because it lived in RAM and tailscaled filled 75 % of it. **Fixed
  on bg-raspberrypi 2026-12-21** (`scripts/raspberry-pi/journald/`): tailscaled has its own journal
  (`journalctl --namespace=tailscale`) and the system journal is persistent (200 MB). bg-proxmox's
  journal also goes back days, but its clock is **US Eastern**, so use
  `TZ=America/Sao_Paulo journalctl -o short-iso`.
  Separately, **bg-raspberrypi reports under-voltage ~1,000–1,500 times a day** (`/var/lib/rpi-health/events`,
  since at least 13/12; `get_throttled=0x50000`). That rate did not change during the outage, so it is
  not the cause. **Fixed 23/12/2026:** the Pi got a dedicated power supply on site; after the
  restart `get_throttled=0x0` and no new `under_voltage` line (last one 22/12 21:10 BRT).
- **`tailscale ping` exits non-zero when the path is DERP-only** ("direct connection not
  established") even though every pong arrived — do not use its exit code as an up/down test
  (a wait loop on it missed bg coming back on 23/12/2026). Grep its output for `pong from`.
- **JuicePassProxy (bnu HA add-on) crash-loops**: it resolves `juicenet-udp-prod3-usa.enelx.com`, which is
  NXDOMAIN since the EnelX JuiceNet cloud shut down → add-on state `error` (seen 2026-12-04 on 0.5.1.13 and
  0.5.1.17). Needs local-only config or retirement.
- **HA add-on SSH has no key auth** — password (`HA_SSH_PW`) via paramiko is the
  only non-interactive route. Left as-is deliberately: REST is the preferred
  interface, so changing add-on config buys little.
- **fln has no folders under `scripts/`** — the site exists in `devtool.py`,
  `.env`, and `globalnet/architecture.yaml`, but not in the docs tree.
- **sshd `PerSourcePenalties` locks out mia-desktop (root cause found
  2026-10-03).** bnu-proxmox runs OpenSSH 10.0 (Debian 13), whose default
  `PerSourcePenalties` (`authfail:5 … min:15 max:600`) charges a source
  address 5 s for every connection that ends in failed authentication; past
  15 s accumulated, sshd drops that source before the banner, for up to
  10 min. Symptoms: paramiko "Error reading SSH protocol banner", OpenSSH
  `kex_exchange_identification: Connection closed by remote host`, and on the
  host `journalctl -u ssh` →
  `drop connection #0 from [100.119.15.101]… penalty: failed authentication`.
  mia-desktop's key (`SHA256:6XWdkUVx…`, comment `netoverview-deploy`) is not
  in those hosts' authorized_keys (§3 *Which key opens what* — bnu-proxmox holds
  three: `root@proxmox`, `eduar@cenci-surface9` and, for the safe rack shutdown,
  `rack-power@bnu-raspberrypi`, which is limited to `from="10.1.1.123"` and the
  command `rack-power-minipc`: it opens no shell), and devtool used to make a
  key-only connect and then a second connect with the password: one failure
  per SSH session (`guest` = 2 sessions), so three calls in a few seconds
  locked this machine out. That is what the "parallel"/"burst" banner errors
  in §3 were. **devtool.py fixed 2026-10-03:** key and password ride ONE
  connection (paramiko falls back on the same transport) — six back-to-back
  sessions, zero drops. Still penalised: plain `ssh` from mia-desktop
  or `bnu-proxmox-linux` (refused key) and `scripts/bnu_lan_forward.py` (key-first connect, one
  failure per run — harmless alone). Locked out anyway? Wait ~1 min. The
  durable fix is authorizing the mia-desktop and `bnu-proxmox-linux` keys on the
  Proxmox hosts, Pis, KVMs and NAS — **Eduardo's decision, not done (2026-12-19).**

Closed on 2026-07-30: `FLN_HA_URL`/`FLN_HA_TOKEN` added (fleet test is now
25/25), and `FINANCE_NOTIFY_URL` on LXC 101 repointed from the dead
`10.1.1.48` to bnu-win11.

> **Why that one is an IP and not a tailnet name:** LXC 101 does not accept
> tailnet DNS (it was not a tailnet node at all until 2026-12-05, and joined
> with `--accept-dns=false`), so MagicDNS names do **not** resolve inside it — `getent hosts
> bnu-win11` fails. LAN-only hosts must address each other by LAN IP
> (`http://10.1.1.127:8799/`, verified from inside the `waha-listener`
> container). The "prefer tailnet names" rule applies only where the tailnet is
> actually reachable. If bnu-win11's DHCP lease ever moves, this breaks again —
> a DHCP reservation is the durable fix.

## 8. Related documents

| Topic | File |
|---|---|
| Repo/folder conventions, deployment, credentials policy | `CLAUDE.md` |
| Fleet dashboard, per-node runbooks, `architecture.yaml` | `globalnet/` |
| Synology/DSM specifics, Copyparty | `scripts/synology/README.md` |
| WhatsApp gateway, listener, condfy bridge | `scripts/proxmox/docker/bnu-docker/*/README.md` |
| mia Docker LXC 102 (senior-* stack) | `scripts/proxmox/docker/mia-docker/README.md`, `…/senior/README.md` |

## Paper printers (recorded 2026-09-09 — Diário de Obra print leg)

Both sites already expose their HP printers as **driverless CUPS queues on the site's
Raspberry Pi** (cups-browsed auto-discovery). Print from the Pi with `lp`; never send
PDFs raw to `:9100` — both printers accept only PCLm/URF/PWG-raster/JPEG natively, CUPS
converts. Neither is on the tailnet; reach the queue through the Pi.

| Site | Printer | LAN | Queue on the Pi | Notes |
|---|---|---|---|---|
| bnu | HP Smart Tank 580-590 | `10.1.1.143` (IPP :631, web :80) | bnu-raspberrypi → **`HP_SmartTank_IPP`** (direct `ipp://10.1.1.143/ipp/print`, added 2026-09-09); the cups-browsed class `HP_Smart_Tank_580_590_series_ACD97F` also exists but lost its host at print time and got disabled — don't rely on it | A4 default media |
| mia | HP OfficeJet Pro 6970 | `192.168.2.74` (IPP :631) | mia-raspberrypi → **`HP_OfficeJet_IPP`** (direct, added 2026-09-09); browsed class `HP_OfficeJet_Pro_6970_03F83E_` kept | **Letter** default; use `-o fit-to-page` for A4 pages; ink low warning on 2026-09-09 |

```bash
python scripts/devtool.py run bnu-raspberrypi "lpstat -p; lp -d HP_Smart_Tank_580_590_series_ACD97F -o media=A4 /path/file.pdf"
python scripts/devtool.py run mia-raspberrypi "ipptool -tv ipp://192.168.2.74:631/ipp/print get-printer-attributes.test | grep -E 'printer-state|media-default'"
```

Containers print through the host CUPS socket with `cups-client` installed in the image —
bind-mount the **directory** `/run/cups`, never the `cups.sock` file: Debian's logrotate restarts
cupsd every midnight (`/etc/logrotate.d/cups-daemon`) and re-creates the socket, and a
socket-file bind mount keeps the dead inode (mia, 10/09/2026: every `lp` failed with the
misleading "The printer or class does not exist" — `lpstat -r` inside the container is the real
test). See `scripts/raspberry-pi/bnu-raspberrypi/canteiro-diario/README.md` (Troubleshooting).
