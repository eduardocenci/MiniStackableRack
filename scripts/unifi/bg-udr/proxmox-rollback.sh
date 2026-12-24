#!/bin/bash
# Undo bg-cutover.sh: put bg-proxmox back on 192.168.0.120 (HUMAX LAN).
set -u
for f in /etc/network/interfaces /etc/hosts /etc/resolv.pre-tailscale-backup.conf /etc/systemd/system/*.service /etc/systemd/system/*.socket; do
    [[ -e $f.pre-udr ]] && cp -a "$f.pre-udr" "$f" && echo "restored $f"
done
systemctl daemon-reload
ifreload -a
systemctl restart tailscaled
for u in $(grep -lE 'bind=192.168.0.120|ListenStream=192.168.0.120' /etc/systemd/system/*.service /etc/systemd/system/*.socket 2>/dev/null); do systemctl restart "$(basename "$u")"; done
ip -br -4 addr show dev vmbr0
