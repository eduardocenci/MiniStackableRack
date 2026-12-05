#!/bin/bash
# pve-mem-health — per-guest memory-pressure counters for the globalnet dashboard.
#
# Authoritative copy: scripts/proxmox/pve-mem-health/ (MiniStackableRack repo)
# Live copy:          /usr/local/sbin/pve-mem-health, run by pve-mem-health.service
#
# Why a host service: the kernel counts every time a cgroup is pushed back at
# its memory limit (memory.events: high / max / oom / oom_kill), but the
# Proxmox API only reports usage and a PSI average — an LXC can sit at its
# limit for days, swapping, with nothing to show for it (mia LXC 102,
# 2026-12-05: `high 9231`, swap 91 % full, dashboard green). The counters of
# every LXC, and of every Docker container running inside one, are readable
# from the HOST's cgroup tree without entering the guest. prometheus-node-
# exporter is already on the host (MiniPC temperatures), so this writes one
# textfile into its collector directory; globalnet scrapes :9100 as before,
# stores the counters and shows the DELTA (events per hour), never the
# since-boot total.
#
# Every POLL_S seconds, for each /sys/fs/cgroup/lxc/<vmid>:
#   pve_cgroup_memory_events_total{scope="lxc",vmid,event}    high|max|oom|oom_kill
#   pve_cgroup_memory_bytes{scope="lxc",vmid,kind}            current|max|swap|swap_max
#   pve_cgroup_memory_pressure_seconds_total{scope="lxc",vmid,kind}   some|full (PSI)
# and for each Docker container cgroup below it (systemd or cgroupfs driver):
#   the same three, scope="docker", plus id="<first 12 chars of the container id>"
#   (the short id of `docker ps` and of globalnet's /api/containers feed).
# An unlimited value ("max") is simply not exported. Counters restart from 0
# when the guest restarts — globalnet treats a drop as a new baseline.
# Written tmp + rename, so the collector never reads a half file.
set -u
PROM_DIR=/var/lib/prometheus/node-exporter
PROM=$PROM_DIR/pve_mem.prom
POLL_S=${POLL_S:-30}

emit() {  # $1 = cgroup dir, $2 = label set
    local dir=$1 labels=$2 k v rest
    while read -r k v; do
        case $k in
            high|max|oom|oom_kill) echo "pve_cgroup_memory_events_total{$labels,event=\"$k\"} $v" ;;
        esac
    done < "$dir/memory.events" 2>/dev/null
    for pair in current:memory.current max:memory.max swap:memory.swap.current swap_max:memory.swap.max; do
        v=$(cat "$dir/${pair#*:}" 2>/dev/null) || continue
        [[ $v =~ ^[0-9]+$ ]] && echo "pve_cgroup_memory_bytes{$labels,kind=\"${pair%%:*}\"} $v"
    done
    while read -r k rest; do
        v=${rest##*total=}
        [[ $v =~ ^[0-9]+$ ]] && echo "pve_cgroup_memory_pressure_seconds_total{$labels,kind=\"$k\"} $((v / 1000000)).$(printf '%06d' $((v % 1000000)))"
    done < "$dir/memory.pressure" 2>/dev/null
}

sample() {
    echo "# TYPE pve_cgroup_memory_events_total counter"
    echo "# TYPE pve_cgroup_memory_bytes gauge"
    echo "# TYPE pve_cgroup_memory_pressure_seconds_total counter"
    echo "# TYPE pve_mem_health_sampled_timestamp_seconds gauge"
    local lxc vmid c id
    for lxc in /sys/fs/cgroup/lxc/*/; do
        vmid=$(basename "$lxc")
        [[ $vmid =~ ^[0-9]+$ ]] || continue
        emit "$lxc" "scope=\"lxc\",vmid=\"$vmid\""
        for c in "$lxc"ns/system.slice/docker-*.scope "$lxc"ns/docker/*/; do
            [[ -e $c/memory.events ]] || continue
            id=$(basename "$c"); id=${id#docker-}; id=${id%.scope}
            [[ $id =~ ^[0-9a-f]{12} ]] || continue
            emit "$c" "scope=\"docker\",vmid=\"$vmid\",id=\"${id:0:12}\""
        done
    done
    echo "pve_mem_health_sampled_timestamp_seconds $(date +%s)"
}

[[ -d $PROM_DIR ]] || { echo "no $PROM_DIR — apt install prometheus-node-exporter first" >&2; exit 1; }
if [[ ${1:-} == --once ]]; then sample; exit 0; fi
while true; do
    sample > "$PROM.tmp" && chmod 0644 "$PROM.tmp" && mv "$PROM.tmp" "$PROM"
    sleep "$POLL_S"
done
