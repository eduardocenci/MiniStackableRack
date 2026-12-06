#!/usr/bin/env python3
"""house-sync — keeps the cockpit host's copy of a house's database and page
bundle current (cockpit redesign, plan step 2, Eduardo 05/12/2026).

home-ara CI builds `house.db` (the unified, derived SQLite database) and the
cockpit's page bundle on every push and publishes them as assets of the
rolling release `house-db`, with a `manifest.json` that names them. This job
asks that release "anything new?" every HOUSE_SYNC_INTERVAL_S, downloads what
the manifest names, checks it (sha256, SQLite integrity) and swaps it in:

    <dir>/<code>/releases/<id>/house.db     read-only for everyone else
    <dir>/<code>/releases/<id>/ui/          index.html + assets/
    <dir>/<code>/current.json               the manifest + which release dir is in place
    <dir>/<code>/status.json                heartbeat of this job

`current.json` is replaced atomically AFTER the release directory is complete,
so a reader (globalnet) sees the old release or the new one, never half of
one. Nothing here is a source of truth: delete the directory and it is
fetched again. Standard library only.

Settings (environment):
    HOUSE_SYNC_TOKEN       GitHub token that can read the home repo (required)
    HOUSE_SYNC_REPO        default eduardocenci/home-ara
    HOUSE_SYNC_CODE        default ara
    HOUSE_SYNC_TAG         default house-db
    HOUSE_SYNC_DIR         default /data/house
    HOUSE_SYNC_INTERVAL_S  default 30
    HOUSE_SYNC_KEEP        releases kept on disk, default 3
    HOUSE_SYNC_PORT        /health port, default 8798 (0 = no HTTP)

    python house_sync.py            # loop
    python house_sync.py --once     # one check, exit 0 when in sync
"""
from __future__ import annotations

import datetime
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

API = "https://api.github.com"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
MAX_AGE_S = 300  # /health turns 503 when the last good check is older


