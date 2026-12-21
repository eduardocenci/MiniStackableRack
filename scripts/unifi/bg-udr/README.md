# bg-udr — UniFi Dream Router at bg (PLAN, not installed yet)

Eduardo bought a **UniFi Dream Router (UDR, the Wi-Fi 6 AX3000 model, not the
UDR7)** for bg and another for fln (21/12/2026). The goal is to stop depending on the
Claro HUMAX for routing, DHCP and Wi-Fi, and to get the same management mia has
with its UCG Max.

**Why now.** bg was offline from 18/12 10:20 to 21/12 14:38. The Claro cable WAN
died, and the HUMAX's LAN DHCP stopped too. It only came back when Jorge
power-cycled the modem by hand, twice (REMOTE_ACCESS.md §7). This plan
therefore has two parts: the router swap, and an automatic **modem
power-cycle** (religamento do modem) that works with no internet.

## What bg looks like today (read 21/12/2026)

| IP | Device | How it gets the IP | Depends on it |
|---|---|---|---|
| `.1` | Claro HUMAX **HGB10R-02** (modem + router + Wi-Fi) | — | gateway of everything; HA `upnp` "Broadcom 7145" |
| `.38` | Windows desktop `DESKTOP-DQ83EFQ` | DHCP | — |
| `.60` | Daikin **reiri** controller | DHCP | — |
| `.111` | unknown (`28:07:08:02:db:c1`, HTTP :8080) | DHCP | identify on site |
| `.113` | GL KVM `bg-glkvm` | DHCP | tailnet |
| `.114` | `bg-raspberrypi` (Pi 4, netoverview) | DHCP | tailnet |
| `.115` | HA VM 100 (`02:B3:E1:7A:2E:20`) | DHCP | tailnet |
| `.116` | **SLZB-06** Zigbee gateway (PoE) | DHCP | **HA ZHA + smlight by IP** |
| `.120` | `bg-proxmox` | **static**, gw `.1` | `socat :3001` (HA WhatsApp → `http://192.168.0.120:3001`) |
| `.126`, `.125`, `.48` | Jorge, Silvana, Duda iPhones | DHCP (private MAC) | **HA `iphonedetect` by IP** |
| `.128` | Ubuntu VM 101 (hostname `myrouter`, `02:78:D9:1C:FF:DF`) | DHCP | — |
| `.131` | Plex LXC 102 (`BC:24:11:82:B5:7C`) | DHCP | Plex remote access (UPnP on the HUMAX?) |
| `.134` | Docker LXC 104 `bg-proxmox-docker` (`BC:24:11:39:AC:A8`) | DHCP | tailnet |
| ? | Win11 VM 103 (`BC:24:11:5B:D0:39`), Samsung 50" QLED (HA `samsungtv`), Apollo TEMP-1 (ESPHome), Cast | DHCP | HA |

Source: netoverview `/api/devices` on bg-raspberrypi, `pct/qm config`, HA config
entries. The HUMAX also does **not answer DNS** for the Proxmox guests
(REMOTE_ACCESS.md, *LXC DNS trap*). The UDR will.

## Target

- **HUMAX in bridge mode** ("Bridge WAN" in its own web UI; the customer can set
  it, no Claro call). Its Wi-Fi and DHCP go away; its admin page stays at
  `192.168.100.1`. The UDR gets the Claro IP by plain **DHCP** (no PPPoE).
- **UDR LAN = `192.168.0.1/24`, the same subnet and gateway as today.** The
  Proxmox static `.120` keeps working, and every hard-coded IP above stays valid.
  This is possible only because of bridge mode. In double NAT the HUMAX keeps
  `192.168.0.0/24` and the whole site must renumber.
- **DHCP pool `.100–.199`** (the fleet IP plan in REMOTE_ACCESS.md), which already
  contains every current address. Day one: reserve every device **at its
  current IP**, as bnu did 2026-12-15. Moving them into the plan's blocks
  (`.10` Pi, `.20` Proxmox, `.21` HA…) is a separate later step.
- **Same SSID and password as the HUMAX today** (password `BG_ROUTER_WIFI_PW` in
  `.env`), WPA2 (not WPA3-only), one SSID on both bands. Every phone, the TV, the
  reiri and the ESPHome sensor rejoin on their own. iPhones keep their private
  MAC, which is per SSID name, so the `iphonedetect` IPs survive. **No IoT VLAN
  for now**: HA must discover the TV, Cast and DLNA. Add a 2.4 GHz-only
  `…-IoT` SSID on the same LAN only if some device misbehaves (mia's
  `Cenci-IoT` pattern).
- Same UI account as the mia UCG Max (Site Manager shows both). Site name `bg`.
- **Teleport subnet off `192.168.2.x`**: mia uses that range, and on mia the default
  collided (`api.err.SettingSubnetOverlapped`). Use `192.168.204.1/24` (mia is on
  `.202`). Do not use `192.168.1.0/24` for anything: it is ara's.

## Before going (remote, this week)

