"""Accept the HA Marketplace (ex-HACS) first-run warning for the API token's user.

usage: python scripts/ha_marketplace_accept.py <site> [<site> ...]

Since HA 2026.11 HACS is the built-in `marketplace` integration. update.install / downloads refuse with
"Open the Marketplace and read the warning first..." until the CALLING user has accepted a one-time
warning (community items are not reviewed by the HA project and can control everything in HA).
Standing rule (Eduardo, 2026-12-05): always accept it, without asking — but read each item's own docs and
release notes before installing or updating it. This sends the same websocket call as the UI's
"I understand the risks and agree" button: {"type": "marketplace/warning/accept"} (admin only).
Accepted for Eduardo's user on bnu, bg, mia on 2026-12-05.
"""
import json, os, sys
from websockets.sync.client import connect

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import devtool  # noqa: E402

for site in sys.argv[1:] or sys.exit(__doc__):
    token = devtool.ENV[f"{site.upper()}_HA_TOKEN"]
    base = devtool.ENV[f"{site.upper()}_HA_URL"].rstrip("/").replace("http://", "ws://").replace("https://", "wss://")
    with connect(f"{base}/api/websocket", open_timeout=20) as ws:
        assert json.loads(ws.recv())["type"] == "auth_required"
        ws.send(json.dumps({"type": "auth", "access_token": token}))
        assert json.loads(ws.recv())["type"] == "auth_ok", f"{site}: auth failed"
        ws.send(json.dumps({"id": 1, "type": "auth/current_user"}))
        user = json.loads(ws.recv(timeout=30)).get("result", {})
        ws.send(json.dumps({"id": 2, "type": "marketplace/warning/accept"}))
        r = json.loads(ws.recv(timeout=30))
        print(f"{site}: user {user.get('name')} (admin={user.get('is_admin')}) -> "
              f"{'accepted' if r.get('success') else r.get('error')}")
