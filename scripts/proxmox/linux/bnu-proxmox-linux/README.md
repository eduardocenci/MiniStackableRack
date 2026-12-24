# bnu-proxmox-linux — Claude's Ubuntu desktop VM (bnu VM 107)

Ubuntu 24.04 (cloud image) + XFCE on bnu-proxmox, built 2026-12-17 to replace bnu-win11 as the place
where Claude sessions run on the bnu LAN. Claude Desktop (apt repo `downloads.claude.ai`) is open in
the autologin session and serves **Remote Control** and **cloud sessions** ("Let cloud sessions use this
computer", auto mode). bnu-win11 (VM 103) was shut down on 2026-12-19.

| | |
|---|---|
| VM | 107 on bnu-proxmox · 2 vCPU · 8 GB + 2 GB swap file · 48 GB `local-lvm` · onboot 1 |
| Network | LAN `10.1.1.23` (EdgeRouter reservation) · tailnet `bnu-proxmox-linux` |
| User | `claude`, passwordless sudo, autologin to XFCE, no lock / blanking / sleep |
| Access | see `REMOTE_ACCESS.md` §4 *bnu-proxmox-linux* |
| Snapshots | `repos-ready` (2026-12-19) — `base-desktop` and `claude-ready` deleted 2026-12-23 (bnu disk pool at 82 %). Each snapshot grows with every block the VM rewrites: check `lvs pve/data` before taking one and delete it once it is no longer needed (globalnet `docs/runbooks/disk-pool.md`) |

## Folders on the VM
| Path | What | Direction |
|---|---|---|
| `~/repos/MiniStackableRack`, `~/repos/Senior` | Git clones (VM's own GitHub key) | edit, commit, push |
| `~/OneDrive/Documents/Scripts` | only the files Git does not hold (`.env`, `gitignore/`, inboxes) | **download only**, every 15 min |
| `~/GoogleDrive` | Eduardo's Google My Drive | **read-write** mount |
| `~/claude-workspace` | scratch space for network tasks | local |

Remote Control serves `~/repos/MiniStackableRack` and `~/repos/Senior` as separate folders with **Worktree on**,
so each session gets its own worktree and branch and loads that repo's CLAUDE.md and skills; the main clones
stay on `main`, fast-forwarded at the start of every Claude session by the `pull-main-clones.sh` hook (only a
fast-forward, never over local changes; it never blocks a session). `~/claude-workspace` is the third folder (Worktree off). `~/repos/MiniStackableRack/.env` and `globalnet/.env` are symlinks into `~/OneDrive`.

## Extra apt packages
| Package | Why |
|---|---|
| `python-is-python3` | makes `python` run the system `python3` (3.12), so the `python scripts/devtool.py …` commands in the docs work as written (2026-12-19) |

After a rebuild: `sudo apt install python-is-python3`.

## User Python packages and shell environment
| What | Why |
|---|---|
| `gspread` (6.2.1) — `pip install --user --break-system-packages gspread` | home-ara sheet scripts (`pendencias.py`, `finance.sheets_client`) reach the Financeiro Google Sheet; no apt package on 24.04 (2026-12-21) |
| `~/.bashrc`, top, above the interactive guard: `export ARA_FIN_GSA_KEYFILE=$HOME/OneDrive/Documents/Scripts/20260329_MiniStackableRack/gitignore/finance/gsa-key.json` and `export MSR_PARENT_REPO=$HOME/repos/MiniStackableRack` | the parent `.env` gives the key as a mia-desktop (Windows) path; details in `REMOTE_ACCESS.md` §4 *bnu-proxmox-linux* (2026-12-21) |

After a rebuild: the `pip` line above and the two `export` lines at the top of `~/.bashrc`.

## Files here (copies of what is installed)
| File | Installed at |
|---|---|
| `systemd-user/rclone-gdrive.service` | `~/.config/systemd/user/` (enabled; linger on for `claude`) |
| `systemd-user/onedrive-scripts.service` + `.timer` | `~/.config/systemd/user/` (timer enabled) |
| `rclone/onedrive-scripts.filter` | `~/.config/rclone/` |
| `claude/CLAUDE.md` | `~/.claude/CLAUDE.md` — standing rules for every session on the VM |
| `claude/pull-main-clones.sh` | `~/.claude/hooks/` — git pull of the main clones at session start |
| `claude/settings.json` | `~/.claude/settings.json` — holds the `SessionStart` hook that runs it |

`~/.config/rclone/rclone.conf` holds the OAuth tokens and is **not** in the repo.

To change one: edit it here, copy it to the VM, then `systemctl --user daemon-reload` and restart the
unit. Check with `systemctl --user status rclone-gdrive onedrive-scripts.timer`.
