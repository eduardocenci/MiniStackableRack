#!/bin/bash
# Show that the cap is in place (run as root). deploy.py runs it after the
# tailscaled restart.
echo "tailscaled LogNamespace=$(systemctl show -p LogNamespace --value tailscaled) active=$(systemctl is-active tailscaled)"
echo "system journal:    $(journalctl --disk-usage)"
echo "tailscale journal: $(journalctl --namespace=tailscale --disk-usage)"
echo "tailscaled lines in system journal since restart: $(journalctl -o cat -u tailscaled --since "$(systemctl show -p ActiveEnterTimestamp --value tailscaled)" | wc -l)"
echo "tailscaled lines in its namespace, last 5 min:     $(journalctl --namespace=tailscale -o cat --since -5min | wc -l)"
journalctl --list-boots --no-pager | tail -2
