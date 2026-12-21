# mia-runner — LXC 103 on mia-proxmox (tailnet: `mia-proxmox-runner`)

Runner próprio do GitHub Actions (self-hosted runner): é a máquina que
**constrói as imagens** `globalnet` e `netoverview` (build para amd64, arm64 e
arm/v7) e as envia aos dois registros privados do tailnet. Antes o build rodava
nas máquinas do GitHub e a imagem ia ao DockerHub público — decisão Eduardo
05/12/2026.

| | |
|---|---|
| VMID / hostname | **103** / `mia-proxmox-runner` |
| Type | unprivileged, `features: nesting=1,keyctl=1`, `dev0: /dev/net/tun` (Tailscale) |
| CPU / RAM / disk | 4 cores · 4096 MB + 2048 MB swap · 24 GB on `local-lvm` |
| Network | static `192.168.2.24/24` (Proxmox block), gw + DNS `192.168.2.1`; tailnet with `--accept-dns=false`, registry names pinned in `/etc/hosts` |
| Why its own LXC | a workflow runs arbitrary code from the repo; here it cannot touch the `senior-*` containers of LXC 102 |
| Runners | two services, one per repository (a personal account has no shared runners): `/opt/actions-runner/globalnet`, `/opt/actions-runner/netoverview`, user `runner`, labels `self-hosted, fleet-builder` |
| Builder | persistent buildx builder `fleet` (docker-container driver, host network) — its layer cache makes the second build fast; capped at 8 GB |
| Outbound only | the runner polls GitHub for jobs over HTTPS; nothing listens for the internet |

## Create (done 2026-12-05)

```bash
# on mia-proxmox
pct create 103 local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst --hostname mia-proxmox-runner \
  --cores 4 --memory 4096 --swap 2048 --rootfs local-lvm:24 \
  --net0 name=eth0,bridge=vmbr0,ip=192.168.2.24/24,gw=192.168.2.1 --nameserver 192.168.2.1 \
  --unprivileged 1 --features nesting=1,keyctl=1 --onboot 1 --timezone America/Sao_Paulo
echo 'dev0: /dev/net/tun' >> /etc/pve/lxc/103.conf && pct start 103
pct push 103 install.sh /root/install.sh --perms 755 && pct exec 103 -- /root/install.sh
pct exec 103 -- tailscale up --accept-dns=false --hostname mia-proxmox-runner   # login URL → Eduardo; then disable key expiry
```

## Register a runner (needs a registration token — valid 1 h)

GitHub → repository → Settings → Actions → Runners → New self-hosted runner
shows the token (or `gh api -X POST repos/eduardocenci/<repo>/actions/runners/registration-token`).

```bash
# inside the LXC, once per repo (globalnet, netoverview)
cd /opt/actions-runner/<repo>
sudo -u runner ./config.sh --unattended --url https://github.com/eduardocenci/<repo> \
  --token <TOKEN> --name mia-proxmox-runner-<repo> --labels fleet-builder --replace
./svc.sh install runner && ./svc.sh start
```

## Check

```bash
python scripts/devtool.py guest mia 103 "systemctl --no-pager --type=service | grep actions.runner; sudo -u runner docker buildx du --builder fleet | tail -2; df -h / | tail -1"
gh api repos/eduardocenci/globalnet/actions/runners --jq '.runners[] | {name,status,busy}'
```

If the runner is offline, pushes to `main` queue their build job until it is
back (GitHub keeps a queued job for 24 h); the running containers are not
affected. Runbook: globalnet `docs/runbooks/image-registry.md`.
