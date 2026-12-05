# mia-docker — LXC 102 on mia-proxmox

Docker host of the mia rack, created **2026-10-29** for the `senior-*`
containers (see [`senior/`](senior/README.md)).
Counterpart of bnu's LXC 101 (`../bnu-docker/`). LAN-only until
2026-12-05; since then the tailnet node **`mia-proxmox-docker`**.

## The LXC

| | |
|---|---|
| VMID / hostname | **102** / `mia-proxmox-docker` (was `mia-docker` until 2026-12-05 — renamed per the `<site>-proxmox-docker` rule; this folder keeps `mia-docker`) |
| Host | `mia-proxmox` (PVE node name still `ply-proxmox` — rename deferred, see `REMOTE_ACCESS.md` § MIA site specifics) |
| Template | Debian 13.6 standard (trixie). Downloaded on **mia-desktop** and pushed to the host, because mia-proxmox cannot resolve public DNS |
| Type | unprivileged, `features: nesting=1,keyctl=1` (both needed for Docker in an unprivileged LXC) |
| CPU / RAM | 4 cores · **8192 MB + 2048 MB swap** since 2026-12-05 (4096 MB + 1024 MB until then; 3072 MB until 2026-11-28) |
| Disk | rootfs `local-lvm:vm-102-disk-0`, 40 GB |
| Network | `net0` on `vmbr0`, **static `192.168.2.23/24`**, gw + nameserver `192.168.2.1` (UCG Max), MAC `BC:24:11:47:8C:FF` |
| Devices | `dev0: /dev/net/tun` (added 2026-12-05 for Tailscale, kernel mode) |
| Boot / TZ | `onboot: 1` · `America/Sao_Paulo` |

**RAM budget since 2026-12-05.** The LXC was full at 4 GB, so Eduardo had the
Win11 VM (VM 101, 4 GB) **shut down and set `onboot: 0`**; the LXC went to
8 GB + 2 GB swap. The host then showed 5.4 GB available with the HA VM (4 GB),
this LXC and the runner LXC 103 (4 GB cap) running. Starting `mia-win11`
again means giving that memory back first. The paragraph below is the
history of the earlier budget.

**RAM budget.** mia-proxmox has 16 GB, of which the host sees 13925 MiB
(`free -m`). The HA VM (4 GB) and the Win11 VM (4 GB — Eduardo: Win11 keeps
**at least 4 GB**) left about 3.7 GB free, so the LXC is capped at 3 GB.
After the first deploy the host showed 3303 MiB available (2026-10-29). The planned containers
must fit inside this cap, so check `free -m` inside the LXC before adding
any of them.

## Network: tailnet node `mia-proxmox-docker` + LAN `192.168.2.23`

