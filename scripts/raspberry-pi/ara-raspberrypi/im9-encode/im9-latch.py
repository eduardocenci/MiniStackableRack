#!/usr/bin/env python3
"""Read / set the RecordLatch (seconds the camera keeps recording after an event ends) of every
event handler that records, on ONE iM9 (one login). Backup of the tables before any change.

usage: im9-latch.py get <ip>
       im9-latch.py set <ip> <seconds 10-300>
"""
import importlib.util, json, os, sys, time

spec = importlib.util.spec_from_file_location("im9", os.path.join(os.path.dirname(os.path.abspath(__file__)), "im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)
TABELAS = ("MotionDetect", "SmartMotionDetect")


def mostra(nome, t):
    for i, c in enumerate(t or []):
        h = c.get("EventHandler") or {}
        print("%s[%d] Enable=%s RecordEnable=%s RecordChannels=%s RecordLatch=%s SnapshotEnable=%s"
              % (nome, i, c.get("Enable"), h.get("RecordEnable"), h.get("RecordChannels"),
                 h.get("RecordLatch"), h.get("SnapshotEnable")))


mode, ip = sys.argv[1], sys.argv[2]
c = im9.Cam(ip); c.login()
tabs = {n: c.get(n) for n in TABELAS}
for n, t in tabs.items():
    mostra(n, t)
if mode == "set":
    seg = int(sys.argv[3]); assert 10 <= seg <= 300
    bk = os.path.expanduser("~/im9-encode/latch-%s-antes-%s.json" % (ip, time.strftime("%Y%m%d-%H%M%S")))
    json.dump(tabs, open(bk, "w"), indent=1)
    print("backup:", bk)
    for n, t in tabs.items():
        mudou = False
        for cfg in t or []:
            h = cfg.get("EventHandler") or {}
            if "RecordLatch" in h:
                h["RecordLatch"] = seg; mudou = True
        if mudou:
            r = c.call("configManager.setConfig", {"name": n, "table": t, "options": []})
            print("setConfig", n, json.dumps(r)[:200])
    print("-- read back")
    for n in TABELAS:
        mostra(n, c.get(n))
c.call("global.logout")