def cfg():
    return {
        "token": os.environ.get("HOUSE_SYNC_TOKEN", ""),
        "repo": os.environ.get("HOUSE_SYNC_REPO", "eduardocenci/home-ara"),
        "code": os.environ.get("HOUSE_SYNC_CODE", "ara"),
        "tag": os.environ.get("HOUSE_SYNC_TAG", "house-db"),
        "dir": Path(os.environ.get("HOUSE_SYNC_DIR", "/data/house")),
        "interval": max(5, int(os.environ.get("HOUSE_SYNC_INTERVAL_S", "30"))),
        "keep": max(2, int(os.environ.get("HOUSE_SYNC_KEEP", "3"))),
        "port": int(os.environ.get("HOUSE_SYNC_PORT", "8798")),
        # state of the automatic /atualiza rounds (home-ara decision 0023): the
        # waha-listener's GET /rodada, copied into status.json as `rodada`
        "rodada_url": os.environ.get("HOUSE_SYNC_RODADA_URL", "").strip(),
    }


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def gh_get(url, token, accept="application/vnd.github+json", etag=None, timeout=60):
    """GET on the GitHub API. Returns (status, headers, bytes). An asset
    download answers 302 to a signed storage URL: that hop is made WITHOUT the
    token (the storage host refuses a request that carries both)."""
    headers = {"Authorization": f"Bearer {token}", "Accept": accept,
               "User-Agent": "house-sync", "X-GitHub-Api-Version": "2022-11-28"}
    if etag:
        headers["If-None-Match"] = etag
    try:
        with _opener.open(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, e.headers, b""
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            req = urllib.request.Request(e.headers["Location"], headers={"User-Agent": "house-sync"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.headers, r.read()
        raise


def write_json_atomic(path, obj):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def safe_untar(data, dest):
    """Extract a .tar.gz of plain files and directories; anything that would
    land outside `dest`, or is a link or device, refuses the whole archive."""
    dest = dest.resolve()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = tar.getmembers()
        for m in members:
            target = (dest / m.name).resolve()
            if not (m.isfile() or m.isdir()) or (dest != target and dest not in target.parents):
                raise ValueError(f"refused archive member {m.name!r}")
        for m in members:
            target = dest / m.name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)


def check_db(path, manifest):
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        ok = con.execute("PRAGMA quick_check").fetchone()[0]
        if ok != "ok":
            raise ValueError(f"house.db quick_check: {ok}")
        meta = dict(con.execute("SELECT key, value FROM meta"))
        if manifest.get("sha") and meta.get("sha") != manifest["sha"]:
            raise ValueError(f"house.db is {meta.get('sha')}, manifest says {manifest['sha']}")
        # `hoje` is the landing page's view; the whole-house `legacy` view this
        # check asked for until 06/12/2026 was retired (cockpit plan, step 8)
        if not con.execute("SELECT 1 FROM views WHERE name = 'hoje'").fetchone():
            raise ValueError("house.db has no `hoje` view")
    finally:
        con.close()


class Sync:
    def __init__(self, c):
        self.c = c
        self.base = c["dir"] / c["code"]
        self.release_etag = None
        self.assets = {}
        self.status = {"ok": False, "error": "starting", "checked_epoch": 0, "checked_utc": ""}
        self.rodada = None

    def fetch_rodada(self):
        """The watcher's round state from the listener — best-effort, never an
        error of the sync: an unreachable listener keeps the last copy (its own
        `recebido_epoch` tells the page how old it is)."""
        url = self.c.get("rodada_url")
        if not url:
            return
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                doc = json.loads(r.read(64 * 1024))
            if isinstance(doc, dict) and doc.get("estado"):
                self.rodada = doc
        except Exception:  # noqa: BLE001 — listener down, bad JSON: keep what we have
            pass

    def _assets(self):
        """name -> asset API url of the rolling release (ETag'd: an unchanged
        release answers 304 and costs nothing against the rate limit)."""
        c = self.c
        status, headers, body = gh_get(f"{API}/repos/{c['repo']}/releases/tags/{c['tag']}", c["token"],
                                       etag=self.release_etag)
        if status == 304:
            return self.assets, False
        self.release_etag = headers.get("ETag")
        self.assets = {a["name"]: a["url"] for a in json.loads(body).get("assets") or []}
        return self.assets, True

    def _download(self, name, part):
        if not NAME_RE.match(name) or name not in self.assets:
            raise ValueError(f"manifest names an asset the release does not have: {name!r}")
        _, _, data = gh_get(self.assets[name], self.c["token"], accept="application/octet-stream", timeout=300)
        if part.get("sha256") and hashlib.sha256(data).hexdigest() != part["sha256"]:
            raise ValueError(f"{name}: sha256 does not match the manifest")
        return data

    def check(self):
        """One round. Returns True when a new release was put in place."""
        assets, changed = self._assets()
        current = read_json(self.base / "current.json")
        if not changed and current and (self.base / "releases" / current.get("dir", "")).is_dir():
            return False
        if "manifest.json" not in assets:
            raise ValueError(f"release {self.c['tag']} has no manifest.json yet")
        _, _, raw = gh_get(assets["manifest.json"], self.c["token"], accept="application/octet-stream")
        manifest = json.loads(raw)
        rel = str(manifest.get("release") or "")
        if not NAME_RE.match(rel):
            raise ValueError(f"bad release id in manifest: {rel!r}")
        target = self.base / "releases" / rel
        if current and current.get("release") == rel and target.is_dir():
            return False
        if current and str(manifest.get("built_utc") or "") < str(current.get("built_utc") or ""):
            return False  # never replace the copy in place with an older build
        tmp = self.base / "releases" / f".tmp-{rel}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            (tmp / "house.db").write_bytes(gzip.decompress(self._download(manifest["db"]["asset"], manifest["db"])))
            check_db(tmp / "house.db", manifest)
            if manifest.get("ui"):
                safe_untar(self._download(manifest["ui"]["asset"], manifest["ui"]), tmp / "ui")
                if not (tmp / "ui" / "index.html").is_file():
                    raise ValueError("page bundle has no index.html")
            shutil.rmtree(target, ignore_errors=True)
            os.replace(tmp, target)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        write_json_atomic(self.base / "current.json", dict(manifest, dir=rel, synced_utc=utc_now()))
        self._prune(rel)
        return True

    def _prune(self, keep_name):
        root = self.base / "releases"
        """Keep the release in place and the newest HOUSE_SYNC_KEEP - 1 before
        it (a page opened before the swap may still ask for their chunks)."""
        others = sorted((d for d in root.iterdir() if d.is_dir() and d.name != keep_name),
                        key=lambda d: d.stat().st_mtime, reverse=True)
        older = [d for d in others if not d.name.startswith(".tmp-")]
        for d in others:
            if d not in older[: self.c["keep"] - 1]:
                shutil.rmtree(d, ignore_errors=True)

    def heartbeat(self, error=None, swapped=False):
        current = read_json(self.base / "current.json") or {}
        now = time.time()
        prev = self.status
        self.status = {
            "ok": error is None, "error": error,
            "checked_epoch": now if error is None else prev.get("checked_epoch", 0),
            "checked_utc": utc_now() if error is None else prev.get("checked_utc", ""),
            "attempt_utc": utc_now(),
            "release": current.get("release"), "sha": current.get("sha"), "branch": current.get("branch"),
            "pending": current.get("pending"), "built_utc": current.get("built_utc"),
            "synced_utc": current.get("synced_utc"),
            "repo": self.c["repo"], "tag": self.c["tag"], "interval_s": self.c["interval"],
            "rodada": self.rodada,
        }
        try:
            self.base.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.base / "status.json", self.status)
        except OSError as exc:
            print(f"[house-sync] cannot write status.json: {exc}", flush=True)
        if swapped:
            print(f"[house-sync] {self.c['code']}: now at {current.get('release')} "
                  f"({current.get('branch')}{', pending' if current.get('pending') else ''}, "
                  f"built {current.get('built_utc')})", flush=True)

    def round(self):
        self.fetch_rodada()
        try:
            swapped = self.check()
            self.heartbeat(swapped=swapped)
            return True
        except Exception as exc:  # network, GitHub, a bad asset: keep what is in place
            msg = f"{type(exc).__name__}: {exc}"
            if msg != self.status.get("error"):
                print(f"[house-sync] {self.c['code']}: {msg}", flush=True)
            self.heartbeat(error=msg)
            return False


def serve_health(sync, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            s = sync.status
            healthy = bool(s.get("release")) and time.time() - float(s.get("checked_epoch") or 0) < MAX_AGE_S
            body = json.dumps(s).encode("utf-8")
            self.send_response(200 if healthy or self.path != "/health" else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, name="health", daemon=True).start()


def main(argv):
    c = cfg()
    if not c["token"]:
        print("[house-sync] HOUSE_SYNC_TOKEN is not set", flush=True)
        return 2
    if not NAME_RE.match(c["code"]):
        print("[house-sync] bad HOUSE_SYNC_CODE", flush=True)
        return 2
    sync = Sync(c)
    if "--once" in argv:
        return 0 if sync.round() else 1
    print(f"[house-sync] {c['repo']}@{c['tag']} -> {c['dir'] / c['code']} every {c['interval']} s", flush=True)
    if c["port"]:
        serve_health(sync, c["port"])
    while True:
        sync.round()
        time.sleep(c["interval"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
