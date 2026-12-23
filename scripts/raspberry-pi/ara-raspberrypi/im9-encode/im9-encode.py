#!/usr/bin/env python3
"""Read (and optionally set) the encode config of an iM9 over Dahua RPC2.

Credentials come from the relay's live mediamtx.yml (the ones that already work for RTSP),
so a login can never be a guess. ONE login per camera per run.

usage: im9-encode.py get <ip> [<ip> ...]
       im9-encode.py set <ip> <channel 0-based> <json patch for MainFormat[0].Video>
"""
import hashlib, json, re, sys, urllib.request

CFG = "/home/eduardocenci/canteiro-relay/mediamtx.yml"


def creds(ip):
    txt = open(CFG).read()
    m = re.search(r"rtsp://([^:/@]+):([^@]+)@" + re.escape(ip) + r"[:/]", txt)
    if not m:
        sys.exit("no credential for %s in %s" % (ip, CFG))
    from urllib.parse import unquote
    return unquote(m.group(1)), unquote(m.group(2))


class Cam:
    def __init__(self, ip):
        self.ip, self.id, self.sid = ip, 0, None

    def call(self, method, params=None, url="RPC2"):
        self.id += 1
        body = {"method": method, "params": params or {}, "id": self.id}
        if self.sid:
            body["session"] = self.sid
        req = urllib.request.Request("http://%s/%s" % (self.ip, url), json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def login(self):
        user, pw = creds(self.ip)
        r = self.call("global.login", {"userName": user, "password": "", "clientType": "Web3.0"},
                      "RPC2_Login")
        self.sid = r.get("session")
        p = r.get("params") or {}
        h1 = hashlib.md5(("%s:%s:%s" % (user, p["realm"], pw)).encode()).hexdigest().upper()
        h2 = hashlib.md5(("%s:%s:%s" % (user, p["random"], h1)).encode()).hexdigest().upper()
        r = self.call("global.login", {"userName": user, "password": h2, "clientType": "Web3.0",
                                       "authorityType": p.get("encryption", "Default"),
                                       "passwordType": p.get("encryption", "Default")}, "RPC2_Login")
        if not r.get("result"):
            sys.exit("LOGIN FAILED on %s: %s  (stop - do not retry)" % (self.ip, r))
        self.sid = r.get("session", self.sid)

    def get(self, name):
        r = self.call("configManager.getConfig", {"name": name})
        return r.get("params", {}).get("table") if r.get("result") else None


def resumo(enc):
    out = []
    for ch, c in enumerate(enc or []):
        for kind in ("MainFormat", "ExtraFormat"):
            f = (c.get(kind) or [{}])[0]
            v = f.get("Video", {})
            a = f.get("Audio", {})
            out.append("ch%d %-11s en=%s %s %sx%s %sfps GOP=%s %s %skbps prof=%s q=%s audio=%s/%s" % (
                ch, kind, f.get("VideoEnable"), v.get("Compression"), v.get("Width"), v.get("Height"),
                v.get("FPS"), v.get("GOP"), v.get("BitRateControl"), v.get("BitRate"), v.get("Profile"),
                v.get("Quality"), f.get("AudioEnable"), a.get("Compression")))
    return "\n".join(out)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "get":
        for ip in sys.argv[2:]:
            c = Cam(ip)
            c.login()
            mb = c.call("magicBox.getSoftwareVersion")
            print("=== %s fw=%s" % (ip, json.dumps(mb.get("params"))))
            enc = c.get("Encode")
            print(resumo(enc))
            for n in ("SmartEncode", "VideoEncodeROI", "VideoInMode", "VideoInOptions"):
                t = c.get(n)
                s = json.dumps(t)
                print("%s: %s" % (n, s[:600] + ("…" if len(s) > 600 else "")))
            json.dump(enc, open("/tmp/encode-%s.json" % ip, "w"), indent=1)
            c.call("global.logout")
    elif mode == "set":
        ip, ch, patch = sys.argv[2], int(sys.argv[3]), json.loads(sys.argv[4])
        c = Cam(ip)
        c.login()
        enc = c.get("Encode")
        json.dump(enc, open("/tmp/encode-%s-antes.json" % ip, "w"), indent=1)
        enc[ch]["MainFormat"][0]["Video"].update(patch)
        r = c.call("configManager.setConfig", {"name": "Encode", "table": enc, "options": []})
        print("setConfig:", json.dumps(r))
        print(resumo(c.get("Encode")))
        c.call("global.logout")
