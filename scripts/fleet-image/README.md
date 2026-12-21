# fleet-image — how every host gets the new `globalnet` / `netoverview` image

Atualização automática das imagens nos Raspberry Pi e no LXC do Docker de bnu
(o "cron de 5 minutos"). Desde 05/12/2026 as imagens vêm dos dois registros
privados do tailnet, não mais do DockerHub.

`fleet-image-update.py <image> <compose-dir> [service]` (installed as `/usr/local/bin/fleet-image-update`; Python 3.9+, standard library only), from cron every 5 min:

1. asks both registries which `<image>:latest` they hold for this machine's
   platform and when it was built, the nearer first (`REGISTRIES` in
   `/etc/fleet-image.conf`) — three small HTTPS requests each, no download;
   one being down is only logged (once per outage);
2. takes the newest copy it saw (image build time);
3. **only if it is newer than the running image**: pulls it by digest, tags it
   `tailnet/<image>:current` — the name the compose file uses — runs
   `docker compose up -d` and removes the image it replaced. An older image is
   never put in place.

Log: `/var/log/fleet-image-update.log` (a line per update, per registry outage,
per refused older image).

| Host | Registry order | Cron lines |
|---|---|---|
| `bnu-raspberrypi` | bnu, mia | `globalnet ~/globalnet` · `netoverview ~/netoverview` |
| `bnu-proxmox-docker` | bnu, mia | `netoverview /root/netoverview-agent netoverview-agent` |
| `bg-raspberrypi` | bnu, mia | `netoverview ~/netoverview` |
| `ara-raspberrypi2` | bnu, mia | `netoverview ~/netoverview` |
| `ara-raspberrypi` (spare) | bnu, mia | no cron: `ara-standby` runs it every 5 min while active (a cron would start netoverview while dormant) |
| `mia-raspberrypi` | mia, bnu | `netoverview ~/netoverview` |
| `fln-raspberrypi` | — | offline since 09/2026: still on the old DockerHub line; switch it when it is back |

## Install on a host

```bash
python scripts/devtool.py push <host> scripts/fleet-image/fleet-image-update.py /tmp/fiu.py
python scripts/devtool.py run <host> "sudo install -m 755 /tmp/fiu.py /usr/local/bin/fleet-image-update \
  && echo 'REGISTRIES=\"bnu-proxmox-docker.woodpecker-shark.ts.net mia-proxmox-docker.woodpecker-shark.ts.net\"' | sudo tee /etc/fleet-image.conf \
  && sudo touch /var/log/fleet-image-update.log && sudo chown \$USER /var/log/fleet-image-update.log"
# compose file: image: tailnet/<image>:current
# crontab:  */5 * * * * /usr/local/bin/fleet-image-update netoverview $HOME/netoverview
```

A host whose resolver does not know tailnet names (the docker LXCs join with
`--accept-dns=false`) pins the two registry names in `/etc/hosts`.

Registries: `scripts/proxmox/docker/{mia,bnu}-docker/registry/`. Builder:
`scripts/proxmox/runner/mia-runner/`. Runbook: globalnet
`docs/runbooks/image-registry.md`.

## Verified on 2026-12-05

- Both registries hold the **same digest** for a commit (the build stamps the
  commit's timestamp and attaches no attestation), so "newer" means a newer
  commit on `main`, whichever registry answers.
- Failover: with the mia registry stopped, a merge still built and reached
  every host through bnu (`registry unreachable` once in the log, then
  `updated … from bnu-proxmox-docker`); when mia came back holding the older
  image, no host downgraded. A registry that missed a push catches up on the
  next push (or `gh run rerun <id>`, 1–2 s per registry from cache).
- Registry garbage collection (`--delete-untagged`) after several pushes kept
  all three platforms pullable; each registry volume was 508 MB.
