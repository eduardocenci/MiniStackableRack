#!/usr/bin/env python3
"""Set FPS / GOP / rate control of the FIXED lens main (channel index 1) of an iM9, in ALL
main profiles (MainFormat[0..n] = normal / motion / alarm…), so an event can never switch the
encoder to a profile with other values. ONE login per run. Backup of the whole Encode table in
~/im9-encode/encode-<ip>-antes-<ts>.json before writing; read back after.

usage: im9-fixa-video.py get <ip>
       im9-fixa-video.py set <ip> <fps> <gop> <VBR|CBR>
revert (experiment 12): im9-fixa-video.py set 192.168.1.56 15 60 VBR
"""
import importlib.util, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("enc", os.path.join(HERE, "im9-encode.py"))
enc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(enc)
CH = 1  # fixed lens


def show(table):
    for i, f in enumerate(table[CH]["MainFormat"]):
        v = f.get("Video", {})
        print("MainFormat[%d] %s %sx%s %sfps GOP=%s %s %skbps" % (
            i, v.get("Compression"), v.get("Width"), v.get("Height"), v.get("FPS"), v.get("GOP"),
            v.get("BitRateControl"), v.get("BitRate")))


def main():
    mode, ip = sys.argv[1], sys.argv[2]
    c = enc.Cam(ip)
    c.login()
    try:
        table = c.get("Encode")
        if mode == "get":
            show(table)
            return
        fps, gop, rc = int(sys.argv[3]), int(sys.argv[4]), sys.argv[5].upper()
        assert rc in ("VBR", "CBR") and 1 <= fps <= 15 and 1 <= gop <= 300
        bk = os.path.join(HERE, "encode-%s-antes-%s.json" % (ip, time.strftime("%Y%m%d-%H%M%S")))
        json.dump(table, open(bk, "w"), indent=1)
        print("backup:", bk)
        for f in table[CH]["MainFormat"]:
            f["Video"].update({"FPS": fps, "GOP": gop, "BitRateControl": rc})
        r = c.call("configManager.setConfig", {"name": "Encode", "table": table, "options": []})
        print("setConfig:", json.dumps(r))
        show(c.get("Encode"))
    finally:
        try:
            c.call("global.logout")
        except Exception:
            pass


if __name__ == "__main__":
    main()
