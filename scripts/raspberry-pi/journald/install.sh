#!/bin/bash
# Cap the Pi journal so tailscaled cannot flood it (run as root from this
# folder; deploy.py ships it). Idempotent.
#  - tailscaled -> its own journal namespace "tailscale", RAM only, 16 MB
#  - system journal -> persistent on the SD card, 200 MB
# Restarting tailscaled drops the tailnet for a few seconds, so it is
# scheduled 3 s after this script returns (deploy.py reconnects afterwards).
set -eu
cd "$(dirname "$0")"
install -d /etc/systemd/system/tailscaled.service.d /etc/systemd/journald.conf.d
install -m 0644 tailscaled-namespace.conf /etc/systemd/system/tailscaled.service.d/10-journal-namespace.conf
install -m 0644 journald@tailscale.conf /etc/systemd/journald@tailscale.conf
# Persistent system journal only where the journal is still volatile (Pi OS
# default) or already ours. A Pi that keeps a persistent journal of its own
# (mia: 2.9 GB since 2026-08, plus rsyslog) is left alone, so that a 200 MB cap
# never deletes history.
if [[ -e /etc/systemd/journald.conf.d/60-persistent.conf ]] || ! compgen -G "/var/log/journal/*/system*.journal" >/dev/null; then
    install -m 0644 60-persistent.conf /etc/systemd/journald.conf.d/60-persistent.conf
    install -d -m 2755 -g systemd-journal /var/log/journal
    systemd-tmpfiles --create --prefix /var/log/journal >/dev/null 2>&1 || true
else
    echo "system journal already persistent ($(du -sh /var/log/journal | cut -f1)) — left as is, only tailscaled moved"
fi
systemctl daemon-reload
systemctl restart systemd-journald
journalctl --flush
if [[ "$(systemctl show -p LogNamespace --value tailscaled)" != "tailscale" ]] || ! systemctl is-active --quiet systemd-journald@tailscale.socket; then
    systemd-run --quiet --on-active=3 --unit="tailscaled-relog-$(date +%s)" systemctl restart tailscaled
    echo "tailscaled restart scheduled in 3 s (tailnet drops for a few seconds)"
fi
echo "--- journald"
journalctl --disk-usage
