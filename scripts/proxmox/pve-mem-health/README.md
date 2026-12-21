# pve-mem-health — memory-pressure counters of every LXC and its containers

Fleet-wide host service (identical on every Proxmox host, so it lives here
rather than under one `<site>-proxmox/`). It feeds the **`MEM` LED and `mem`
row** on the LXC and Docker-container cards of the globalnet dashboard:

```
mem ● 12/h at limit · stalled 9s/h · swap 91%        ▁▁▁▁█▁▁▁▁▁▁▁▁▁  3h ago
```

Semantics, thresholds and what to do when the LED is amber/red: globalnet
`docs/runbooks/memory-pressure.md`.

## What it does

Every 30 s, **on the host, without entering any guest**, it reads the cgroup
of each LXC (`/sys/fs/cgroup/lxc/<vmid>/`) and of each Docker container
running inside one (`…/ns/system.slice/docker-<id>.scope`):
`memory.events` (`high`, `max`, `oom`, `oom_kill`), memory and swap use
versus limit, and PSI stall time. It writes
`/var/lib/prometheus/node-exporter/pve_mem.prom`; the host's
prometheus-node-exporter (already installed for the MiniPC temperatures)
serves it on `:9100` as `pve_cgroup_memory_*`. globalnet turns the counters
into rates — the script itself keeps no state.

| File | Live copy |
|---|---|
| `pve-mem-health.sh` | `/usr/local/sbin/pve-mem-health` |
| `pve-mem-health.service` | `/etc/systemd/system/pve-mem-health.service` |
| `install.sh` | run once per host by `deploy.py` (idempotent) |

## Install / update

```bash
python scripts/proxmox/pve-mem-health/deploy.py mia          # one host
python scripts/proxmox/pve-mem-health/deploy.py bnu bg fln   # several
```

Needs prometheus-node-exporter on the host (`apt-get install -y
--no-install-recommends prometheus-node-exporter`). Print one sample without
installing anything: `bash pve-mem-health.sh --once`.

Installed 2026-12-05: **mia-proxmox**, **bnu-proxmox**, **bg-proxmox**. Pending: fln (offline).

Uninstall: `systemctl disable --now pve-mem-health; rm
/usr/local/sbin/pve-mem-health /etc/systemd/system/pve-mem-health.service
/var/lib/prometheus/node-exporter/pve_mem.prom`.
