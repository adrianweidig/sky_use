"""Switch an existing managed stdio connection only between complete requests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading

from skydive_pipeline import session_access

CHILD = "--managed-stdio-child"
MAX_REPLY = 32 * 1024 * 1024


def connect(home):
    # The outer process remains the only reader of the host's buffered stdin.
    # An updated worker is a leaf even if another release arrives later.
    if sys.platform != "win32" or CHILD in sys.argv[1:]:
        return None
    from skyuse_managed_update import managed
    return Connection(home) if managed(home) else None


class Connection:
    """No extra worker or protocol hop until the first completed installation."""

    def __init__(self,home: Path):
        self.home = home
        self.receipt = home / "managed-install.json"
        self.entry = home / "scripts" / "skytools.py"
        self.loaded = self._generation()
        self.local = True
        self.process = None
        self._io = threading.Lock()

    def _generation(self):
        st = self.receipt.lstat()
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _verify(self,generation):
        # The receipt is written last via an atomic rename. It may attest to
        # our fixed entry point, but can never choose a program or argument.
        if (generation[2] > 4 * 1024 * 1024 or self.receipt.is_symlink()
                or self.receipt.resolve(strict=True) != self.receipt or self.entry.resolve(strict=True) != self.entry):
            raise ValueError("Invalid SkyUse installation")
        records = json.loads(self.receipt.read_bytes())
        expected = records.get(str(self.entry)) if isinstance(records,dict) else None
        digest = hashlib.sha256(self.entry.read_bytes()).hexdigest()
        if (not isinstance(expected,str) or expected.lower() != digest
                or self._generation() != generation):
            raise ValueError("Uncommitted SkyUse installation")

    def close(self):
        with self._io:
            self._close_worker()

    def _close_worker(self):
        proc = self.process
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            # Do not terminate an uncertain operation or start another worker.
            return
        finally:
            proc.stdout.close()
        self.process = None

    def retire_outdated(self):
        """Release only this connection's idle worker after a committed update."""
        if self.process is None or not self._io.acquire(blocking=False):
            return
        try:
            generation = self._generation()
            if self.process is None or generation == self.loaded:
                return
            self._verify(generation)
            if any(session_access.event_exists(name) for name in (
                session_access.UPDATE_EVENT, session_access.CONTROL_EVENT,
                session_access.OBSERVERS_EVENT, session_access.VOICE_EVENT,
            )):
                return
            # EOF retires the old worker. The agent's pipe stays open and no
            # replacement is started until the next complete request arrives.
            self._close_worker()
        except (OSError,ValueError,RecursionError,subprocess.SubprocessError):
            return  # The request path independently validates a future switch.
        finally:
            self._io.release()

    def _switch(self,generation):
        self._verify(generation)
        self._close_worker()
        if self.process is not None:
            raise OSError("Previous worker has not finished")
        self.process = subprocess.Popen(
            [sys.executable,"-I","-B","-X","utf8",str(self.entry),CHILD],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            close_fds=True,cwd=self.home,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.loaded = generation

    def forward(self,raw,identifier):
        """Return one encoded reply, or None for the original in-process host."""
        with self._io:
            return self._forward(raw,identifier)

    def _forward(self,raw,identifier):
        sent = False
        try:
            generation = self._generation()
            if self.local and generation == self.loaded:
                return None
            self.local = False
            if (generation != self.loaded or self.process is None
                    or self.process.stdin.closed or self.process.poll() is not None):
                if session_access.event_exists(session_access.UPDATE_EVENT):
                    raise OSError("Installation in progress")
                self._switch(generation)
            proc = self.process
            sent = True
            proc.stdin.write(raw if raw.endswith(b"\n") else raw+b"\n")
            proc.stdin.flush()
            reply = proc.stdout.readline(MAX_REPLY+1)
            if not reply.endswith(b"\n") or len(reply)>MAX_REPLY:
                raise ValueError("Incomplete response")
            message = json.loads(reply)
            if (not isinstance(message,dict) or message.get("jsonrpc")!="2.0"
                    or "id" not in message or type(message["id"]) is not type(identifier)
                    or message["id"]!=identifier or ("result" in message)==("error" in message)):
                raise ValueError("Unexpected response")
            return reply
        except (OSError,ValueError,RecursionError,subprocess.SubprocessError):
            if sent:
                self._close_worker()
            # No fallback to the old implementation or replay after a write.
            text = ("Antwort unterbrochen. Wirkung prüfen. Keine Eingabe wurde wiederholt." if sent else
                    "Aktualisierung noch nicht verfügbar. Kein Auftrag gesendet. Installation prüfen.")
            return json.dumps({"jsonrpc":"2.0","id":identifier,
                               "error":{"code":-32003,"message":text,
                                        "data":{"check_effect_before_retry":sent}}}).encode()+b"\n"
