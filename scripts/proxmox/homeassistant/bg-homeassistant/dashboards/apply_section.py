"""Upsert one section of a storage-mode dashboard on bg HA from a yaml file.

usage: python scripts/proxmox/homeassistant/bg-homeassistant/dashboards/apply_section.py <file.yaml> [--dry-run]

The yaml holds `url_path`, `view` (view title) and `section`. The section is matched by the
text of its first `heading` card: replaced in place if it exists, else inserted first.
Every other section, badge and view is left as it is. A backup of the whole dashboard is
written next to this script (`.backup-<url_path>-<timestamp>.json`, gitignored by name).
"""
import json
import sys
import time
from pathlib import Path

import yaml
from websockets.sync.client import connect

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))  # scripts/
import devtool  # noqa: E402


def heading(section):
    for c in section.get("cards") or []:
        if c.get("type") == "heading":
            return c.get("heading")
    return None


def main():
    path = Path(sys.argv[1])
    dry = "--dry-run" in sys.argv
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    token = devtool.ENV["BG_HA_TOKEN"]
    base = devtool.ENV["BG_HA_URL"].rstrip("/").replace("http://", "ws://").replace("https://", "wss://")
    n = 0

    def call(ws, msg):
        nonlocal n
        n += 1
        msg["id"] = n
        ws.send(json.dumps(msg))
        while True:
            r = json.loads(ws.recv(timeout=60))
            if r.get("id") == n:
                if not r.get("success"):
                    sys.exit(f"{msg['type']} failed: {r.get('error')}")
                return r.get("result")

    with connect(f"{base}/api/websocket", open_timeout=20, max_size=None) as ws:
        ws.recv()
        ws.send(json.dumps({"type": "auth", "access_token": token}))
        assert json.loads(ws.recv())["type"] == "auth_ok"
        cfg = call(ws, {"type": "lovelace/config", "url_path": spec["url_path"]})
        backup = HERE / f".backup-{spec['url_path']}-{time.strftime('%Y%m%d%H%M%S')}.json"
        backup.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        view = next(v for v in cfg["views"] if v.get("title") == spec["view"])
        sections = view.setdefault("sections", [])
        want = heading(spec["section"])
        idx = next((i for i, s in enumerate(sections) if heading(s) == want), None)
        if idx is None:
            sections.insert(0, spec["section"])
            print(f"insert section '{want}' first in view '{spec['view']}'")
        else:
            sections[idx] = spec["section"]
            print(f"replace section '{want}' (position {idx}) in view '{spec['view']}'")
        print(f"backup: {backup.name}")
        if dry:
            print("dry run: nothing saved")
            return
        call(ws, {"type": "lovelace/config/save", "url_path": spec["url_path"], "config": cfg})
        print("saved")


if __name__ == "__main__":
    main()
