"""Create (if missing) and save a whole storage-mode dashboard on bg HA from a yaml file.

usage: python scripts/proxmox/homeassistant/bg-homeassistant/dashboards/apply_dashboard.py <file.yaml> [--dry-run]

The yaml holds `dashboard` (url_path, title, icon, show_in_sidebar, require_admin) and `config`
(the full Lovelace config: views, ...). The dashboard is created when no dashboard has that
url_path, then its whole config is replaced by `config`. Use this for dashboards that live
entirely in the repo; for a dashboard that is partly edited in the UI, use apply_section.py.
A backup of the previous config is written next to this script (`.backup-<url_path>-<ts>.json`).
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


def main():
    path = Path(sys.argv[1])
    dry = "--dry-run" in sys.argv
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    dash, config = spec["dashboard"], spec["config"]
    token = devtool.ENV["BG_HA_TOKEN"]
    base = devtool.ENV["BG_HA_URL"].rstrip("/").replace("http://", "ws://").replace("https://", "wss://")
    n = 0

    def call(ws, msg, ok_errors=()):
        nonlocal n
        n += 1
        msg["id"] = n
        ws.send(json.dumps(msg))
        while True:
            r = json.loads(ws.recv(timeout=60))
            if r.get("id") == n:
                if not r.get("success"):
                    if (r.get("error") or {}).get("code") in ok_errors:
                        return None
                    sys.exit(f"{msg['type']} failed: {r.get('error')}")
                return r.get("result")

    with connect(f"{base}/api/websocket", open_timeout=20, max_size=None) as ws:
        ws.recv()
        ws.send(json.dumps({"type": "auth", "access_token": token}))
        assert json.loads(ws.recv())["type"] == "auth_ok"
        existing = {d["url_path"]: d for d in call(ws, {"type": "lovelace/dashboards/list"})}
        if dash["url_path"] not in existing:
            print(f"create dashboard {dash['url_path']} ({dash['title']})")
            if dry:
                print("dry run: nothing saved")
                return
            call(ws, {"type": "lovelace/dashboards/create", "mode": "storage", **dash})
        else:
            old = call(ws, {"type": "lovelace/config", "url_path": dash["url_path"]}, ok_errors=("config_not_found",))
            backup = HERE / f".backup-{dash['url_path']}-{time.strftime('%Y%m%d%H%M%S')}.json"
            backup.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"backup: {backup.name}")
            d = existing[dash["url_path"]]
            changes = {k: v for k, v in dash.items() if k != "url_path" and d.get(k) != v}
            if changes and not dry:
                call(ws, {"type": "lovelace/dashboards/update", "dashboard_id": d["id"], **changes})
                print(f"dashboard settings updated: {changes}")
        if dry:
            print("dry run: nothing saved")
            return
        call(ws, {"type": "lovelace/config/save", "url_path": dash["url_path"], "config": config})
        print(f"saved {dash['url_path']}: {len(config.get('views', []))} view(s)")


if __name__ == "__main__":
    main()
