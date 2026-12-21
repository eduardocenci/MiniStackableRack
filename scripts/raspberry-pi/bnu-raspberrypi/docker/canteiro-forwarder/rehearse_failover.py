#!/usr/bin/env python3
"""Failover rehearsal of haproxy.cfg with two fake Pis (README, "Rehearse").

Runs inside the network namespace of a throwaway haproxy container, where the two
tailnet IPs were replaced by 127.0.0.2 (principal) and 127.0.0.3 (reserva).
"""
import socket
import sys
import threading
import time

P, R = "127.0.0.2", "127.0.0.3"


class Fake:
    def __init__(self, ip, port, name, rtsp_status=b"200 OK"):
        self.name, self.status, self.conns, self.open = name, rtsp_status, [], True
        self.s = socket.create_server((ip, port))
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            if not self.open:
                c.close()
                return
            self.conns.append(c)
            threading.Thread(target=self.talk, args=(c,), daemon=True).start()

    def talk(self, c):
        try:
            while True:
                d = c.recv(4096)
                if not d:
                    break
                if d.startswith(b"WHO"):
                    c.sendall(self.name.encode())
                elif d.startswith(b"OPTIONS"):
                    c.sendall(b"RTSP/1.0 " + self.status + b"\r\nCSeq: 1\r\n\r\n")
                else:
                    c.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 0\r\n\r\n")
                    break
        except OSError:
            pass
        c.close()

    def stop(self):
        self.open = False
        self.s.shutdown(socket.SHUT_RDWR)
        self.s.close()
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def who(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as c:
            c.sendall(b"WHO")
            return c.recv(64).decode() or "nobody"
    except OSError:
        return "nobody"


def until(what, port, want, limit=30):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        got = who(port)
        if got == want:
            print(f"ok   {what}: {got}", flush=True)
            return
        time.sleep(0.2)
    print(f"FAIL {what}: wanted {want}, got {got}", flush=True)
    sys.exit(1)


for label, front, back in (("rtsp", 18554, 8554), ("netoverview", 15000, 5000)):
    until(f"{label}: both Pis down", front, "nobody")
    r = Fake(R, back, "reserva")
    until(f"{label}: only the standby up", front, "reserva")
    held = socket.create_connection(("127.0.0.1", front), timeout=30)
    held.sendall(b"WHO")
    assert held.recv(64) == b"reserva"
    p = Fake(P, back, "principal")
    until(f"{label}: main Pi back", front, "principal")
    try:
        left = held.recv(64)
    except ConnectionResetError:
        left = b""
    assert left == b"", "old connection stayed on the standby"
    print(f"ok   {label}: old connection moved off the standby")
    p.stop()
    until(f"{label}: main Pi lost", front, "reserva")
    if label == "rtsp":
        sick = Fake(P, back, "principal", rtsp_status=b"404 Not Found")
        time.sleep(4)                       # 4 check rounds of the rehearsal config
        assert who(front) == "reserva"
        print("ok   rtsp: main relay without the camera does not count as up")
        sick.stop()
    r.stop()
print("ALL OK")
