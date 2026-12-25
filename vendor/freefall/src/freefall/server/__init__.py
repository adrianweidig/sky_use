"""WebSocket sessions and an owner-only local control channel.

POSIX uses a private Unix socket (see control_path.py). Windows has no asyncio unix
server, so there the control channel is a loopback TCP port; its port and a
random per-run token go to ~/.freefall/control-<port>.json, protected by the
user profile's ACLs, and every request must carry that token.
"""

import asyncio
import functools
import hashlib
import hmac
import itertools
import json
import logging
import os
import secrets
import stat
import struct
import sys
import tempfile
from pathlib import Path

from websockets.asyncio.server import serve as listen
from websockets.exceptions import ConnectionClosed, InvalidMessage, InvalidUpgrade

from ..config import ConfigError
from ..control_path import socket_path
from ..redact import redact
from .dispatch import DryRunOnly, MissingKey
from .session import DriveNotAllowed, Session, SpendCapReached


# The app that starts this brain puts a fresh random token here (public
# #958). Read once and removed from the environment, so programs the brain
# starts never inherit it; never logged, never written anywhere.
OWNER_TOKEN_ENV = "FREEFALL_OWNER_TOKEN"

# The token itself never crosses the socket. The app sends a fresh nonce and
# HMAC(token, APP_ROLE + nonce); the brain answers HMAC(token, BRAIN_ROLE +
# nonce) in session.created. Each side proves it holds the token, and the
# two labels keep one side's proof from being replayed as the other's.
OWNER_APP_ROLE = b"freefall owner app\n"
OWNER_BRAIN_ROLE = b"freefall owner brain\n"


def take_owner_token() -> str | None:
    token = os.environ.pop(OWNER_TOKEN_ENV, None)
    return token if token and len(token) >= 32 else None


def read_owner_token_stdin(stream=None) -> str:
    """Consume only the launcher's fixed-size line. EOF later still stops the brain."""
    stream = getattr(sys.stdin, "buffer", sys.stdin) if stream is None else stream
    try:
        if stream is not None and not stream.isatty():
            raw = stream.readline(66)
            if isinstance(raw, str):
                raw = raw.encode("ascii")
            if isinstance(raw, bytes) and raw[64:] in (b"\n", b"\r\n"):
                value = raw[:64]
                if all(c in b"0123456789abcdef" for c in value):
                    return value.decode("ascii")
    except (AttributeError, OSError, ValueError):
        pass
    raise ValueError("No valid owner proof material on the launcher's private input pipe.")


def owner_proof(token: str, role: bytes, nonce: str) -> str:
    return hmac.new(token.encode(), role + nonce.encode(), hashlib.sha256).hexdigest()


def _valid_nonce(nonce) -> bool:
    return isinstance(nonce, str) and 32 <= len(nonce) <= 128 and nonce.isascii() and nonce.isalnum()


# Task ids stay numeric and fit a JSON safe integer, but each brain process
# starts in its own block: a random 35-bit prefix times the block size. A
# reconnect keeps counting from the same Hub, while an id from before a brain
# restart never names a newer task (public #1159). Hubs in one process get
# successive blocks so their ids cannot collide either.
_TASK_ID_BLOCK = 100_000
_TASK_ID_PREFIX_BITS = 35  # max id ~3.4e15, below 2**53
_PROCESS_TASK_BASE = secrets.randbelow(1 << _TASK_ID_PREFIX_BITS) * _TASK_ID_BLOCK
_HUB_TASK_BLOCKS = itertools.count()


def _task_id_start() -> int:
    # +1: never 0, even when the random prefix is 0 (code reads a task id 0 as no task).
    return _PROCESS_TASK_BASE + next(_HUB_TASK_BLOCKS) * _TASK_ID_BLOCK + 1


def new_task_ids():
    """Disjoint safe numeric IDs shared by hubs and local bridges (#1039, #1159)."""
    def blocks():
        while True:
            first = _task_id_start()
            if first + _TASK_ID_BLOCK > 2**53:
                raise RuntimeError("Task identifier space exhausted. Restart the brain.")
            yield from range(first, first + _TASK_ID_BLOCK)

    return functools.partial(next, blocks())


