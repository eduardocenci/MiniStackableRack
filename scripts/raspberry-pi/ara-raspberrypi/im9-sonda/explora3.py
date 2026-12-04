#!/usr/bin/env python3
"""Read-only: does RPC2 event notification flow over /SubscribeNotify.cgi? (one login)"""
import importlib.util, json, os, socket, sys, time, urllib.request

spec = importlib.util.spec_from_file_location("im9", os.path.expanduser("~/im9-encode/im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)
ip = sys.argv[1]
c = im9.Cam(ip); c.login()
print("attach", c.call("eventManager.attach", {"codes": ["All"]}))
s = socket.create_connection((ip, 80), timeout=5)
s.sendall(("GET /SubscribeNotify.cgi?sessionId=%s HTTP/1.1\r\nHost: %s\r\nConnection: keep-alive\r\n\r\n"
           % (c.sid, ip)).encode())
t0 = time.time(); buf = b""
s.settimeout(2)
while time.time() - t0 < 40:
    try:
        d = s.recv(65536)
        if not d:
            print("closed"); break
        buf += d
        print("+%.1fs %d bytes: %r" % (time.time() - t0, len(d), d[:400]))
    except socket.timeout:
        pass
s.close()
c.call("eventManager.detach", {"codes": ["All"]})
c.call("global.logout")
