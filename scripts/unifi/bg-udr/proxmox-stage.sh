#!/bin/bash
# Run ON bg-proxmox BEFORE the trip (Claude does it over devtool). Harmless today:
#  - adds 10.1.3.20/24 as a SECOND address on vmbr0 (nothing uses 10.1.3.x yet),
#    so on cutover day a laptop on the UDR LAN reaches https://10.1.3.20:8006
#    while the host still has its old 192.168.0.120 config;
#  - drops the cutover and rollback scripts into /root.
set -eu
cd "$(dirname "$0")"
install -m 0755 proxmox-cutover.sh /root/bg-cutover.sh
install -m 0755 proxmox-rollback.sh /root/bg-rollback.sh
grep -q 'ip addr add 10.1.3.20/24' /etc/network/interfaces || \
    sed -i '/^iface vmbr0 inet static/,/^$/ s@^\(\s*bridge-fd 0\)$@\1\n\tpost-up ip addr add 10.1.3.20/24 dev vmbr0 || true  # bg-udr staging@' /etc/network/interfaces
ip addr show dev vmbr0 | grep -q '10.1.3.20/24' || ip addr add 10.1.3.20/24 dev vmbr0
ip -br -4 addr show dev vmbr0
grep -n 'bg-udr staging' /etc/network/interfaces
