#!/bin/sh
# Daily clean-up of the private registry (cron 04:10, installed by the README).
# Every push of :latest leaves the previous image untagged; this deletes those
# and their layers, so the volume stays at about one copy of each image.
# Refuses to run while a push is in flight would be ideal; the registry has no
# such lock, so it runs at an hour with no builds and is safe to re-run.
set -eu
LOG=/var/log/registry-gc.log
MAX_MB=${REGISTRY_MAX_MB:-4096}
{
  echo "=== $(date -Is) gc"
  docker exec registry registry garbage-collect --delete-untagged /etc/distribution/config.yml 2>&1 | tail -3
  dir=$(docker volume inspect -f '{{.Mountpoint}}' registry_registry-data)
  mb=$(du -sm "$dir" | cut -f1)
  echo "size_mb=$mb limit_mb=$MAX_MB"
  [ "$mb" -le "$MAX_MB" ] || echo "WARNING registry volume above limit"
} >> "$LOG" 2>&1
tail -c 200000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
