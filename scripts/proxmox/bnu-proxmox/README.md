# bnu-proxmox — host-level config

Beelink SER5, LAN `10.1.1.50` (vmbr0, static), NIC `enp2s0` `78:55:36:03:fb:ed`.

- **Power off / on:** by `rack-power` on bnu-raspberrypi
  ([README](../../raspberry-pi/bnu-raspberrypi/docker/rack-power/README.md)) — falta de energia
  (10 min no nobreak) and planned shutdown of the rack. `rack-power/rack-power-minipc` is its forced
  command, `systemd/wol-enp2s0.service` keeps Wake-on-LAN armed.
- **Autostart (`onboot: 1`):** VM 100 Home Assistant, VM 103 Win11, LXC 101 docker, LXC 105 Frigate.
  Off on purpose: VM 102 ubuntu, LXC 104 watchyourlan, LXC 106 ollama.
- `gpu-vigia/` — amdgpu hang watcher. `lxc/` — container configs. `udev/` — stable GPU names.
