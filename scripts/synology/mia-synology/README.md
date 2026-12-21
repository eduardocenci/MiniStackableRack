# mia-synology — the mia NAS (mia-nas-ds918plus)

Synology **DS918+**, DSM 7.1.1-42962, rack LAN `192.168.2.15` (LAN 2 / `eth1`,
`ovs_eth1`; LAN 1 / `eth0` is unplugged), tailnet `mia-nas-ds918plus`
(`100.110.80.51`). Access (SSH user, sudo, Docker quirks): [`../README.md`](../README.md).

What runs on it (2026-12-07): Docker `influxdb`, `copyparty`, `portainer`,
`synology_docviewer_1/2`; packages Plex, Surveillance Station, Synology Drive,
Tailscale, Virtualization (VMM) with guest **`VMwindows`** (4 vCPU, autostart
**On** — `autorun 2`), plus `VM-HA` and `ubuntu`, both off.

## Remote power off / on — Wake-on-LAN (verified 2026-12-07)

Desligar e religar o NAS da mia à distância (ligar / desligar / religar,
tempo de desligamento, tempo para voltar, quando cada serviço volta).

### Commands and interfaces

Every `sudo` below reads `MIA_NAS_SSH_PW` on stdin (`sudo -S -p ''`; from Python:
`devtool.ssh_run("mia-nas", cmd, input_bytes=(pw+"\n").encode())` — `devtool.py run`
does not forward stdin).

| Action | Interface | Command |
|---|---|---|
| **Stop the VMM guests first** (see the trap below) | SSH + `sudo`, DSM WebAPI | `sudo -S -p '' /usr/syno/bin/synowebapi --exec api=SYNO.Virtualization.API.Guest.Action method=shutdown version=1 guest_name=VMwindows` — VMwindows was off in < 81 s; check with `… api=SYNO.Virtualization.API.Guest method=list version=1` |
| **Off** (clean: stops packages, unmounts the volume, powers off) | SSH + `sudo` | `sudo -S -p '' sh -c 'cd /; setsid nohup sh -c "sleep 3; /usr/syno/sbin/synopoweroff" >/dev/null 2>&1 </dev/null &'` |
| **On** | Wake-on-LAN magic packet from **mia-raspberrypi** | `python scripts/devtool.py run mia-raspberrypi "python3 ~/wol.py nas"` → `00:11:32:94:c2:48` (LAN 2) via `192.168.2.255` |
| **Is it really off?** | LAN ping from the Pi | `python scripts/devtool.py run mia-raspberrypi "ping -c3 -W1 192.168.2.15"` (the tailnet showed it `offline` ~5 min after the cut — slower than the LAN) |
| **Did it really cold-boot?** | SSH | `cat /proc/sys/kernel/random/boot_id` (changes on every boot), `uptime`, `grep "finished boot up" /var/log/messages` |

- **Trap: `synopoweroff` refuses silently while a VMM guest is running.** It
  runs a feasibility check first; with VMwindows up it logged `Guests running 1`
  and returned, and the NAS stayed on (first attempt, 2026-12-07 00:29Z).
  Stop the guests first (above). `synopoweroff -f` skips the check — not tested.
- Run it from `/`: started from `/volume1/homes/…` the volume unmount has to
  kill the calling shell (`umount: Kill the process "sh" with /volume1/homes/globalnet`);
  the poweroff still completed.
- WoL is set in DSM → Control Panel → Hardware & Power → General → *Enable WOL
  on LAN 2* (on; LAN 1 off) — `synoinfo.conf` `eth1_wol_options="g"`, `ethtool
  eth1` `Wake-on: g`, WebAPI `SYNO.Core.Hardware.PowerRecovery` `wol2: true`.
  Same page: *Restart automatically when power supply issue is fixed* is **on**
  (`rc_power_config: true`). No power-on/off schedule is set.
- No ATX board on the mia GL KVM, so no remote power button for anything in
  the rack; WoL is the remote power-on.

### Typical timeline (measured 2026-12-07)

**Power off — about 2 min from `synopoweroff` to dark** (VMwindows already stopped)

| t | What |
|---|---|
| 0 s | `synopoweroff` |
| +41 s | feasibility / DSM-update check done, `System is going to [poweroff]` |
| +45 s | LAN DHCP client stopped; packages begin to stop (synorelayd, Docker, VPN, iSCSI…) |
| +1 min 28 s | packages stopped |
| +1 min 41 s | `/volume1` unmounted |
| **+1 min 50 s** | **no more LAN ping — NAS off** |

Add ~1 min 20 s before it to stop VMwindows → **~3 min 10 s** for the whole off.

**Power on — about 5 min to the core services, ~7½ min to everything**

