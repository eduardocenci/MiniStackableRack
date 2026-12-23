#!/usr/bin/env python3
"""Second read-only round on ONE camera (one login): alternative names for log, events,
media-file search and caps. usage: explora2.py <ip>"""
import datetime, importlib.util, json, os, sys, urllib.request

spec = importlib.util.spec_from_file_location("im9", os.path.expanduser("~/im9-encode/im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)
ip = sys.argv[1]
c = im9.Cam(ip); c.login()
R = {}


def call(m, p=None, obj=None, key=None):
    c.id += 1
    b = {"method": m, "params": p or {}, "id": c.id, "session": c.sid}
    if obj is not None:
        b["object"] = obj
    try:
        req = urllib.request.Request("http://%s/RPC2" % ip, json.dumps(b).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as x:
            r = json.loads(x.read())
    except Exception as e:  # noqa
        r = {"erro": repr(e)}
    R[key or m] = r
    print("%-45s %-5s %s" % (key or m, r.get("result"), json.dumps(r, ensure_ascii=False)[:200]))
    return r


now = call("global.getCurrentTime")["params"]["time"]
t1 = datetime.datetime.strptime(now, "%Y-%m-%d %H:%M:%S")
t0 = (t1 - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
call("system.getCaps")
call("system.multiSec")
cond = {"condition": {"StartTime": t0, "EndTime": now, "Translate": True, "Order": "Descent", "Types": ""}}
for m in ("log.startFind", "Log.startFind", "logManager.startFind"):
    call(m, cond)
for m in ("log.instance", "Log.factory.instance", "LogManager.factory.instance", "logManager.factory.instance"):
    call(m)
for m in ("eventManager.factory.instance", "eventManager.getEventIndexes", "eventManager.getCaps"):
    call(m, {"code": "VideoMotion"} if m.endswith("Indexes") else None)
call("eventManager.attach", {"codes": ["All"]}, key="eventManager.attach")
call("eventManager.detach", {"codes": ["All"]}, key="eventManager.detach")
for m in ("encode.getConfigCaps", "encode.getCaps", "devVideoEncode.factory.instance",
          "devVideoInput.factory.instance", "magicBox.getUptime", "magicBox.getMachineName",
          "magicBox.getSerialNo", "magicBox.getProductDefinition", "netApp.getNetDataStat",
          "PerformanceMonitor.getInfo", "recordManager.getState", "storage.getDeviceNames"):
    call(m, {"channel": 1} if m.startswith("encode") else None)
# SD files of the last 2 h, channel 1 (fixed) and 0 (PT)
for ch in (1, 0):
    f = call("mediaFileFind.factory.create", key="mff.create.%d" % ch)
    obj = f.get("result")
    if obj:
        q = {"condition": {"Channel": ch, "StartTime": t0, "EndTime": now, "Types": ["dav"],
                           "VideoStream": "Main", "Flags": None, "Events": None}}
        call("mediaFileFind.findFile", q, obj, "mff.findFile.%d" % ch)
        call("mediaFileFind.findNextFile", {"count": 100}, obj, "mff.next.%d" % ch)
        call("mediaFileFind.close", None, obj, "mff.close.%d" % ch)
        call("mediaFileFind.destroy", None, obj, "mff.destroy.%d" % ch)
call("global.logout")
json.dump(R, open(os.path.expanduser("~/im9-sonda/explora2-%s.json" % ip), "w"), indent=1, ensure_ascii=False)
