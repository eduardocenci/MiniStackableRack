#!/bin/bash
# Install or update pve-mem-health on this Proxmox host (run as root, from the
# folder holding pve-mem-health.sh + .service). Idempotent. deploy.py ships
# this folder and runs it. Uninstall: systemctl disable --now pve-mem-health;
# rm /usr/local/sbin/pve-mem-health /etc/systemd/system/pve-mem-health.service
#    /var/lib/prometheus/node-exporter/pve_mem.prom
set -eu
cd "$(dirname "$0")"
[[ -d /var/lib/prometheus/node-exporter ]] || {
    echo "prometheus-node-exporter is not installed (no /var/lib/prometheus/node-exporter) — apt install it first" >&2
    exit 1
}
install -m 0755 pve-mem-health.sh /usr/local/sbin/pve-mem-health
install -m 0644 pve-mem-health.service /etc/systemd/system/pve-mem-health.service
systemctl daemon-reload
systemctl enable --quiet pve-mem-health.service
systemctl restart pve-mem-health.service
sleep 3
systemctl --no-pager --lines=3 status pve-mem-health.service || true
echo "--- pve_ metrics now served on :9100"
curl -s localhost:9100/metrics | grep -E '^pve_(cgroup_memory_events_total|mem_health)' | head -20 || echo "(none yet — see journalctl -u pve-mem-health)"
