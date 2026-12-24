#!/usr/bin/env python3
"""Cap the journal on one or more rack Pis from this machine.

    python scripts/raspberry-pi/journald/deploy.py bg
    python scripts/raspberry-pi/journald/deploy.py bnu mia
    python scripts/raspberry-pi/journald/deploy.py ara      # plain ssh to ara-raspberrypi2 (main)
    python scripts/raspberry-pi/journald/deploy.py ara-spare # plain ssh to ara-raspberrypi (spare)

Same shape as ../rpi-health/deploy.py: tars this folder in memory (CRLF
stripped), ships it over devtool's SSH as stdin, runs install.sh as root
(`sudo -S` with RASPBERRYPI_PW on fln). install.sh schedules a tailscaled
restart 3 s later; devtool reaches the Pis over the tailnet, so this waits,
reconnects and runs check.sh. Safe to re-run.
"""
import io
import subprocess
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


def ssh_ara(host: str):
    """ara is not in devtool.py: plain OpenSSH with the key (BatchMode)."""
    base = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25", f"eduardocenci@{host}"]

    def run(cmd: str, input_bytes: bytes | None = None):
        r = subprocess.run(base + [cmd], input=input_bytes, capture_output=True, timeout=120)
        if r.returncode == 255:
            raise ConnectionError(r.stderr.decode(errors="replace").strip())
        return r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")
    return run


def ssh_password(host: str):
    """The spare ara Pi takes the fleet Pi password (RASPBERRYPI_PW), not
    bnu-proxmox-linux's key (checked 2026-12-21)."""
    import paramiko

    def run(cmd: str, input_bytes: bytes | None = None):
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect(host, username="eduardocenci", password=devtool.ENV["RASPBERRYPI_PW"],
                  timeout=25, look_for_keys=False, allow_agent=False)
        try:
            i, o, e = c.exec_command(cmd, timeout=120)
            if input_bytes:
                i.write(input_bytes)
                i.channel.shutdown_write()
            out, err = o.read().decode(errors="replace"), e.read().decode(errors="replace")
            return o.channel.recv_exit_status(), out, err
        finally:
            c.close()
    return run


def runner(site: str):
    if site == "ara":
        return "ara-raspberrypi2", ssh_ara("ara-raspberrypi2")
    if site == "ara-spare":
        return "ara-raspberrypi", ssh_password("ara-raspberrypi")
    dev = f"{site}-raspberrypi"
    return dev, lambda cmd, input_bytes=None: devtool.ssh_run(dev, cmd, input_bytes=input_bytes)


def as_root(run, cmd: str):
    if run("sudo -n true")[0] == 0:
        return run(f"sudo {cmd}")
    pw = devtool.ENV.get("RASPBERRYPI_PW", "")  # fln: sudo asks
    return run(f"sudo -S {cmd}", (pw + "\n").encode())


def deploy(site: str, tgz: bytes) -> int:
    dev, run = runner(site)
    code, out, err = run(UNPACK, tgz)
    if code != 0:
        print(f"{dev}: unpack failed ({code}): {err or out}")
        return code
    code, out, err = as_root(run, "bash /tmp/journald-cap/install.sh")
    print(out.strip() or err.strip())
    if code != 0:
        return code
    for _ in range(6):  # tailscaled restarts 3 s after install.sh returns
        time.sleep(15)
        try:
            code, out, err = as_root(run, "bash /tmp/journald-cap/check.sh")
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
