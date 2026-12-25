# bg-udr — UniFi Dream Router at bg (record + step-by-step guide)

Status: **DONE, cutover on 22/12/2026** (evening, Eduardo on site). bg runs on
`10.1.3.0/24` behind the UDR; see *Cutover record*. The step-by-step below stays as
the guide for fln, with what bg taught folded in.

Eduardo bought a **UniFi Dream Router (UDR, the Wi-Fi 6 AX3000 model, not the
UDR7)** for bg and another for fln (21/12/2026). It takes routing, DHCP and Wi-Fi
off the Claro HUMAX. **Why now:** bg was offline 18/12 10:20 → 21/12 14:38. The
cable WAN died, the HUMAX's DHCP stopped too, and only Jorge power-cycling the
modem by hand brought it back (REMOTE_ACCESS.md §7).

## Decisions (21/12/2026)

- **Topology:** Claro HUMAX in **bridge mode** → UDR **WAN** port; one UDR LAN
  port → **switch** (everything wired). The **SLZB-06 goes on a UDR PoE port**
  (it is PoE-powered, unless the switch gives PoE).
- **bg moves to `10.1.3.0/24`** (decided 21/12/2026) at the cutover, gateway `10.1.3.1` = UDR. See
  *Fleet IP ranges*: bg's `192.168.0.0/24` collides with bnu (its modem side,
  where the NVR lives) and fln, and with most hotel and home networks, so it
  can never be advertised on the tailnet. The cutover already re-addresses every
  device, so this is the moment.
- **Same Wi-Fi SSID and password as the HUMAX has today.** Phones, TV, Daikin,
  sensors rejoin on their own, and each iPhone keeps its private MAC (it is tied to the
  SSID name), so presence keeps working.
- **One network, no IoT VLAN** for now: HA must discover the TV, Cast and DLNA.
- **Modem power-cycle:** a Wi-Fi **Tuya** plug on the HUMAX through **Tuya Local**,
  driven by bg's HA (section at the end; Zigbee was the earlier plan).

## Cutover record (22/12/2026)

- **WAN:** public IPv4 `177.35.83.229` (Claro NET), **no CGNAT**. The HUMAX is in bridge.
- **The 5-minute HUMAX power-off (step 14) was skipped at first**, and the UDR
  got no internet. It worked once the modem had been off for 5 minutes with only
  the UDR behind it. (bg-proxmox-docker stayed on the tailnet the whole time,
  while every other bg node was off it; the cause was not found.)
- **UniFi login for scripts:** a *local* admin `claude-bg` (Super Admin). Eduardo's
  own UI account is SSO with 2FA: the API answers `499 MFA_AUTH_REQUIRED`, so
  scripts cannot use it. `.env` names: `BG_UNIFI_URL`, `BG_UNIFI_USER`,
  `BG_UNIFI_PW` (the tool also reads `_PASSWORD`).
- **Fixed IPs** set with `scripts/unifi/unifi_api.py bg fixed scripts/unifi/bg-udr/fixed-ips.tsv --apply`
  (16 reservations), then each device renewed: HA (`nmcli con up` through the
  guest agent), Win11 (`ipconfig /release & /renew`), LXCs (`dhclient`, then the
  leftover pool address removed with `ip addr del`), Pi (`nmcli con up` via
  `systemd-run`), GL KVM (`connmanctl disconnect/connect` of its ethernet
  service), SLZB-06 (HA button *Reiniciar core*).
- **SLZB-06 is on Wi-Fi**, not on a PoE port as planned: −70 dBm on 2.4 GHz
  channel 1 at the cutover (−73…−76 dBm on 25/12/2026), pings up to 1.1 s. ZHA works over it but slowly; a cable is still the plan.
  On Ethernet it shows another MAC, so its reservation must move with it.
