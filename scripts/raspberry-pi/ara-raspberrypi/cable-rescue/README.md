# cable-rescue — a cable between the two canteiro Pis repairs the main one

Runs on `ara-raspberrypi` (the spare; pedido Eduardo 2026-12-20). Plug an Ethernet cable straight
from it to `ara-raspberrypi2`; nothing to type.

1. It listens for up to ~50 s. Only when the main Pi's Ethernet MAC is the **only** device heard
   does it go on. Any other MAC = a normal network: it does nothing, and stops sharing at once if
   one shows up later (it must never be a DHCP server on a LAN).
2. It shares its own internet over the cable (`10.42.77.0/24`, DHCP + NAT), so `ara-raspberrypi2`
   is back on the tailnet even with no Wi-Fi settings. The spare needs its own Wi-Fi up for this.
3. It logs in with a dedicated key and installs [`../wifi-guard/`](../wifi-guard/) and the obra
   Wi-Fi settings there.

**First time**: `ara-raspberrypi2` accepts SSH keys only and does not know this key yet, so step 3
is refused and retried every minute while step 2 keeps it online. `bnu-proxmox-linux`, whose key
it trusts, then installs wifi-guard and authorizes the rescue key over the tailnet.

Sharing needs an exception in Docker's firewall (its forward policy drops everything); it is opened
for this cable only and removed with the sharing profile, which is never saved to disk. Tested
2026-12-20 on the spare with a simulated main Pi (network namespace with its MAC): address, internet,
and sharing that stops for good when another device appears. Not yet tried with the two real Pis.

```bash
ssh eduardocenci@ara-raspberrypi "journalctl -u ara-cable-rescue -n 20"
```

Only helps if the main Pi boots and its Ethernet port works; a dead SD card or board needs the swap.
