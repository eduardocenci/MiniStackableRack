"""Unit tests for the Reiri protocol layer (no network, no Home Assistant)."""
import base64
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

# protocol.py has no Home Assistant imports; load it without the package __init__
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "custom_components" / "reiri"))
from protocol import ReiriSession, frame  # noqa: E402


def _controller_sys_info(session, key):
    """What the controller does: RSA-OAEP-SHA1 the AES key to the client's public key."""
    pub = serialization.load_pem_public_key(session.public_pem.encode())
    ct = pub.encrypt(key, padding.OAEP(padding.MGF1(hashes.SHA1()), hashes.SHA1(), None))
    return {"common_key": base64.b64encode(ct).decode(), "model": "H01", "ver": "1.8.1"}


def test_sys_info_frame_carries_pkcs1_pem():
    s = ReiriSession()
    msg = json.loads(s.sys_info_frame())
    assert msg[0] is None and msg[2][0] == "sys_info"
    assert msg[2][1].startswith("-----BEGIN RSA PUBLIC KEY-----")


def test_key_exchange_and_enc_roundtrip():
    s = ReiriSession()
    key = os.urandom(16)
    s.accept_sys_info(_controller_sys_info(s, key))
    assert s.common_key == key
    login = json.loads(s.login_frame("u", "p", "id"))
    assert login[0] == "enc" and login[2][0] == "login"
    assert s.decrypt(login[2][1]) == {"name": "u", "passwd": "p", "uuid": "id"}
    # an incoming encrypted frame parses back to plain data
    incoming = json.dumps(["enc", None, ["op", s.encrypt({"result": "OK"})]])
    assert s.parse(incoming) == ("op", {"result": "OK"})


def test_op_frame_shape():
    s = ReiriSession()
    s.accept_sys_info(_controller_sys_info(s, os.urandom(16)))
    op = json.loads(s.op_frame({"dcpa1:1-00001": {"stat": "off"}}))
    assert op[2][0] == "op"
    assert s.decrypt(op[2][1]) == {"dcpa1:1-00001": {"stat": "off"}}


def test_plain_frames():
    assert frame("mplist") == '[null,null,["mplist"]]'
    s = ReiriSession()
    assert s.parse('[null,null,["cos",{"p":{"temp":22.7}}]]') == ("cos", {"p": {"temp": 22.7}})
