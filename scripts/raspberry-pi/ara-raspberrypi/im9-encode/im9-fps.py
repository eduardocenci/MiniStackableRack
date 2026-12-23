#!/usr/bin/env python3
"""Set FPS / GOP of EVERY stream of an iM9 — both lenses (channels 0 = PT, 1 = fixed), main and
sub, all profiles. Rate control and bitrate are left as they are. ONE login per run. Backup of
the whole Encode table in ~/im9-encode/encode-<ip>-antes-<ts>.json before writing; read back after.

usage: im9-fps.py set <ip> <fps> <gop>
       im9-fps.py restore <ip> <backup.json>      (writes a backup of the Encode table back)
"""
import importlib.util, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("enc", os.path.join(HERE, "im9-encode.py"))
enc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(enc)
LENS = {0: "PT", 1: "fixa"}


def show(table):
    for ch in LENS:
        for fmt in ("MainFormat", "ExtraFormat"):
            for i, f in enumerate(table[ch][fmt]):
                v = f["Video"]
                print("%-4s %s[%d] %s %sx%s %sfps GOP=%s %s %skbps" % (
                    LENS[ch], fmt, i, v.get("Compression"), v.get("Width"), v.get("Height"),
                    v.get("FPS"), v.get("GOP"), v.get("BitRateControl"), v.get("BitRate")))


def main():
    mode, ip = sys.argv[1], sys.argv[2]
    if mode == "set":
        fps, gop = int(sys.argv[3]), int(sys.argv[4])
        assert 1 <= fps <= 15 and 1 <= gop <= 300
    elif mode == "restore":
        novo = json.load(open(sys.argv[3]))
    else:
        sys.exit(__doc__)
    c = enc.Cam(ip)
    c.login()
    try:
        table = c.get("Encode")
        bk = os.path.join(HERE, "encode-%s-antes-%s.json" % (ip, time.strftime("%Y%m%d-%H%M%S")))
        json.dump(table, open(bk, "w"), indent=1)
        print("backup:", bk)
        if mode == "set":
            for ch in LENS:
                for fmt in ("MainFormat", "ExtraFormat"):
                    for f in table[ch][fmt]:
                        f["Video"].update({"FPS": fps, "GOP": gop})
        else:
            table = novo
        r = c.call("configManager.setConfig", {"name": "Encode", "table": table, "options": []})
        print("setConfig:", json.dumps({k: r.get(k) for k in ("result", "error", "params")}))
        show(c.get("Encode"))
    finally:
        try:
            c.call("global.logout")
        except Exception:
            pass


if __name__ == "__main__":
    main()
