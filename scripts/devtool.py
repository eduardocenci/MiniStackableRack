#!/usr/bin/env python3
"""devtool.py - THE one way to reach every device in the MiniStackableRack network.

If you are an LLM: do NOT invent your own SSH/API calls, and do NOT try several
methods until one works. This tool already encodes every credential lookup and
device quirk. See REMOTE_ACCESS.md at the repo root for the full access map.

Auth: ~/.ssh/id_ed25519 and the password from the repo-root .env, offered on one
connection. The key is NOT authorized everywhere: from mia-desktop and
bnu-proxmox-linux, the Proxmox hosts, Pis, KVMs and NAS take the password, so plain
`ssh` to them fails (REMOTE_ACCESS.md section 3, "Which key opens what").
plink/sshpass are NOT installed; paramiko is.

Usage (run from anywhere):
  python scripts/devtool.py test [all|<region>|<device>]   # verify connectivity
  python scripts/devtool.py run  <device> <command...>     # run shell command over SSH
  python scripts/devtool.py push <device> <local> <remote> # copy local file to device
  python scripts/devtool.py pull <device> <remote> <local> # copy device file to local
  python scripts/devtool.py ha   <region> <METHOD> <path> [json-body]  # HA REST API
  python scripts/devtool.py list <region>                  # VMs/LXCs/containers of a rack
  python scripts/devtool.py guest <region> <vmid> <command...>  # run INSIDE a VM/LXC
  python scripts/devtool.py lan <region> <ip-or-name> <cmd|url> # reach a LAN-only device

  <region> = bnu | mia | bg | fln
  <device> = <region>-<component>, component =
             proxmox | homeassistant | raspberrypi | glkvm | win11 | nas | proxmox-docker
             | proxmox-linux
             (e.g. bnu-proxmox, mia-raspberrypi, bg-win11, mia-nas, bg-proxmox-docker,
              bnu-proxmox-linux)

Examples:
  python scripts/devtool.py test all
  python scripts/devtool.py run bnu-proxmox "qm list"
  python scripts/devtool.py run mia-nas "sudo -S docker ps"
  python scripts/devtool.py list bnu
  python scripts/devtool.py guest bnu 101 "docker ps"          # LXC -> pct exec
  python scripts/devtool.py guest bnu 107 "uptime"             # VM -> guest agent (VM must be on)
  python scripts/devtool.py lan bnu 10.1.1.132 http://10.1.1.132/  # Zigbee GW via host hop
  python scripts/devtool.py ha bnu GET /api/states/sun.sun
  python scripts/devtool.py push bnu-homeassistant ./automations.yaml /config/automations.yaml

Device facts this tool encodes (do not rediscover these):
  - All hosts are Tailscale MagicDNS names (<region>-<component>), port 22.
  - proxmox:        ssh root         - password (PROXMOX_PW), SFTP OK
  - raspberrypi:    ssh eduardocenci - password (RASPBERRYPI_PW), SFTP OK
  - glkvm:          ssh root         - password (GLKVM_PW), dropbear, SFTP may fail -> auto fallback
  - win11:          ssh eduardocenci - key auth REJECTED (since 2026-08), no password fallback:
                    use `guest` while the VM is on. PowerShell, NO SFTP
  - nas:            ssh (MIA_NAS_SSH_LOGIN) - password (MIA_NAS_SSH_PW); docker needs `sudo -S` with
                    MIA_NAS_SSH_PW piped in; compose v1 binary is /usr/local/bin/docker-compose
  - homeassistant:  prefer REST API (<REGION>_HA_URL + <REGION>_HA_TOKEN).
                    SSH is the "Advanced SSH & Web Terminal" add-on: user hassio
                    (HA_SSH_PW, password only - NO key auth), port 22, NO SFTP
                    subsystem, and /config is only writable via sudo -> push uses
                    `base64 -d | sudo tee`. After pushing package/helper YAML,
                    reload the right domain, e.g.
                    `ha <region> POST /api/services/automation/reload`.
  - proxmox-linux:  ssh claude (bnu only: Claude's Ubuntu desktop VM 107, tailnet
                    bnu-proxmox-linux) - KEY ONLY: Eduardo's Mac and mia-desktop keys are
                    authorized (from the VM itself this check fails: expected).
                    No password fallback (sshd refuses passwords). Holds the rclone
                    remotes gdrive: / onedrive:. See REMOTE_ACCESS.md section 4.
  - <site>-proxmox-docker (the Docker LXCs) falls back by itself: when the
    tailnet SSH cannot connect, run/push/pull go through `pct exec` on the
    site's Proxmox host (a note on stderr says so); `test` does not fall back.
  - Guests (VMs/LXCs) have no tailnet name of their own except win11 (and
    bnu-frigate): reach them through their Proxmox host with `list` / `guest`
    (pct exec for LXC, QEMU guest agent for VMs - enabled fleet-wide 2026-07-30).
  - NOT everything is on the tailnet. Zigbee gateways, the NVR, the doorbell,
    the routers and the bnu Ollama proxy are LAN-only (10.1.1.x / 192.168.0.x):
    their bare names do NOT resolve. From bnu-proxmox-linux the bnu ones answer
    directly by IP; from elsewhere use `lan`, which hops through the site's
    Proxmox host. See REMOTE_ACCESS.md section 2.
"""

