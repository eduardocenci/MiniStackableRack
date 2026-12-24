---
name: fleet-update
description: Run a full MiniStackableRack fleet update wave — plan with risk-tiered tables and the 2-week age rule, execute site-by-site (fln→bg→mia→ara→bnu) with backup gates, per-step verification, live dashboards, and an append-only log; finish with summary, lessons, and wave-2 scheduling. Use when Eduardo asks to update the fleet, HA instances, or run an update wave/cycle.
---

# Fleet Update Wave

Reference runs: `updateCycles/20260828_wave1.md` and `updateCycles/20261204_wave2.md` (+ their `_timings.json` —
use the actuals as the next cycle's estimates). This file is the canonical skill; an identical copy belongs at
`.claude/skills/fleet-update/SKILL.md` so it is invocable.

## 1. Plan (present, then wait for explicit "go")

1. Survey the WHOLE architecture: 4× HA (core/OS/supervisor/add-on/HACS update entities via
   `devtool.py ha <site> POST /api/template` over `states.update`), 4× Proxmox hosts (`pveversion`, apt),
   5× Pis (apt, docker, tailscale), LXC apps (Frigate, Plex, WAHA stack), NAS, GL-KVMs, Win11 (QEMU guest
   agent — SSH key auth to win11 is broken; bnu and mia Win11 are stopped → excluded, see §2b), the Claude Linux
   VMs `<site>-proxmox-linux` (§2b). Capture config-entry states per HA site = verification baseline.
   **Also every running LXC's own OS, whether or not its app is in scope**: on each host
   `for c in $(pct list | awk 'NR>1 && $2=="running"{print $1}'); do pct exec $c -- bash -c 'tailscale version
   | head -1; apt-get update -qq; apt list --upgradable | wc -l'; done` — tailscale gets its own row
   (`apt-get install --only-upgrade tailscale`, pct snapshot first), the Debian security set its own row.
   Excluding an APP (Frigate) does not exclude its container: bnu-frigate's tailscale sat at 1.98.4 and its
   apt lists at 2026-06-22 through three waves until Eduardo spotted it (2026-12-05).
2. Web-research EXACT release dates + changelogs for every pending item. **2-week minimum age rule**: only
   install releases ≥14 days old; younger ones go to a dated Wave 2. Read every changelog against the site's
   integrations; eligible-but-buggy versions may be skipped with the reason highlighted (e.g. fr24 v2.1.0
   recorder bug → jump to v2.1.1).
3. Tables: current→target with release ages → risk≥medium (own table) → low risk → Wave 2 (dated) →
   excluded items (each with its reason).
4. Dashboards — 2 artifacts: main page + 32:9 wallboard (Samsung Odyssey Neo G9 nominal res, everything
   visible without scrolling). Conventions:
   - globalnet `architecture.yaml` node-id tag on every step (`bnu_ha`, `bg_plex`, `mia_pi`…)
   - per-step start time + est vs actual minutes; **Elapsed = wall-clock since go**, never sum of actuals
   - yellow only WHILE a step misbehaves; once recovered → green dot + yellow text remark
   - live feed window ONLY inside the actively running step's box (one per step → ready for parallel runs);
     source is the MONITOR's own stdout via `stream_tail.py --file` (covers reboot windows); local-time
     stamps at line start; site window below = command history
   - state in `run_state.json`, injected by `patch_dash.py` between `/*STATE*/…/*ENDSTATE*/` markers in both
     HTMLs; republish both artifacts after every step (~90s cycles during long steps); 60s page auto-refresh
5. Log `updateCycles/YYYYMMDD_<name>.md`: Summary placeholder at TOP (total time, issues, components w/
   versions — filled at the end), append-only Execution log LAST. Copy `run_state.json` to
   `updateCycles/YYYYMMDD_<name>_timings.json` when done.

## 2. Execute (unattended: fix, retry, fall back; roll back only the failed step; never leave a site broken; don't stop to ask)

Site order **fln → bg → mia → ara → bnu** (bnu last — heart of the architecture).
Per site: backup gate → HA core → HAOS → add-ons/HACS one at a time → site apps (LXCs) → Pi → host LAST.

**Backup gate (verified to exist before anything updates):** `ha backups new` FIRST, then
`qm snapshot 100 pre-w1`. Order matters — the snapshot's fsfreeze hook can freeze Supervisor and block the
backup ("system is not running - freeze"); if it happens: `ha backups thaw`, retry. `pct snapshot <id>`
before each LXC app. All rollback points live on local-lvm.
**A snapshot is a debt that grows**: it keeps every block the guest overwrites. Check the pool before taking
one (`lvs pve/data`, stay under 85 %). **Frigate (bnu LXC 105) grows ~11 GB/day: delete its snapshot the same
day, asking Eduardo as soon as the verify passes** — one left for 6 days filled bnu's pool and took HA, Docker and Frigate
down (2026-12-10, `20261205_wave2b.md` → Aftermath).

**Helper scripts** (recreate in scratchpad if lost; wave 2 rebuilt them as `w2lib.py` (devtool wrappers),
`gate.py <site> <step> <name>`, `haos.py`, `addon.py`, `hacs.py`, `pi_upgrade.py`, `dash.py` (state → both HTMLs, file-locked); wave 2b added `core.py` (Core fire-and-poll + entry diff), `pi_pkgs.py` (named packages only, no reboot), `host_upgrade.py`, `plex.py`, `waha.py` (snapshot + pull + session + SmokeTests ×2), `mk_accept.py` (Marketplace warning)): `pi_upgrade.py` (detached w1apt
unit → reboot → verify, 3 tries), `host_upgrade.py` (same for Proxmox + guests/HA verify),
`stream_tail.py` (journal `-o short-unix` or `--file` monitor-tail → step feed → patch → publish),
`w1frig.sh` pattern for in-LXC app tarball swaps with `.bak` retention.

**Hard-won rules (each cost real time in wave 1):**
- Long `ha` CLI ops: FIRE-AND-POLL — the SSH channel recv-times-out ~2 min while the server-side op
  continues. `ha` needs `bash -lc` (SUPERVISOR_TOKEN comes from the login shell); REST tokens 401 on
  `/api/hassio/*`; strip the "addons→apps" deprecation banner (parse from first `{`) and use `raw_decode`.
- `ha os update` only STAGES the new slot. NEVER reboot until Supervisor raises the **reboot_required**
  issue — slow WANs stage late (mia rebooted early once and came back on the old OS).
- After any `ha host reboot`, Supervisor blocks add-on/OS ops for ~5 min ("startup") — wait, then retry.
- apt on hosts/Pis: detached `systemd-run --unit=w1apt` ALWAYS (ssh/tailscale restarts can't kill dpkg);
  `DEBIAN_FRONTEND=noninteractive` + confdef/confold; password-sudo compound commands must be wrapped
  `sudo bash -c "…"`; apt can upgrade `sudo` itself mid-run and break passwordless sudo → monitors always
  use piped-password `sudo -S -p ''`.
- Monitors: retry transient SSH errors (banner drops / WinError 10054 under apt load, 3×); catch
  **BaseException** — devtool `sys.exit()`s (SystemExit) on connect timeout and a bare `except Exception`
  lets the monitor die mid-reboot; poll deadline ≥60 min for 400+-pkg Pis; resume-aware firing
  (`is-active` precheck; treat "already exists"/"already loaded" as running → attach). Background work ONLY
  via tracked mechanisms — never shell `&` (orphan monitors double-fire reboots).
- Pi kernels can need a SECOND reboot to activate — verify `uname -r`, reboot again if stale.
- Before a host reboot, check guest `onboot` flags: every running guest =1; stopped guests intentionally 0.
- mia WAN is the fleet's slowest (~2GB HAOS core image ≈ 10 min, host apt ≈ 20 min DL) — pre-download
  (`apt-get -d`, fire `ha core update` early) during other sites' windows next time.
- WhatsApp tests ONLY to the SmokeTests group (`SMOKETESTS_WHATSAPP_GROUP_JID`); send paths:
  bnu `rest_command.alertablu_send_whatsapp`, bg `rest_command.send_whatsapp_bg`.
- **The SSH app cannot update itself** through its own `ha` CLI ("can't update itself") — update it with
  REST `POST /api/services/update/install {entity_id: update.advanced_ssh_web_terminal_update, backup: true}`.
- **bg fsfreeze → frozen Supervisor recurs every wave**: one `ha backups thaw` in the gate was not enough in
  wave 2 — thaw again and re-fire if any op answers "system is not running - freeze".
- **Read Core patch notes for regressions, not only breaking changes**: 2026.11.2 passed the age rule but
  leaked an RTSP session per camera view (go2rtc, fixed in .3) — would have exhausted the canteiro cameras.
- **Age rule granularity**: Supervisor add-ons install only `version_latest` (all-or-latest → defer whole);
  HACS items take a pinned `version` in `update.install` (→ newest eligible release).
- **LXC DNS**: a guest with no `pct ... nameserver` inherits the host's MagicDNS-only resolv.conf and its apt
  silently rots (bg LXC 102, 3.5 months). Check `getent hosts deb.debian.org` in every app LXC at plan time.
- Monitors on Windows: parse REST bodies after the `HTTP nnn` line; force UTF-8 stdout (cp1252 dies on `→`);
  publish artifacts from a copied snapshot (the live HTML changes mid-attach); `devtool.py test all` aborts on
  the first unreachable host — test sites one by one; `MSYS_NO_PATHCONV=1` for every `ha <site> GET /api/...`.
- Sanitize U+FFFD (`�`) out of anything flowing into artifact HTML — the deploy 400s on it.
- **Wave 2b (2026-12-05) lessons:**
  - **The backup-gate name is an argument, never a constant**: `gate.py` with a hardcoded `pre-w2` found the
    previous night's backups and "attached" — no new rollback point. Pass the wave's name (`pre-w2b`) and
    check the slug is NEW before any update fires.
  - **Never route a FIRE command through the retry wrapper**: `ha core update` hit the 2-min SSH timeout, the
    wrapper retried, and the retry answered "Another job is running for job group home_assistant_core" —
    the first call had already started it. Harmless, but a retried non-idempotent op can double-fire;
    fire once, then poll.
  - **HA 2026.11 replaced HACS with the built-in `marketplace` integration**, and `update.install` on a
    Marketplace item refuses ("Open the Marketplace and read the warning first…") until the CALLING USER
    accepts a one-time first-run warning ("Marketplace items are made by community contributors and are not
    reviewed by the Home Assistant project…").
    **Standing rule (Eduardo, 2026-12-05): always accept it — never stop to ask.**
    `python scripts/ha_marketplace_accept.py <site>…` (websocket `marketplace/warning/accept`, what the UI
    button sends; per user, idempotent). Done for Eduardo's user on bnu, bg, mia on 2026-12-05; run it on any
    new site or new user before the first Marketplace install/update.
    **The other half of the rule: read the docs yourself.** Because the HA project does not review these items,
    before installing or updating ANY Marketplace item read its README and the release notes of EVERY version
    being jumped (GitHub releases of the repo in `release_url`), and record in the plan what changes and
    what could break — breaking changes, new/removed options, required HA version, migrations.
  - **Version probes: anchor the regex to the element** — Plex `/identity` matched the `<?xml version="1.0"?>`
    header and read "1.0" before and after.
  - **Host DNS after an IP-plan change**: tailscaled forwards non-tailnet lookups to
    `/etc/resolv.pre-tailscale-backup.conf`; mia's still held the pre-cutover router (192.168.0.1) and its apt
    had been dead for 3 months. Plan-time check on every host: `getent hosts deb.debian.org`.
  - **Two parallel chains, bnu still last at the HA layer**: bg+mia Core in parallel, Pis in parallel with
    everything, bnu Core only after bg+mia were verified, the bnu host strictly last (after WAHA's smoke test,
    which needs bg HA up too). 22 steps in 32.6 min.
- Known blocker: **Frigate bare-metal (LXC 105) is stuck on 0.17.1.** 0.17.2 crashed there in wave 1
  (asyncio.SubprocessError, missing build-generated `frigate/version.py`); the official 0.18 image itself runs
  Python 3.11 on debian:12, so the gap is the unsupported bare-metal build, not Python. Dockerize Frigate
  (own project) before retrying; until then exclude it from waves. That excludes the Frigate APP only — LXC 105's
  tailscale and Debian packages stay in every wave's survey (see Plan step 1).

**Per-step verify (before marking done, no exceptions):** HA core → API version + config-entry diff vs
baseline (pre-existing failures stay excluded) + `ha core logs`; HAOS → version + active boot slot;
add-ons → running + function probe (ingress page / tracker data / device scan); Plex → `:32400/identity`;
WAHA stack → containers Up + SmokeTests delivery on both paths; Frigate → `/api/version` + `/api/stats`
detector fps; Pi → containers auto-restarted + tailscale up + kernel; host → pveversion, kernel, expected
guests running, HA API answering.

## 2b. Claude Linux VMs (`<site>-proxmox-linux`) — every cycle

bnu VM 107 since 2026-12-17; the mia twin `mia-proxmox-linux` is being built (2026-12-20) and gets the same
treatment once it is in `architecture.yaml`. They are **redundant twins**: Claude Remote Control and cloud
sessions run on them, and each is the fallback when the other region drops. Folder:
`scripts/proxmox/linux/` (README, installed config; drift check/apply script once the twin work lands).

**Plan-time survey (one row each, ages shown like everything else):**
- Ubuntu 24.04 packages: `apt-get update -qq; apt list --upgradable` (security set its own row),
  `/var/run/reboot-required`, `uname -r`; `getent hosts archive.ubuntu.com` (DNS, as for LXCs).
- **Claude Desktop** (apt repo `downloads.claude.ai`): `dpkg -s claude-desktop` vs `apt-cache policy` candidate.
  Same 2-week age rule. Also note the bundled Claude Code version
  (`ls ~/.config/Claude/claude-code/`) — it self-updates; record it, don't pin it.
- **rclone** is a `.deb` from downloads.rclone.org, NOT apt (Ubuntu's apt is 1.60): compare `rclone version`
  with the GitHub release list; same age rule; changelog read for the `drive` and `onedrive` backends and VFS.
- **Tailscale** (apt, pkgs.tailscale.com) and its key expiry (`tailscale status --json | jq .Self.KeyExpiry`
  — `null` = expiry disabled, as on bnu 2026-12-20; a date means it will expire: flag it).
- Python tooling used by devtool (`python3-paramiko`, `-yaml`, `-requests`) comes with apt — nothing extra.
- Live config = `main`: md5 of `~/.claude/CLAUDE.md`, `~/.claude/settings.json`, `~/.claude/hooks/*`,
  `~/.config/systemd/user/{rclone-gdrive.service,onedrive-scripts.*}`, `~/.config/rclone/onedrive-scripts.filter`
  against `git show origin/main:scripts/proxmox/linux/<site>-proxmox-linux/...` (or run the drift check when
  it exists). A difference is an unfinished change: fix it in the plan, don't update over it.

**Gate and order:**
- **Never take both twins down in the same window.** Update one, verify it fully, then the other. They follow
  the normal site order (mia twin in the mia slot, bnu twin in the bnu slot), so the bnu twin is the last guest
  touched before the bnu host.
- **Do not run the wave from a session that lives on the VM being updated** — restarting Claude Desktop or
  rebooting kills that session mid-step. Run the wave from mia-desktop or from the other twin.
- **Busy check before touching it**: `pgrep -af 'claude-code/.*/claude '` and the newest lines of
  `~/.config/Claude/logs/remote-control.log`. Active sessions (worktrees under
  `~/repos/*/.claude/worktrees/` with uncommitted work) → wait or ask; never delete a worktree or branch.
- Backup gate: `qm snapshot <vmid> pre-<wave>` (qemu-guest-agent → fsfreeze is fine). Snapshots contain the
  synced `.env` copies and `rclone.conf` tokens — they stay on local-lvm, never exported.
- apt via detached `systemd-run --unit=<wave>apt` like the Pis (user `claude` has passwordless sudo);
  `apt-get install --only-upgrade claude-desktop` is part of it. The running app keeps the old version until
  it restarts. Restart it by **rebooting the VM** (`sudo reboot`; autologin + XFCE autostart bring the app back,
  verified 2026-12-19). XFCE autostart runs only at login, so a plain `pkill` leaves the app closed.
- rclone upgrade: `dpkg -i` the new `.deb`, then `systemctl --user restart rclone-gdrive` (the mount drops
  for a few seconds; open files on it fail).

**Per-step verify (all of it, after every update or reboot of the VM):**
1. `dpkg -s claude-desktop` = target and the running binary is the new one (`/usr/lib/claude-desktop/claude-desktop` up).
2. Remote Control re-registered every folder after the restart: `remote-control.log` shows `registered` for
   `repos/MiniStackableRack`, `repos/Senior`, `claude-workspace` and `no-folder`, with timestamps after the restart.
3. Still signed in and still offering cloud sessions: `~/.claude/state/unattended-serving-consent.json` exists;
   `jq .permissions.defaultMode ~/.claude/settings.json` = `"auto"`; start a cloud session against the VM
   (Eduardo's [HUMAN] spot check if no session can do it) — if the app asks to sign in again, that is Eduardo's.
4. `systemctl --user is-active rclone-gdrive onedrive-scripts.timer` both active; `ls ~/GoogleDrive | wc -l` > 0;
   `systemctl --user start onedrive-scripts.service` → `Result=success`; no new `ERROR` in
   `~/.cache/rclone-onedrive/sync.log` beyond a single transient.
5. `tailscale status` shows the node online; `ssh -o BatchMode=yes -T git@github.com` greets eduardocenci.
6. From a fresh worktree of MiniStackableRack: `python3 scripts/devtool.py run <site>-proxmox hostname` works
   (reads the main clone's `.env` through `scripts/repo_env.py`).
7. Main clones `~/repos/*` on `main`, clean; list (don't delete) stale worktrees.
8. Desktop: no lock/blanking (screendump via `qm monitor <vmid>` → `screendump` if in doubt); autologin
   reached XFCE after a reboot (`loginctl list-sessions` has `claude` on seat0).
9. Resources: `free -m` (8 GB + 2 GB swap, swap nearly unused), `df -h /` (< 80 %), VFS cache
   `du -sh ~/.cache/rclone-gdrive` (≤ 10 GB cap).
10. Live config = `main` again (the md5 check above / drift check exit 0).

**Excluded on purpose (each wave lists them with the reason):** bnu-win11 (VM 103, stopped since 2026-12-19,
disks kept, Eduardo: "keep stopped") and mia-win11 (VM 101, stopped since 2026-12-05) — no OS updates while
stopped; never start them for a wave without Eduardo's say-so. Host reboot step: VM 107 (and the mia twin)
have `onboot 1`; after the host comes back, re-run verify 2–5 for the twin on that host.

## 3. Parallelization plan (observed in wave 1 — apply next cycle)

- All 4 backup gates upfront, in parallel (they don't touch what other sites update).
- Each Pi in parallel with its own site's HA stack (independent devices).
- Overlap two site chains: start next site's HA stack while current site is in its host-upgrade phase;
  bnu still strictly last.
- Pre-stage mia's slow downloads during earlier sites' windows.
- Wave-1 sequential total 4h00m → projected **~1h45m**.
- Wave 2b (Core + hosts + WAHA/Plex + Pis, 22 steps): **32.6 min** — bg and mia chains in parallel, every Pi
  at t0, bnu Core after bg+mia verified, bnu host last.
- Wave 2 (no Core, no hosts) applied all of the above: **1h15m** vs 2h47m sequential. The long pole was the
  bnu Pi apt (333 pkgs, 57 min) — fire the biggest Pi FIRST, even before the backup gates.

## 4. Close

Fill the log Summary (total + per-site times, components with final versions, issues, parallelization
notes) · copy timings JSON · final dashboard state (run pill green "Run finished", feeds cleared, final
console line) · snapshots kept 48h soak — deletion only on Eduardo's explicit ok, so **ask at 48 h and end every close with the list of snapshots still open** (one-off upgrades outside a wave too) · announce Wave 2 (items
that were <14 days old, with the dates they become eligible) · record any new access/behavior learnings in
`REMOTE_ACCESS.md` and memory in the same session.

## Wave-1 timing reference (est → actual, minutes)

fln 45→42 · bg 55→68 (417-pkg Pi apt + fsfreeze incident) · mia 55→64 (slow WAN + early-reboot redo) ·
ara 10→10 · bnu 75→55. Per-step actuals: `20260828_wave1_timings.json`.

Wave 2 (HAOS + add-ons + HACS + Pis, parallel): HAOS 4–8 per site (bg +4 for the freeze detour) · add-on 1
· HACS batch + core restart 3–4 · Pi apt 28 (ara 203 pkgs) / 30 (bg 326) / 63 (bnu 333). `20261204_wave2_timings.json`.
