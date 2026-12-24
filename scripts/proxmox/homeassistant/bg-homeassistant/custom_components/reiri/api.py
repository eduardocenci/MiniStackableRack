"""Async client for the Reiri controller: one persistent WebSocket, pushed state."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

import aiohttp

from .protocol import PORT, ReiriSession, frame

_LOGGER = logging.getLogger(__name__)

CLIENT_UUID = "home-assistant-reiri"
REFRESH_S = 60           # mplist + interlock programs refresh (also a keepalive)
RECONNECT_S = (5, 10, 30, 60)


class ReiriError(Exception):
    """Connection or protocol failure."""


class ReiriAuthError(ReiriError):
    """Login refused."""


class ReiriClient:
    def __init__(self, http: aiohttp.ClientSession, host: str, user: str, password: str) -> None:
        self._http = http
        self.host = host
        self._user = user
        self._password = password
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._session: ReiriSession | None = None
        self._waiters: dict[str, asyncio.Future] = {}
        self._reader: asyncio.Task | None = None
        self._runner: asyncio.Task | None = None
        self._listeners: list[Callable[[], None]] = []
        self.points: dict[str, dict] = {}
        self.programs: dict[str, dict] = {}   # interlock programs (intertravamento)
        self._lock = asyncio.Lock()          # one request in flight: answers are matched by command
        self.sys_info: dict = {}
        self.login_info: dict = {}
        self.connected = False

    # --- public -----------------------------------------------------------------
    async def connect(self) -> None:
        """Open, key-exchange, log in, read all points. Raises on failure."""
        await self._close_ws()
        loop = asyncio.get_running_loop()
        # RSA key generation is CPU work: keep it off the event loop.
        self._session = await loop.run_in_executor(None, ReiriSession)
        try:
            self._ws = await self._http.ws_connect(
                f"ws://{self.host}:{PORT}/", origin=f"http://{self.host}",
                timeout=aiohttp.ClientWSTimeout(ws_close=10), heartbeat=None,
            )
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise ReiriError(f"cannot open ws://{self.host}:{PORT}: {exc}") from exc
        self._reader = asyncio.create_task(self._read_loop(), name="reiri-reader")
        info = await self._request("sys_info", self._session.sys_info_frame())
        self._session.accept_sys_info(info)
        self.sys_info = {k: v for k, v in info.items() if k != "common_key"}
        login = await self._request(
            "login", self._session.login_frame(self._user, self._password, CLIENT_UUID)
        )
        if not isinstance(login, dict) or login.get("result") != "OK":
            await self._close_ws()
            raise ReiriAuthError(f"login refused: {login!r}"[:200])
        self.login_info = {k: v for k, v in login.items() if k not in ("favorite",)}
        await self.refresh()
        self.connected = True
        self._notify()

    async def refresh(self) -> None:
        pts = await self._request("mplist", frame("mplist"))
        if isinstance(pts, dict):
            self.points = pts
        await self.refresh_programs(notify=False)
        self._notify()

    async def refresh_programs(self, notify: bool = True) -> None:
        res = await self._request("interlock", self._session.enc_frame("interlock", ["get_program"]))
        if isinstance(res, list) and len(res) > 1 and isinstance(res[1], dict):
            self.programs = res[1].get("program") or {}
        if notify:
            self._notify()

    async def modify_programs(self, programs: dict) -> object:
        """programs = {program_id: full program dict} (what the app sends)."""
        _LOGGER.debug("interlock modify %s", programs)
        res = await self._request("interlock",
                                  self._session.enc_frame("interlock", ["modify_program", programs]))
        await self.refresh_programs()
        return res

    async def enable_programs(self, enables: dict[str, bool]) -> object:
        """enables = {program_id: True|False}."""
        _LOGGER.debug("interlock enable %s", enables)
        res = await self._request("interlock", self._session.enc_frame(
            "interlock", ["enable", {pid: {"enable": on} for pid, on in enables.items()}]))
        await self.refresh_programs()
        return res

    async def operate(self, point_id: str, **changes) -> object:
        if not self._ws or self._ws.closed or not self._session:
            raise ReiriError("not connected")
        _LOGGER.debug("op %s %s", point_id, changes)
        res = await self._request("op", self._session.op_frame({point_id: changes}))
        # Optimistic: the controller confirms through a 'cos' push shortly after.
        self.points.setdefault(point_id, {}).update(changes)
        self._notify()
        return res

    def start(self) -> None:
        """Keep the connection alive in the background (after a first connect)."""
        if self._runner is None:
            self._runner = asyncio.create_task(self._run(), name="reiri-runner")

    async def stop(self) -> None:
        for t in (self._runner,):
            if t:
                t.cancel()
        self._runner = None
        await self._close_ws()

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    # --- internals --------------------------------------------------------------
    def _notify(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("listener failed")

    async def _request(self, command: str, text: str, timeout: float = 10) -> object:
        async with self._lock:
            if self._ws is None or self._ws.closed:
                raise ReiriError("not connected")
            fut = asyncio.get_running_loop().create_future()
            self._waiters[command] = fut
            await self._ws.send_str(text)
            try:
                return await asyncio.wait_for(fut, timeout)
            except asyncio.TimeoutError as exc:
                raise ReiriError(f"no answer to {command}") from exc
            finally:
                self._waiters.pop(command, None)

    async def _read_loop(self) -> None:
        ws = self._ws
        try:
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    if msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSE):
                        break
                    continue
                try:
                    command, data = self._session.parse(msg.data)
                except Exception:  # noqa: BLE001
                    _LOGGER.warning("unparsable frame: %.200s", msg.data)
                    continue
                if command == "cos" and isinstance(data, dict):
                    for pid, change in data.items():
                        if isinstance(change, dict):
                            self.points.setdefault(pid, {}).update(change)
                    self._notify()
                fut = self._waiters.get(command)
                if fut and not fut.done():
                    fut.set_result(data)
        finally:
            for fut in self._waiters.values():
                if not fut.done():
                    fut.set_exception(ReiriError("connection closed"))
            if ws is self._ws:
                self.connected = False
                self._notify()

    async def _run(self) -> None:
        attempt = 0
        while True:
            try:
                if not self.connected:
                    await self.connect()
                    _LOGGER.info("reconnected to Reiri %s", self.host)
                attempt = 0
                for _ in range(REFRESH_S):
                    await asyncio.sleep(1)
                    if not self.connected:
                        break
                else:
                    await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.connected = False
                self._notify()
                delay = RECONNECT_S[min(attempt, len(RECONNECT_S) - 1)]
                attempt += 1
                _LOGGER.warning("Reiri %s: %s; retry in %ss", self.host, exc, delay)
                await self._close_ws()
                await asyncio.sleep(delay)

    async def _close_ws(self) -> None:
        ws, self._ws = self._ws, None
        if self._reader:
            self._reader.cancel()
            self._reader = None
        if ws and not ws.closed:
            await ws.close()
        self.connected = False
