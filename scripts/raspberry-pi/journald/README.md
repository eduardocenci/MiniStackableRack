# journald — keep tailscaled from flooding the Pi's log

**Why.** Pi OS keeps the journal in RAM only (`Storage=volatile`, ~75 MB under
`/run`, gone at every reboot), there is no rsyslog, and tailscaled writes ~75 %
of all lines (`magicsock: derp-11 does not know about peer`, every 5 s, plus
logtail 429s). On bg-raspberrypi that left **~14 h of history**: when bg went
offline on 18/12/2026 the Pi's log started at 01:01 on 21/12, mid-outage, and
the start had to be read from bg-proxmox (REMOTE_ACCESS.md §7).

**What `install.sh` does** (idempotent):

| File | Installed as | Effect |
|---|---|---|
| `tailscaled-namespace.conf` | `/etc/systemd/system/tailscaled.service.d/10-journal-namespace.conf` | `LogNamespace=tailscale`: tailscaled gets its own journald instance (`systemd-journald@tailscale`) |
| `journald@tailscale.conf` | `/etc/systemd/journald@tailscale.conf` | that journal: RAM only, **16 MB**, not forwarded |
| `60-persistent.conf` | `/etc/systemd/journald.conf.d/60-persistent.conf` | system journal **on the SD card, 200 MB** (`SystemKeepFree=2G`); overrides Pi OS's `40-rpi-volatile-storage.conf` |

Then it restarts journald (flushing the RAM journal to `/var/log/journal`)
and, 3 s after returning, tailscaled. That drops the tailnet for a few
seconds, so `deploy.py` waits and reconnects before running `check.sh`.

**Reading the logs afterwards:**

```bash
journalctl -u tailscaled                     # now only systemd's start/stop lines
journalctl --namespace=tailscale             # tailscaled itself (last ~16 MB, lost on reboot)
journalctl --namespace='*' --since -1h       # both, interleaved
journalctl --list-boots                      # survives reboots now
```

**Deploy:** `python scripts/raspberry-pi/journald/deploy.py <site>…` (rack Pis
via devtool; `ara` = ara-raspberrypi2 by key, `ara-spare` = ara-raspberrypi by
`RASPBERRYPI_PW`). `install.sh` only makes the system journal persistent where it
is still volatile; a Pi that already keeps one (mia) just gets the tailscaled move.

## Rollout

| Pi | Date | Result |
|---|---|---|
| bg-raspberrypi | 2026-12-21 | done: system journal 68 MB on SD, tailscale journal 2 MB; tailnet back after the restart |
| bnu-raspberrypi | 2026-12-21 | done: 82 MB persistent, tailscale 2 MB |
| mia-raspberrypi | 2026-12-21 | **namespace only**: its system journal was already persistent (2.9 GB since 2026-08, plus rsyslog), left as is so nothing is deleted |
| ara-raspberrypi2 (main) | 2026-12-21 | done (`deploy.py ara`, plain ssh with the key) |
| ara-raspberrypi (spare) | 2026-12-21 | done (`deploy.py ara-spare`: **password** login, this machine's key is not authorized there). It was on bnu's Wi-Fi (`10.1.1.187`) that day |
| fln-raspberrypi | — | offline since 2026-09-28 |
