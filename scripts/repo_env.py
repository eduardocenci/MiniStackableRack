"""Where the repo-root .env is, also from a git worktree.

.env is gitignored, so `git worktree add` does not bring it. It is never copied
into a worktree (a copy spreads the credentials and goes stale): a checkout
without its own .env reads the one of the main clone.
"""
import os
import subprocess
from pathlib import Path


def env_file(root):
    """Path of the .env for the checkout at `root`: its own one if it exists,
    else the main clone's if that exists, else root/.env (which is missing)."""
    root = Path(root)
    own = root / ".env"
    if own.exists():
        return own
    # A git hook exports GIT_DIR & co, which would point git at another repo.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        out = subprocess.run(["git", "-C", str(root), "worktree", "list", "--porcelain"],
                             capture_output=True, encoding="utf-8", env=env, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return own
    # git lists the main clone first: "worktree <path>"
    first = out.stdout.splitlines()[0] if out.returncode == 0 and out.stdout else ""
    if first.startswith("worktree "):
        main = Path(first[len("worktree "):]) / ".env"
        if main.exists():
            return main
    return own
