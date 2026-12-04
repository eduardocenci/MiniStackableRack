#!/bin/sh
# usage (on ara-raspberrypi2, files already in /tmp): sh instala.sh
set -e
sudo install -m 0755 /tmp/im9-sonda.py /usr/local/bin/im9-sonda.py
sudo install -m 0644 /tmp/im9-sonda.service /etc/systemd/system/im9-sonda.service
sudo systemctl daemon-reload
sudo systemctl enable im9-sonda
sudo systemctl restart im9-sonda
sleep 5
systemctl is-active im9-sonda
tail -5 /var/lib/im9-sonda/sonda-"$(date +%Y-%m)".jsonl
