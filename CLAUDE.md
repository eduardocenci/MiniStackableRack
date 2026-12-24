# MiniStackableRack

## Folder Structure

**The folder hierarchy must mirror the system architecture.** A component that runs inside another component lives in a subfolder of it — not alongside it.

```
Root
├── 3d-models/                  3D print files for the physical rack enclosure
├── gitignore/                  Local-only files, never committed (gitignored)
├── netoverview/                Submodule — github.com/eduardocenci/netoverview (network overview tool)
├── globalnet/                  Submodule — github.com/eduardocenci/globalnet (private; multi-site dashboard)
├── homes/                      One submodule per home build — construction documentation, not rack sites
│   └── ara/                    Submodule — github.com/eduardocenci/home-ara (private; House Hangar, Araquari SC)
├── .github/workflows/ci.yml    CI: runs scripts/ci/check.py on every PR (checks only, deploys nothing)
└── scripts/
    ├── ci/                     check.py: syntax, credential and unit-test checks; run it before opening a PR
    ├── devtool.py              THE entry point for reaching any device (see REMOTE_ACCESS.md)
    ├── fleet-image/            fleet-image-update: the 5-min cron on every host that pulls globalnet / netoverview from the two tailnet registries (never an older image)
    ├── proxmox/                MiniPC runs Proxmox (hypervisor)
    │   ├── <site>-proxmox/     Host-level config (lxc/, udev/; bnu: gpu-vigia/ — amdgpu hang watcher, systemd timer on the host)
    │   ├── pve-mem-health/     Fleet-wide host service: LXC/container memory-pressure counters → node exporter (globalnet MEM LED)
    │   ├── homeassistant/      Home Assistant OS runs as a VM on Proxmox
    │   │   └── <site>-homeassistant/
    │   ├── docker/             Docker host on Proxmox — one folder per deployment, one subfolder per container
    │   │   ├── bnu-docker/     LXC 101, tailnet node `bnu-proxmox-docker` (LAN 10.1.1.126): waha, waha-listener (WhatsApp events + the question queue `/perguntas` of the cockpit's Perguntar box and of "Claudinho, …" in the obra group — answered by `python -m canteiro.perguntas loop` on mia-desktop, home-ara decision 0024), condfy-bridge, netoverview-agent, psvis-tracker, weather-fusion, registry (private image registry, twin of mia's, since 2026-12-05); `canteiro-olho/` = Mirage vision model test on the ARA canteiro lenses, deactivated 2026-12-06 — folder kept, no container
    │   │   ├── bg-docker/      LXC 104, tailnet node `bg-proxmox-docker` (DHCP 192.168.0.134; LAN 10.1.3.25 since the UDR): influxdb/ (since 2026-12-23: InfluxDB 2, registro térmico do ar-condicionado — bg HA's thermal log for the Daikin Reiri AC model, runbook `ar-condicionado-bg`), tv-painel/ (since 2026-12-23: the bg living-room TV page — AC panel + bnu/ARA live cameras rotating every 15 s + Últimos Eventos GIFs from the bnu Frigate, one stream on :1984 built only while the TV watches, bg HA `script.ac_na_tv`, runbook `tv-painel`)
    │   │   └── mia-docker/     LXC 102, tailnet node `mia-proxmox-docker` (LAN 192.168.2.23): senior/ = ONE compose project /opt/senior — senior-waha, -postgres, -n8n, -whisper, -mcp, -agente, -painel, -sync (senior-nocodb planned); registry/ = private image registry of the fleet (globalnet, netoverview), twin of bnu's, since 2026-12-05
    │   ├── frigate/            Frigate NVR in an LXC (bnu: LXC 105)
    │   ├── ollama/             Ollama LLM host in an LXC (bnu: LXC 106)
    │   ├── plex/               Plex media server in an LXC (bg: LXC 102)
    │   ├── runner/             GitHub Actions self-hosted runner in an LXC (mia: LXC 103, tailnet node `mia-proxmox-runner`) — builds the globalnet and netoverview images and pushes them to the two tailnet registries
    │   ├── linux/              Claude's Ubuntu desktop VM (bnu: VM 107, tailnet node `bnu-proxmox-linux`, user `claude`, since 2026-12-17) — Claude Remote Control folders `claude-workspace`, `repos/MiniStackableRack` and `repos/Senior` (Worktree on), `~/GoogleDrive` mount, download-only `~/OneDrive` copy; access in REMOTE_ACCESS.md §4; config in `bnu-proxmox-linux/`
    │   └── win11/              Windows 11 VM (Tailscale node, e.g. bnu-win11; bnu VM 103 stopped since 2026-12-19, mia since 2026-12-05) — folder not created yet
    ├── raspberry-pi/           Raspberry Pi — independent rack component (not a VM); runs Docker; serves as network monitoring node (device discovery, traffic analysis via ARP spoofing)
    │   ├── <site>-raspberrypi/
    │   │   └── docker/         Docker deployments on that Pi (e.g. globalnet, netoverview)
    │   ├── mia-raspberrypi/    docker/nut-upsd (the rack nobreak on USB, NUT server :3493), docker/ups-monitor (episodes → globalnet card, MODE log), docker/rack-power (falta de energia: desligamento em fases — NAS + monitor com 1 min, minipc aos 10 min, o Pi por último até a bateria acabar (no UPS command since v1.1, 07/12/2026: the CyberPower restarts its output on battery after shutdown.return) — WhatsApp com o gráfico de fases, Wake-on-LAN na volta, recharge time per outage, :8796, since 2026-12-06; strategy + tests in scripts/ups/mia-ups/), rack-power-host/, wol.py
    │   ├── ara-raspberrypi/    Canteiro Pis of the ARA house build: `ara-raspberrypi2` (main) and `ara-raspberrypi` (reserva/backup since 2026-12-20): docker/canteiro-relay (camera RTSP → tailnet), docker/canteiro-timelapse, ptz/, site-gate/, starlink-names/; on the spare: standby/ (starts the stacks only while the main Pi is down), wifi-guard/ (puts lost Wi-Fi settings back), cable-rescue/ (a direct Ethernet cable repairs the main Pi)
    │   └── bnu-raspberrypi/    The ARA canteiro JOBS run here (bnu holds the Frigate and the OpenAI-allowlisted IP): docker/canteiro-jobs = one image, services canteiro-alertas (Frigate vehicle events → OpenAI Decisions API → one WhatsApp alert per truck; truck TYPE = caçamba · munck · poliguindaste com caçamba (para retirar entulho) · carroceria · prancha · betoneira · bomba — V3 on recording frames since 29/10/2026 18:56; cars/vans learned as V-NNN — PR #45 merged 29/10; engine in home-ara#210 + gallery/V3 in PR #52), canteiro-diario, canteiro-presenca, canteiro-watchdog, canteiro-sunset-compare; docker/canteiro-vigia (empty-site watch), docker/canteiro-hls, docker/go2rtc; docker/canteiro-forwarder (haproxy: one address for the canteiro Pi, main or spare, whichever works, since 2026-12-20); docker/rack-power (desligamento seguro do rack bnu: minipc off aos 10 min no nobreak, Wake-on-LAN na volta, `planned-off` para manutenção, :8796, since 2026-12-15); docker/ups-monitor (rack nobreak SMS Premium 1500 VA over USB-serial /dev/ttyUSB0 → WhatsApp Casa Blumenau on falta de energia / bateria < 20 % / energia voltou + ativações stats on globalnet, :8795, since 2026-11-11). Since 2026-11-04 the iM9's FIXED lens is a second Frigate camera, `canteiro_fixa` (640×480 substream, 5 fps, relay `canteiro-alt-sub` → go2rtc `canteiro_fixa_sub`), aimed at the path vehicles take in (re-aimed 2026-11-14 to look left to the street; nothing moves the PT lens any more and the mosaic `[fixed | PT]` — `canteiro-mosaico.service` in the bnu Frigate LXC → canteiro-hls `mosaico` — is the live view on `/live` and the TV); canteiro-alertas reads both lenses and keeps ONE episode per truck across them (`FRIGATE_CAMERAS=canteiro=10,canteiro_fixa=3`); docker/house-sync (cockpit da obra: fetches the derived `house.db` + page bundle from the home-ara release `house-db` into globalnet's data volume every 30 s, :8798/health, since 2026-12-05 — banco de dados do cockpit, `/house/ara`)
    ├── ups/
    │   └── mia-ups/            The mia rack nobreak (CyberPower CP1000PFCLCD): loads per outlet, power-outage strategy v1, tests/ (one report per outage test)
    ├── unifi/                  UniFi gateways that replace the ISP router: bg-udr/ = Dream Router at bg (LIVE since 22/12/2026: HUMAX in bridge, bg LAN 10.1.3.0/24, fixed IPs in fixed-ips.tsv, cutover record + step-by-step guide + Proxmox cutover scripts; religamento do modem since 23/12/2026: Tuya Local plug on the HUMAX, bg HA power-cycles it after 10 min without internet — bg-homeassistant/packages/modem_religamento.yaml, globalnet runbook `modem-religamento`); unifi_api.py = read a UniFi gateway / set its fixed IPs through the site's Proxmox host; fln gets the same with 10.1.4.0/24; mia's UCG Max is documented in REMOTE_ACCESS.md
    └── synology/               Synology NAS — independent rack component (mia only)
        └── mia-synology/
            └── docker/         e.g. copyparty
```

