#!/bin/sh
# rack-power-nas.sh — the ONLY thing mia-raspberrypi's rack-power key may run on the
# mia NAS (forced command in ~globalnet/.ssh/authorized_keys, from 192.168.2.10 only).
# The first line of stdin is the globalnet sudo password (rack-power.env on the Pi);
# it is passed to sudo -S and never written anywhere.
# Phase 1 of the mia power-outage strategy: stop the VMM guests, then (NAS_MODE=safemode,
# since 2026-12-07) confirm DSM's own UPS client put the NAS in Safe Mode (`volume` = 0;
# once /volume1 is unmounted this script and the key are gone and the login fails), or
# (fallback / NAS_MODE=poweroff) synopoweroff from / — it refuses silently while a VM runs.
# Strategy: scripts/ups/mia-ups/README.md.
# Installed at /var/services/homes/globalnet/bin/rack-power-nas.sh (globalnet 700).
IFS= read -r PW
s() { printf '%s\n' "$PW" | sudo -S -p '' "$@"; }
API=/usr/syno/bin/synowebapi
running() { s $API --exec api=SYNO.Virtualization.API.Guest method=list version=1 2>/dev/null \
              | jq -r '.data.guests[] | select(.status != "shutdown") | .guest_name'; }
cd / || exit 1
case "$SSH_ORIGINAL_COMMAND" in
  vm-list)    s $API --exec api=SYNO.Virtualization.API.Guest method=list version=1 2>/dev/null \
                | jq -c '.data.guests[] | {guest_name, status}' ;;
  vm-running) running | grep -c . ;;
  vm-stop)    for g in $(running); do
                echo "shutdown $g"
                s $API --exec api=SYNO.Virtualization.API.Guest.Action method=shutdown version=1 guest_name="$g" 2>&1 | tail -n 2
              done ;;
  poweroff)   s logger -t rack-power "synopoweroff requested by mia-raspberrypi rack-power (power outage)"
              s sh -c 'cd /; setsid nohup sh -c "sleep 3; /usr/syno/sbin/synopoweroff" >/dev/null 2>&1 </dev/null &'
              echo "synopoweroff in 3 s" ;;
  volume)     grep -c ' /volume1 ' /proc/mounts ;;   # 0 = DSM Safe Mode (volume unmounted)
  bootinfo)   echo "boot_id $(cat /proc/sys/kernel/random/boot_id)"; uptime ;;
  log)        s grep -ahE "poweroff|synopoweroff|finished boot|Guests running|going to|UPS|ups|rack-power" \
                /var/log/messages /var/log/messages.1 2>/dev/null | tail -n 150 ;;
  *) echo "rack-power-nas: not allowed: $SSH_ORIGINAL_COMMAND" >&2; exit 2 ;;
esac
