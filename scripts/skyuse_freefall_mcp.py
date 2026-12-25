"""Lazy, local stdio connection. Requests are never replayed after an uncertain outcome."""
from __future__ import annotations

import atexit
import json
from pathlib import Path
import queue
import subprocess
import threading

from skyuse_companion import FLAGS, TOOLS, python_path, ready
from skydive_pipeline import __version__

NAMES = frozenset("freefall_" + s for s in TOOLS)
MAX_REPLY = 24 * 1024 * 1024
TIMEOUT = 110
HOME = Path(__file__).resolve().parents[1]


def advertised(home=HOME):
    cfg = ready(home)
    if not cfg:
        return []
    tools = cfg["tools"]
    if {t["name"] for t in tools} != NAMES or len(tools) != len(NAMES):
        raise ValueError("Invalid companion registration.")
    return tools


class Client:
    """One Freefall session per SkyUse stdio host. No provider, screen or mic at discovery."""

    def __init__(self, home):
        self.home = home
        self.proc = None
        self.lock = threading.RLock()
        self.serial = 0
        self.binding = None
        self.replies = None

    @staticmethod
    def _read(pipe, replies):
        try:
            while True:
                data = pipe.readline(MAX_REPLY + 1)
                if not data or len(data) > MAX_REPLY or not data.endswith(b"\n"):
                    break
                msg = json.loads(data)
                if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                    break
                if "id" in msg:
                    replies.put_nowait(msg)
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            try:
                replies.put_nowait(None)
            except queue.Full:
                pass

    def close(self):
        with self.lock:
            proc, self.proc = self.proc, None
            self.binding = None
            if proc is None:
                return
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=3)
            finally:
                if proc.stdout:
                    proc.stdout.close()

    def _rpc(self, method, params, timeout, *, notification=False):
        self.serial += 1
        req = dict(jsonrpc="2.0", method=method, params=params)
        if not notification:
            req["id"] = self.serial
        packet = json.dumps(req, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() + b"\n"
        if len(packet) > 1024 * 1024:
            raise ValueError("Freefall request too large.")
        self.proc.stdin.write(packet)
        self.proc.stdin.flush()
        if notification:
            return
        response = self.replies.get(timeout=timeout)
        if not response or response.get("id") != self.serial or "error" in response:
            raise RuntimeError("Companion did not acknowledge the request.")
        return response["result"]

    def _open(self, cfg):
        exe = python_path(self.home, cfg)
        self.proc = subprocess.Popen([str(exe), *FLAGS, "-m", "freefall", "mcp"],
            cwd=self.home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.binding = (cfg["snapshot"], cfg["venv"])
        self.replies = queue.Queue(4)
        threading.Thread(target=self._read, args=(self.proc.stdout, self.replies), daemon=True).start()
        info = self._rpc("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                         clientInfo=dict(name="skyuse", version=__version__)), 25)
        if not info.get("serverInfo", {}).get("name") == "freefall" or "tools" not in info.get("capabilities", {}):
            raise RuntimeError("Unexpected companion server.")
        self._rpc("notifications/initialized", {}, 0, notification=True)

    def call(self, name, args):
        if name not in NAMES or type(args) is not dict:
            raise ValueError("Invalid Freefall request.")
        with self.lock:
            try:
                cfg = ready(self.home)
                if not cfg:
                    raise RuntimeError("Freefall is disabled.")
                if self.proc is None:
                    self._open(cfg)
                elif self.binding != (cfg["snapshot"], cfg["venv"]) or self.proc.poll() is not None:
                    raise RuntimeError("Companion session was lost.")
                result = self._rpc("tools/call", {"name": name, "arguments": args}, TIMEOUT)
                if not isinstance(result, dict) or not isinstance(result.get("content"), list):
                    raise ValueError("Invalid Freefall reply.")
                for block in result["content"]:
                    if block.get("type") == "text":
                        continue
                    if not (name == "freefall_observe" and not result.get("isError")
                            and block.get("type") == "image" and block.get("mimeType") == "image/jpeg"):
                        raise ValueError("Unexpected companion media.")
                return result
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
                    queue.Empty, subprocess.SubprocessError) as exc:
                self.close()
                raise RuntimeError("Freefall session unavailable or interrupted. Check the effect before retrying. "
                                   "No request was repeated.") from exc


CLIENT = Client(HOME)
atexit.register(CLIENT.close)