Each deployment instance is named `<deployment>-<component>` (e.g. `bnu-homeassistant`, `mia-proxmox`).

`<site>` is one of **bnu, mia, bg, fln**. Only folders for sites that have
site-specific config exist — the absence of a folder does not mean the device is
absent (fln has a full rack but no folders yet). The authoritative device
inventory is `globalnet/architecture.yaml`; the authoritative way to reach any of
them is `REMOTE_ACCESS.md`.

## Deployment

### netoverview and globalnet (containers on the Pis and the bnu docker LXC)

**`git push` to `main` of `netoverview/` or `globalnet/` is the only deployment step needed.**

Since 2026-12-05 the images are **private** (decisão Eduardo): built by the
self-hosted GitHub Actions runner at mia (`mia-proxmox-runner`, LXC 103) and
kept in two registries on the tailnet — `mia-proxmox-docker` and
`bnu-proxmox-docker` (`https://<site>-proxmox-docker.woodpecker-shark.ts.net/`).
Nothing goes to DockerHub any more.

Each host runs a cron job every 5 minutes that asks both registries (the nearer
first), and restarts the container only when one of them holds an image newer
than the running one:

```bash
*/5 * * * * /usr/local/bin/fleet-image-update netoverview $HOME/netoverview
```

Sequence on a code change:
1. Push to `main` → the runner at mia builds the image (multi-arch: amd64, arm64, arm/v7) and pushes `<name>:latest` to both registries
2. Within ≤5 min, each host's cron sees the newer image → pulls → restarts the container automatically
3. No SSH, no `deploy_all.ps1`, no manual intervention required. A registry or site that is down does not block the others

