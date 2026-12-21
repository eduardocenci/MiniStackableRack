#!/usr/bin/env python3
"""Cap the journal on one or more rack Pis from this machine.

    python scripts/raspberry-pi/journald/deploy.py bg
    python scripts/raspberry-pi/journald/deploy.py bnu mia

Same shape as ../rpi-health/deploy.py: tars this folder in memory (CRLF
stripped), ships it over devtool's SSH as stdin, runs install.sh as root
(`sudo -S` with RASPBERRYPI_PW on fln). install.sh schedules a tailscaled
restart 3 s later; devtool reaches the Pis over the tailnet, so this waits,
reconnects and runs check.sh. Safe to re-run.
"""
import io
import sys
import tarfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # scripts/
import devtool  # noqa: E402

FILES = ("tailscaled-namespace.conf", "journald@tailscale.conf", "60-persistent.conf", "install.sh", "check.sh")
UNPACK = "rm -rf /tmp/journald-cap && mkdir -p /tmp/journald-cap && tar xz -C /tmp/journald-cap"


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


def as_root(dev: str, cmd: str):
    if devtool.ssh_run(dev, "sudo -n true")[0] == 0:
        return devtool.ssh_run(dev, f"sudo {cmd}")
    pw = devtool.ENV.get("RASPBERRYPI_PW", "")  # fln: sudo asks
    return devtool.ssh_run(dev, f"sudo -S {cmd}", input_bytes=(pw + "\n").encode())


def deploy(site: str, tgz: bytes) -> int:
    dev = f"{site}-raspberrypi"
    code, out, err = devtool.ssh_run(dev, UNPACK, input_bytes=tgz)
    if code != 0:
        print(f"{dev}: unpack failed ({code}): {err or out}")
        return code
    code, out, err = as_root(dev, "bash /tmp/journald-cap/install.sh")
    print(out.strip() or err.strip())
    if code != 0:
        return code
    for attempt in range(6):  # tailscaled restarts 3 s after install.sh returns
        time.sleep(15)
        try:
            code, out, err = as_root(dev, "bash /tmp/journald-cap/check.sh")
            print(out.strip() or err.strip())
            return code
        except Exception as e:  # noqa: BLE001 — tailnet still coming back
            print(f"  waiting for {dev} ({type(e).__name__})")
    return 1


def main() -> None:
    sites = sys.argv[1:] or sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    tgz = bundle()
    failed = [s for s in sites if (print(f"=== {s}") or deploy(s, tgz)) != 0]
    sys.exit(f"failed: {', '.join(failed)}" if failed else 0)


if __name__ == "__main__":
    main()
