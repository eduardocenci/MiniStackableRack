#!/bin/sh
# usage: sudo-capable user runs: sh instala.sh ara|bnu   (files already in /tmp)
set -e
HOP="$1"
sudo install -m 0755 /tmp/canteiro-quadros.py /usr/local/bin/canteiro-quadros.py
sudo install -m 0644 /tmp/canteiro-quadros@.service /etc/systemd/system/canteiro-quadros@.service
sudo systemctl daemon-reload
# stop the hand-started copy, carry its record over
for p in $(pgrep -f "python3 canteiro_quadros.py"); do kill "$p"; done
sudo mkdir -p /var/lib/canteiro-quadros
if ls "$HOME"/canteiro-quadros/dados/quadros-*.jsonl >/dev/null 2>&1; then
  for f in "$HOME"/canteiro-quadros/dados/quadros-*.jsonl; do
    sudo sh -c "cat '$f' >> /var/lib/canteiro-quadros/$(basename "$f")"
    mv "$f" "$f.migrado"
  done
fi
sudo chown -R eduardocenci:eduardocenci /var/lib/canteiro-quadros
sudo systemctl enable --now "canteiro-quadros@$HOP"
sleep 3
systemctl is-active "canteiro-quadros@$HOP"
echo "ffmpeg readers: $(pgrep -c -x ffmpeg -P "$(systemctl show -p MainPID --value canteiro-quadros@$HOP)")"
