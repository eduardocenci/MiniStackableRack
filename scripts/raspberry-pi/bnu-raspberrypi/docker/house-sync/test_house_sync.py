"""house-sync without the network: a fake GitHub release in memory.

    python -m pytest scripts/raspberry-pi/bnu-raspberrypi/docker/house-sync -q
"""
import gzip
import hashlib
import io
import json
import sqlite3
import tarfile

import pytest

import house_sync


def make_db(path, sha):
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);"
        "CREATE TABLE views(name TEXT PRIMARY KEY, etag TEXT, bytes INTEGER, gz BLOB);")
    con.execute("INSERT INTO meta VALUES ('sha', ?)", (sha,))
    con.execute("INSERT INTO views VALUES ('legacy', 'e', 2, ?)", (gzip.compress(b"{}"),))
    con.commit()
    con.close()
    return gzip.compress(path.read_bytes())


def make_ui(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class FakeGitHub:
    """Stands in for gh_get: one rolling release whose assets can be replaced."""

    def __init__(self):
        self.assets = {}
        self.version = 0
        self.calls = []

    def publish(self, tmp_path, sha, built, ui_files=None, release=None):
        db = make_db(tmp_path / f"src-{sha}.db", sha)
        ui = make_ui(ui_files or {"./index.html": b"<html>" + sha.encode(), "./assets/a-12345678.js": b"x"})
        rel = release or f"{sha[:12]}-1"
        manifest = {
            "schema": 1, "home": "ara", "release": rel, "sha": sha, "branch": "main", "pending": False,
            "built_utc": built,
            "db": {"asset": f"house-{rel}.db.gz", "sha256": hashlib.sha256(db).hexdigest(), "bytes": len(db)},
            "ui": {"asset": f"ui-{rel}.tar.gz", "sha256": hashlib.sha256(ui).hexdigest(), "bytes": len(ui)},
        }
        self.assets.update({manifest["db"]["asset"]: db, manifest["ui"]["asset"]: ui,
                            "manifest.json": json.dumps(manifest).encode()})
        self.version += 1
        return manifest

    def __call__(self, url, token, accept="application/vnd.github+json", etag=None, timeout=60):
        self.calls.append(url)
        if "/releases/tags/" in url:
            tag = f'"v{self.version}"'
            if etag == tag:
                return 304, {"ETag": tag}, b""
            body = {"assets": [{"name": n, "url": f"asset://{n}"} for n in self.assets]}
            return 200, {"ETag": tag}, json.dumps(body).encode()
        return 200, {}, self.assets[url.removeprefix("asset://")]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    gh = FakeGitHub()
    monkeypatch.setattr(house_sync, "gh_get", gh)
    c = {"token": "t", "repo": "o/r", "code": "ara", "tag": "house-db", "dir": tmp_path / "data",
         "interval": 30, "keep": 2, "port": 0}
    return gh, house_sync.Sync(c), tmp_path


def current(sync):
    return json.loads((sync.base / "current.json").read_text(encoding="utf-8"))


def test_first_sync_puts_release_in_place(env):
    gh, sync, tmp = env
    gh.publish(tmp, "a" * 40, "2026-12-05 10:00:00 UTC")
    assert sync.round() is True
    cur = current(sync)
    rel = sync.base / "releases" / cur["dir"]
    assert cur["sha"] == "a" * 40 and cur["synced_utc"]
    assert (rel / "house.db").is_file() and (rel / "ui" / "index.html").is_file()
    assert (rel / "ui" / "assets" / "a-12345678.js").is_file()
    status = json.loads((sync.base / "status.json").read_text(encoding="utf-8"))
    assert status["ok"] is True and status["release"] == cur["release"] and status["checked_epoch"] > 0


def test_unchanged_release_costs_one_conditional_call(env):
    gh, sync, tmp = env
    gh.publish(tmp, "a" * 40, "2026-12-05 10:00:00 UTC")
    sync.round()
    gh.calls.clear()
    assert sync.check() is False
    assert len(gh.calls) == 1 and "/releases/tags/" in gh.calls[0]


def test_new_build_swaps_and_prunes(env):
    gh, sync, tmp = env
    for i, sha in enumerate(("a" * 40, "b" * 40, "c" * 40)):
        gh.publish(tmp, sha, f"2026-12-05 1{i}:00:00 UTC")
        assert sync.round() is True
    assert current(sync)["sha"] == "c" * 40
    kept = sorted(d.name for d in (sync.base / "releases").iterdir())
    assert len(kept) == 2 and current(sync)["dir"] in kept  # keep = 2


def test_older_build_never_replaces_newer(env):
    gh, sync, tmp = env
    gh.publish(tmp, "b" * 40, "2026-12-05 12:00:00 UTC")
    sync.round()
    gh.publish(tmp, "a" * 40, "2026-12-05 09:00:00 UTC")
    assert sync.check() is False
    assert current(sync)["sha"] == "b" * 40


def test_bad_checksum_keeps_what_is_in_place(env):
    gh, sync, tmp = env
    gh.publish(tmp, "a" * 40, "2026-12-05 10:00:00 UTC")
    sync.round()
    m = gh.publish(tmp, "b" * 40, "2026-12-05 11:00:00 UTC")
    gh.assets[m["db"]["asset"]] = gzip.compress(b"not the file the manifest hashed")
    assert sync.round() is False
    assert current(sync)["sha"] == "a" * 40
    status = json.loads((sync.base / "status.json").read_text(encoding="utf-8"))
    assert status["ok"] is False and "sha256" in status["error"]
    assert not any(d.name.startswith(".tmp-") for d in (sync.base / "releases").iterdir())


def test_db_of_another_commit_is_refused(env):
    gh, sync, tmp = env
    m = gh.publish(tmp, "a" * 40, "2026-12-05 10:00:00 UTC")
    m["sha"] = "f" * 40
    gh.assets["manifest.json"] = json.dumps(m).encode()
    assert sync.round() is False
    assert not (sync.base / "current.json").exists()


def test_archive_escaping_its_folder_is_refused(env):
    gh, sync, tmp = env
    gh.publish(tmp, "a" * 40, "2026-12-05 10:00:00 UTC",
               ui_files={"./index.html": b"x", "../../evil.txt": b"x"})
    assert sync.round() is False
    assert not (sync.base / "current.json").exists()
    assert not (tmp / "data" / "evil.txt").exists() and not (tmp / "evil.txt").exists()
