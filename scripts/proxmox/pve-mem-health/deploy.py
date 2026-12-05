#!/usr/bin/env python3
"""Roll pve-mem-health out to one or more Proxmox hosts from this machine.

    python scripts/proxmox/pve-mem-health/deploy.py mia
    python scripts/proxmox/pve-mem-health/deploy.py bnu bg fln

Tars this folder in memory (CRLF stripped), ships it over devtool's SSH as
stdin, runs install.sh as root and prints the pve_ metrics the node exporter
serves afterwards. Safe to re-run: install.sh is idempotent.
"""
import io
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # scripts/
import devtool  # noqa: E402

FILES = ("pve-mem-health.sh", "pve-mem-health.service", "install.sh")
UNPACK = "rm -rf /tmp/pve-mem-health && mkdir -p /tmp/pve-mem-health && tar xz -C /tmp/pve-mem-health"
INSTALL = "bash /tmp/pve-mem-health/install.sh"


def bundle() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in FILES:
            data = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def main() -> None:
    sites = sys.argv[1:] or sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    tgz = bundle()
    failed = []
    for site in sites:
        dev = f"{site}-proxmox"
        print(f"=== {dev}")
        code, out, err = devtool.ssh_run(dev, UNPACK, input_bytes=tgz)
        if code == 0:
            code, out, err = devtool.ssh_run(dev, INSTALL)
        print(out.strip() or err.strip())
        if code != 0:
            failed.append(site)
    sys.exit(f"failed: {', '.join(failed)}" if failed else 0)


if __name__ == "__main__":
    main()