1. **Count the cables in the HUMAX today.** The UDR has **4 LAN ports, 2 of them
   PoE** (15.4 W each, ~32–40 W total). Rack alone = Proxmox, Pi, GL KVM,
   SLZB-06 = 4. Any other wired device (desktop, reiri, TV) needs a switch: a
   **USW Flex Mini** fed by the UDR's second PoE port is the cheapest fit. Buy it
   with the plug below.
2. **Where does the UDR sit?** It is also the only Wi-Fi access point. Next to the
   rack is only fine if the rack is central; otherwise put it central and run
   one cable to the rack, or add a U6/U7 AP later.
3. Buy the **Zigbee plug** for the modem (see *Modem power-cycle* below).
4. Read the label of the **HUMAX's power adapter** (V and A) and note it here.
5. Eduardo adds `BG_UNIFI_URL`, `BG_UNIFI_USER`, `BG_UNIFI_PASSWORD` to `.env`
   and `.env.example` (local admin with **full admin** role; at mia the
   view-only one got `403 NoPermission`).

## Cutover day (on site, ~2 h, house offline ~20 min)

1. **Snapshot.** HA backup of bg; run
   `curl -s http://bg-raspberrypi:5000/api/devices` and save the output (the
   IP/MAC list); write down the HUMAX SSID and password.
2. **Stage the UDR behind the HUMAX** (still router mode): UDR WAN → a HUMAX LAN
   port. Set it up with the UniFi app (Bluetooth) under Eduardo's account, **update
   the firmware**, name the site `bg`, move Teleport to `192.168.204.1/24`, and
   create the Wi-Fi with a **temporary** name. Leave its LAN at the default
   `192.168.1.1` for now: it cannot be `192.168.0.x` while the WAN is `192.168.0.x`.
3. **HUMAX → bridge.** Turn off both of its Wi-Fi bands, then set *Bridge WAN*
   in its web UI (admin creds `BG_ROUTER_ADMIN_USER/PASSWORD`). The house is
   offline from here.
4. **Power the HUMAX off for 5+ min**, then on, with only the UDR on its LAN
   port 1. Cable modems hold on to the first MAC they saw, so a short
   reboot or none leaves the UDR with no IP.
5. **Check the UDR WAN address**:
   - a public IP: done;
   - `100.64.x.x–100.127.x.x` = **CGNAT**: works for everything here (Tailscale
     does not care), but if Plex remote access or Site Magic is wanted, call
     **Claro 10621** and ask to "remover o CGNAT / IP público dinâmico";
   - `192.168.100.x` = it took the modem's own fallback lease: power-cycle the
     HUMAX again (long off).
6. **UDR LAN → `192.168.0.1/24`**, DHCP pool `.100–.199`, DNS = the UDR itself.
7. **Move the cables**:
   - PoE port: SLZB-06 (its separate injector/PSU can go);
   - other ports: Proxmox, Pi, GL KVM;
   - (switch) the rest.
8. **Rename the Wi-Fi to the old SSID and password.**
9. **Renew the DHCP clients.** The UDR's DHCP hands a device its previous address
   when that address is free, so most come back on the same IP.
   - The Pi renews on the cable move.
   - HAOS ignores a link flap: `qm guest exec 100 -- sh -c 'nmcli con down "Supervisor enp6s18"; nmcli con up "Supervisor enp6s18"'` (check the connection name first: `nmcli -t con`).
   - The LXCs: `pct reboot 102` / `104`, or `dhclient` inside.
   - Win11: `qm guest exec 103 -- cmd /c "ipconfig /renew"`.
10. **Reserve every device at its current IP** (UniFi app → client → *Fixed IP*),
    the table above first: SLZB-06 `.116`, HA `.115`, Pi `.114`, KVM `.113`, Plex
    `.131`, docker LXC `.134`, Ubuntu `.128`, the three iPhones, reiri, TV, ESPHome.
    Once `BG_UNIFI_*` is in `.env`, Claude can do this over the API through
    bg-proxmox instead (mia's `ipcut.py` pattern).
11. **Verify** (Claude can run all of it remotely):
    - `python scripts/devtool.py test bg`, `tailscale status | grep bg`
    - globalnet bg card green; netoverview speedtest `curl -X POST "http://bg-raspberrypi:5000/api/speedtest/run?wait=1"`
    - HA: ZHA up (SLZB-06), `iphonedetect` home/away right, TV entity alive
    - `cd globalnet && make fleet`

## After cutover (remote, Claude)

- **HA:** remove the `upnp` "Broadcom 7145" entry (that device is gone in bridge
  mode). Add the **UniFi Network** integration (local admin) for WAN status and
  client trackers.
- **bg-proxmox DNS:** `/etc/resolv.pre-tailscale-backup.conf` points at Claro's
  `181.213.132.2`; change it to `192.168.0.1` (the UDR answers DNS) and restart
  tailscaled.
- **Plex remote access:** it used the HUMAX's UPnP. With a public IP, add a port
  forward of `32400` to `.131` on the UDR (prefer this to turning UPnP on); with
  CGNAT it falls back to Plex relay.
- **UniFi Alarm Manager:** "WAN offline" → webhook to a **LAN** target (HA
  `http://192.168.0.115:8123/api/webhook/…`), since a webhook to the internet
  cannot get out while the WAN is down.
- **Docs and registration, same PR** (CLAUDE.md checklists):
  - `globalnet/architecture.yaml`: `bg_gw` becomes the UDR plus the HUMAX as a
    bridged modem;
  - REMOTE_ACCESS.md: the bg router row in §2, the IP plan table (bg gateway =
    UDR, reservations on the UDR), a *bg UniFi API* note;
  - `systemarchitecture.excalidraw`;
  - this README turns from plan into record.
- Later: move the reservations into the plan's blocks; possibly Site Magic between
  mia's UCG Max and bg (non-overlapping subnets already; it needs a public IP on
  at least one side).

