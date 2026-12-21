#!/bin/bash
# Claude Code SessionStart hook (~/.claude/settings.json): fast-forward the main
# clones so every session starts from the current main.
# Only a fast-forward, only on main, only without local changes: it never merges,
# resets or discards anything. Always exits 0, so it cannot block a session. What it
# prints goes into the session's context; it is silent when there is nothing to say.
export GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=5"
REPOS=("$@"); [ $# -gt 0 ] || REPOS=("$HOME/repos/MiniStackableRack" "$HOME/repos/Senior")

ff() {  # ff <dir> <label>: fast-forward a checkout that is on main
  local d=$1 n=$2 old new
  if [ "$(git -C "$d" symbolic-ref -q --short HEAD)" != main ]; then
    echo "$n: not updated, it is not on main"; return 1; fi
  if [ -n "$(git -C "$d" status --porcelain --untracked-files=no --ignore-submodules=all)" ]; then
    echo "$n: not updated, it has local changes"; return 1; fi
  old=$(git -C "$d" rev-parse --short HEAD)
  if ! timeout 20 git -C "$d" fetch -q origin main 2>/dev/null; then
    echo "$n: not updated, GitHub did not answer (still at $old)"; return 1; fi
  if ! git -C "$d" merge -q --ff-only FETCH_HEAD >/dev/null 2>&1; then
    echo "$n: not updated, main cannot fast-forward (still at $old)"; return 1; fi
  new=$(git -C "$d" rev-parse --short HEAD)
  [ "$old" = "$new" ] || echo "$n: updated $old -> $new"
}

update() {
  local d=$1 n s; n=$(basename "$d")
  [ -e "$d/.git" ] || return 0
  exec 9>"$(git -C "$d" rev-parse --absolute-git-dir)/pull-main-clones.lock"
  flock -w 25 9 || { echo "$n: not updated, another session is updating it"; return 0; }
  ff "$d" "$n" || return 0
  [ -f "$d/.gitmodules" ] || return 0
  git -C "$d" config -f .gitmodules --get-regexp '\.path$' | while read -r _ s; do
    [ -e "$d/$s/.git" ] || continue
    if git -C "$d/$s" symbolic-ref -q HEAD >/dev/null; then
      ff "$d/$s" "$n/$s"                 # on a branch: follow its main
    elif [ "$(git -C "$d" rev-parse "HEAD:$s")" != "$(git -C "$d/$s" rev-parse HEAD)" ]; then
      # detached: go to the recorded commit (git refuses if that would lose changes)
      timeout 25 git -C "$d" submodule --quiet update -- "$s" >/dev/null 2>&1 \
        || echo "$n/$s: submodule not updated"
    fi
  done
}

for r in "${REPOS[@]}"; do update "$r" & done
wait
exit 0