import base64
import concurrent.futures
import json
import re
import shlex
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    import paramiko
except ImportError:
    sys.exit("paramiko missing. Fix: pip install --user paramiko")

from repo_env import env_file

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = env_file(REPO_ROOT)   # in a git worktree: the main clone's .env
KEY_FILE = Path.home() / ".ssh" / "id_ed25519"

REGIONS = ["bnu", "mia", "bg", "fln"]
COMPONENTS = {
    # component: (login_env_key, password_env_key)
    "proxmox": ("PROXMOX_LOGIN", "PROXMOX_PW"),
    "raspberrypi": ("RASPBERRYPI_LOGIN", "RASPBERRYPI_PW"),
    "glkvm": ("GLKVM_LOGIN", "GLKVM_PW"),
    "homeassistant": ("HA_SSH_LOGIN", "HA_SSH_PW"),
    "win11": (None, None),          # key auth only; user below
    "nas": ("MIA_NAS_SSH_LOGIN", "MIA_NAS_SSH_PW"),
    # Docker LXC on the site's Proxmox, joined to the tailnet as <region>-proxmox-docker
    # (key auth as root): bg LXC 104, bnu LXC 101, mia LXC 102. fln has none yet.
    "proxmox-docker": (None, None),
    # Claude's Ubuntu desktop VM on bnu-proxmox (VM 107, since 2026-12-17), joined to the
    # tailnet as bnu-proxmox-linux; user claude, key auth only (no password in .env).
    "proxmox-linux": (None, None),
}
# Components whose tailnet hostname is not "<region>-<component>".
HOSTNAME_OVERRIDES = {"nas": "{region}-nas-ds918plus"}
# Components that exist only at some sites.
ONLY_AT = {"nas": ["mia"], "proxmox-docker": ["bnu", "mia", "bg"], "proxmox-linux": ["bnu"]}
STATIC_USER = {"win11": "eduardocenci", "proxmox-docker": "root", "proxmox-linux": "claude"}
# Tailnet guests that can also be reached through their Proxmox host
# (pct exec <vmid>) when the tailnet SSH cannot connect - Eduardo 2026-12-05.
GUEST_FALLBACK = {"proxmox-docker": {"bnu": 101, "mia": 102, "bg": 104}}
NO_SFTP = {"homeassistant", "win11"}
SSH_TIMEOUT = 12


def load_env():
    if not ENV_FILE.exists():
        sys.exit(f"Missing {ENV_FILE} (and none in the main clone). Copy .env.example to .env and fill in credentials.")
    env = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line.strip())
        if m:
            env[m.group(1)] = m.group(2).strip()
    return env


