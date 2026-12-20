import os
import subprocess

import pytest

from repo_env import env_file


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def clone(tmp_path):
    main, tree = tmp_path / "main clone", tmp_path / "a worktree"
    main.mkdir()
    git(main, "init", "-q")
    git(main, "commit", "-q", "--allow-empty", "-m", "x")
    git(main, "worktree", "add", "-q", "--detach", str(tree))
    return main, tree


def test_main_clone_uses_its_own(clone):
    main, _ = clone
    (main / ".env").write_text("A=main")
    assert env_file(main) == main / ".env"


def test_worktree_reads_the_main_clone(clone):
    main, tree = clone
    (main / ".env").write_text("A=main")
    assert env_file(tree).samefile(main / ".env")
    assert not (tree / ".env").exists()      # nothing is copied


def test_worktree_with_its_own_env_keeps_it(clone):
    main, tree = clone
    (main / ".env").write_text("A=main")
    (tree / ".env").write_text("A=tree")
    assert env_file(tree) == tree / ".env"


def test_missing_everywhere_names_the_checkout(clone):
    _, tree = clone
    assert env_file(tree) == tree / ".env"


def test_not_a_git_checkout(tmp_path):
    assert env_file(tmp_path) == tmp_path / ".env"


def test_git_not_installed(clone, monkeypatch):
    main, tree = clone
    (main / ".env").write_text("A=main")
    monkeypatch.setenv("PATH", "")
    assert env_file(tree) == tree / ".env"


def test_git_dir_of_a_hook_is_ignored(clone, tmp_path, monkeypatch):
    main, tree = clone
    (main / ".env").write_text("A=main")
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    (other / ".env").write_text("A=other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert env_file(tree).samefile(main / ".env")
