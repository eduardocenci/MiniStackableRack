# raspberry-pi — rack Pi fleet

One Pi per rack site (`<site>-raspberrypi`), each a 29 GB-SD Raspberry Pi 4
running the netoverview container (bnu additionally runs globalnet). The ara
Pi (`ara-raspberrypi/`) is a home-build device — all-Docker since 2026-08-29;
replacement unit since 2026-09-28 (Pi 4 4 GB, 32 GB SD, staged off-site
behind `ara-raspberrypi/site-gate/`); registered 2026-08-26
in `globalnet/architecture.yaml` as a `home: true` site (decisão Eduardo),
so `make fleet` audits it like the rack Pis.

## rpi-health — temperature, throttling and SD health (fleet-wide)

[`rpi-health/`](rpi-health/) is a host systemd service, identical on every
Pi, that exports the PMIC temperature and the `vcgencmd get_throttled`
history to the node-exporter every Pi already runs; globalnet turns that
into the health row on each Pi card (SoC/PMIC °C, throttle LED with a 24 h
memory, SD bar, uptime) and into a WhatsApp alert when a card's root
filesystem goes read-only. `python scripts/raspberry-pi/rpi-health/deploy.py
<site>…` installs or updates it; the folder README has the metric list and
the rollout log.

## journald — tailscaled in its own journal (fleet-wide)

[`journald/`](journald/) moves tailscaled's log into its own 16 MB RAM journal
(`journalctl --namespace=tailscale`) and makes the system journal persistent
(200 MB on the SD card), so tailscaled's chatter can no longer push the rest of
the log out. `python scripts/raspberry-pi/journald/deploy.py <site>…`; bg since
2026-12-21, rollout table in the folder README.

## Docker auto-update (and why it prunes)

Every rack Pi self-updates its `netoverview` (and, on bnu, `globalnet`)
container with the 5-min cron from the root `CLAUDE.md`. Since 2026-12-05 that
cron is [`../fleet-image/`](../fleet-image/)'s `fleet-image-update`, which
pulls from the two private tailnet registries instead of DockerHub:

```
*/5 * * * * /usr/local/bin/fleet-image-update netoverview /home/eduardocenci/netoverview netoverview
```

**Each new image leaves the previous one behind, and on a 29 GB SD card those
layers eventually fill the disk** — audited 2026-08-26 after bnu hit 91 %: bnu
had 12.15 GB of danglings, bg ~9 GB, fln 3.93 GB. The updater therefore removes
the image it just replaced and runs `docker image prune -f` after every update
(until 2026-12-05 the prune was a suffix of the `docker compose pull` cron line).

Per-site state (user crontab of `eduardocenci`):

| Pi | Update mechanism | Registry order |
|---|---|---|
| `bnu-raspberrypi` | two `fleet-image-update` lines (`globalnet`, `netoverview`) — see [`bnu-raspberrypi/README.md`](bnu-raspberrypi/README.md) | bnu, mia |
| `bg-raspberrypi` | one line (`netoverview`); the old root-cron `/usr/local/bin/netoverview-update.sh` was retired 2026-12-05 | bnu, mia |
| `mia-raspberrypi` | one line (`netoverview`, arm/v7 image — 32-bit userland); the old root-cron `netoverview-update.sh` was retired 2026-12-05 | mia, bnu |
| `ara-raspberrypi2` | one line (`netoverview`). On a replacement unit `site-gate` writes this line when the Pi arms on the ara LAN, never off-site (the unit needs `/usr/local/bin/fleet-image-update` and `/etc/fleet-image.conf` first) | bnu, mia |
| `fln-raspberrypi` | **offline since 09/2026**: still has the old `~/netoverview/update.sh` DockerHub cron; switch it when it is back (`../fleet-image/README.md` § Install) | — |

`docker system df` shows the image bloat; the bytes live under
`/var/lib/containerd` (containerd image store), not `/var/lib/docker`.
`sudo apt-get clean` is the other recurring win (1–3 GB of package cache
per Pi). `sudo` needs a password on fln — see `REMOTE_ACCESS.md` §3.
