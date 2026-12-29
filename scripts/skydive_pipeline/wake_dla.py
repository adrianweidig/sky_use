"""Conditional DLA preselection for the optional, already enabled wake check.

This is never an authority for input or even a positive wake vote. The CPU
re-evaluates possible hits. Scores for public diagnostics remain unchanged.
"""
from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import queue
from statistics import median
import subprocess
import sys
import threading
import time

# Only this separately qualified, unmodified public classifier was tested.
HEAD = "94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb"
IDLE_SECONDS = 180.
WORKER = Path(__file__).with_name("wake_dla_worker.py")
MARKER = Path("accelerators/wake-dla-1/qualified.json")


def revision():
    digest = hashlib.sha256()
    for path in (Path(__file__), WORKER, WORKER.with_name("wake_windows.py"), WORKER.with_name("wake_models.py"),
                 WORKER.with_name("wake_decision.py"), WORKER.with_name("gpu_cuda.py")):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def marker_stamp(home):
    info = (home / MARKER).lstat()
    if (info.st_size > 4096 or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("invalid marker")
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def eligible(home):
    if (sys.platform != "win32" or platform.machine().lower() != "arm64"
            or sys.version_info[:2] != (3, 13) or home != Path(os.environ["LOCALAPPDATA"]) / "SkyUse"):
        return False
    marker = home / MARKER
    if not marker.is_file() or marker.resolve() != marker:
        return False
    stamp = marker_stamp(home)
    value = json.loads(marker.read_text(encoding="utf-8"))
    return (isinstance(value, dict) and type(value.get("schema")) is int and value["schema"] == 1
            and value.get("enabled") is True and value.get("revision") == revision()
            and value.get("classifier_sha256") == HEAD and stamp == marker_stamp(home))


class Lane:
    """One local child, one outstanding request. No retries on a stale pipe."""
    def __init__(self, home):
        self.home = home
        self.stamp = marker_stamp(home)
        self.models = None
        self.verifier = None
        self.expired = False
        self.ready = threading.Event()
        self.stopped = threading.Event()
        self.idle = threading.Lock()
        self.jobs = queue.SimpleQueue()
        self.pid = None
        self.proc = None
        self.thread = None

    def start(self, encode):
        self.thread = threading.Thread(target=self._serve, args=(encode,),
                                       name="SkyUse wake DLA", daemon=True)
        self.thread.start()

    def close(self, *, abort=False):
        self.stopped.set()
        self.ready.clear()
        self.jobs.put(None)
        if not abort and self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(.35)
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _exchange(self, features):
        import numpy as np
        n = len(features)
        if (features.shape != (n, 32) or features.dtype != np.float32
                or not 76 <= n <= 644 or not np.isfinite(features).all()):
            raise ValueError("invalid features")
        limit = 48 if n <= 452 else 72
        padded = np.zeros((76+8*(limit-1),32), np.float32)
        padded[:n] = features
        self.proc.stdin.write(bytes([limit]) + padded.tobytes())
        self.proc.stdin.flush()
        body = self.proc.stdout.read(limit*96*4)
        if len(body) != limit*96*4:
            raise OSError("incomplete reply")
        result = np.frombuffer(body, np.float32).reshape(limit,96)[:(n-76)//8+1]
        if not np.isfinite(result).all():
            raise ValueError("invalid result")
        return result

    def _preflight(self, encode):
        """Check numerical quality and warm IPC-inclusive benefit on this host."""
        import numpy as np
        from .wake_windows import cpu as cpu_check
        rng = np.random.default_rng(945)
        for n in (48, 72):
            spec = rng.standard_normal((76 + 8*(n-1), 32), dtype=np.float32)
            expected = encode(np.stack([spec[k:k+76] for k in range(0, len(spec)-75, 8)])
                              [:,:,:,None]).reshape(-1, 96)
            compact = cpu_check(self.home, spec)
            result = self._exchange(spec)
            if (result.shape != expected.shape or not np.isfinite(expected).all()
                    or np.max(np.abs(expected-result)) > .2
                    or not np.allclose(compact, expected, rtol=0, atol=.0002)):
                raise ValueError("quality check failed")
            # Compare the same work with the faster contiguous CPU implementation.
            # Alternate execution order, include pipe traffic, permit some jitter.
            times = [[], []]
            methods = (lambda: cpu_check(self.home, spec), lambda: self._exchange(spec))
            for i in range(6):
                for index in (i % 2, 1 - i % 2):
                    if self.stopped.is_set():
                        raise ValueError("stopped")
                    start = time.perf_counter()
                    methods[index]()
                    times[index].append(time.perf_counter() - start)
            if median(times[1]) >= .9 * median(times[0]):
                raise ValueError("no local advantage")

    def _serve(self, encode):
        watchdog = threading.Timer(12., self.close, kwargs={"abort": True})
        watchdog.daemon = True
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", "-B", str(WORKER)], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW)
            watchdog.start()
            if self.stopped.is_set() or self.proc.stdout.read(8) != b"SKYDLA2\n":
                return
            # The Windows venv launcher may own the Popen handle. Report the
            # actual worker PID for scoped performance counters only.
            pid = self.proc.stdout.read(4)
            if len(pid) != 4 or not int.from_bytes(pid, "little"):
                return
            self.pid = int.from_bytes(pid, "little")
            self._preflight(encode)
            watchdog.cancel()
            if self.stopped.is_set():
                return
            self.verifier = ThreadPoolExecutor(max_workers=1, thread_name_prefix="SkyUse asset")
            self.ready.set()
            while not self.stopped.is_set():
                try:
                    job = self.jobs.get(timeout=IDLE_SECONDS)
                except queue.Empty:
                    self.expired = True
                    return
                if job is None:
                    return
                features, event, result = job
                try:
                    result.append(self._exchange(features))
                finally:
                    event.set()
                    del job, features, event, result
        except Exception:
            pass  # The CPU is authoritative, no raw audio or driver paths in logs.
        finally:
            watchdog.cancel()
            self.stopped.set()
            self.ready.clear()
            if self.verifier is not None:
                self.verifier.shutdown(wait=False)
            self.models = None
            if self.proc is not None:
                for pipe in (self.proc.stdin, self.proc.stdout):
                    try:
                        pipe.close()
                    except OSError:
                        pass
                try:
                    self.proc.wait(timeout=1.)
                except subprocess.TimeoutExpired:
                    self.close(abort=True)
                    self.proc.wait(timeout=1.)

    def try_encode(self, features):
        if self.stopped.is_set() or not self.ready.is_set() or not self.idle.acquire(False):
            return None
        try:
            result = []
            event = threading.Event()
            self.jobs.put((features,event,result))
            if not event.wait(.025) or not result or self.stopped.is_set():
                self.close(abort=True)
                return None
            return result[0]
        finally:
            self.idle.release()


_lock = threading.Lock()
_lane = None


def overlap(home, entry, verify):
    """Use only previously verified, in-memory models while rechecking the file."""
    lane = _lane
    if (lane is None or lane.home != home or not lane.ready.is_set()
            or lane.stopped.is_set() or entry.get("sha256") != HEAD
            or entry.get("file") != "hey_jarvis_v0.1.onnx"):
        return None
    models = lane.models
    if models is None:
        return None
    return models, lane.verifier.submit(verify)


def shutdown():
    if _lane is not None:
        _lane.close()


atexit.register(shutdown)


def preselect(home, digest, spec, encode, score, *, mel=None):
    """Return a conclusive vote or None for an unchanged full CPU evaluation."""
    global _lane
    if digest != HEAD or spec.ndim != 2 or spec.shape[1] != 32:
        return None
    n = (len(spec)-76)//8+1
    if not 24 <= n <= 72:
        return None
    with _lock:
        if _lane is None or (_lane.expired and not _lane.thread.is_alive()):
            if not eligible(home):
                return None
            lane = Lane(home)
            lane.models = (mel, encode, score) if mel is not None else None
            lane.start(encode)
            _lane = lane
            return None
        lane = _lane
    if lane.stopped.is_set():
        return None
    try:
        valid = home == lane.home and lane.stamp == marker_stamp(home)
    except (OSError, ValueError):
        valid = False
    if not valid:
        lane.close(abort=True)
        return None
    spec = spec[:76+(n-1)*8]
    vectors = lane.try_encode(spec)
    if vectors is None or vectors.shape != (n,96):
        return None
    from .wake_windows import cpu
    return decide(vectors, spec, lambda x:cpu(home,x), score)


def decide(vectors, spec, cpu, score):
    """NPU alone can only reject. Require a separate FP32 CPU score for any hit."""
    # The classifier and both wake thresholds remain the original CPU ones.
    if len(vectors) < 16:
        return None
    peak = 0.
    for i in range(len(vectors)-15):
        value = float(score(vectors[None, i:i+16]).ravel()[0])
        if not 0 <= value <= 1:
            return None
        peak = max(peak, value)
        if value >= .92:
            # One independently verified strong window decides the maximum.
            # Its 16 embeddings span 76 + 15*8 input rows.
            candidate = cpu(spec[8*i:8*i+196])
            confirmed = float(score(candidate[None]).ravel()[0])
            if .92 <= confirmed <= 1.:
                return confirmed
            break
    if peak < .15:
        return 0.
    # Recompute every window on CPU if the best NPU candidate was not
    # conclusive. Near either threshold defer to the unmodified stock path.
    confirmed = cpu(spec)
    results = [float(score(confirmed[None,i:i+16]).ravel()[0]) for i in range(len(confirmed)-15)]
    if len(confirmed) != len(vectors) or not all(0 <= value <= 1 for value in results):
        return None
    value = max(results)
    if min(abs(value-.50),abs(value-.90)) < .01:
        return None
    return value