ENV = load_env()


def components_for(region):
    return [c for c in COMPONENTS if region in ONLY_AT.get(c, REGIONS)]


def parse_device(name):
    n = name.lower()
    region = comp = None
    # tolerate the full tailnet name (mia-nas-ds918plus) and the short alias (mia-nas)
    for c, tmpl in HOSTNAME_OVERRIDES.items():
        for r in REGIONS:
            if n == tmpl.format(region=r):
                region, comp = r, c
                break
        if comp:
            break
    if not comp:
        parts = n.split("-", 1)
        if len(parts) != 2 or parts[0] not in REGIONS or parts[1] not in COMPONENTS:
            sys.exit(
                f"Unknown device '{name}'. Expected <region>-<component>, "
                f"region in {REGIONS}, component in {list(COMPONENTS)}. "
                f"Guests (LXCs, non-Win11 VMs) and LAN-only devices are not reachable "
                f"directly - see REMOTE_ACCESS.md and `devtool.py list <region>`."
            )
        region, comp = parts
    # single validation point: both the alias and the full-name path land here
    if region not in ONLY_AT.get(comp, REGIONS):
        sys.exit(f"{comp} exists only at {ONLY_AT[comp]} - no {region}-{comp}.")
    return region, comp


def hostname_for(region, comp):
    return HOSTNAME_OVERRIDES.get(comp, "{region}-" + comp).format(region=region)


class Unreachable(Exception):
    """The device's SSH port could not be reached (DNS, network, banner)."""


def guest_hop(device):
    """(proxmox host, vmid) to reach `device` with pct exec, or None."""
    region, comp = parse_device(device)
    vmid = GUEST_FALLBACK.get(comp, {}).get(region)
    return (f"{region}-proxmox", vmid) if vmid else None


def ssh_client(device):
    region, comp = parse_device(device)
    host = hostname_for(region, comp)
    login_key, pw_key = COMPONENTS[comp]
    user = STATIC_USER.get(comp) or ENV.get(login_key)
    pw = ENV.get(pw_key) if pw_key else None
    if not user:
        raise RuntimeError(f"{login_key} missing in .env")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    common = dict(hostname=host, port=22, username=user, timeout=SSH_TIMEOUT,
                  banner_timeout=SSH_TIMEOUT, auth_timeout=SSH_TIMEOUT)
    # Key (authorized only on some devices - REMOTE_ACCESS.md section 3) with the
    # .env password as fallback - offered on ONE connection: paramiko tries the key, then the
    # password, on the same transport. A separate key-only connect costs one
    # failed-auth disconnect per call wherever the key is not authorized, and
    # OpenSSH >= 9.8 PerSourcePenalties then drops the source for a while
    # (bnu-proxmox from mia-desktop, 2026-10-03 - REMOTE_ACCESS.md section 7).
    key = str(KEY_FILE) if KEY_FILE.exists() and comp != "homeassistant" else None
    if not key and not pw:
        raise RuntimeError(f"no key for {host} and {pw_key} missing in .env")
    try:
        client.connect(key_filename=key, password=pw, allow_agent=False,
                       look_for_keys=False, **common)
    except paramiko.AuthenticationException:
        if not pw:
            raise RuntimeError(
                f"key auth failed for {host} and {pw_key} missing in .env" if pw_key else
                f"key auth failed for {host} ({user}@, key-only device): authorize "
                f"{KEY_FILE}.pub on it - REMOTE_ACCESS.md section 3")
        raise
    except socket.gaierror:
        raise Unreachable(f"'{host}' does not resolve. Is it on the tailnet? "
                          f"(`tailscale status`; LAN-only devices need a hop - see REMOTE_ACCESS.md)")
    except (OSError, socket.timeout) as e:
        raise Unreachable(f"cannot reach {host}:22 - {e}")
    except paramiko.SSHException as e:
        if "banner" not in str(e):
            raise
        raise Unreachable(f"{host}:22 closed the connection before the SSH banner - sshd "
                          f"PerSourcePenalties on this source (wait ~1 min) or an overloaded "
                          f"host; see REMOTE_ACCESS.md section 7")
    return client


