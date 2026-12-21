#!/bin/sh
# bg-docker (LXC 104): Docker Engine + Compose from Docker's official apt repo
# (same tooling as bnu LXC 101 / mia LXC 102). Runs once, as root, inside the LXC.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get upgrade -y -qq >/dev/null
apt-get install -y -qq ca-certificates curl >/dev/null
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update -qq
apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null
# Cap container logs so a chatty container cannot fill the 40 GB rootfs.
mkdir -p /etc/docker
printf '{\n  "log-driver": "json-file",\n  "log-opts": {"max-size": "10m", "max-file": "3"}\n}\n' > /etc/docker/daemon.json
systemctl enable --now docker containerd >/dev/null 2>&1
systemctl restart docker
docker version --format 'server {{.Server.Version}}'
docker compose version
docker run --rm hello-world 2>&1 | grep -E "Hello from Docker|Error|denied" | head -3
docker image rm -f hello-world >/dev/null 2>&1 || true
