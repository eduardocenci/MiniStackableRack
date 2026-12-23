#!/usr/bin/env python3
"""Read-only, ONE login: event handlers + push-related tables of an iM9; saves a dump."""
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("im9", os.path.expanduser("~/im9-encode/im9-encode.py"))
im9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(im9)
ip = sys.argv[1]
c = im9.Cam(ip); c.login()
out = {}
for n in ("MotionDetect", "SmartMotionDetect", "MobilePushNotification", "PushNotification",
          "MobilePushNotificationCfg", "PushNotificationCfg", "NetAbort", "LoginFailureAlarm",
          "StorageFailure", "StorageNotExist", "StorageLowSpace", "MediaGlobal", "Snap", "ExAlarm"):
    try:
        out[n] = c.get(n)
    except Exception as e:
        out[n] = "ERRO %s" % e
c.call("global.logout")
p = os.path.expanduser("~/im9-encode/push-%s-%s.json" % (ip, time.strftime("%Y%m%d-%H%M%S")))
json.dump(out, open(p, "w"), indent=1)
print(p)
for n, v in out.items():
    print("==", n, json.dumps(v, ensure_ascii=False)[:600])