- **Wi-Fi:** SSID `netvirtuaapt302` (the HUMAX's), WPA2 only, PMF off, Fast Roaming
  off, Proxy ARP off, BSS Transition on; 2.4 GHz **channel 11** (since 25/12/2026, was 1), 20 MHz,
  power High; 5 GHz auto (153), 40 MHz.
  **Why 11 (Eduardo, 25/12/2026):** that afternoon HA's ZHA connection to the SLZB-06 (a TCP socket
  over the SLZB's Wi-Fi) kept dropping and the Porta Sala sensor fell off Zigbee. Measured
  minute by minute (ping ×20 from bg-proxmox, the SLZB's `socket_uptime`, UDR client stats):

  | | channel 1 (21 min) | channel 11 (20 + 60 min) |
  |---|---|---|
  | minutes with packet loss | 10 of 21 | 1 of 20 · 13 of 60 |
  | average loss · average ping | 3.3 % · 93 ms | 0.2 % · 67 ms · 1.2 % · 71 ms |
  | minutes with a ping > 500 ms (worst) | 4 (1.1 s) | 1 (571 ms, the switch) · 1 (583 ms) |
  | SLZB → UDR rate · retransmissions | 5.9 Mbps · 44 % | 16.1 / 14.1 Mbps · 40 / 37 % |
  | SLZB signal · ZHA reconnects | −73 dBm · 0 | −73.5 dBm · 0 |

  Channel 1 airtime was 34 % busy, only 5 % of it the UDR's own (12 neighbours); 11 is empty.
  Zigbee 20 (2450 MHz) sits right below Wi-Fi 11 (from 2452 MHz) — the reason 1 was kept on 22/12 —
  but the water valve kept reporting on 11, so no harm seen on the Zigbee side. Back to 1 if Zigbee
  devices start dropping. The floor left is the SLZB's weak signal (−73…−76 dBm, ~40 % retries, pings
  60–70 ms): no channel fixes that; the PoE cable below does.
  How to change it: `PUT /proxy/network/api/s/default/rest/device/<UDR _id>` with its `radio_table`
  (`ng` → `channel`), through `scripts/unifi/unifi_api.py`'s `UniFi('bg').call`; 2.4 GHz clients drop
  for ~3 s.
- **LG TV** (old webOS 4, Wi-Fi 2.4 GHz): **no internet**. The TV's test passes the
  gateway and fails at DNS, also with DNS `8.8.8.8`, IPv6 off, and the same SSID
  where a phone works. The UDR counters show why: −76 dBm, 6 Mbps down / 1 Mbps up,
  **77,369 retries out of 98,174 sends (79 %)**. The link is too weak and too
  crowded, so it is not a setting; a second SSID on the same radio would not
  help. Fix: a cable to the TV, or an AP near it. Setup notes in
  `scripts/proxmox/homeassistant/bg-homeassistant/LG_TV.md`.
- **DNS checks after the change:** `getent hosts deb.debian.org` resolves on bg-proxmox and
  the Pi, and HA reaches `api.met.no` (REMOTE_ACCESS.md *Host DNS trap*).
- **Not seen on the UDR yet (22/12):** Apollo TEMP-1, Ubuntu VM 101. (Duda's iPhone joined
  22/12 on DHCP `.189`; reserved `.40` on 23/12.)
- **HA presence was blind at bg from the cutover until 23/12** (`device_tracker.duda/jorge/silvana`
  `not_home` the whole time, family at home). Duda's iPhone took a pool address (`.189`) instead
  of `.40` because its bg private MAC (`16:29:e0:fd:97:38`, Apple/iOS fingerprint, last seen
  minutes after Eduardo left on 23/12) had no reservation yet; reserved `.40` on 23/12.
  **Jorge's and Silvana's iPhones never asked the UDR for an address**: the UDR sees them
  (right MACs, seen until they left on 23/12) still on `192.168.0.126` / `.125` (the HUMAX-era
  addresses, typed into the phones by hand) with no DHCP fingerprint. On those addresses the
  phones get no internet over Wi-Fi (they quietly use 4G) and HA's `.41`/`.42` never answer.
  **Fix on each phone, at bg:** Ajustes → Wi-Fi → (i) on the house network → *Configurar IP* →
  **Automático** (and *Endereço Wi-Fi Privado* **Fixo**, not *Rotativo*); the reservations then
  give `.41` / `.42`. Check: `unifi_api.py bg clients` shows them on `.41`/`.42`, and
  `device_tracker.jorge` / `.silvana` go `home`.
- **No Plex port forward** (Eduardo, 22/12/2026): Plex stays on its relay for remote use.
- **Ordered 22/12/2026** (Ubiquiti store BR, order BR6915610), for the TV room and the SLZB:
  **UniFi PoE++ Adapter (60 W, 802.3bt)** at the rack end of the existing cable →
  **Switch Flex** (USW-Flex, 46 W to share when fed by 802.3bt) at the far end →
  **U7 Lite** (13 W) next to the LG TV + the **SLZB-06** (~3 W) + the device already on that cable.
  When it is in: set the Flex's *Power Source* to the PoE++ adapter in the UniFi app,
  move the SLZB's reservation `10.1.3.12` to its Ethernet MAC and switch it to Ethernet
  mode, then check the TV's retries and that it lands on `.81`.
- **Open:** the PoE kit above; the HA UniFi Network integration (the dead `upnp` entry was deleted); the modem Zigbee plug.

## Fleet IP ranges — today and proposed

For "reach every device of every site over the tailnet" (Tailscale **subnet
routes**: one always-on node per site advertises its LAN), every site LAN must be
unique in the fleet. It should also be unlikely on any network a laptop or phone
roams onto, or that remote client loses its local LAN. Hence one `/16` for the
fleet, `10.1.0.0/16`, with **third octet = site number** in the order the docs
always list the sites (bnu, mia, bg, fln). The last octet keeps meaning the same thing
at every site (`.20` Proxmox, `.21` HA… REMOTE_ACCESS.md *IP plan*).

**In use today** (checked live 21/12/2026):

| Range | Where | Note |
|---|---|---|
| `10.1.1.0/24` | **bnu** LAN, EdgeRouter `.2` | already in the scheme |
| `192.168.0.0/24` | bnu **modem side** (ZTE + Hikvision NVR `.22`, routed through `10.1.1.2`) | not a LAN of ours, but bnu routes to it |
| `192.168.2.0/24` | **mia** LAN, UCG Max `.1` | since 2026-09-04 |
| `192.168.1.0/24` | mia ISP side (behind the UCG) **and ara** LAN (Starlink router `.1`) | the most common home range |
| `192.168.202.0/24` | mia UniFi Teleport (moved off the default) | |
| `10.25.37.0/24` | mia-raspberrypi `wg0` (WireGuard) | |
| ~~`192.168.86.0/24`~~ | was advertised on the tailnet by mia-raspberrypi, which is not on it (its LAN is `192.168.2.10`) | stale route from before the UCG, **removed 21/12/2026** (`tailscale set --advertise-routes=`) |
| `192.168.0.0/24` | **bg** LAN (HUMAX `.1`) | collides with bnu's modem side and fln |
| `192.168.0.0/24` | **fln** LAN (HUMAX `.1`), offline since 2026-09-28 | earlier plan was `192.168.3.0/24` |
| `192.168.100.1` | cable-modem / Starlink-dish management (bg, fln, ara) | never use `192.168.100.0/24` |
| `10.42.77.0/24` | ara spare↔main rescue cable | point-to-point only |
| `172.16.0.0/12` | Docker bridges on every host | never use |
| `100.64.0.0/10`, `fd7a:115c:a1e0::/48` | the tailnet itself | never use |

**Decided** (Eduardo, 21/12/2026). `10.1.x` was preferred to `192.168.3`/`.4`:
- one `/16` covers the fleet in a single Tailscale ACL or route;
- `192.168.4.1` is the setup hotspot of ESP devices (WLED, Tasmota, ESPHome), so a laptop sits on that range while configuring one;
- `192.168.3.1` is a common consumer-router default (Huawei).


| Site | LAN | Gateway | Teleport | When |
|---|---|---|---|---|
| bnu | `10.1.1.0/24` | `.2` EdgeRouter | — | unchanged |
| mia | `192.168.2.0/24` (later `10.1.2.0/24`) | `.1` UCG Max | `192.168.202.0/24` | no change needed now: no overlap |
| **bg** | **`10.1.3.0/24`** | `.1` UDR | **`192.168.203.0/24`** | this cutover |
| **fln** | **`10.1.4.0/24`** (instead of `192.168.3.0/24`) | `.1` UDR | **`192.168.204.0/24`** | its own cutover |
| ara | `192.168.1.0/24` (Starlink, fixed) → `10.1.5.0/24` if it ever gets a router | `.1` Starlink | — | if needed, Tailscale **4via6** can publish an overlapping range |

How the routes would be used later: bg-proxmox runs `tailscale set
--advertise-routes=10.1.3.0/24`, the route is approved in the Tailscale admin
console, and remote clients turn on *Use Tailscale subnets* (`--accept-routes`).
**Do not turn `--accept-routes` on for Linux nodes that sit on the same LAN**:
Linux then sends its own LAN through the tailnet.

## bg fixed IP list (UDR reservations, `10.1.3.0/24`)

DHCP pool `10.1.3.100–10.1.3.199`; everything below is outside it. The
machine-readable copy is **`fixed-ips.tsv`**, applied with
`python scripts/unifi/unifi_api.py bg fixed scripts/unifi/bg-udr/fixed-ips.tsv --apply`
(without `--apply` it only shows what would change). All set on 22/12/2026.

| IP | Device | MAC | Before (HUMAX) | Note |
|---|---|---|---|---|
| `.1` | **UDR** (gateway, DNS) | — | — | |
| `.2` | switch | its MAC | — | only if it is a managed switch (UniFi switches adopt and get it) |
| `.10` | `bg-raspberrypi` (Pi 4, netoverview) | `2c:cf:67:55:7d:3f` | `.114` | |
| `.11` | `bg-glkvm` (GL KVM) | `94:83:c4:bb:2c:d3` | `.113` | |
| `.12` | **SLZB-06** Zigbee gateway | `00:4b:12:95:b0:e0` (Wi-Fi) | `.116` | HA ZHA `socket://…:6638` + smlight follow. On Wi-Fi since the cutover; on a cable it has another MAC |
| `.20` | **`bg-proxmox`** | `e8:ff:1e:df:2f:24` | `.120` | **static on the host** (cutover script); reserved too, so DHCP never hands it out |
| `.21` | HA VM 100 | `02:b3:e1:7a:2e:20` | `.115` | |
| `.22` | Win11 VM 103 | `bc:24:11:5b:d0:39` | `.119` | |
| `.23` | Ubuntu VM 101 (`myrouter`) | `02:78:d9:1c:ff:df` | `.128` | |
| `.24` | Plex LXC 102 | `bc:24:11:82:b5:7c` | `.131` | |
| `.25` | Docker LXC 104 `bg-proxmox-docker` | `bc:24:11:39:ac:a8` | `.134` | |
| `.30` | Desktop `DESKTOP-DQ83EFQ` | `5c:cd:5b:fe:20:8b` | `.38` | |
| `.40` | Duda iPhone | `16:29:e0:fd:97:38` (reserved 23/12) | `.48` | HA `iphonedetect` Duda |
| `.41` | Jorge iPhone | `0e:8d:ac:f2:df:d7` | `.126` | HA `iphonedetect` Jorge — phone still has a manual IP (23/12), see above |
| `.42` | Silvana iPhone | `22:c3:8f:55:95:36` | `.125` | HA `iphonedetect` Silvana — phone still has a manual IP (23/12), see above |
| `.70` | Daikin **reiri** controller | `00:01:29:af:d2:43` | `.60` | HA `climate.ar_condicionado_1_00` (`reiri` integration) |
| `.71` | Apollo TEMP-1 (ESPHome) | `90:e5:b1:5f:a9:50` | `.117` | |
| `.80` | Samsung 50" QLED (QN50Q7FA) | `28:07:08:02:db:c1` | `.111` | HA `samsungtv` |
| `.81` | LG TV (webOS 4, `LGwebOSTV`) | `60:ab:14:16:ec:a8` | — | added 22/12; Wi-Fi 2.4 GHz |
| pool | phone `fa:b5:e6:be:cb:33` (private MAC) | | `.42` | unknown; name it in the UniFi app when seen |

The Zigbee plug has no IP (it talks Zigbee to the SLZB-06).

## Step-by-step

UniFi menu names below are as of UniFi Network 9/10. If one moved, use the search
box in *Settings*.

### A. Before the trip

**Eduardo:**
1. Buy the **Zigbee plug** for the modem ("tomada inteligente **Zigbee**",
   Brazilian pins), and a switch if the one at bg cannot be reused.
2. Find out (Jorge can look) **how many cables go into the HUMAX** and whether a switch
   is already there. Decide **where the UDR sits**: it is the only Wi-Fi in the
   house, so central beats rack.

**Claude (remote), on your go:**
3. Stage bg-proxmox: `scripts/unifi/bg-udr/proxmox-stage.sh`. It adds `10.1.3.20`
   as a **second** address (harmless today) and puts `/root/bg-cutover.sh` and
   `/root/bg-rollback.sh` on the host. On cutover day your laptop on the new LAN
   then reaches Proxmox at `https://10.1.3.20:8006`.
4. Take an HA backup of bg and save the device list.

**Steps 3 and 4 were done on 21/12/2026:**
- bg-proxmox `vmbr0` now has `192.168.0.120/24` **and** `10.1.3.20/24`. The `post-up` line is marked `# bg-udr staging`.
- The scripts are in `/root/`; the interfaces file from before staging is kept at `/root/bg-udr/interfaces.before-stage`.
- Afterwards Proxmox, the WhatsApp and TV relays, and all VMs and LXCs stayed normal.
- The HA backup and the address inventory are in `ha-migration.md`.

### B. On site — 1. set the UDR up (house still online, ~30 min)

5. Plug the **UDR WAN** port into a free **HUMAX** LAN port, power it on.
6. **UniFi app** on the phone → *+* / set up a new console (Bluetooth) → sign in
   with your UI account (the same as mia's UCG Max) → name **`bg`**. Let it
   **update the firmware**.
7. In the setup wizard, Wi-Fi: SSID **`bg-setup`** (temporary), any password.
8. Open the UDR's settings (app, or on a laptop joined to `bg-setup`:
   **`https://10.1.3.1` after the next step**; until then the wizard's default
   `https://192.168.1.1`):
   - **Settings → Networks → Default**: *Gateway IP/Subnet* **`10.1.3.1/24`**;
     *DHCP Range* **`10.1.3.100` – `10.1.3.199`**; DHCP DNS = *Auto* (the UDR
     itself). Apply. Rejoin `bg-setup`; the UDR is now `https://10.1.3.1`.
   - **Settings → VPN → Teleport** (if shown): subnet **`192.168.203.0/24`**.
     The default `192.168.2.x` collides with mia.
   - **Settings → Internet → Primary (WAN1)**: *IPv4* **DHCP** (Claro uses no
     PPPoE); *IPv6* **DHCPv6**, *Prefix Delegation Size* **64**.
   - **Local admin for Claude.** It is *not* in the Network app's Settings. Open
     the console itself (`https://10.1.3.1/`, or the UniFi logo top left) →
     **Admins & Users** (two-people icon in the left bar) → **Create New → Admin**
     → turn on **Restrict to Local Access Only** → user `claude-bg`, a new
     password, role **Super Admin** (or Network: *Full Management*). Put it in `.env`
     as `BG_UNIFI_URL=https://10.1.3.1`, `BG_UNIFI_USER=claude-bg`, `BG_UNIFI_PW`.
     **Your own UI account does not work for this:** it has 2FA (`499
     MFA_AUTH_REQUIRED`). At mia a view-only user got `403 NoPermission`.

### C. On site — 2. HUMAX to bridge (house offline from here, ~20 min)

No computer with a cable needed: a phone or laptop on Wi-Fi does every step.
The order is what matters. Switch to bridge **first** (over the HUMAX's own
Wi-Fi). Turn the HUMAX Wi-Fi off **later** (step 15a), from the UDR side,
because turning it off first would cut the Wi-Fi you are using.

9. Phone or laptop on the **HUMAX Wi-Fi** → **`http://192.168.0.1`** → log in
   (`BG_ROUTER_ADMIN_USER` / `BG_ROUTER_ADMIN_PASSWORD`). Write down the HUMAX's
   **SSID and Wi-Fi password** if you don't have them (`BG_ROUTER_WIFI_PW`).
10. *(Only if you are on a cable:* **Wi-Fi → Rádio**: turn **off 2.4 GHz and
    5 GHz** → save. *On Wi-Fi, skip this; it is step 15a.)*
11. **Rede → Configurações Básicas → "Tipo de conexão WAN" → `Bridge`** → **Aplicar
    Ajustes** → **OK** on the "requires a reboot" message. It reboots as a plain modem
    and your Wi-Fi connection to it drops; that is expected. Its admin page is now
    **`http://192.168.100.1`**. From here on, use the UDR's `bg-setup` Wi-Fi.

### D. On site — 3. cables (~10 min)

12. **HUMAX LAN port 1 → UDR WAN port** (the one marked Internet/WAN). Nothing
    else on the HUMAX.
13. **UDR LAN port → switch.** **SLZB-06 → a UDR port with the PoE mark.**
    Proxmox, Pi, GL KVM, desktop, everything else wired → switch.
14. **Unplug the HUMAX's power for 5 minutes**, plug it back, wait ~5 min for the
    online light. Cable modems keep the first router's MAC; a short reboot often
    leaves the new router with no IP. **Do not skip it:** at bg it was forgotten,
    and the UDR had no internet until it was done.
15. UniFi app → the `bg` console → **Internet**: connected, and look at the **WAN IP**:
    - a normal public address → fine;
    - **`100.64.x.x`–`100.127.x.x`** = CGNAT. Everything here still works
      (Tailscale does not care). For Plex remote access or Site Magic, call
      **Claro 10621** and ask to "remover o CGNAT / IP público dinâmico";
    - **`192.168.100.x`** = it took the modem's own fallback address → step 14
      again (longer off).

15a. **HUMAX Wi-Fi off** (if you skipped step 10). On `bg-setup`, open
    **`http://192.168.100.1`**: the UDR routes it to the modem →
    log in → **Wi-Fi → Rádio**: **off 2.4 GHz and 5 GHz** → save. Then check with
    the phone's Wi-Fi list that the HUMAX's SSID is **gone**.
    - If `192.168.100.1` does not open from behind the UDR, plug the phone or
      laptop straight into a HUMAX LAN port with a USB-Ethernet adapter, or do it
      on a later day; until then **leave step 16 undone**.
    - I could not confirm what this model does with its Wi-Fi left on in bridge
      mode (off, or a bridged hotspot); either way it must be off before step 16.

### E. On site — 4. Wi-Fi and Proxmox (~15 min)

16. **Only once the HUMAX's SSID is gone** (step 15a): two radios with the same
    name would let phones and IoT latch onto the modem and get no proper address.
    **Settings → WiFi → `bg-setup`**: rename to **the HUMAX's old SSID**,
    password = the old one, *Security* **WPA2 Personal** (not WPA3-only), bands
    2.4 + 5 GHz. Phones, TV, Daikin and sensors reconnect on their own.
17. Laptop/phone on the UDR Wi-Fi → **`https://10.1.3.20:8006`** → log in `root`
    (`PROXMOX_PW`, realm *Linux PAM*) → **bg-proxmox → Shell** → type
    **`bash /root/bg-cutover.sh`**. It moves the host to `10.1.3.20` (gateway
    `10.1.3.1`), moves the WhatsApp relay (`waha-proxy`) and the canteiro-on-TV
    relay (`canteiro-tv-proxy`), renews HA, Win11 and
    Ubuntu over the guest agent, and reboots the Plex and Docker LXCs. Log:
    `/root/bg-cutover.log`. If the page freezes, reload it.
18. Tell Claude **"bg cutover done"**.

### F. Claude (remote, as soon as bg-proxmox is back on the tailnet)

19. Work through **`ha-migration.md`**: every `192.168.0.x` found on bg on 21/12/2026, with its new value.
    **Reservations** from the table above via the UDR API (needs `BG_UNIFI_*`):
    `scripts/unifi/unifi_api.py bg fixed scripts/unifi/bg-udr/fixed-ips.tsv --apply`; then renew the rest: Pi (`nmcli`), GL KVM, SLZB-06 (restart), phones (rejoin).
    Without `BG_UNIFI_*`, do it in the app instead: **Client Devices → the device
    → Settings (⚙) → Fixed IP Address → the IP from the table**. Then unplug and
    replug that device's cable (or Wi-Fi off/on).
20. **HA (bg):**
    - ZHA path → `socket://10.1.3.12:6638`, smlight host `10.1.3.12`;
    - `iphonedetect` Duda/Jorge/Silvana → `.40/.41/.42` (reconfigure flow);
    - `samsungtv` → `.80`;
    - `packages/whatsapp.yaml` → `http://10.1.3.20:3001`;
    - remove the `upnp` "Broadcom 7145" entry and add the **UniFi Network**
      integration.
21. **Plex**: with a public IP, port forward `32400` → `10.1.3.24` (Settings →
    Routing/Firewall → Port Forwarding). UPnP on the UDR stays off.
22. **Checks**:
    - `python scripts/devtool.py test bg`, `tailscale status | grep bg`;
    - globalnet bg card green; netoverview speedtest;
    - HA: ZHA up, presence right;
    - `cd globalnet && make fleet`.
23. **Docs, same PR** (CLAUDE.md checklists):
    - `globalnet/architecture.yaml` (`bg_gw` → UDR + bridged modem, `bg_zb` IP,
      `bg_docker` LAN IP);
    - REMOTE_ACCESS.md: IP plan table, bg router row, bg iPhone IPs, SLZB table,
      a *bg UniFi API* note;
    - `scripts/proxmox/docker/bg-docker/README.md`;
    - `systemarchitecture.excalidraw`;
    - this README → record.

### Rollback (any time on site)

- **Proxmox:** Shell → `bash /root/bg-rollback.sh` (back to `192.168.0.120`).
- **HUMAX back to router:** `http://192.168.100.1` (from the UDR Wi-Fi) → *Rede →
  Configurações Básicas → Router → Aplicar Ajustes* (or the reset pin), Wi-Fi back on.
- **Cables:** everything back into the HUMAX, UDR unplugged.

## Modem power-cycle (religamento automático do modem)

**The HUMAX cannot be rebooted remotely** (checked 21/12/2026):
- **UPnP:** its IGD offers only status, port mappings, `ForceTermination` and
  `RequestConnection`. Those touch its IP session, not the cable side, and in
  bridge mode the IGD is gone.
- **SNMP:** `docsDevResetNow` is locked by operators.
- **Web UI:** the reboot sits behind the CryptoJS login, and it was dead anyway on
  18/12 (even DHCP had stopped).

Only cutting power fixes a hung modem.

**About bnu's "Tomada Boiler"**: until 21/12/2026 bnu's HA drove it through
the **official `tuya` integration, which sends every command through the Tuya
cloud**, so with the internet down HA could neither switch it nor read its real
state. On 16/12 HA showed "on" while it was off. Since 21/12/2026 it is
**local**: Tuya Local (`make-all/tuya-local`) on TCP 6668, with the `local_key`
read once from the cloud. The off → on test passed with the cloud entry
disabled. The method, if bg ever uses a Tuya plug, is in
`scripts/proxmox/homeassistant/TUYA_LOCAL.md`. Caveat for a **modem** plug: the
Tuya Local README warns that many Tuya devices stop answering locally after a
long time without reaching the Tuya servers, which is exactly the state a hung
modem causes. This was not tested at bnu.

**Decided (Eduardo, 22/12/2026): a Wi-Fi Tuya plug through Tuya Local**, `local_key`
read once from the cloud, control on the LAN only (the default of `TUYA_LOCAL.md`).
The Zigbee option below stays as the fallback if the plug stops answering locally
in the no-internet test. Steps:
1. On site: only the HUMAX on the plug (never the UDR); pair in Smart Life on
   `netvirtuaapt302` (2.4 GHz); power-on state after a power loss = **On**.
2. **Done 22/12/2026:** plug MAC `30:48:7d:46:a8:79` on `10.1.3.72`, TCP 6668 open, Tuya Local
   `2026.12.0` on bg HA, entry `Tomada Modem` (`switch.tomada_modem`, protocol 3.5, power-on
   state `on`). Was: Claude: fixed IP `10.1.3.72` (`tomada-modem`) in `fixed-ips.tsv`; check TCP 6668;
   install Tuya Local on bg HA (one HA restart); Eduardo's QR scan; add the plug
   without the key passing through the session; row in `TUYA_LOCAL.md`.
3. **No-internet test, done differently (22–23/12/2026):** instead of pulling the WAN
   cable, a UDR firewall policy blocks the plug alone from the internet: *tomada-modem sem
   internet (teste Tuya Local)*, Internal → External, client MAC `30:48:7d:46:a8:79`,
   BLOCK, index 10000 (created via `/proxy/network/v2/api/site/default/firewall-policies`).
   Proof it works: the UDR's traffic flows (`POST …/traffic-flows`) show the plug's
   attempts to `out-mqtt-tytls-…amazonaws.com:8886` and `us-httpdns-…:443` as `blocked`,
   and Smart Life on 4G shows it **offline** (on the house Wi-Fi the app still switches it
   locally). **Result: PASS** — HA switched it off/on and read it back at 0, 15 min, 1 h, 3 h
   and 9½ h of the block (22/12 23:55 → 23/12 09:19). **Block removed 23/12/2026** (Eduardo:
   how the plug behaves after weeks without the cloud is unknown, so it keeps its cloud link).
   Afterwards the UDR logged no more blocked flows from the plug; HA still controls it
   locally (TCP 6668).
4. **Power-cycle test, done 23/12/2026** (HUMAX on the plug since that morning):
   `script.religar_modem` in `bg-homeassistant/packages/modem_religamento.yaml` (off → 60 s →
   on → re-read after 10 s, one more "on" if needed) runs wholly inside HA, because with the
   modem off the tailnet cannot reach HA to send the "on". Started over REST at 14:10:55 UTC:
   plug off 14:10:55, **on 14:11:56 sent with no internet** (Tuya Local on the LAN), script
   done 14:12:06 without the retry; internet back at ~14:15:00 (bg-proxmox's tailscaled: DERP
   still failing at 14:14:56, ICMP to the internet OK at 14:15:06, DERP connected 14:15:07) —
   **the HUMAX needs ≈3 min after power returns**. Second test (Eduardo asked, 23/12/2026,
   local time): plug off 12:14:09, on 12:15:09 (drawing 5 W at 12:15:18), bg-homeassistant
   reachable over the tailnet again at 12:18:23, ping sensors on at 12:19:04 (they ping every
   60 s, so the internet was back between 12:18:04 and 12:18:23) → **≈3 min again**; bg was
   dark ≈4 min. A manual cycle counts no religamento and sends no WhatsApp. Each real
   religamento adds one: the WhatsApp message carries "a internet voltou X min depois do
   último religamento" (= `resync`, from `input_datetime.modem_ultimo_religamento` to
   `binary_sensor.internet_bg` back on, ±1 min of ping resolution). If those grow toward
   10 min, raise "Verificando retorno" (600 s) in the package. The rules cannot loop: after a
   cycle they wait 10 min, then 30 min from the previous cycle, at most 6 a day. No extra test
   cycles without Eduardo's OK (each cuts bg's internet ~4 min). UDR WAN `ok`. **Result: PASS.** Run it by hand with
   `devtool.py ha bg POST /api/services/script/turn_on '{"entity_id":"script.religar_modem"}'`
   — bg goes dark for ~4 min.