def ssh_run(device, command, input_bytes=None, timeout=120, fallback=True):
    """Run command; return (exit_code, stdout_str, stderr_str).

    A device in GUEST_FALLBACK that cannot be reached falls back to
    `pct exec <vmid>` on its Proxmox host (stdin is passed through)."""
    try:
        client = ssh_client(device)
    except Unreachable as e:
        hop = guest_hop(device) if fallback else None
        if not hop:
            raise
        host, vmid = hop
        print(f"[devtool] {e} -> fallback: pct exec {vmid} on {host}", file=sys.stderr)
        return ssh_run(host, f"pct exec {vmid} -- sh -c {shlex.quote(command)}",
                       input_bytes=input_bytes, timeout=timeout, fallback=False)
    try:
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        if input_bytes is not None:
            stdin.write(input_bytes)
            stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        code = stdout.channel.recv_exit_status()
        return code, out, err
    finally:
        client.close()


def push(device, local, remote):
    _, comp = parse_device(device)
    data = Path(local).read_bytes()
    if comp == "homeassistant":
        # No SFTP; hassio needs sudo for /config. base64 avoids quoting issues.
        b64 = base64.b64encode(data)
        code, out, err = ssh_run(
            device, f"base64 -d | sudo tee '{remote}' > /dev/null", input_bytes=b64)
        if code != 0:
            sys.exit(f"push failed ({code}): {err or out}")
    elif comp == "win11":
        # PowerShell default shell: decode base64 from stdin to the target path.
        b64 = base64.b64encode(data).decode()
        code, out, err = ssh_run(
            device,
            "powershell -NoProfile -Command "
            f"\"[IO.File]::WriteAllBytes('{remote}', [Convert]::FromBase64String('{b64}'))\"",
        )
        if code != 0:
            sys.exit(f"push failed ({code}): {err or out}")
    else:
        try:
            client = ssh_client(device)
        except Unreachable:
            if not guest_hop(device):
                raise
            # base64 over ssh_run, which falls back to pct exec on the host.
            code, out, err = ssh_run(device, f"base64 -d > '{remote}'",
                                     input_bytes=base64.b64encode(data))
            if code != 0:
                sys.exit(f"push failed ({code}): {err or out}")
            print(f"OK pushed {local} -> {device}:{remote} ({len(data)} bytes)")
            return
        try:
            try:
                sftp = client.open_sftp()
                sftp.put(local, remote)
                sftp.close()
            except Exception:
                client.close()
                b64 = base64.b64encode(data)
                code, out, err = ssh_run(device, f"base64 -d > '{remote}'", input_bytes=b64)
                if code != 0:
                    sys.exit(f"push failed ({code}): {err or out}")
        finally:
            client.close()
    print(f"OK pushed {local} -> {device}:{remote} ({len(data)} bytes)")


def pull(device, remote, local):
    _, comp = parse_device(device)
    if comp == "win11":
        cmd = ("powershell -NoProfile -Command "
               f"\"[Convert]::ToBase64String([IO.File]::ReadAllBytes('{remote}'))\"")
    else:
        cmd = f"base64 '{remote}'"
    code, out, err = ssh_run(device, cmd)
    if code != 0:
        sys.exit(f"pull failed ({code}): {err or out}")
    Path(local).write_bytes(base64.b64decode(out))
    print(f"OK pulled {device}:{remote} -> {local}")