| t | What |
|---|---|
| 0 s | magic packet from the Pi |
| +13 s | kernel up (new `boot_id`) |
| **+2 min 27 s** | **answers ping on the LAN** — the network comes up late in DSM's boot |
| +2 min 45 s | SSH `:22` and DSM `:5000`/`:5001` open |
| +2 min 48 s | `== DSM 7.1.1 42962-9 finished boot up ==` |
| +2 min 54 s | Plex `:32400` open |
| +4 min 03 s | `portainer` started |
| +4 min 24 s | InfluxDB `:8086` open (container healthy before +9 min) |
| +5 min 30 s | `copyparty` started (tailnet only; HTTP 200 checked at +8 min 54 s, healthy by +10 min) |
| +6 min 30 s | `synology_docviewer_1/2` up (`_2` failed its first start at +7 min 39 s, came up on its own retry) |
| **+7 min 36 s** | **VMwindows started by VMM autostart** — nothing to do by hand |
| ≤ +8 min 54 s | tailnet `active` again |

The NAS stayed dark from 00:38:04Z to 00:43:13Z (51 pings, zero answers, ARP
`INCOMPLETE`) before the packet at 00:43:14Z. Raw logs on the Pi:
`~/wol-nas-test-20261207.log` (ping every 5 s) and
`~/wol-nas-ports-20261207.log` (first time each port opened).

### Power outage (falta de energia) — what the NAS does today

Unlike the minipc, **the NAS is already a UPS client**: DSM → Hardware & Power
→ UPS is **enabled**, type *Synology UPS server* (`mode: SLAVE`), server
`192.168.2.10` = the `nut-upsd` container on mia-raspberrypi
(`../../raspberry-pi/mia-raspberrypi/docker/nut-upsd/`), listed by
`upsc -c ups` as client `192.168.2.15`. Settings read 2026-12-07 through
`SYNO.Core.ExternalDevice.UPS`: *time before Safe Mode* was **until low battery**
(`delay_time -1`); *shut down the UPS* = **off** (`shutdown_device false`).

**Since 2026-12-07 (decisão Eduardo): Safe Mode at 1 min** — `delay_time 1`, stored as
`ups_wait_time="1"` in `/usr/syno/etc/ups/synoups.conf` (DSM: Control Panel ›
Hardware & Power › UPS › *Time before the system enters Safe Mode*). DSM's `upsmon`
polls `nut-upsd` every 5 s; `upssched` runs `synoups onbatt` on the outage and
`synoups lowbatt` at once if the nobreak raises LB. Set it by hand with (as root):
`/usr/syno/bin/synowebapi --exec api=SYNO.Core.ExternalDevice.UPS version=1 method=set
enable=true mode='"SLAVE"' net_server_ip='"192.168.2.10"' shutdown_device=false
ACL_enable=false delay_time=1` (every field is required; strings JSON-quoted).

So on a cut DSM enters Safe Mode (stops services, stops the VM, unmounts the volume).
**Outage test #2 (2026-12-07, `../../ups/mia-ups/tests/2026-12-07-safemode-outage.md`):**
- DSM logged `waittimeup` **2 s** after `onbatt` — the 1-min delay was not honoured.
- The NAS log: "Server is going to Safe Mode" 08:06:04 → VM down 08:07:18 → SSH gone
  08:08:00 → disk arrays released **08:08:13**, then silence. DSM sends nothing out when
  Safe Mode is reached (internally: `safe-shutdown.target` active).
- In Safe Mode the box stays on: **38 W** on outlet 4 (47 W running). Ping answers, every port closed.
- Grid back while in Safe Mode → DSM **reboots by itself** (`/usr/syno/bin/synoups`
  `UPSRestart`: "UPS back to On-Line and reboot"), up ~2½ min after the grid.

Since that test (v1.2) rack-power switches outlet 4 **off** 60 s after Safe Mode is seen,
and on again when the grid returns; outlet 4's *power-on behavior* is `on`. DSM's
*Restart automatically when power supply issue is fixed* is on (`SYNO.Core.Hardware.PowerRecovery`
`rc_power_config: true`), so the NAS boots when the outlet gets power again (not yet tested).
**Outage test 2026-12-07:** after a clean shutdown followed by a power loss the NAS
does **not** come back: outlet 4 reads 0.0 W (no WoL standby), Wake-on-LAN and an
outlet off/on cycle do nothing, and *Restart automatically* does not apply after a
clean shutdown. Press the power button (`../../ups/mia-ups/tests/2026-12-07-full-outage.md`).
**`rack-power`** on the Pi runs phase 1 at **1 min** on battery (since v1.1; was 3 min):
it stops the VMM guests and, with `NAS_MODE=safemode` (default since 2026-12-07),
only confirms that DSM put the NAS in Safe Mode (forced-command word `volume` = 0, or
the login fails: `~globalnet` with the key and the script is on the unmounted
`/volume1`). If `/volume1` is still mounted 4 min after phase 1, it falls back to
`synopoweroff`. 60 s after Safe Mode it switches outlet 4 off through Home Assistant (v1.2).
Everything goes through `~globalnet/bin/rack-power-nas.sh` ←
`rack-power/` in this folder; Wake-on-LAN is still sent when the grid returns.
Strategy v1: [`../../ups/mia-ups/`](../../ups/mia-ups/README.md).