- **On the tailnet since 2026-12-05** (Tailscale 1.106 from the official apt
  repo, `tailscale up --hostname=mia-proxmox-docker --accept-dns=false`,
  login approved by Eduardo, key expiry disabled). Reach it:
  - shell: `python scripts/devtool.py run mia-proxmox-docker "<cmd>"` (root,
    key — this machine's key is in `/root/.ssh/authorized_keys`); fallback
    without the tailnet: `python scripts/devtool.py guest mia 102 "<cmd>"`;
  - its services from any tailnet machine: `http://mia-proxmox-docker:3000/`
    (senior-waha), `:5678` (senior-n8n), `:8080` (senior-painel) — Docker's
    published ports listen on every interface;
  - or directly from any machine on the mia LAN (mia-desktop `192.168.2.30` reaches `http://192.168.2.23:3000/` as-is).
- **Inside the LXC tailnet names do not resolve** (`--accept-dns=false`, so
  Docker keeps the UCG resolver; bnu LXC 101 and bg LXC 104 are the same).
  Services here call other hosts by LAN IP, or by `100.x` address.
- How the tailnet was added (2026-12-05): `pct snapshot 102 pre-tailscale`,
  `pct set 102 --dev0 /dev/net/tun --hostname mia-proxmox-docker`,
  `pct reboot 102` (the eight `senior-*` containers came back by their restart
  policy), then the Tailscale apt install and `tailscale up` as in
  `../bg-docker/README.md`.
- **IP plan.** `.23` sits in the Proxmox block (`.20–.29`, `.23+` = LXCs)
  and outside the UCG DHCP pool (`.100–.199`), so no lease can collide. The
  address is set statically in the LXC config. **No UCG reservation exists
  yet** (follow-up): add a fixed-IP client `mia-docker` → MAC
  `bc:24:11:47:8c:ff` → `192.168.2.23`, so the UCG stays the single record of
  the plan (`REMOTE_ACCESS.md` § Fleet IP plan).
- **The central globalnet (bnu-raspberrypi) has no route to the mia LAN.**
  Verified 2026-10-29: `ip route get 192.168.2.23` → `via 10.1.1.2` (the bnu
  EdgeRouter, i.e. the internet), and both ping and HTTP time out. So the
  dashboard never probes `192.168.2.23`; since 2026-12-05 it probes the
  tailnet name (`host: mia-proxmox-docker`, `check_url`s on senior-waha and
  senior-n8n), and the CPU/RAM bar comes from the mia-proxmox API (vmid 102). See the globalnet runbook
  `docs/runbooks/senior-acervo-bot.md`.

## Containers

| Container | Folder | What |
|---|---|---|
| `senior-*` (8) | [`senior/`](senior/README.md) | Senior acervo bot — one compose project `/opt/senior` |
| `registry` | [`registry/`](registry/README.md) | Private image registry of the fleet (`globalnet`, `netoverview`), published on the tailnet by Tailscale Serve at `https://mia-proxmox-docker.woodpecker-shark.ts.net/`; twin at bnu. Since 2026-12-05 |

The image builder is **not** here: it has its own LXC 103
([`../../runner/mia-runner/`](../../runner/mia-runner/README.md)), so a workflow
cannot touch the `senior-*` containers.

## Docker

[`install-docker.sh`](install-docker.sh) installs Docker CE from Docker's
official apt repo (trixie). It installed **Docker 29.9.2 + Compose v5.6.1**
on 2026-10-29. It runs once, as root, inside the LXC. The LXC resolves DNS
through the UCG, so apt works here even though it does not on the host.

```bash
# from the repo root on a tailnet machine
python scripts/devtool.py push mia-proxmox scripts/proxmox/docker/mia-docker/install-docker.sh /root/install-docker.sh
python scripts/devtool.py run mia-proxmox "pct push 102 /root/install-docker.sh /root/install-docker.sh"
python scripts/devtool.py guest mia 102 "nohup sh /root/install-docker.sh > /root/install-docker.log 2>&1 &"
python scripts/devtool.py guest mia 102 "cat /root/install-docker.log"
```

(Anything that runs longer than about a minute over `devtool` goes detached.
See `REMOTE_ACCESS.md` § MIA site specifics.)

## Layout: one folder per compose project

| Repo folder | On the LXC | What |
|---|---|---|
| `install-docker.sh` | — | Host preparation (Docker CE + Compose plugin) |
| [`senior/`](senior/README.md) | `/opt/senior/` | Compose project **`senior`**. Running: `senior-waha` (`:3000`), `senior-postgres`, `senior-n8n` (`:5678`), `senior-whisper`, `senior-mcp`, `senior-agente`, `senior-painel` (`:8080`), `senior-sync`. Planned: `senior-nocodb`. Nightly backup to the NAS |

Why this differs from `bnu-docker/`, which has one folder per container:
on LXC 101 each container is its own compose project in its own
`/opt/<name>/`. Here the `senior-*` containers form **one** compose project.
They share a network (`senior_default`), a `.env` and a lifecycle, and they
are deployed and rolled back as a unit. So the subfolder mirrors the deployed
directory, which is the compose project, and `senior/README.md` documents
each container in it. Any unrelated service that later moves into this LXC
gets its own sibling folder and its own `/opt/<name>/`.

## Monitoring and drift

- globalnet node `mia_docker` (child of `mia_prx`) has the docker children
  `senior-*`, each with a box and a Docs button. `senior-waha` and
  `senior-n8n` have a real LED over the tailnet since 2026-12-05; the others
  publish no port and stay grey.
- **There is no container feed yet.** `containers_api` points to
  `http://mia-proxmox-docker:5005/api/containers`, the port bnu's
  netoverview-agent uses on LXC 101. That agent is **not deployed here**, so
  `make fleet` prints "feed unreachable" for `mia_docker` and does not check
  drift. Until it is deployed, check drift by hand:

  ```bash
  python scripts/devtool.py guest mia 102 "docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'"
  ```

## Backups

**None scheduled.** mia-proxmox has no vzdump job (`/etc/pve/jobs.cfg`
absent, 2026-10-29), and nothing in the LXC dumps the database. The
application-level backups to set up (pg_dump to the NAS and a tarball of
the WAHA sessions) are listed in [`senior/README.md`](senior/README.md#backups).

## Follow-ups

1. UCG fixed-IP reservation for `.23` (above).
2. Backups (pg_dump → mia-nas, WAHA sessions tarball, optionally a vzdump
   job for LXC 102).
3. A container feed: netoverview-agent on `:5005` — the bnu dashboard
   reaches it over the tailnet now (`containers_api` already points at
   `mia-proxmox-docker:5005`).