class Hub:
    def __init__(self, cfg, owner_token=None):
        self.cfg = cfg
        self.sessions = set()
        # A session that proves this token in session.create is the app that
        # started the brain: it may set the user's settings (Drive,
        # confirmations, the Live provider). A brain started with a token
        # serves that app only; a brain started by hand (no token) serves any
        # local client, and those can only make settings stricter.
        self._owner_token = owner_token
        # Task ids for every session of this brain: a reconnect starts a new
        # session but never reuses an id, so an MCP client polling an id from
        # before it gets "unknown task", not a newer task (public #1039). The
        # starting block is per process, so a task id from before a brain
        # restart cannot name a task of the new process either (public #1159).
        self.task_ids = new_task_ids()
        self._nonces = set()  # owner nonces already used: a proof is good once
        self._control_tasks: set[asyncio.Task] = set()  # control requests in flight

    @property
    def owner_only(self) -> bool:
        return self._owner_token is not None

    def owner_proof(self, data) -> str | None:
        """The brain's answer when `data` proves the owner token, else None.
        Pops the owner fields so nothing after this sees them."""
        nonce = data.pop("owner_nonce", None)
        presented = data.pop("owner_proof", None)
        data.pop("owner_token", None)  # the old form: the raw token is no longer accepted
        token = self._owner_token
        if token is None or not _valid_nonce(nonce) or not isinstance(presented, str) or nonce in self._nonces:
            return None
        if not hmac.compare_digest(presented.encode(), owner_proof(token, OWNER_APP_ROLE, nonce).encode()):
            return None
        self._nonces.add(nonce)
        return owner_proof(token, OWNER_BRAIN_ROLE, nonce)

    def is_owner(self, data) -> bool:
        return self.owner_proof(data) is not None

    async def websocket(self, ws):
        if ws.request.path != "/v1/session":
            await ws.close(1008, "expected /v1/session")
            return
        s = Session(self.cfg, ws, task_ids=self.task_ids)
        try:
            async with asyncio.timeout(10):
                raw = await ws.recv()
            if not isinstance(raw, str):
                raise ValueError
            first = json.loads(raw)
            if not isinstance(first["data"], dict):
                raise ValueError
            if first["type"] != "session.create":
                raise ValueError
            proof = self.owner_proof(first["data"])  # pops the owner fields before anything sees the data
            if proof is None and self.owner_only:
                # The app's brain: another local process or user gets no
                # session, so no planning on the user's keys and no notes.
                await ws.close(1008, "this brain serves only the app that started it")
                return
            s.owner = proof is not None
            s.owner_proof = proof
            await s.create(first["data"])
            self.sessions.add(s)
            async for msg in ws:
                try:
                    await s.receive(msg)
                except DryRunOnly as exc:
                    await s.emit("error", code="dry_run_only", message=str(exc))
                except MissingKey as exc:
                    await s.emit("error", code="missing_key", message=str(exc))
                except ConfigError as exc:
                    # A model spec no request can use (public #2487): say what to
                    # fix, instead of the bad_event below and a client timeout.
                    await s.emit("error", code="bad_config", message=redact(str(exc)))
                except SpendCapReached as exc:
                    await s.emit("error", code="spend_cap", message=str(exc))
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RecursionError,
                    OverflowError,
                    SyntaxError,
                    struct.error,
                    OSError,
                ):
                    await s.emit(
                        "error",
                        code="bad_event",
                        message="Invalid event or busy session",
                    )
        except DriveNotAllowed as exc:
            await ws.close(1008, str(exc))
        except (ValueError, TypeError, KeyError, IndexError, RecursionError, TimeoutError):
            await ws.close(1008, "invalid session.create or missing consent")
        except ConnectionClosed:
            pass
        finally:
            self.sessions.discard(s)
            await s.close()

    async def control(self, reader, writer, *, token=None):
        # Tracked so a brain shutdown can cancel it (cancel_control).
        task = asyncio.current_task()
        self._control_tasks.add(task)
        try:
            try:
                async with asyncio.timeout(5):
                    line = await reader.readline()
                req = json.loads(line)
                if token is not None:  # Windows loopback port: anyone local can connect
                    presented = req.pop("token", None) if isinstance(req, dict) else None
                    if not isinstance(presented, str) or not hmac.compare_digest(presented, token):
                        raise ValueError("unauthorized")
                if not self.sessions:
                    result = {"offline": True}
                elif len(self.sessions) > 1:
                    raise ValueError("connect only one app for MCP control")
                else:
                    result = {"value": await next(iter(self.sessions)).call(**req)}
            except ValueError as exc:
                result = {"error": str(exc)}
            except Exception:
                result = {"error": "control request failed"}
            writer.write(json.dumps(result).encode() + b"\n")
            await writer.drain()
        finally:
            # Also on cancellation, which propagates: nothing is answered then.
            self._control_tasks.discard(task)
            writer.close()

    async def cancel_control(self) -> None:
        """Brain shutdown: cancel the control requests still running and wait
        for them to end. Without this, closing the control server waits for
        each one (Python 3.12 waits for open connections), so a request that
        waits on the app (observe before the first frame) held the shutdown
        for seconds before the app sessions closed (public #974)."""
        tasks = [t for t in self._control_tasks if t is not asyncio.current_task() and not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


class _WindowsControl:
    """Loopback control server plus its endpoint file, removed on exit."""

    def __init__(self, server, path, token):
        self.server = server
        self.token = token
        self.path = path

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        try:
            await asyncio.to_thread(_unlink_windows_control_file, self.path, self.token)
        finally:
            await self.server.wait_closed()
        return False


async def _start_windows_control(hub, path):
    token = secrets.token_hex(32)
    server = await asyncio.start_server(lambda r, w: hub.control(r, w, token=token), "127.0.0.1", 0, limit=256 << 10)
    path = Path(path)
    write = asyncio.create_task(
        asyncio.to_thread(_write_windows_control_file, path, server.sockets[0].getsockname()[1], token)
    )
    try:
        await asyncio.shield(write)
    except BaseException:
        server.close()
        try:
            # A cancelled await does not cancel a running I/O thread.
            await asyncio.gather(write, return_exceptions=True)
            await asyncio.to_thread(_unlink_windows_control_file, path, token)
        finally:
            await server.wait_closed()
        raise
    return _WindowsControl(server, path, token)


def _unlink_windows_control_file(path, token):
    """Leave a newer instance's handoff alone."""
    try:
        if path.is_symlink() or not path.is_file():
            return
        with path.open("rb") as file:
            body = json.loads(file.read(4096))
        if isinstance(body, dict) and body.get("token") == token:
            path.unlink(missing_ok=True)
    except (OSError, ValueError):
        return


def _write_windows_control_file(path, port, token):
    tmp = None
    try:
        fd, name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
        tmp = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"port": port, "token": token}))
        os.replace(tmp, path)
    except BaseException:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise


class _ProbeFilter(logging.Filter):
    """Drop websockets' "opening handshake failed" traceback when the peer was
    only checking the port: the macOS app connects and closes to see whether a
    brain is listening, and plain HTTP clients send `Connection: close`. Any
    other handshake failure keeps its traceback."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.getMessage() != "opening handshake failed" or not record.exc_info:
            return True
        exc = record.exc_info[1]
        probe = isinstance(exc, InvalidUpgrade) or (
            isinstance(exc, InvalidMessage) and isinstance(exc.__cause__, EOFError)
        )
        return not probe


def ws_logger() -> logging.Logger:
    log = logging.getLogger("freefall.server.ws")
    if not any(isinstance(f, _ProbeFilter) for f in log.filters):
        log.addFilter(_ProbeFilter())
    return log


def _socket_stat(path: Path) -> os.stat_result | None:
    """The unix socket now at `path`, or None when there is none."""
    try:
        info = path.lstat()
    except OSError:
        return None
    return info if stat.S_ISSOCK(info.st_mode) else None


def _remove_if_ours(path: Path, ours: os.stat_result) -> None:
    """Remove the unix control socket this brain made. Closing the server does
    not remove the file before Python 3.13, so every stopped brain left
    control-<port>.sock behind (public #1931; also #808). A file that is no
    longer the one we made (same device and inode) is left alone."""
    try:
        now = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISSOCK(now.st_mode) and (now.st_dev, now.st_ino) == (ours.st_dev, ours.st_ino):
        path.unlink(missing_ok=True)


async def serve(host, port, cfg, *, owner_token=None):
    legacy = take_owner_token()  # clear inherited values even for a pipe launch
    if owner_token is not None and (not isinstance(owner_token, str) or len(owner_token) < 32):
        raise ValueError("Invalid owner launch configuration.")
    hub = Hub(cfg, owner_token=owner_token if owner_token is not None else legacy)
    path = socket_path(port)
    async with listen(hub.websocket, host, port, max_size=8 << 20, origins=[None], logger=ws_logger()):
        ours = None
        try:
            if sys.platform == "win32":
                control = await _start_windows_control(hub, path)
            else:
                try:
                    previous = _socket_stat(path)
                    control = await asyncio.start_unix_server(hub.control, path)
                except asyncio.CancelledError:
                    # A stop that lands after the bind, before the server is
                    # returned: the file is ours and exists by then.
                    if previous is None:
                        ours = _socket_stat(path)
                    raise
                ours = _socket_stat(path)
            async with control:
                try:
                    await asyncio.Future()
                finally:
                    # Before the control server closes: it would wait for them.
                    await hub.cancel_control()
        finally:
            if ours is not None:
                _remove_if_ours(path, ours)