5. **Automation live since 23/12/2026** (wording approved by Eduardo the same day, sample sent to
   Casa SmokeTests): `modem_religamento.yaml` — 5 min (10 min until 23/12/2026, Eduardo asked for 5) with neither `1.1.1.1` nor `8.8.8.8` while
   the UDR `10.1.3.1` answers → `script.religar_modem`; next try 30 min later, at most 6 a day;
   one WhatsApp to Casa BG once the internet is back. Rules, switches and traps: globalnet
   runbook `modem-religamento`.

**Earlier recommendation (21/12): a Zigbee plug on bg's ZHA (SLZB-06), driven by HA.**
- It needs no cloud and no `local_key`, and no Wi-Fi.
- It does need bg-proxmox, HA and the SLZB-06 up; all three stayed up through
  18–21/12.
- In ZHA, set *power-on state* = **on**, so a power cut never leaves the modem off.

The automation `bg-homeassistant/packages/modem_religamento.yaml` (plan of 21/12; as built
on 23/12 it pings `1.1.1.1`/`8.8.8.8`/the UDR from HA instead of using the UniFi integration,
waits 5 min instead of 10, and the "ensure on" runs only after an interrupted cycle — see step 5 above):
- **Trigger:** no ping to `1.1.1.1` **and** `8.8.8.8` for 10 min, and the UniFi
  integration says the UDR is up but its WAN is down.
