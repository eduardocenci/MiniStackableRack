"""Reiri for Home local protocol probe (stdlib WebSocket + cryptography).

Usage: python3 probe.py HOST [USER PASS]   (USER/PASS may also come from env REIRI_LOGIN/REIRI_PW)
Without credentials: only the sys_info handshake (proves the RSA/AES layer).
Read-only: sends sys_info, login, mplist, group get_groups, interlock get_program. Never 'op'.
"""
import base64, json, os, socket, struct, sys

from cryptography.hazmat.primitives import hashes, padding as sympad, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


class WS:
    def __init__(self, host, port):
        self.s = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
               f"Origin: http://{host}\r\n\r\n")
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        head, self.rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise RuntimeError(head.decode(errors="replace"))

    def _read(self, n):
        while len(self.rest) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise EOFError
            self.rest += chunk
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def send(self, text):
        data = text.encode()
        hdr = bytes([0x81])
        n = len(data)
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        msg = b""
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            op = b1 & 0x0F
            if op == 8:
                raise EOFError("closed")
            if op == 9:  # ping -> ignore
                continue
            msg += payload
            if b1 & 0x80:
                return msg.decode()


def aes(key, data=None, hexdata=None):
    c = Cipher(algorithms.AES(key), modes.CBC(key))
    if data is not None:
        p = sympad.PKCS7(128).padder()
        raw = p.update(json.dumps(data, separators=(",", ":")).encode()) + p.finalize()
        e = c.encryptor()
        return (e.update(raw) + e.finalize()).hex()
    d = c.decryptor()
    raw = d.update(bytes.fromhex(hexdata)) + d.finalize()
    u = sympad.PKCS7(128).unpadder()
    return json.loads(u.update(raw) + u.finalize())


def main():
    host = sys.argv[1]
    user = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("REIRI_LOGIN")
    pw = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("REIRI_PW")
    priv = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pub = priv.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.PKCS1).decode()
    ws = WS(host, 52001)
    ws.send(json.dumps([None, None, ["sys_info", pub]]))
    msg = json.loads(ws.recv())
    info = msg[2][1]
    ck_b64 = info.get("common_key")
    print("sys_info keys:", sorted(info))
    print({k: v for k, v in info.items() if k not in ("common_key",)})
    ct = base64.b64decode(ck_b64)
    key = None
    for name, pad in (("oaep-sha1", padding.OAEP(padding.MGF1(hashes.SHA1()), hashes.SHA1(), None)),
                      ("pkcs1v15", padding.PKCS1v15())):
        try:
            key = priv.decrypt(ct, pad)
            print("common_key decrypted with", name, "len", len(key))
            break
        except Exception as exc:
            print(name, "failed:", type(exc).__name__)
    if key is None or not user:
        return
    ws.send(json.dumps(["enc", None, ["login", aes(key, {"name": user, "passwd": pw, "uuid": "ha-reiri-probe"})]]))

    def rx():
        m = json.loads(ws.recv())
        if m[0] == "enc":
            m[2][1] = aes(key, hexdata=m[2][1])
        return m

    def wait(cmd, tries=20):
        for _ in range(tries):
            m = rx()
            if m[2][0] == cmd:
                return m[2][1]
            print("  (other:", m[2][0], json.dumps(m[2][1])[:300], ")")

    r = wait("login")
    print("login ->", json.dumps({k: v for k, v in r.items()} if isinstance(r, dict) else r)[:1500])
    if not (isinstance(r, dict) and r.get("result") == "OK"):
        return
    ws.send(json.dumps(["enc", None, ["mplist"]]))
    print("mplist ->", json.dumps(wait("mplist"), ensure_ascii=False)[:6000])
    ws.send(json.dumps(["enc", None, ["group", aes(key, ["get_groups"])]]))
    print("group ->", json.dumps(wait("group"), ensure_ascii=False)[:3000])
    ws.send(json.dumps(["enc", None, ["interlock", aes(key, ["get_program"])]]))
    print("interlock ->", json.dumps(wait("interlock"), ensure_ascii=False)[:8000])


if __name__ == "__main__":
    main()
