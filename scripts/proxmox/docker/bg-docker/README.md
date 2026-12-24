# bg-docker — LXC 104 on bg-proxmox (tailnet: `bg-proxmox-docker`)

Docker host of the bg rack, created **2026-12-05** so bg has the same
building block as the other racks (bnu LXC 101 `../bnu-docker/`, mia LXC 102
`../mia-docker/`). Containers: **`influxdb/`** (since 2026-12-23: InfluxDB 2, registro térmico do
ar-condicionado — thermal log of the Daikin AC, written by bg HA) and **`tv-painel/`** (since
2026-12-23: the living-room TV page — AC panel from InfluxDB + rotating bnu/ARA live cameras +
Últimos Eventos from the bnu Frigate, one H.264 stream on `:1984`, built only while the TV watches;
bg HA `script.ac_na_tv`). Every container deployed here gets
its own subfolder (`bg-docker/<container>/`, deployed to `/opt/<container>/`
on the LXC) and goes through the registration checklist in the root
`CLAUDE.md`.

## The LXC

| | |
|---|---|
| VMID / hostname | **104** / `bg-proxmox-docker` (was `bg-docker` until 2026-12-05 — renamed per the `<site>-proxmox-docker` rule; this folder keeps `bg-docker`, since its path already says *inside Proxmox*) |
| Host | `bg-proxmox` (PVE 9.3.1) |
| Template | `debian-13-standard_13.6-1_amd64` (trixie), downloaded on the host with `pveam download local …` (bg-proxmox resolves public DNS, unlike mia-proxmox) |
| Type | unprivileged, `features: nesting=1,keyctl=1` (both needed for Docker in an unprivileged LXC) |
| CPU / RAM | 4 cores · 4096 MB + 1024 MB swap |
| Disk | rootfs `local-lvm:vm-104-disk-0`, 40 GB |
| Network | `net0` on `vmbr0`, **DHCP** with a **fixed IP `10.1.3.25`** on the UDR (since 2026-12-22; before, pool lease `192.168.0.134`), MAC `BC:24:11:39:AC:A8` |
| Devices | `dev0: /dev/net/tun` — passed in at creation, so Tailscale runs in kernel mode (`tailscale0`, "opened 4 of 4 TUN queues") |
| Boot / TZ | `onboot: 1` · `America/Sao_Paulo` · tag `docker` |

**RAM budget.** bg-proxmox has 32 GB (27981 MiB seen by the host). With the
HA VM (4 GB), Ubuntu VM (2 GB), Win11 VM (4 GB) and Plex LXC (2 GB) running,
the host showed ~18 GB available after this LXC started (2026-12-05), so
there is room to raise the 4 GB cap if a container needs it.

## Network: tailnet node `bg-proxmox-docker`

**Naming rule (Eduardo, 2026-12-05):** a site's Docker LXC joins the tailnet
as **`<site>-proxmox-docker`** — the name says it runs *inside the Proxmox
mini PC*, not on the Raspberry Pi (which also runs Docker). bnu LXC 101 and mia
LXC 102 take `bnu-proxmox-docker` / `mia-proxmox-docker` when they join.

- **On the tailnet since 2026-12-05** — `100.118.76.84`, Tailscale 1.106.4
  from the official apt repo (`pkgs.tailscale.com`, trixie), joined with
  `tailscale up --hostname=bg-proxmox-docker --accept-dns=false`
  (interactive login approved by Eduardo). Reach it:
  - shell: `python scripts/devtool.py run bg-proxmox-docker "<cmd>"` (component
    `proxmox-docker`, root, key auth — mia-desktop's key is in
    `/root/.ssh/authorized_keys`, and `bnu-proxmox-linux`'s since 2026-12-23 (it was missing;
    added through `devtool.py guest bg 104`)); plain `ssh root@bg-proxmox-docker` works too;
  - fallback without the tailnet: `python scripts/devtool.py guest bg 104 "<cmd>"`
    (`pct exec` through bg-proxmox);
  - its services: `http://bg-proxmox-docker:<port>/` — Docker's published
    ports listen on every interface, so they answer on the tailnet address
    with no extra config (verified 2026-12-05 with a throwaway nginx on `:8099`,
    by name and by `100.x`, from mia-desktop).
- **`--accept-dns=false` on purpose.** Tailscale does not touch
  `/etc/resolv.conf` (`CorpDNS: false`), so Docker containers keep the DHCP
  resolvers (Claro `181.213.132.2/.3`) and never hit the boot race that broke
  tailnet names inside the Pis' containers (`REMOTE_ACCESS.md` §2). The flip
  side: **tailnet names do not resolve inside the LXC or its containers.** A
  container that must call a tailnet name gets `dns: [100.100.100.100]` +
  `dns_search: [woodpecker-shark.ts.net]` in its compose file (the globalnet
  pattern), or uses the `100.x` address.
- **DNS works from DHCP**, so the "LXC DNS trap" in `REMOTE_ACCESS.md` §4
  (an LXC inheriting the host's Tailscale-only resolv.conf) does not apply
  here; apt worked across both reboots on 2026-12-05.
- **Key expiry** must be disabled for the machine in the Tailscale admin
  console, as on every node (§6 of `REMOTE_ACCESS.md`).
- **DHCP with a reservation.** Since the UDR cutover (2026-12-22) bg is
  `10.1.3.0/24` and this LXC always gets `10.1.3.25` (UDR fixed IP,
  `scripts/unifi/bg-udr/fixed-ips.tsv`); the LXC config itself stays on DHCP.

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
  --hostname bg-proxmox-docker --arch amd64 --ostype debian --unprivileged 1 \
  --features nesting=1,keyctl=1 --cores 4 --memory 4096 --swap 1024 \
  --rootfs local-lvm:40 --net0 name=eth0,bridge=vmbr0,ip=dhcp,type=veth \
  --dev0 /dev/net/tun --onboot 1 --timezone America/Sao_Paulo --tags docker
pct start 104
```

Then Docker (above), and Tailscale inside the LXC:

```bash
. /etc/os-release
curl -fsSL "https://pkgs.tailscale.com/stable/debian/$VERSION_CODENAME.noarmor.gpg" -o /usr/share/keyrings/tailscale-archive-keyring.gpg
curl -fsSL "https://pkgs.tailscale.com/stable/debian/$VERSION_CODENAME.tailscale-keyring.list" -o /etc/apt/sources.list.d/tailscale.list
apt-get update && apt-get install -y tailscale
nohup tailscale up --hostname=bg-proxmox-docker --accept-dns=false --qr=false > /root/ts-up.log 2>&1 &
cat /root/ts-up.log    # login URL -> Eduardo approves; then disable key expiry in the admin console
```

## Monitoring and drift

- globalnet node `bg_docker` (child of `bg_prx`), `host: bg-proxmox-docker`:
  the LED is a ping over the tailnet from bnu-raspberrypi (it cannot reach
  `10.1.3.25` — that routes to the WAN), the CPU/RAM bar comes from the
  bg-proxmox API by vmid 104.
- Containers are declared as children of `bg_docker` (`influxdb` since 2026-12-23) with
  `containers_api: http://bg-proxmox-docker:5005/api/containers`, but the feed
  (netoverview-agent on `:5005`, as on bnu LXC 101) is not deployed yet, so
  `make fleet` warns "feed unreachable" here (same as mia_docker). Check by hand:

  ```bash
  python scripts/devtool.py guest bg 104 "docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'"
  ```

## Backups

None scheduled (no vzdump job for LXC 104). Add one once something stateful
runs here.
