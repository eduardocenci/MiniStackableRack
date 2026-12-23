#!/usr/bin/env python3
"""One-shot read of what an iM9 exposes over RPC2 (ONE login per camera, read-only).

usage: explora.py <ip> [<ip> ...]   -> ~/im9-sonda/explora-<ip>.json + a short summary
"""
import datetime, importlib.util, json, os, sys

spec = importlib.util.spec_from_file_location("im9", os.path.expanduser("~/im9-encode/im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)
OUT = os.path.expanduser("~/im9-sonda")


def safe(c, method, params=None):
    try:
        return c.call(method, params)
    except Exception as e:  # noqa
        return {"erro": repr(e)}


def explora(ip):
    c = im9.Cam(ip)
    c.login()
    r = {}
    for m in ("system.listMethod", "system.listService", "global.getCurrentTime",
              "magicBox.getUpTime", "magicBox.getMemoryInfo", "magicBox.getProcessInfo",
              "magicBox.getDeviceType", "magicBox.getHardwareVersion", "magicBox.getSoftwareVersion",
              "magicBox.getSystemInfo", "netApp.getNetInterfaces", "userManager.getActiveUserInfoAll",
              "storage.getDeviceAllInfo", "Nat.getTurnStatus", "WlanManager.getSTAInfo"):
        r[m] = safe(c, m)
    r["magicBox.getCPUUsage"] = safe(c, "magicBox.getCPUUsage", {"index": 0})
    for n in ("Record", "RecordMode", "StorageGlobal", "MediaGlobal", "NetAbort", "RTSP",
              "T2UServer", "VSP_PaaS", "Nat", "AutoMaintain"):
        r["cfg." + n] = safe(c, "configManager.getConfig", {"name": n})
    ifs = ((r["netApp.getNetInterfaces"].get("params") or {}).get("netInterface") or [])
    for i in ifs:
        n = i.get("Name")
        if n:
            r["netApp.getNetDataStat." + n] = safe(c, "netApp.getNetDataStat", {"Name": n})
    # camera log, last 3 h
    now = ((r["global.getCurrentTime"].get("params") or {}).get("time"))
    if now:
        t1 = datetime.datetime.strptime(now, "%Y-%m-%d %H:%M:%S")
        t0 = t1 - datetime.timedelta(hours=3)
        inst = safe(c, "log.factory.instance")
        r["log.factory.instance"] = inst
        obj = inst.get("result")
        if obj:
            cond = {"condition": {"StartTime": t0.strftime("%Y-%m-%d %H:%M:%S"), "EndTime": now,
                                  "Translate": True, "Order": "Descent", "Types": ""}}
            c.id += 1
            sf = c.call("log.startFind", dict(cond))  # object passed at top level below
            r["log.startFind(no obj)"] = sf
            body_obj = {"object": obj}
            def callo(m, p=None):
                c.id += 1
                body = {"method": m, "params": p or {}, "id": c.id, "session": c.sid, "object": obj}
                import urllib.request
                req = urllib.request.Request("http://%s/RPC2" % ip, json.dumps(body).encode(),
                                             {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=10) as x:
                    return json.loads(x.read())
            try:
                sf = callo("log.startFind", cond); r["log.startFind"] = sf
                tok = (sf.get("params") or {}).get("token")
                if tok is not None:
                    r["log.getCount"] = callo("log.getCount", {"token": tok})
                    r["log.doSeekFind"] = callo("log.doSeekFind", {"token": tok, "offset": 0, "count": 100})
                    r["log.stopFind"] = callo("log.stopFind", {"token": tok})
                callo("log.destroy")
            except Exception as e:  # noqa
                r["log.erro"] = repr(e)
    safe(c, "global.logout")
    os.makedirs(OUT, exist_ok=True)
    json.dump(r, open(os.path.join(OUT, "explora-%s.json" % ip), "w"), indent=1, ensure_ascii=False)
    print("=== %s" % ip)
    for k, v in r.items():
        s = json.dumps(v, ensure_ascii=False)
        ok = v.get("result") if isinstance(v, dict) else None
        print("%-40s %-5s %s" % (k, ok, s[:160]))


for ip in sys.argv[1:]:
    explora(ip)
