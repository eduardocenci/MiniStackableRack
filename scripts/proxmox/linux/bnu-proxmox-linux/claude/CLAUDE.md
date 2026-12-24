# Machine rules: bnu-proxmox-linux (Proxmox VM 107 at Blumenau, LAN 10.1.1.23, tailnet bnu-proxmox-linux)

This is a dedicated Linux VM on the bnu rack for Claude sessions (Remote Control and cloud sessions).
User `claude` has passwordless sudo. Claude Desktop must stay open in the XFCE session for sessions to reach it.

## Folders
- `~/repos/<project>`: Git clones from GitHub. ALL code changes happen here and leave through Git.
  Remote Control serves `~/repos/MiniStackableRack` and `~/repos/Senior` as separate folders with
  **Worktree on**: each session gets its own worktree and branch, so parallel sessions never share a checkout.
  Never switch branches in, or commit from, the main clones `~/repos/<project>` themselves: they stay on
  `main` as the base for worktrees. A SessionStart hook (`~/.claude/hooks/pull-main-clones.sh`)
  fast-forwards them at the start of every session; it says so when it could not. A session started elsewhere (no folder, `claude-workspace`) that must
  edit a repo makes its own `git worktree add` first.
  - `~/repos/MiniStackableRack` (submodules globalnet, netoverview, homes/ara) and `~/repos/Senior` (senior-sistemas).
  - Follow each repo's own CLAUDE.md for branches, PRs and merging (MiniStackableRack: open a PR,
    merge it yourself once CI is green, under the conditions in its "Merging PRs without asking" rule).
- `~/OneDrive/Documents/Scripts`: READ-ONLY, download-only copy of the files Git does not hold
  (`.env`, `gitignore/`, home-ara `inbox/`, Senior `inbox/`, `originais/`, `site/`). Refreshed every 15 min by
  the user timer `onedrive-scripts.timer` (rclone, filter `~/.config/rclone/onedrive-scripts.filter`).
  Never create, edit or delete anything under `~/OneDrive`: the next sync overwrites or removes it, and nothing is uploaded.
  If something there needs to change, tell Eduardo; he changes it on his desktop.
- `~/repos/MiniStackableRack/.env` and `globalnet/.env` are symlinks into `~/OneDrive`: read them, never edit them.
- `~/GoogleDrive`: Eduardo's Google My Drive, mounted READ-WRITE (user service `rclone-gdrive.service`).
  Changes go straight to his Drive; deletions go to Drive's trash. Edit or delete only what the task needs.
- `~/claude-workspace`: scratch space for network tasks (ping, nmap, scans of 10.1.1.0/24).

## Credentials
- Never print, commit, copy elsewhere or paste the contents of `.env`, token or key files. Refer to them by path and variable name.
- Before every commit, run `git status` and confirm no credential file is staged.
- Reaching other devices: use `scripts/devtool.py` in `~/repos/MiniStackableRack` and its `REMOTE_ACCESS.md`.

## This machine
- Not a production host: it runs no service other machines depend on. Do not move fleet duties here without Eduardo's say-so.
- Snapshots (Proxmox): repos-ready only (base-desktop and claude-ready deleted 2026-12-23). Host: bnu-proxmox. The host's disk pool is tight (82 % on 2026-12-23): ask Eduardo before taking a new snapshot, and name the one it replaces.
