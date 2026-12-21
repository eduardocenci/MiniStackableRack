# registry — private image registry at mia (`mia-proxmox-docker`, LXC 102)

Registro privado de imagens Docker da frota (onde ficam as imagens
`globalnet` e `netoverview` que os Raspberry Pi baixam). Substitui o
DockerHub público `cenci/globalnet` e `cenci/netoverview` — decisão Eduardo
05/12/2026. Twin: `../../bnu-docker/registry/` (same files, same images).

| | |
|---|---|
| Address | `https://mia-proxmox-docker.woodpecker-shark.ts.net/` — tailnet only, certificate from Tailscale (Let's Encrypt) |
| Container | `registry` (`registry:3`), compose project `/opt/registry`, listens on `127.0.0.1:5000` only |
| Published by | Tailscale Serve on the LXC: `tailscale serve --bg --https 443 http://127.0.0.1:5000` (persists across reboots; `tailscale serve status`) |
| Data | Docker volume `registry_registry-data` |
| Images | `globalnet:latest`, `netoverview:latest` — each for linux/amd64, arm64 and arm/v7 |
| Who pushes | the runner `mia-proxmox-runner` (`scripts/proxmox/runner/mia-runner/`), on every push to `main` of globalnet / netoverview |
| Who pulls | every host that runs those images, through `scripts/fleet-image/fleet-image-update.sh` (tries this registry and the twin) |
| Access | anyone on the tailnet can pull **and push**; there is no login. Nothing is reachable from the internet |

## Check

```bash
curl -s https://mia-proxmox-docker.woodpecker-shark.ts.net/v2/_catalog
curl -s https://mia-proxmox-docker.woodpecker-shark.ts.net/v2/globalnet/tags/list
python scripts/devtool.py run mia-proxmox-docker "docker ps --filter name=registry; tailscale serve status; tail -4 /var/log/registry-gc.log"
```

## Storage and clean-up

Every push of `:latest` leaves the previous image untagged. `registry-gc.sh`
(root cron, 04:10 daily) runs `registry garbage-collect --delete-untagged`,
which keeps about one copy of each image (≈ 0.7 GB for both), and writes the
volume size to `/var/log/registry-gc.log` with a WARNING above
`REGISTRY_MAX_MB` (default 4096). `registry:3` is required: the collector of
`registry:2` deletes the per-platform manifests of multi-arch images.

## Deploy / change

```bash
for f in compose.yml config.yml registry-gc.sh; do
  python scripts/devtool.py push mia-proxmox-docker scripts/proxmox/docker/mia-docker/registry/$f /opt/registry/$f
done
python scripts/devtool.py run mia-proxmox-docker "cd /opt/registry && chmod +x registry-gc.sh && docker compose up -d"
```

If this registry is down, nothing stops: the runner still pushes to the twin
and every host falls back to it. When it comes back it holds the image of the
last push it received; hosts take the newest copy of the two.

Runbook: globalnet `docs/runbooks/image-registry.md`.