- **Action:** plug **off 60 s → on**.
- **Re-arming:** waits 30 min before trying again, at most 6 a day, and "ensure on"
  at HA start and every 5 min.
- **Report:** one WhatsApp message to Casa BG after the internet is back (wording
  approved 23/12/2026).

A Wi-Fi Tuya plug run through **Tuya Local** would also work. Zigbee is preferred
because it does not depend on the UDR's Wi-Fi.

Not recommended:
- **Shelly's on-device "Router Watchdog":** no Shelly plug comes with Brazilian
  pins, so it means wiring a relay box.
- **Powering the HUMAX from a UDR PoE port through a 12 V splitter:** ≤15.4 W,
  likely too little for the modem, and the modem would drop at every UDR reboot.

## fln

Same plan with **`10.1.4.0/24`** and Teleport `192.168.204.0/24`. fln has been
offline since 2026-09-28, so it needs someone on site first. Check that its modem
is also an HGB10R-02, and build its fixed IP list from what netoverview sees
once it is back.

## Files here

| File | Runs on | What |
|---|---|---|
| `proxmox-stage.sh` | bg-proxmox, before the trip | second address `10.1.3.20`, drops the two scripts into `/root` |
| `proxmox-cutover.sh` → `/root/bg-cutover.sh` | bg-proxmox, step 17 | host → `10.1.3.20`/gw `10.1.3.1`, `waha-proxy` and `canteiro-tv-proxy` binds, DNS backup → UDR, renew guests (detached, log `/root/bg-cutover.log`) |
| `proxmox-rollback.sh` → `/root/bg-rollback.sh` | bg-proxmox | puts the `*.pre-udr` copies back |
| `ha-migration.md` | — | inventory of every old address in HA, add-ons and bg-proxmox, with the backup taken before the cutover, and what was done with each |
| `fixed-ips.tsv` | — | the reservations, `mac<TAB>ip<TAB>name` |
| `../unifi_api.py` | here (tunnel through `<site>-proxmox`) | `health` (WAN), `clients`, `fixed <tsv> [--apply]`; local admin from `.env` `<SITE>_UNIFI_*` |

## Sources (research 21/12/2026)

- UDR specs: https://techspecs.ui.com/unifi/cloud-gateways/udr, https://dl.ui.com/ds/udr_ds.pdf
- HGB10R-02 bridge by the customer: https://tecnoblog.net/comunidade/t/modem-da-operadora-no-modo-bridge/35188,
  https://forum.netgate.com/topic/155340/. The screen and option names above
  come from the modem's own page code (`basic_settings.js`: "Tipo de conexão WAN",
  Router/Bridge, "Aplicar Ajustes").
- Claro CGNAT removal: https://natchecker.com/pt/blog/claro-cgnat
- `docsDevResetNow`: https://mibs.observium.org/object/DOCS-CABLE-DEVICE-MIB/docsDevResetNow
- Shelly Router Watchdog: https://github.com/ALLTERCO/shelly-script-examples/blob/main/networking/router-watchdog.shelly.js
- UniFi HA integration: https://www.home-assistant.io/integrations/unifi
- Tailscale subnet routers / 4via6: https://tailscale.com/kb/1019/subnets, https://tailscale.com/kb/1201/4via6-subnets