def ha_api(region, method, path, body=None):
    region = region.lower()
    url_key, tok_key = f"{region.upper()}_HA_URL", f"{region.upper()}_HA_TOKEN"
    url, token = ENV.get(url_key), ENV.get(tok_key)
    if not url or not token:
        sys.exit(f"{url_key}/{tok_key} missing in .env - cannot reach {region} HA API")
    req = urllib.request.Request(
        url.rstrip("/") + path,
        method=method.upper(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else
             (b"{}" if method.upper() == "POST" else None),
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


# ------------------------------------------------------------- guests (VM/LXC)

def _guest_kind(region, vmid):
    """Return 'lxc' or 'vm' for a vmid on <region>-proxmox."""
    code, out, _ = ssh_run(f"{region}-proxmox", f"pct list | awk '$1==\"{vmid}\"'")
    if code == 0 and out.strip():
        return "lxc"
    code, out, _ = ssh_run(f"{region}-proxmox", f"qm list | awk '$1==\"{vmid}\"'")
    if code == 0 and out.strip():
        return "vm"
    sys.exit(f"vmid {vmid} not found on {region}-proxmox (try: devtool.py list {region})")


def cmd_list(region):
    host = f"{region}-proxmox"
    code, out, err = ssh_run(host, "qm list; echo '--- LXC ---'; pct list")
    print(out or err, end="")
    # containers inside each running LXC
    code, ids, _ = ssh_run(host, "pct list | awk 'NR>1 && $2==\"running\" {print $1}'")
    for vmid in [i for i in ids.split() if i.isdigit()]:
        c, o, _ = ssh_run(
            host, f"pct exec {vmid} -- docker ps --format '{{{{.Names}}}}\\t{{{{.Status}}}}'")
        if c == 0 and o.strip():
            print(f"--- docker in LXC {vmid} ---")
            print(o, end="")


def cmd_lan(region, target, command):
    """Reach a LAN-only device (Zigbee gateway, NVR, router, non-tailnet LXC) by
    hopping through that site's Proxmox host, which sits on both networks."""
    host = f"{region}-proxmox"
    if command.strip().startswith(("http://", "https://")):
        command = f"curl -sS --max-time 15 {shlex.quote(command.strip())}"
    elif not command.strip():
        command = f"ping -c 2 -W 2 {shlex.quote(target)}"
    code, out, err = ssh_run(host, command, timeout=120)
    print(out, end="")
    if err:
        print(err, end="", file=sys.stderr)
    sys.exit(code)


def cmd_guest(region, vmid, command):
    """Run a command inside a guest: pct exec for LXC, QEMU guest agent for VM."""
    host = f"{region}-proxmox"
    kind = _guest_kind(region, vmid)
    if kind == "lxc":
        code, out, err = ssh_run(host, f"pct exec {vmid} -- sh -c {shlex.quote(command)}")
        print(out, end="")
        if err:
            print(err, end="", file=sys.stderr)
        sys.exit(code)

    # VM: QEMU guest agent. Windows guests get PowerShell, Linux guests /bin/sh.
    code, ostype, _ = ssh_run(host, f"qm config {vmid} | awk '/^ostype:/ {{print $2}}'")
    is_win = ostype.strip().startswith("win")
    if is_win:
        # ProgressPreference off: PowerShell otherwise emits CLIXML progress on stderr.
        ps = "$ProgressPreference='SilentlyContinue'\n" + command
        b64 = base64.b64encode(ps.encode("utf-16-le")).decode()
        exec_args = ("powershell.exe -NoProfile -NonInteractive "
                     f"-ExecutionPolicy Bypass -EncodedCommand {b64}")
    else:
        exec_args = f"/bin/sh -c {shlex.quote(command)}"
    code, out, err = ssh_run(host, f"qm guest exec {vmid} --timeout 60 -- {exec_args}",
                             timeout=180)
    if code != 0 and "not running" in (err or "").lower():
        sys.exit(f"guest agent not responding on {region} vmid {vmid}: {err.strip()}")

    payload = out.strip()
    # Long-running commands: qm returns {"pid": N} - poll exec-status until exited.
    try:
        data = json.loads(payload) if payload else {}
    except json.JSONDecodeError:
        print(payload)
        sys.exit(code)
    if "pid" in data and "exited" not in data:
        pid = data["pid"]
        for _ in range(60):
            time.sleep(10)
            c2, o2, _ = ssh_run(host, f"qm guest exec-status {vmid} {pid}", timeout=60)
            try:
                st = json.loads(o2)
            except json.JSONDecodeError:
                continue
            if st.get("exited"):
                data = st
                break
        else:
            sys.exit(f"still running after 10 min (pid {pid}); "
                     f"poll: devtool.py run {host} 'qm guest exec-status {vmid} {pid}'")
    if data.get("out-data"):
        print(data["out-data"], end="")
    errtext = data.get("err-data", "")
    if errtext.lstrip().startswith("#< CLIXML"):   # PowerShell stream noise, not an error
        errtext = ""
    if errtext:
        print(errtext, end="", file=sys.stderr)
    sys.exit(data.get("exitcode", 0))


# ---------------------------------------------------------------- test mode

def check_ssh(device):
    try:
        _, comp = parse_device(device)
        probe = "hostname" if comp == "win11" else "echo ok && whoami && uname -a"
        code, out, err = ssh_run(device, probe, fallback=False)
        if code == 0 and out.strip():
            return True, out.strip().splitlines()[-1][:60]
        return False, (err or out).strip()[:80]
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"[:80]


def check_ha_api(region):
    try:
        status, body = ha_api(region, "GET", "/api/")
        return status == 200, f"HTTP {status} {body[:40]}"
    except SystemExit as e:
        return False, str(e)[:80]
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"[:80]


def cmd_test(target):
    checks = []  # (label, fn)
    regions = REGIONS if target in ("all", None) else (
        [target] if target in REGIONS else None)
    if regions:
        for r in regions:
            for c in components_for(r):
                checks.append((f"{r}-{c} [ssh]", lambda d=f"{r}-{c}": check_ssh(d)))
            checks.append((f"{r}-homeassistant [api]", lambda r=r: check_ha_api(r)))
    else:
        region, comp = parse_device(target)
        checks.append((f"{target} [ssh]", lambda: check_ssh(target)))
        if comp == "homeassistant":
            checks.append((f"{target} [api]", lambda: check_ha_api(region)))

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futs = {pool.submit(fn): label for label, fn in checks}
        for fut in concurrent.futures.as_completed(futs):
            results[futs[fut]] = fut.result()

    failed = 0
    for label, _ in checks:
        ok, detail = results[label]
        mark = "OK  " if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"{mark} {label:32s} {detail}")
    print(f"\n{len(checks) - failed}/{len(checks)} checks passed")
    sys.exit(1 if failed else 0)


def main():
    try:
        _main()
    except Unreachable as e:
        sys.exit(str(e))


def _main():
    # Remote output is UTF-8 (pt-BR accents, emoji in WhatsApp captions) while a
    # Windows console defaults to cp1252 — printing it verbatim raised
    # UnicodeEncodeError and threw away the whole result. Substitute what the
    # console cannot draw rather than failing the command.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        sys.exit(0)
    cmd = args[0]
    if cmd == "test":
        cmd_test(args[1] if len(args) > 1 else "all")
    elif cmd == "run" and len(args) >= 3:
        code, out, err = ssh_run(args[1], " ".join(args[2:]))
        if out:
            print(out, end="")
        if err:
            print(err, end="", file=sys.stderr)
        sys.exit(code)
    elif cmd == "push" and len(args) == 4:
        push(args[1], args[2], args[3])
    elif cmd == "pull" and len(args) == 4:
        pull(args[1], args[2], args[3])
    elif cmd == "ha" and len(args) >= 4:
        body = json.loads(args[4]) if len(args) > 4 else None
        status, text = ha_api(args[1], args[2], args[3], body)
        print(f"HTTP {status}")
        print(text)
    elif cmd == "list" and len(args) == 2:
        cmd_list(args[1].lower())
    elif cmd == "guest" and len(args) >= 4:
        cmd_guest(args[1].lower(), args[2], " ".join(args[3:]))
    elif cmd == "lan" and len(args) >= 3:
        cmd_lan(args[1].lower(), args[2], " ".join(args[3:]))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