Details and failure cases: `scripts/fleet-image/README.md`,
`scripts/proxmox/docker/{mia,bnu}-docker/registry/`,
`scripts/proxmox/runner/mia-runner/`, globalnet runbook `image-registry`.

> `deploy_all.ps1` is for **first-time setup only** (installing Docker and dropping the compose file on a new Pi). Do not use it as a routine update mechanism — the cron handles that.

### New container, service or automation — registration checklist

Every container, scheduled job or automation is created through Claude, so this
checklist **is** the gate: creating, renaming, or retiring one on **any** host is
not done until, in the same session:

1. **Folder** — compose file + README under the host's folder per the
   hierarchy rule (e.g. `scripts/proxmox/docker/bnu-docker/<container>/`).
2. **Register** — declare it as a `kind: docker` child of its host node in
   `globalnet/architecture.yaml` (`container:` = exact Docker name;
   `check_url` if it serves HTTP; `doc:` slug).
3. **Runbook** — `globalnet/docs/runbooks/<name>.md`, added to the toctree in
   `globalnet/docs/runbooks/index.md`.
4. **Verify** — `cd globalnet && make docs && make check && make fleet`;
   `make fleet` diffs every host's live containers against architecture.yaml
   (both directions) and must exit clean.
5. **Ship** — push globalnet `main` (deploys dashboard + docs via the runner at
   mia → tailnet registries → Pi cron), then bump the globalnet submodule pointer in this repo.

