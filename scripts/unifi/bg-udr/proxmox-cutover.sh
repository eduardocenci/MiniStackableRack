#!/bin/bash
# bg-proxmox: move from the HUMAX LAN (192.168.0.120, gw .1) to the UDR LAN
# (10.1.3.20, gw 10.1.3.1) and renew every guest. Run it from the Proxmox web
# Shell (https://10.1.3.20:8006 → bg-proxmox → Shell) ONCE the UDR LAN is live:
#     bash /root/bg-cutover.sh
# Undo: bash /root/bg-rollback.sh   (puts the 192.168.0.120 config back)
set -u
NEW=10.1.3.20; GW=10.1.3.1; OLD=192.168.0.120
# The web Shell's own connection may drop while the network is reloaded, so the
# real work runs detached under systemd and logs to /root/bg-cutover.log.
if [[ -z ${BGCUT_DETACHED:-} ]]; then
    ping -c2 -W2 "$GW" >/dev/null || { echo "UDR $GW does not answer: is the UDR LAN 10.1.3.1/24 live and this host's cable on it? Nothing changed."; exit 1; }
    : > /root/bg-cutover.log
    systemd-run --quiet --unit="bg-cutover-$(date +%s)" --setenv=BGCUT_DETACHED=1 \
        --property=StandardOutput=append:/root/bg-cutover.log --property=StandardError=append:/root/bg-cutover.log \
        /bin/bash "$(readlink -f "$0")"
    echo "running detached; log: /root/bg-cutover.log (if this page freezes, reload https://$NEW:8006)"
    timeout 120 tail -f /root/bg-cutover.log
    exit 0
fi
for f in /etc/network/interfaces /etc/hosts /etc/resolv.pre-tailscale-backup.conf; do
    [[ -e $f.pre-udr ]] || cp -a "$f" "$f.pre-udr"
done
sed -i '/bg-udr staging/d' /etc/network/interfaces
sed -i "s#address $OLD/24#address $NEW/24#; s#gateway 192.168.0.1\$#gateway $GW#" /etc/network/interfaces
sed -i "s#^$OLD\b#$NEW#" /etc/hosts
printf 'search lan\nnameserver %s\n' "$GW" > /etc/resolv.pre-tailscale-backup.conf
# LAN relays bound to the host IP: waha-proxy.service (socat bind=, :3001 WhatsApp)
# and canteiro-tv-proxy.socket (ListenStream=, :1984 canteiro cast to the TV).
for u in $(grep -lE "bind=$OLD|ListenStream=$OLD" /etc/systemd/system/*.service /etc/systemd/system/*.socket 2>/dev/null); do
    cp -a "$u" "$u.pre-udr"; sed -i "s#bind=$OLD#bind=$NEW#; s#ListenStream=$OLD#ListenStream=$NEW#" "$u"; echo "LAN relay: $u now on $NEW"
done
systemctl daemon-reload
# ifupdown2 keeps 10.1.3.20 (now the configured address, already present from
# staging) and purges 192.168.0.120, so the Shell's connection survives.
ifreload -a
for u in $(grep -lE "bind=$NEW|ListenStream=$NEW" /etc/systemd/system/*.service /etc/systemd/system/*.socket 2>/dev/null); do systemctl restart "$(basename "$u")"; done
systemctl restart tailscaled
echo "--- host"; ip -br -4 addr show dev vmbr0; ip -4 route | head -2
echo "--- guests: renew DHCP"
# HAOS ignores a link flap (mia 2026-09-04): bring its active connections up again via the guest agent.
qm guest exec 100 -- sh -c 'for u in $(nmcli -t -f UUID,TYPE con show --active | grep -v loopback | cut -d: -f1); do nmcli con up uuid $u; done' >/dev/null 2>&1 && echo "VM 100 HA renewed" || echo "VM 100 HA: guest agent failed — qm reboot 100"
qm guest exec 103 -- cmd /c "ipconfig /renew" >/dev/null 2>&1 && echo "VM 103 Win11 renewed" || echo "VM 103 Win11: no guest agent answer (renews by itself within its lease)"
qm guest exec 101 -- sh -c 'networkctl renew 2>/dev/null || dhclient -r && dhclient' >/dev/null 2>&1 && echo "VM 101 Ubuntu renewed" || echo "VM 101 Ubuntu: no guest agent — qm reboot 101 when convenient"
for c in 102 104; do pct reboot "$c" && echo "LXC $c rebooted"; done
sleep 30
echo "--- after"
qm guest cmd 100 network-get-interfaces 2>/dev/null | grep -oE '"ip-address" *: *"10\.1\.3\.[0-9]+"' | head -2
for c in 102 104; do echo "LXC $c: $(pct exec $c -- hostname -I 2>/dev/null)"; done
tailscale status --self --peers=false | head -1
