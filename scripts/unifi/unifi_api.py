#!/usr/bin/env python3
"""unifi_api.py - read a site's UniFi gateway and set its fixed IPs.

The gateway is LAN-only, so the HTTPS traffic goes through an SSH tunnel to the
site's Proxmox host (devtool.ssh_client). The login is a LOCAL UniFi OS admin
from the repo-root .env: <SITE>_UNIFI_URL, <SITE>_UNIFI_USER, <SITE>_UNIFI_PASSWORD (or _PW).
A <SITE>_UNIFI_USER set in the shell overrides the .env one.
The password is never printed and never leaves this machine except inside the
TLS session to the gateway.

Usage:
  python scripts/unifi/unifi_api.py <site> health              # WAN status and IP
  python scripts/unifi/unifi_api.py <site> clients             # connected clients
  python scripts/unifi/unifi_api.py <site> fixed <file.tsv>    # show what would change
  python scripts/unifi/unifi_api.py <site> fixed <file.tsv> --apply

<file.tsv>: one reservation per line, `mac<TAB>ip<TAB>name`; `#` starts a comment.
A client keeps its current address until it renews: replug it or wait for the lease.
"""
import json
import os
import select
import socket
import ssl
import sys
import threading
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import devtool  # noqa: E402  (loads the repo-root .env)

NET = "/proxy/network/api/s/default"


def tunnel(site, host, port):
    """Local port forwarded to host:port through <site>-proxmox."""
    client = devtool.ssh_client(f"{site}-proxmox")
    transport = client.get_transport()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)

    def pipe(sock, chan):
        try:
            while True:
                ready, _, _ = select.select([sock, chan], [], [])
                if sock in ready:
                    data = sock.recv(65536)
                    if not data:
                        break
                    chan.sendall(data)
                if chan in ready:
                    data = chan.recv(65536)
                    if not data:
                        break
                    sock.sendall(data)
        except OSError:
            pass  # the client or the gateway closed the connection
        finally:
            sock.close()
            chan.close()

    def serve():
        while True:
            sock, peer = srv.accept()
            chan = transport.open_channel("direct-tcpip", (host, port), peer)
            threading.Thread(target=pipe, args=(sock, chan), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()[1], client


class UniFi:
    def __init__(self, site):
        pre = site.upper() + "_UNIFI_"
        pw = devtool.ENV.get(pre + "PASSWORD") or devtool.ENV.get(pre + "PW")
        missing = [pre + k for k in ("URL", "USER") if not devtool.ENV.get(pre + k)]
        if not pw:
            missing.append(pre + "PASSWORD (or _PW)")
        if missing:
            sys.exit(f"missing in .env: {', '.join(missing)}")
        url = urllib.parse.urlparse(devtool.ENV[pre + "URL"])
        lport, self._ssh = tunnel(site, url.hostname, url.port or 443)
        self.base = f"https://127.0.0.1:{lport}"
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the gateway's self-signed certificate
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx),
            urllib.request.HTTPCookieProcessor(CookieJar()))
        self.csrf = None
        self.call("POST", "/api/auth/login", {
            "username": os.environ.get(pre + "USER") or devtool.ENV[pre + "USER"],
            "password": pw,
            "rememberMe": False})

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.csrf:
            req.add_header("X-CSRF-Token", self.csrf)
        with self.opener.open(req, timeout=30) as resp:
            self.csrf = resp.headers.get("X-CSRF-Token") or resp.headers.get(
                "X-Updated-CSRF-Token") or self.csrf
            raw = resp.read()
        out = json.loads(raw) if raw else {}
        return out.get("data", out) if isinstance(out, dict) else out


def read_tsv(path):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            mac, ip, name = line.split("\t")[:3]
            rows.append((mac.strip().lower(), ip.strip(), name.strip()))
    return rows


def cmd_health(u):
    for sub in u.call("GET", NET + "/stat/health"):
        if sub.get("subsystem") in ("wan", "www"):
            print(sub.get("subsystem"), sub.get("status"),
                  sub.get("wan_ip", ""), sub.get("isp_name", ""),
                  "latency", sub.get("latency", ""))


def cmd_clients(u):
    for c in sorted(u.call("GET", NET + "/stat/sta"),
                    key=lambda c: tuple(int(x) for x in c.get("ip", "0.0.0.0").split("."))):
        print(f"{c.get('ip', '-'):15} {c['mac']}  {'wired' if c.get('is_wired') else 'wifi '}  "
              f"{'fixed' if c.get('use_fixedip') else '     '}  "
              f"{c.get('name') or c.get('hostname') or ''}")


def cmd_fixed(u, path, apply):
    rows = read_tsv(path)
    nets = u.call("GET", NET + "/rest/networkconf")
    users = {x["mac"].lower(): x for x in u.call("GET", NET + "/rest/user")}
    for mac, ip, name in rows:
        prefix = ip.rsplit(".", 1)[0] + "."
        net = next((n for n in nets if n.get("ip_subnet", "").startswith(prefix)), None)
        if not net:
            sys.exit(f"no network on the gateway holds {ip}")
        want = {"name": name, "use_fixedip": True, "fixed_ip": ip, "network_id": net["_id"]}
        cur = users.get(mac)
        if cur and all(cur.get(k) == v for k, v in want.items()):
            print(f"ok      {ip:15} {mac}  {name}")
            continue
        action = "update " if cur else "create "
        print(f"{action} {ip:15} {mac}  {name}")
        if apply:
            if cur:
                u.call("PUT", f"{NET}/rest/user/{cur['_id']}", want)
            else:
                u.call("POST", NET + "/rest/user", dict(want, mac=mac))
    if not apply:
        print("(dry run: add --apply to write)")


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in ("health", "clients", "fixed"):
        sys.exit(__doc__)
    u = UniFi(sys.argv[1].lower())
    if sys.argv[2] == "health":
        cmd_health(u)
    elif sys.argv[2] == "clients":
        cmd_clients(u)
    else:
        cmd_fixed(u, sys.argv[3], "--apply" in sys.argv)


if __name__ == "__main__":
    main()
