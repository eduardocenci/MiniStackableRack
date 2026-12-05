# bg-docker — LXC 104 on bg-proxmox

Docker host of the bg rack, created **2026-12-05** so bg has the same
building block as the other racks (bnu LXC 101 `../bnu-docker/`, mia LXC 102
`../mia-docker/`). **No containers yet.** Every container deployed here gets
its own subfolder (`bg-docker/<container>/`, deployed to `/opt/<container>/`
on the LXC) and goes through the registration checklist in the root
`CLAUDE.md`.

## The LXC

| | |
|---|---|
| VMID / hostname | **104** / `bg-docker` |
| Host | `bg-proxmox` (PVE 9.3.1) |
| Template | `debian-13-standard_13.6-1_amd64` (trixie), downloaded on the host with `pveam download local …` (bg-proxmox resolves public DNS, unlike mia-proxmox) |
| Type | unprivileged, `features: nesting=1,keyctl=1` (both needed for Docker in an unprivileged LXC) |
| CPU / RAM | 4 cores · 4096 MB + 1024 MB swap |
| Disk | rootfs `local-lvm:vm-104-disk-0`, 40 GB |
| Network | `net0` on `vmbr0`, **DHCP** — leased `192.168.0.134` on 2026-12-05, MAC `BC:24:11:39:AC:A8` |
| Devices | `dev0: /dev/net/tun` — passed in at creation so Tailscale can run inside later without another LXC restart |
| Boot / TZ | `onboot: 1` · `America/Sao_Paulo` · tag `docker` |

**RAM budget.** bg-proxmox has 32 GB (27981 MiB seen by the host). With the
HA VM (4 GB), Ubuntu VM (2 GB), Win11 VM (4 GB) and Plex LXC (2 GB) running,
the host showed ~18 GB available after this LXC started (2026-12-05), so
there is room to raise the 4 GB cap if a container needs it.

## Network: LAN-only (for now)

- **Not a tailnet node yet.** `bg-docker` does not resolve anywhere. Reach it:
  - shell: `python scripts/devtool.py guest bg 104 "<cmd>"` (`pct exec` through bg-proxmox);
  - its LAN services: `python scripts/devtool.py lan bg 192.168.0.134 "curl -sS http://192.168.0.134:<port>/"`.
- **Inside the LXC tailnet names do not resolve** (same as bnu LXC 101 and
  mia LXC 102). Services here must call other hosts by LAN IP.
- **DHCP, not static.** bg's LAN (Claro HUMAX, `192.168.0.0/24`) has no
  address blocks applied yet (`REMOTE_ACCESS.md` § Fleet IP plan), and every
  other bg guest is on DHCP. `.134` is a pool lease and **can move**. Before
  anything addresses this LXC by IP, either reserve it on the HUMAX or move it
  to `.23` (the Proxmox block's first LXC slot) when bg gets its blocks.
- Planned: Tailscale inside the LXC (`tailscale up --hostname=bg-docker
  --accept-dns=false`) as part of the fleet-wide "Tailscale on every docker
  LXC" rollout — the tun device is already in place.

## Docker

[`install-docker.sh`](install-docker.sh) installs Docker CE + the Compose and
buildx plugins from Docker's official apt repo and caps container logs at
3 × 10 MB (`/etc/docker/daemon.json`). It installed **Docker 29.10.1 +
Compose v5.8.1** on 2026-12-05, and Docker came back by itself after a
`pct reboot 104` (storage driver overlayfs, cgroup v2).

```bash
# from the repo root on a tailnet machine (Git Bash: MSYS_NO_PATHCONV=1 keeps /tmp remote)
MSYS_NO_PATHCONV=1 python scripts/devtool.py push bg-proxmox scripts/proxmox/docker/bg-docker/install-docker.sh /tmp/install-docker.sh
python scripts/devtool.py run bg-proxmox "pct push 104 /tmp/install-docker.sh /root/install-docker.sh && pct exec 104 -- sh /root/install-docker.sh"
```

How it was created (2026-12-05), for a rebuild:

```bash
pveam download local debian-13-standard_13.6-1_amd64.tar.zst
pct create 104 local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst \
  --hostname bg-docker --arch amd64 --ostype debian --unprivileged 1 \
  --features nesting=1,keyctl=1 --cores 4 --memory 4096 --swap 1024 \
  --rootfs local-lvm:40 --net0 name=eth0,bridge=vmbr0,ip=dhcp,type=veth \
  --dev0 /dev/net/tun --onboot 1 --timezone America/Sao_Paulo --tags docker
pct start 104
```

## Monitoring and drift

- globalnet node `bg_docker` (child of `bg_prx`). Its LED and CPU/RAM bar
  come from the bg-proxmox API (vmid 104 running = up, the same probe as
  `bg_plex`). No direct probe on purpose: the dashboard runs on
  bnu-raspberrypi, which sends `192.168.0.134` out through the bnu
  EdgeRouter to the WAN (`ip route get`, 2026-12-05). bg's netoverview did
  not list the MAC yet on 2026-12-05, so it is not used as the LED either.
- No containers, so nothing for `make fleet` to diff yet. When the first
  container lands, add a container feed (netoverview-agent on `:5005`, as on
  bnu LXC 101) or check by hand:

  ```bash
  python scripts/devtool.py guest bg 104 "docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'"
  ```

## Backups

None scheduled (no vzdump job for LXC 104). Add one once something stateful
runs here.
