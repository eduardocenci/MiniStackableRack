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

**First time**: until 2026-12-21 `ara-raspberrypi2` did not know this key, so step 3
was refused and retried every minute while step 2 kept it online; `bnu-proxmox-linux`, whose key
it trusts, was to install wifi-guard and authorize the rescue key over the tailnet.

**Since 2026-12-21** both are done on `ara-raspberrypi2`: wifi-guard is installed and the rescue
key is in its `authorized_keys`, limited to `from="10.42.77.1"` (the spare's end of the cable) and
with no forwarding (REMOTE_ACCESS §3 *Which key opens what*). A cable rescue now goes through on its
own. Not yet tried with the two real Pis.

Sharing needs an exception in Docker's firewall (its forward policy drops everything); it is opened
for this cable only and removed with the sharing profile, which is never saved to disk. Tested
2026-12-20 on the spare with a simulated main Pi (network namespace with its MAC): address, internet,
and sharing that stops for good when another device appears. Not yet tried with the two real Pis.

```bash
ssh eduardocenci@ara-raspberrypi "journalctl -u ara-cable-rescue -n 20"
```

Only helps if the main Pi boots and its Ethernet port works; a dead SD card or board needs the swap.
