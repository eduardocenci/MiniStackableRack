#!/bin/sh
# mia-proxmox-runner (mia LXC 103): GitHub Actions self-hosted runner that
# builds the fleet images (globalnet, netoverview) for amd64/arm64/arm-v7 and
# pushes them to the two tailnet registries. Run once as root inside the LXC.
# Registration itself (config.sh --token …) is a separate step: see README.md.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl gnupg git jq sudo >/dev/null
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian trixie stable" > /etc/apt/sources.list.d/docker.list
apt-get update -qq
apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin >/dev/null
systemctl enable --now docker >/dev/null 2>&1

command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh >/dev/null

# The LXC joins the tailnet with --accept-dns=false (like the docker LXCs), so
# the two registry names are pinned here. 100.x addresses are stable per node.
grep -q proxmox-docker.woodpecker-shark.ts.net /etc/hosts || cat >> /etc/hosts <<HOSTS
100.98.234.56 mia-proxmox-docker.woodpecker-shark.ts.net
100.85.33.108 bnu-proxmox-docker.woodpecker-shark.ts.net
HOSTS

id runner >/dev/null 2>&1 || useradd -m -s /bin/bash -G docker runner

# One persistent builder: its layer cache survives between jobs (the cached
# build skips the dependency install under emulation). Capped at 8 GB.
install -d -o runner -g runner /home/runner/.config/buildkit
cat > /home/runner/.config/buildkit/buildkitd.toml <<TOML
[worker.oci]
  gc = true
  gckeepstorage = "8GB"
TOML
chown runner:runner /home/runner/.config/buildkit/buildkitd.toml
sudo -u runner docker buildx inspect fleet >/dev/null 2>&1 || \
  sudo -u runner docker buildx create --name fleet --driver docker-container \
    --driver-opt network=host \
    --buildkitd-config /home/runner/.config/buildkit/buildkitd.toml --bootstrap >/dev/null

# Runner software, one directory per repository (a personal account has only
# repository-level runners).
VER=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | sed 's/^v//')
for repo in globalnet netoverview; do
  dir=/opt/actions-runner/$repo
  [ -x "$dir/config.sh" ] && continue
  install -d -o runner -g runner "$dir"
  curl -fsSL "https://github.com/actions/runner/releases/download/v$VER/actions-runner-linux-x64-$VER.tar.gz" \
    | sudo -u runner tar -xz -C "$dir"
done
/opt/actions-runner/globalnet/bin/installdependencies.sh >/dev/null

# Weekly clean-up of images left by builds (the builder cache has its own cap).
echo '30 4 * * 0 root docker image prune -af --filter until=168h >/dev/null 2>&1' > /etc/cron.d/runner-prune
docker --version; docker buildx ls | head -4; tailscale version | head -1; echo "runner $VER"; echo INSTALL-DONE
