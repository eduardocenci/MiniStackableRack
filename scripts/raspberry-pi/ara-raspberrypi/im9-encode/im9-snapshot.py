#!/usr/bin/env python3
"""Read / set the event snapshot (EventHandler.SnapshotEnable) of every MotionDetect handler of ONE
iM9 (one login). Human events (SmartMotionDetect) act through the MotionDetect handler on this
firmware. Backup of the table before any change.

usage: im9-snapshot.py get <ip>
       im9-snapshot.py set <ip> on|off
"""
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("im9", os.path.join(os.path.dirname(os.path.abspath(__file__)), "im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)


def mostra(t):
    for i, cfg in enumerate(t or []):
        h = cfg.get("EventHandler") or {}
        print("MotionDetect[%d] SnapshotEnable=%s SnapshotChannels=%s SnapshotTimes=%s"
              % (i, h.get("SnapshotEnable"), h.get("SnapshotChannels"), h.get("SnapshotTimes")))


mode, ip = sys.argv[1], sys.argv[2]
c = im9.Cam(ip); c.login()
t = c.get("MotionDetect")
mostra(t)
if mode == "set":
    val = {"on": True, "off": False}[sys.argv[3]]
    bk = os.path.expanduser("~/im9-encode/snapshot-%s-antes-%s.json" % (ip, time.strftime("%Y%m%d-%H%M%S")))
    json.dump(t, open(bk, "w"), indent=1); print("backup:", bk)
    for cfg in t:
        h = cfg.get("EventHandler") or {}
        if "SnapshotEnable" in h:
            h["SnapshotEnable"] = val
    r = c.call("configManager.setConfig", {"name": "MotionDetect", "table": t, "options": []})
    print("setConfig", json.dumps(r)[:200])
    print("-- read back"); mostra(c.get("MotionDetect"))
c.call("global.logout")
