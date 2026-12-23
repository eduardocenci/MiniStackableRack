"""Daikin Reiri for Home local protocol: framing and crypto, no I/O, no Home Assistant.

Decoded on 2026-12-23 from the controller's own web app (http://<reiri>/,
static/js/main.*.chunk.js) and verified live on the bg controller (H01, fw 1.8.1).

Transport: WebSocket ws://<host>:52001/ (text frames, JSON).

Every frame is a JSON list [param1, param2, [command, data?]]:
  * param1 "enc"  -> data is the hex of AES-128-CBC(JSON(data)), PKCS#7 padded,
                     key = IV = the 16-byte session "common_key"
  * param1 null   -> data is plain JSON (or absent)

Session:
  1. client -> [null, null, ["sys_info", <client RSA public key, PKCS#1 PEM>]]
  2. ctrl   -> [null, null, ["sys_info", {common_key: b64(RSA-OAEP-SHA1(key)),
                                          model, ver, macaddr, name, ssc, url, ...}]]
  3. client -> ["enc", null, ["login", enc({name, passwd, uuid})]]
     ctrl   -> ["enc", null, ["login", enc({result: "OK", class: "Admin", ...})]]
  4. client -> [null, null, ["mplist"]]           (all points, full state)
     client -> ["enc", null, ["op", enc({<point_id>: {<key>: <value>, ...}})]]
     ctrl   -> [.., ["cos", {<point_id>: {<changed key>: <value>}}]]   (push, unasked)

Point keys used (indoor unit, type "Ac"): stat "on"/"off", mode "C"/"H"/"F"
(also "D" dry, "A" auto when mode_cap has them), csp/hsp (cool/heat setpoint,
C), temp (room, C), thermo "on"/"off", comm_stat bool, filter/defrost "on"/"off",
mode_cap {"C":bool,...}, csp_range/hsp_range [min,max], sp_step.
"""
from __future__ import annotations

import base64
import json

from cryptography.hazmat.primitives import hashes, padding as sympad, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PORT = 52001


class ReiriSession:
    """Holds the client RSA key pair and the AES session key."""

    def __init__(self, key_size: int = 1024) -> None:
        self._priv = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
        self.common_key: bytes | None = None

    @property
    def public_pem(self) -> str:
        return self._priv.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.PKCS1
        ).decode()

    # --- frames ---------------------------------------------------------------
    def sys_info_frame(self) -> str:
        return frame("sys_info", self.public_pem)

    def accept_sys_info(self, info: dict) -> None:
        ct = base64.b64decode(info["common_key"])
        self.common_key = self._priv.decrypt(
            ct, padding.OAEP(padding.MGF1(hashes.SHA1()), hashes.SHA1(), None)
        )

    def login_frame(self, user: str, password: str, uuid: str) -> str:
        return self.enc_frame("login", {"name": user, "passwd": password, "uuid": uuid})

    def op_frame(self, changes: dict) -> str:
        """changes = {point_id: {key: value}}."""
        return self.enc_frame("op", changes)

    def enc_frame(self, command: str, data) -> str:
        return json.dumps(["enc", None, [command, self.encrypt(data)]], separators=(",", ":"))

    def parse(self, text: str) -> tuple[str, object]:
        """Return (command, data) of an incoming frame, decrypted when needed."""
        msg = json.loads(text)
        body = msg[2]
        command = body[0]
        data = body[1] if len(body) > 1 else None
        if msg[0] == "enc" and isinstance(data, str):
            data = self.decrypt(data)
        return command, data

    # --- AES ------------------------------------------------------------------
    def _cipher(self) -> Cipher:
        if self.common_key is None:
            raise RuntimeError("no session key yet (sys_info not done)")
        return Cipher(algorithms.AES(self.common_key), modes.CBC(self.common_key))

    def encrypt(self, data) -> str:
        p = sympad.PKCS7(128).padder()
        raw = p.update(json.dumps(data, separators=(",", ":")).encode()) + p.finalize()
        e = self._cipher().encryptor()
        return (e.update(raw) + e.finalize()).hex()

    def decrypt(self, hexdata: str):
        d = self._cipher().decryptor()
        raw = d.update(bytes.fromhex(hexdata)) + d.finalize()
        u = sympad.PKCS7(128).unpadder()
        return json.loads(u.update(raw) + u.finalize())


def frame(command: str, data=None) -> str:
    body = [command] if data is None else [command, data]
    return json.dumps([None, None, body], separators=(",", ":"))
