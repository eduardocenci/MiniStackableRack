# bnu-docker — LXC 101 on bnu-proxmox (tailnet: `bnu-proxmox-docker`)

Docker host of the bnu rack and home of the fleet's WhatsApp gateway. Each
container is its own compose project, deployed to `/opt/<container>/` on the
LXC, with its own subfolder here (`waha/`, `waha-listener/`, `condfy-bridge/`,
`netoverview-agent/`, `psvis-tracker/`, `registry/` — the private image
registry of the fleet, twin of mia's, published by Tailscale Serve at
`https://bnu-proxmox-docker.woodpecker-shark.ts.net/` since 2026-12-05;
`weather-fusion` runs from
`/opt/weather-fusion/` and has no folder here yet; `canteiro-olho/` — the Mirage
vision model reading the four ARA canteiro lenses into a searchable text record,
tested in shadow on 2026-12-06 and **deactivated the same day** (low performance);
code kept, container removed). New containers go through
the registration checklist in the root `CLAUDE.md`.

## The LXC

| | |
|---|---|
| VMID / hostname | **101** / `bnu-proxmox-docker` (was `docker` until 2026-12-05 — renamed per the `<site>-proxmox-docker` rule; this folder keeps `bnu-docker`) |
| Host | `bnu-proxmox` |
| OS | Debian 12 (bookworm), created by a Proxmox community script (tag `community-script`) |
| Type | **privileged**, `features: nesting=1,fuse=1`; `lxc.cgroup2.devices.allow: a` + USB serial and `/dev/dri` passthrough |
| CPU / RAM | 2 cores · 4096 MB + 512 MB swap |
| Disk | rootfs `local-lvm:vm-101-disk-0`, 40 GB |
| Network | `net0` on `vmbr0`, **static `10.1.1.126/24`**, gateway and DNS `10.1.1.2`, MAC `BC:24:11:55:F1:B1` — set in Proxmox on 2026-12-11 (`pct set … ip=…/24,gw=10.1.1.2 --nameserver 10.1.1.2`). It used to be a DHCP lease with no reservation: after the 2026-12-10 disk-pool outage the router handed out a new address and everything calling this one lost it (globalnet `docs/runbooks/disk-pool.md`). The address is inside the router's DHCP pool (`.100–.199`): a reservation on the EdgeRouter would stop it ever being handed to another device, but no router login is on file |
| Devices | `dev0: /dev/net/tun` (added 2026-12-05 for Tailscale, kernel mode) |
| Docker | 28.5.2 · Compose 2.40.3 (2026-12-05) |

## Network: tailnet node `bnu-proxmox-docker` + LAN `10.1.1.126`

- **On the tailnet since 2026-12-05** (Tailscale 1.106 from the official apt
  repo, `tailscale up --hostname=bnu-proxmox-docker --accept-dns=false`,
  login approved by Eduardo, key expiry disabled). Reach it:
  - shell: `python scripts/devtool.py run bnu-proxmox-docker "<cmd>"` (root,
    key — this machine's key is in `/root/.ssh/authorized_keys`); fallback
    without the tailnet: `python scripts/devtool.py guest bnu 101 "<cmd>"`;
  - its services from any tailnet machine: `http://bnu-proxmox-docker:3000/`
    (WAHA), `:8788` (waha-listener), `:5005` (netoverview-agent), `:8791`
    (weather-fusion) — Docker's published ports listen on every interface.
    Before 2026-12-05 these needed `devtool.py lan` or `scripts/bnu_lan_forward.py`
    (`REMOTE_ACCESS.md` §2); both still work.
- **Inside the LXC tailnet names do not resolve** (`--accept-dns=false`), so
  Docker keeps the router's resolver and nothing in the running containers
  changed. Services here keep calling other hosts by LAN IP (e.g.
  `FINANCE_NOTIFY_URL` → bnu-win11 by `10.1.1.127`), or by `100.x` address.
- **The dashboard keeps the LAN probes** (`host: 10.1.1.126`, `check_url`s on
  `10.1.1.126`): globalnet on bnu-raspberrypi shares `10.1.1.0/24`.
- How the tailnet was added (2026-12-05): `pct snapshot 101 pre-tailscale`,
  `pct set 101 --dev0 /dev/net/tun --hostname bnu-proxmox-docker`,
  `pct reboot 101` (all six containers came back by their restart policy and
  the WAHA session returned to `WORKING`), then the Tailscale apt install and
  `tailscale up` as in `../bg-docker/README.md`.