6. **Upstream pointer** — the README of every producer the new thing consumes
   (Frigate, WAHA, Home Assistant, go2rtc…) names it as a consumer, and so does
   the producer's row in `REMOTE_ACCESS.md`. A session that starts from the
   camera must be led to the alert, not stop at the detector.
7. **Vocabulary** — the runbook/README carries the pt-BR words a question would
   use (caminhão, munck, caçamba, betoneira…), not only the English category
   ("truck type"): this repo is searched by grep, and a feature whose docs lack
   the words of the question does not exist for the next session.
8. **Map** — the folder tree above names the container; if it touches the ARA
   build, a row in `homes/ara/CLAUDE.md` → *How to find any fact*, same PR.
9. **Merge** — code, decision and docs reach `main` in the same session (or the
   same day): a container running live whose code sits on an unmerged branch is
   an unfinished deploy. Precedent: `canteiro-alertas` live since 09/10/2026
   with its code on `feat/canteiro-alertas` (PR #45) + home-ara#210 + globalnet#57, no pointer
   from the Frigate docs and no row in the ARA find-table — on 29/10/2026 a
   session answered "which trucks are recognised?" from Frigate alone and
   never found it (decisão Eduardo 29/10/2026, home-ara decision 0015).

The dashboard renders an unregistered container as a nameless italic row — no
box, no health LED, no Docs button. Treat that row, a failing `make fleet`, or a
feature that `grep` cannot reach from the words of the question, as an
unfinished deploy, not cosmetics. (Details: `DOCS_WORKFLOW.md`.)

### Changing something that is already live — repo, docs and host move together

Every change to a running container, service or automation — an env var, an
interval, a threshold, a mode, a port, a schedule, a line of code — is made
through Claude too, so this is the gate for changes the same way the checklist
above is the gate for creation. The change is not done until, in the same
session:

1. **Repo first** — edit the file in the repo and deploy *from it*. If the value
   was tried on the host first, copy it back before the session ends: a value
   that exists only on the host is lost on the next deploy from `main`.
2. **Sweep the old value** — `grep` the old number/name/mode and fix every
   mention: the container's README (prose *and* config table), the host
   README's services row, `REMOTE_ACCESS.md`, the node `detail` in
   `globalnet/architecture.yaml`, the runbook (text and diagrams) and, for the
   ARA build, the row in `homes/ara/CLAUDE.md`. Twins count: when two sites run
   the same service (the bnu and ara `ups-monitor`), check both.
3. **Verify live = main** — after the merge, `md5sum` the deployed files on the
   host against `git show origin/main:<path> | md5sum`; they must match, and
   `docker inspect <name>` must show the env values the compose file declares.
4. **Merge** — to `main` in the same session, with the globalnet submodule bump
   when the docs moved.

When a session answers "how is X configured?", the live host is the evidence
and the repo is the claim: read the host (`docker inspect`, the deployed file)
before quoting a number from a README. A difference between the two is an
unfinished change — fix it, do not report either side as the answer.

Precedent: on 23/11/2026 the bnu `ups-monitor` went from `POLL_S` 2 to 0.5 on the
Pi only. Next day the ara twin was built at 2 s "like bnu", the docs of both
said 2 s, and a session told Eduardo that bnu polls every 2 s (decisão Eduardo
24/11/2026).

## Credentials

- All credentials live in a single `.env` at the repo root
- Keys shared by a **device type** across every site are **unprefixed**, in the `COMMON` section (`PROXMOX_LOGIN/PW`, `RASPBERRYPI_LOGIN/PW`, `GLKVM_LOGIN/PW`, `HA_SSH_LOGIN/PW`) — the same credential works on that device type at every site. Do not guess these from the region convention
- Site-specific keys are prefixed and sectioned by region (`BG_`, `BNU_`, `MIA_`, `FLN_`), plus an `ARA` section for the house build
- Within each region section, keys are grouped by component (e.g. `# Home Assistant`, `# Raspberry Pi`)
- Live copies exist outside `.env` (LXC 101 service `.env`s, HA `secrets.yaml`, NAS compose) — the root `.env` is authoritative; see `REMOTE_ACCESS.md` §5 for the drift list
- `.env` and `.env.*` are gitignored — never committed
- A git worktree has no `.env`: scripts find the main clone's through `scripts/repo_env.py` (`env_file(root)`). Never copy `.env` into a worktree; a new script that reads the root `.env` uses that function
- `.env.example` mirrors `.env` structure exactly but with placeholder values — **keep it in sync whenever `.env` changes** — it is committed to the repo
- The `gitignore/` folder is also gitignored and can hold any other local-only files

## Remote Access

**→ Full access map: [`REMOTE_ACCESS.md`](REMOTE_ACCESS.md). Read it before
reaching any device, and use `scripts/devtool.py` rather than hand-rolled
`ssh`/`curl`. Do not try several methods until one works — every method that
works is recorded there, and the ones that don't have already been tried.**

```bash
python scripts/devtool.py test all       # verify connectivity, all sites
python scripts/devtool.py run bnu-proxmox "qm list"
python scripts/devtool.py list bnu       # VMs + LXCs + containers of a rack
python scripts/devtool.py guest bnu 101 "docker ps"   # inside an LXC/VM
```

**Tailscale is the network layer.** Tailnet devices are nodes named exactly after their `<deployment>-<component>` name (e.g. `bnu-proxmox`, `mia-nas-ds918plus`). A site's **Docker LXC on the Proxmox mini PC joins as `<site>-proxmox-docker`** (`bnu-proxmox-docker`, `mia-proxmox-docker`, `bg-proxmox-docker` since 2026-12-05) — the name says it runs inside Proxmox, not on the Raspberry Pi (Eduardo, 2026-12-05). The machine Claude runs on is itself a tailnet node, so **those devices are directly reachable by their bare name** (MagicDNS) — no VPN setup, no port forwarding. Run `tailscale status` locally to list all nodes and their `100.x` IPs. Services bound to a device's Tailscale IP (e.g. Copyparty on the NAS) are reachable only through the tailnet, by design.

**But not every device is on the tailnet.** Ollama, the Zigbee gateways, the Hikvision NVR and doorbell, and the routers are **LAN-only**: their bare names do not resolve. From `bnu-proxmox-linux` the bnu ones answer directly by IP; from anywhere else, hop through the site's Proxmox host — `python scripts/devtool.py lan bnu 10.1.1.132 "curl -sS http://10.1.1.132/"`. Full list in `REMOTE_ACCESS.md` §2. Outside those devices, prefer tailnet names over LAN IPs in new work.

**Sites are `bnu`, `mia`, `bg`, `fln`** — four, not three. `fln` has no folders under `scripts/` yet, but it is a full rack in `.env`, `devtool.py` and `globalnet/architecture.yaml`.

**SSH tooling:** use `devtool.py`, not plain `ssh`. The keys of mia-desktop and `bnu-proxmox-linux` are authorized only on the Docker LXCs and the ARA Pi (mia-desktop's also on `bnu-proxmox-linux`); the Proxmox hosts, Pis, KVMs and NAS take the `.env` password, which needs Python `paramiko` (installed). Table: `REMOTE_ACCESS.md` §3 *Which key opens what*. `plink` and `sshpass` are **not** installed — do not use them.

Priority-ordered access interfaces — LLM vs human (details, users and auth in `REMOTE_ACCESS.md`):

| Device | LLM priority | Human priority |
|---|---|---|
| Proxmox | SSH (`root`, password via `devtool.py`) | Web UI `https://<host>:8006` |
| Home Assistant | REST API (`<REGION>_HA_TOKEN`) → SSH add-on (`hassio`, password only) | Web UI `http://<host>:8123` |
| Windows 11 VM | QEMU guest agent via Proxmox, only while the VM is running (SSH key is rejected; all four off or offline on 2026-12-19) | RDP |
| Raspberry Pi | SSH (`eduardocenci`, password via `devtool.py`) | SSH |
| GL KVM | SSH (`root`, password via `devtool.py`; dropbear) | Web UI `http://<host>` |
| Synology NAS | SSH (`MIA_NAS_SSH_LOGIN`, password via `devtool.py`; see `scripts/synology/README.md`) | Web UI (DSM) `http://<host>:5000` |
| Docker LXC (`<site>-proxmox-docker`: bnu, mia, bg) | SSH (`root`, key) — `devtool.py run bnu-proxmox-docker "docker ps"`; its services at `http://<site>-proxmox-docker:<port>/` | SSH |
| VMs / LXCs / containers | `devtool.py list` + `devtool.py guest` through the Proxmox host | Proxmox web console |

**LLM rule:** prefer the highest-priority interface that works; fall back down the list. Never open a browser unless all CLI/API options are exhausted.

## Rules

- Before adding a new script or config, place it under the component it belongs to
- If a component runs inside another (VM, container, add-on), its folder goes inside the parent's folder
- Independent rack components (Raspberry Pi, Remote KVM, Zigbee Gateway) sit at the top level of `scripts/`
- Keep system architecture representation up-to-date using Excalidraw (`systemarchitecture.excalidraw` at repo root) — use the Excalidraw skill to edit it directly
- In docs, reference devices by their bare component name (e.g. `proxmox`) when settings are uniform across all regions; list the region-specific names (e.g. `bnu-proxmox`, `mia-proxmox`, `bg-proxmox`, `fln-proxmox`) only when providing per-region context or when settings differ between regions
- When you learn a new way to reach or manage a device — or find that a documented way no longer works — record it in `REMOTE_ACCESS.md` in the same session. That file is the fleet's memory of what works; leaving it stale is what causes the next session to fail through several methods before finding the right one
- **Merging PRs without asking (rule Eduardo 2026-12-03)**: a session merges the PRs it opened itself, without asking, when (1) the repo is Eduardo's (home-ara, globalnet, MiniStackableRack, netoverview), (2) the PR does what he asked for in that session, (3) CI is green — wait with `gh pr checks N --watch`, then `gh pr merge N --merge`; **never `gh pr merge --auto`**: these repos are private with no branch protection, so `--auto` merges at once, before the checks (correction Eduardo 2026-12-06; precedent: the first Conversa action, home-ara#489), (4) whatever is already deployed was verified live, (5) house rules hold (merge commits; `make activity` first in home-ara; bump the submodule pointer here afterwards). **Still ask** when the PR changes what goes out to people (the obra group, WhatsApp, e-mail, alert wording or recipients), records a money/contract decision Eduardo didn't state, deletes data or history, restarts/replaces a running service he didn't ask to touch, or was opened by another session or person. `/atualiza` keeps its own merge flow.
- **Tuya plugs (and any Tuya Wi-Fi device) go local by default (decisão Eduardo 21/12/2026)**: at every site and home build, a Tuya device in Home Assistant runs through **Tuya Local** (`make-all/tuya-local`, TCP 6668), never through the official cloud `tuya` integration. Read the `local_key` once from the cloud (Eduardo does one QR scan in the HA UI; never print, log or commit the key), keep or set clean entity IDs, and leave any cloud entry disabled, not deleted. The method, ID mapping and gotchas (commanded state shown for 5 s: re-read after 10 s) are in `scripts/proxmox/homeassistant/TUYA_LOCAL.md`; add each new device to its *Done so far* table. Only a device with no TCP 6668 open (e.g. mia FancyLEDs) stays on the cloud, and the reason is recorded there. When buying a plug that must work with the internet down (e.g. a modem power-cycle plug), a Zigbee plug is still preferred (`scripts/unifi/bg-udr/README.md`)
- A home build (`homes/<code>`, e.g. `homes/ara`) uses a region code but is **not** a rack site — its data lives in its own `home-<code>` repo (single-source `house.yaml` + registries), its cockpit is globalnet `/house/<code>`, and its document intake is the `ingest-home-docs` skill inside the home repo (see `homes/ara/CLAUDE.md`). Once it has monitored devices it MAY also be a dashboard site in `globalnet/architecture.yaml` flagged `home: true` (relaxed core-stack test: Pi + netoverview only) — ara is one since 2026-08-26 (decisão Eduardo)

## Image Generation (Nano Banana)

Claude Code can generate images via the **Nano Banana** skill (`~/.claude/skills/nano-banana/`), which calls the Gemini CLI's nanobanana extension.

**How it works:** Claude runs `gemini --yolo "/generate 'prompt'"` via Bash → Gemini CLI → nanobanana MCP server → Gemini image model (`gemini-2.5-flash-image`). Images are saved to `./nanobanana-output/` in the current directory.

**Setup (already done):**
- Gemini CLI: installed globally (`npm install -g @google/gemini-cli`)
- nanobanana extension: cloned and built at `~/.gemini/extensions/nanobanana/`
- `GEMINI_API_KEY` and `NANOBANANA_API_KEY`: set in `~/.bashrc`
- Skill: `~/.claude/skills/nano-banana/SKILL.md`

**Usage examples:**
- "Generate a blog header image about home automation"
- "Create an app icon for a monitoring dashboard"
- "Draw a flowchart of the Proxmox + Home Assistant architecture"

**Available commands:** `/generate`, `/edit`, `/restore`, `/icon`, `/diagram`, `/pattern`, `/story`

## Excalidraw Diagrams

Claude Code can create and edit `.excalidraw` files (JSON format) directly using the **excalidraw-diagram skill** (`~/.claude/skills/excalidraw-diagram/`). The **Excalidraw MCP** (`https://mcp.excalidraw.com`) is also connected for interactive diagram generation.

**How it works:** The skill teaches Claude the Excalidraw JSON schema and design principles. Claude edits `.excalidraw` files directly with `Write`/`Edit` tools. A Playwright renderer validates the result visually.

**Setup (already done):**
- Skill: `~/.claude/skills/excalidraw-diagram/` (includes JSON schema, element templates, color palette)
- Playwright + Chromium: installed at `~/.claude/skills/excalidraw-diagram/references/` via `uv`
- Excalidraw MCP: configured in `~/.claude/mcp.json` → `https://mcp.excalidraw.com`

**To render/validate a diagram:**
```bash
cd ~/.claude/skills/excalidraw-diagram/references && uv run python render_excalidraw.py <path-to-file.excalidraw>
```

**Key file:** `systemarchitecture.excalidraw` at repo root — keep it in sync with the system architecture.
