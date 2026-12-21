#!/usr/bin/env python3
"""Minimal NUT network client for rack-power: read every variable of the mia
nobreak (CyberPower CP1000PFCLCD) from the nut-upsd container of this Pi, and send
the ONE instant command rack-power needs at the end of an outage:
`shutdown.return` (cut the output after ups.delay.shutdown, bring it back
ups.delay.start after the grid returns).

The command needs the `rackpower` account of nut-upsd/upsd.users, which is
allowed `shutdown.return` and `shutdown.stop` only (password in rack-power.env,
not in git). Reading needs no login.

    python3 nut.py [ups@127.0.0.1:3493]        # dump the variables
Stdlib only.
"""
import socket
import sys


class NutError(Exception):
    pass


def split_dev(dev):
    """'ups@host:port' → (ups, host, port)."""
    name, _, rest = dev.partition("@")
    host, _, port = (rest or "127.0.0.1").partition(":")
    return name or "ups", host or "127.0.0.1", int(port or 3493)


class _Conn:
    def __init__(self, host, port, timeout):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.f = self.s.makefile("rb")

    def send(self, line):
        self.s.sendall((line + "\n").encode())

    def line(self):
        raw = self.f.readline()
        if not raw:
            raise NutError("connection closed by upsd")
        return raw.decode("utf-8", "replace").rstrip("\r\n")

    def ok(self, line):
        self.send(line)
        r = self.line()
        if not r.startswith("OK"):
            raise NutError(f"{line.split()[0]}: {r}")
        return r

    def close(self):
        try:
            self.send("LOGOUT")
        except OSError:
            pass
        self.s.close()


def parse_list(lines, ups):
    out, done = {}, False
    for line in lines:
        if line.startswith("ERR"):
            raise NutError(line.strip())
        if line.startswith(f"END LIST VAR {ups}"):
            done = True
        elif line.startswith(f"VAR {ups} "):
            name, _, val = line[len(f"VAR {ups} "):].partition(" ")
            out[name] = val.strip().strip('"').replace('\\"', '"')
    if not done:
        raise NutError("truncated reply from upsd")
    return out


def list_vars(dev, timeout=4):
    ups, host, port = split_dev(dev)
    c = _Conn(host, port, timeout)
    try:
        c.send(f"LIST VAR {ups}")
        lines = []
        while True:
            ln = c.line()
            lines.append(ln)
            if ln.startswith("ERR") or ln.startswith("END LIST VAR"):
                break
        return parse_list(lines, ups)
    finally:
        c.close()


def instcmd(dev, user, password, cmd, timeout=6):
    """INSTCMD <ups> <cmd> as `user` → the server's OK line; raises NutError."""
    if not user or not password:
        raise NutError("no NUT account configured (NUT_USER / NUT_PASSWORD)")
    ups, host, port = split_dev(dev)
    c = _Conn(host, port, timeout)
    try:
        c.ok(f"USERNAME {user}")
        c.ok(f"PASSWORD {password}")
        return c.ok(f"INSTCMD {ups} {cmd}")
    finally:
        c.close()


def _f(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def reading(v):
    """The variables → the fields rack-power uses."""
    tokens = (v.get("ups.status") or "").split()
    load_pct = _f(v.get("ups.load"), 0.0)
    nominal = _f(v.get("ups.realpower.nominal"), 600.0)
    return {
        "status": " ".join(tokens),
        "ob": "OB" in tokens,
        "ol": "OL" in tokens,
        "lb": "LB" in tokens,
        "cal": "CAL" in tokens,
        "charge": _f(v.get("battery.charge")),
        "runtime": _f(v.get("battery.runtime")),
        "load_pct": load_pct,
        "load_w": round(load_pct * nominal / 100.0, 1),
        "input_v": _f(v.get("input.voltage"), 0.0),
        "output_v": _f(v.get("output.voltage")),
        "battery_v": _f(v.get("battery.voltage")),
        "delay_shutdown": _f(v.get("ups.delay.shutdown")),
        "delay_start": _f(v.get("ups.delay.start")),
    }


if __name__ == "__main__":
    for k, val in sorted(list_vars(sys.argv[1] if len(sys.argv) > 1 else "ups@127.0.0.1:3493").items()):
        print(f"{k}: {val}")
