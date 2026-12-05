#!/usr/bin/env python3
"""Read / set MediaGlobal.SnapFormatAs (stream the event snapshot is taken from) on ONE iM9, one login.
Backup of MediaGlobal before any change.

usage: im9-snapfmt.py get <ip>
       im9-snapfmt.py set <ip> MainFormat|ExtraFormat
"""
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("im9", os.path.join(os.path.dirname(os.path.abspath(__file__)), "im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)
mode, ip = sys.argv[1], sys.argv[2]
c = im9.Cam(ip); c.login()
mg = c.get("MediaGlobal")
print("antes:", json.dumps(mg))
if mode == "set":
    alvo = sys.argv[3]; assert alvo in ("MainFormat", "ExtraFormat")
    bk = os.path.expanduser("~/im9-encode/mediaglobal-%s-antes-%s.json" % (ip, time.strftime("%Y%m%d-%H%M%S")))
    json.dump(mg, open(bk, "w"), indent=1); print("backup:", bk)
    mg["SnapFormatAs"] = alvo
    r = c.call("configManager.setConfig", {"name": "MediaGlobal", "table": mg, "options": []})
    print("setConfig", json.dumps(r)[:200])
    print("depois:", json.dumps(c.get("MediaGlobal")))
c.call("global.logout")