## Modem power-cycle (religamento automático do modem)

**Rebooting the HUMAX remotely is not an option** (checked 21/12/2026):
- **UPnP:** its IGD offers only `GetStatusInfo`, port mappings,
  `ForceTermination` and `RequestConnection`. Those touch its IP session, not the
  cable (DOCSIS) side, and they vanish in bridge mode.
- **SNMP:** `docsDevResetNow` is locked by operators.
- **Web UI:** the reboot sits behind the CryptoJS login and was dead anyway
  when the modem hung (18/12: even its DHCP stopped).

Only cutting power fixes a hung modem, so it gets a plug.

**The plug must work with no internet.** bnu's "Tomada Boiler" is a Tuya
Wi-Fi plug commanded **only through the Tuya cloud**. Once the internet is
down it cannot be switched, and it once took bnu's internet down by sitting on the
modem (see `bnu-homeassistant/packages/boiler_religamento.yaml`). Do not copy it.

**Recommended: a Zigbee plug on bg's existing ZHA (SLZB-06), driven by an HA
automation.**
- **What to buy:** a "tomada inteligente **Zigbee** 10 A/16 A" with the
  Brazilian plug (Tuya `TS011F`-type, Sonoff Zigbee). It must say Zigbee, not
  Wi-Fi.
- **Setup:** in ZHA, set *power-on state* = **on**, so a power cut never leaves
  the modem off.
- It works with no internet and no Wi-Fi. It needs bg-proxmox, the HA VM and the
  SLZB-06 up, and all three were up through the whole 18–21/12 outage.

The automation (`bg-homeassistant/packages/modem_religamento.yaml`, written by
Claude once the plug is paired):
- **Trigger:** HA itself cannot reach `1.1.1.1` **and** `8.8.8.8` for 10 min, and
  the UDR reports its WAN down. With the UDR up and the WAN down, the fault is the
  modem.
- **Action:** plug off **60 s** (a long off clears the cable modem), then on.
- **Re-arming:** waits 30 min before trying again, at most 6 times a day, and
  "ensure plug on" at HA start and every 5 min.
- **Report:** one WhatsApp message to Casa BG *after* the internet is back
  (duration, number of cycles). Messages to the group need Eduardo's OK on
  the wording first.

Alternative with no HA dependency: a **Shelly 1PM Gen3/Gen4** relay in an outlet
box running Shelly's on-device **Router Watchdog** script
(`ALLTERCO/shelly-script-examples/networking/router-watchdog.shelly.js`: 3 failed
checks 60 s apart → off 30 s → on). Shelly makes no plug with the Brazilian pins,
so this means wiring a box. It is also dumber: it cycles the modem when the UDR or
the Wi-Fi is the problem. **Not recommended**: powering the HUMAX from a UDR PoE
port through a 12 V splitter. One port gives ≤15.4 W, likely less than the modem
needs, and the modem would also go down whenever the UDR reboots.

## fln

The same UDR plan applies at fln (also a Claro HUMAX, `192.168.0.0/24`). There
the IP plan already says `192.168.3.0/24` behind a router in bridge mode, so fln
renumbers to `.3` at the same time. fln has been offline since 2026-09-28, so it
needs someone on site first. Check that its modem is also an HGB10R-02.

## Sources (research 21/12/2026)

- UDR specs: https://techspecs.ui.com/unifi/cloud-gateways/udr, https://dl.ui.com/ds/udr_ds.pdf
- HGB10R-02 bridge by the customer: https://tecnoblog.net/comunidade/t/modem-da-operadora-no-modo-bridge/35188, https://forum.netgate.com/topic/155340/
- Claro CGNAT removal: https://natchecker.com/pt/blog/claro-cgnat
- `docsDevResetNow`: https://mibs.observium.org/object/DOCS-CABLE-DEVICE-MIB/docsDevResetNow
- Shelly Router Watchdog: https://github.com/ALLTERCO/shelly-script-examples/blob/main/networking/router-watchdog.shelly.js
- UniFi HA integration (PoE power-cycle, trackers): https://www.home-assistant.io/integrations/unifi
