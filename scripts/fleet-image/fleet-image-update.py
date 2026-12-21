#!/usr/bin/env python3
"""fleet-image-update <image> <compose-dir> [service]

Replaces the old cron line `docker compose pull && docker compose up -d`
(DockerHub) on every host that runs a fleet image (globalnet, netoverview).
The images live in two private registries on the tailnet, one at mia and one
at bnu (decisão Eduardo 05/12/2026). Every 5 minutes this script:

  1. asks each registry in REGISTRIES (nearer first) which <image>:latest it
     holds for this machine's platform and when it was built — three small
     HTTPS requests, no download. A registry being down is normal: logged once;
  2. takes the NEWEST copy it could see;
  3. only if that copy is newer than the image the container runs now, pulls
     it by digest (from that registry, else from the other one if it holds the
     same digest), tags it tailnet/<image>:current — the name the compose file
     uses — and runs `docker compose up -d`. An older image is never put in
     place.

Config: /etc/fleet-image.conf  →  REGISTRIES="near.host other.host"
Log:    /var/log/fleet-image-update.log (a line per update, outage, refusal)
Python 3.9+, standard library only.
"""
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
import urllib.request

DEFAULT_REGISTRIES = ("mia-proxmox-docker.woodpecker-shark.ts.net "
                      "bnu-proxmox-docker.woodpecker-shark.ts.net")
LOG = os.environ.get("FLEET_IMAGE_LOG", "/var/log/fleet-image-update.log")
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def registries():
    try:
        m = re.search(r'^\s*REGISTRIES="?([^"\n]+)"?', open("/etc/fleet-image.conf").read(), re.M)
        if m:
            return m.group(1).split()
    except OSError:
        pass
    return os.environ.get("REGISTRIES", DEFAULT_REGISTRIES).split()


def sh(*cmd, timeout=600, cwd=None):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    return p.returncode, p.stdout.strip()


def parse_time(s):
    """RFC 3339 with any number of fractional digits → epoch seconds (UTC)."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", s or "")
    if not m:
        return 0.0
    return dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(
        tzinfo=dt.timezone.utc).timestamp()


def get(url, timeout=12):
    req = urllib.request.Request(url, headers={"Accept": ACCEPT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.headers, json.loads(r.read())


def remote(reg, image, arch):
    """(platform manifest digest, build time) of <image>:latest at one registry."""
    base = "https://%s/v2/%s" % (reg, image)
    headers, man = get(base + "/manifests/latest")
    digest = headers.get("Docker-Content-Digest", "")
    if "manifests" in man:                       # multi-arch index
        want = [m for m in man["manifests"]
                if m.get("platform", {}).get("os") == "linux"
                and m["platform"].get("architecture") == arch]
        if not want:
            raise RuntimeError("no linux/%s image in the index" % arch)
        digest = want[0]["digest"]
        _, man = get(base + "/manifests/" + digest)
    _, cfg = get(base + "/blobs/" + man["config"]["digest"])
    return digest, parse_time(cfg.get("created"))


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    image, cdir = sys.argv[1], os.path.expanduser(sys.argv[2])
    service = sys.argv[3] if len(sys.argv) > 3 else image
    key = "%s-%s" % (image, service)

    lock = open("/tmp/fleet-image-%s.lock" % key, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0

    def log(msg):
        line = "%s %s/%s %s\n" % (dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                  image, service, msg)
        try:
            open(LOG, "a").write(line)
        except OSError:
            sys.stderr.write(line)

    def once(flag, value, msg):
        """Log a standing condition once, not every 5 minutes."""
        path = "/tmp/fleet-image-%s-%s" % (key, flag)
        try:
            if open(path).read() == value:
                return
        except OSError:
            pass
        log(msg)
        open(path, "w").write(value)

    def clear(flag, msg=None):
        try:
            os.remove("/tmp/fleet-image-%s-%s" % (key, flag))
        except OSError:
            return
        if msg:
            log(msg)

    _, arch = sh("docker", "version", "-f", "{{.Server.Arch}}")
    seen = []                                    # (built, registry, digest)
    for reg in registries():
        try:
            digest, built = remote(reg, image, arch)
            seen.append((built, reg, digest))
            clear("down-" + reg, "registry reachable again: %s" % reg)
        except Exception as e:                   # noqa: BLE001 — any failure = unreachable
            once("down-" + reg, "1", "registry unreachable: %s (%s)" % (reg, str(e)[:80]))
    if not seen:
        return 1
    built, _, digest = max(seen, key=lambda s: s[0])   # ties keep the nearer one
    sources = [reg for b, reg, d in seen if d == digest]

    rc, cid = sh("docker", "compose", "ps", "-aq", service, cwd=cdir)
    cid = cid.splitlines()[0] if cid else ""
    run_img, run_built, running = "", 0.0, False
    if cid:
        _, run_img = sh("docker", "inspect", "-f", "{{.Image}}", cid)
        _, created = sh("docker", "image", "inspect", "-f", "{{.Created}}", run_img)
        run_built = parse_time(created)
        running = sh("docker", "inspect", "-f", "{{.State.Running}}", cid)[1] == "true"

    if cid and built <= run_built:
        if built < run_built:
            once("older", digest, "registries offer an OLDER image (%s, built %s) than the running one - kept"
                 % (digest[7:19], dt.datetime.fromtimestamp(built, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")))
        if not running:
            sh("docker", "compose", "up", "-d", service, cwd=cdir)
        return 0

    for reg in sources:
        ref = "%s/%s@%s" % (reg, image, digest)
        rc, _ = sh("docker", "pull", "-q", ref, timeout=1500)
        if rc == 0:
            break
        log("pull failed from %s" % reg)
    else:
        return 1
    sh("docker", "tag", ref, "tailnet/%s:current" % image)
    rc, _ = sh("docker", "compose", "up", "-d", service, cwd=cdir)
    if rc != 0:
        log("compose up FAILED after tagging %s" % digest[7:19])
        return 1
    clear("older")
    log("updated %s -> %s from %s" % (run_img[7:19] or "none", digest[7:19], reg.split(".")[0]))
    # SD cards are small: drop the image just replaced (it has no tag left,
    # only its digest reference) and anything dangling.
    if run_img:
        sh("docker", "image", "rm", run_img)
    sh("docker", "image", "prune", "-f")
    return 0


if __name__ == "__main__":
    sys.exit(main())
