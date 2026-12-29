"""Run one Studio-owned command, with interactive consent and targeted cancellation."""
from __future__ import annotations

from .studio_i18n import tr

import codecs
import json
import os
import queue
import signal
import subprocess
import threading
import time

from .studio_commands import command

_ACTIVATE = object()
_WAKE = object()
_TEST_WORD = object()


def _interrupt_console(pid):
    """Called in a disposable helper, so the Studio process keeps its console."""
    import ctypes as c

    api = c.WinDLL("kernel32", use_last_error=True)
    api.FreeConsole()
    if not api.AttachConsole(pid):
        return
    try:
        # Our target was created with CREATE_NEW_CONSOLE. Never broadcast
        # on Studio's own console, which could contain unrelated processes.
        if api.SetConsoleCtrlHandler(None, True):
            api.GenerateConsoleCtrlEvent(0, 0)
            time.sleep(.15)
    finally:
        api.FreeConsole()


class _WindowsJob:
    """Track only newly launched descendants for emergency shutdown."""
    def __init__(self, process, *, linked=False):
        import ctypes as c

        self.api = c.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.restype = c.c_void_p
        self.api.AssignProcessToJobObject.argtypes = [c.c_void_p, c.c_void_p]
        self.api.TerminateJobObject.argtypes = [c.c_void_p, c.c_uint]
        self.api.CloseHandle.argtypes = [c.c_void_p]
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle or not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            self.close()
            raise OSError(tr("Die eigene Prozessgruppe konnte nicht angelegt werden."))
        if linked:
            try:
                self._link_lifetime()
            except OSError:
                self.close(terminate=True)
                raise

    def _link_lifetime(self):
        """Close a test microphone even if Studio crashes while a driver is opening."""
        import ctypes as c

        # winnt.h, JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Use native pointer width.
        class Basic(c.Structure):
            _fields_ = [("times", c.c_longlong * 2), ("flags", c.c_uint32),
                        ("working_set", c.c_size_t * 2), ("processes", c.c_uint32),
                        ("affinity", c.c_size_t), ("priority", c.c_uint32 * 2)]

        class Extended(c.Structure):
            _fields_ = [("basic", Basic), ("io", c.c_ulonglong * 6), ("memory", c.c_size_t * 4)]

        limits = Extended()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        apply = self.api.SetInformationJobObject
        apply.argtypes = [c.c_void_p, c.c_int, c.POINTER(Extended), c.c_uint32]
        apply.restype = c.c_int
        if not apply(self.handle, 9, c.byref(limits), c.sizeof(limits)):
            raise c.WinError(c.get_last_error())

    def close(self, terminate=False):
        if self.handle:
            if terminate:
                self.api.TerminateJobObject(self.handle, 130)
            self.api.CloseHandle(self.handle)
            self.handle = None


class Runner:
    """UTF-8 logs go to Tk via a queue. Only the UI can answer a terminal prompt."""

    def __init__(self, args, interactive=False, *, local_home=None, local_planner=None,
                 test_word=None, test_alternate=""):
        test_phrase = bool(args and args[0] == "voice" and
                           set(args) & {"--test-wake", "--learn-wake", "--check-pattern"})
        if test_word is not None or test_phrase or test_alternate:
            from .live_voice import valid_word, valid_alternate
            if not (test_phrase and "--stdio" in args and valid_word(test_word)
                    and valid_alternate(test_word, test_alternate)):
                raise ValueError("Invalid wake phrase test.")
        if local_planner is not None:
            from .studio_bound_planner import job_environment
            if local_home or (interactive and (not args or args[0] != "freefall")):
                raise ValueError("Invalid isolated planner.")
            env = job_environment(args, local_planner)
            if args[0] == "freefall" and bool(interactive) != ("--live" in args):
                raise ValueError("Invalid Freefall confirmation channel.")
        elif args and args[0] in ("live", "pilot") and ("--studio-external" in args or "--image-provider" in args):
            from .provider_routes import check_args, environment
            env = environment(check_args(args))
        elif args and args[0] == "planner-check":
            if len(args) != 1 or local_home or interactive:
                raise ValueError("Invalid model check.")
            from .studio_bound_planner import local_environment
            env = local_environment()
        elif args and args[0] == "local-model":
            from .studio_local_endpoint import probe_environment
            if not local_home or interactive:
                raise ValueError("Use an isolated home for the model check.")
            env = probe_environment(local_home)
        else:
            env = os.environ.copy()
            env.pop("SKYUSE_STUDIO_LOCAL_PLAN", None)
        self.events = queue.SimpleQueue()
        self.stopping = False
        self.terminal = interactive and os.name == "nt"
        self.job = None
        self.tty = None
        test_input = test_phrase or bool(args and args[0] == "voice" and "--test-input" in args)
        self.listening = test_input or bool(args and args[0] == "listen")
        self.live = bool(args and (self.listening or args[0] == "live") and "--stdio" in args)
        self.allow_activation = self.live and not test_input and "--activate" in args and "--report-owner" in args
        if self.live:
            if "--full-access" in args:
                env["SKYUSE_STUDIO_PID"] = str(os.getpid())
            if interactive:
                raise ValueError("Live JSON and an interactive terminal cannot share input.")
            self.outbox = queue.SimpleQueue()
            if test_phrase:
                # The unsaved phrase stays off the command line and out of the environment.
                self.outbox.put((_TEST_WORD, test_word, test_alternate))
        self._stop_done = threading.Event()
        launch = {}
        if args and args[0] == "local-model":
            launch["cwd"] = local_home
        slave = None
        if os.name == "nt":
            launch["creationflags"] = subprocess.CREATE_NEW_CONSOLE
            if not self.terminal:
                info = subprocess.STARTUPINFO()
                info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                info.wShowWindow = subprocess.SW_HIDE
                launch["startupinfo"] = info
        else:
            launch["start_new_session"] = True
            if interactive:
                import pty
                self.tty, slave = pty.openpty()
        if not self.terminal:
            launch.update(stdin=slave if slave is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        if self.live:
            launch["stdin"] = subprocess.PIPE
        env.pop("SKYUSE_STUDIO_WRAPPER", None)
        env.pop("SKYUSE_STUDIO_HEARD", None)
        if self.live and args[0] in ("listen", "live") and "--mic" in args:
            # Private, pipe-only notification. Ordinary CLI, MCP, phone and
            # microphone tests do not opt in to recognized text.
            env["SKYUSE_STUDIO_HEARD"] = "1"
        if args and args[0] in ("pilot", "native", "freefall", "dictate", "live","listen"):
            env["SKYUSE_STUDIO_WRAPPER"] = "1"
        env.update(FREEFALL_CONFIRMATIONS="true", FREEFALL_RISK_CHECK="mutating",
                   FREEFALL_POINTER="off", FREEFALL_STT="off", FREEFALL_GROUNDER="")
        self.trace = None
        if self.live and args[0] in ("listen", "live"):
            from .live_diagnostics import Trace
            self.trace = Trace(args)
        try:
            self.proc = subprocess.Popen(command(args), env=env, **launch)
            if os.name == "nt":
                try:
                    self.job = _WindowsJob(self.proc, linked=test_input)
                except OSError:
                    self.proc.terminate()
                    self.proc.wait()
                    raise
        except Exception:
            if self.trace:
                self.trace.mark("start_failed")
            if self.tty is not None:
                os.close(self.tty)
            raise
        finally:
            if slave is not None:
                os.close(slave)
        self.readers = []
        if self.trace:
            self.trace.mark("process_started")
        for stream, kind in ((self.proc.stdout, "out"), (self.proc.stderr, "err")):
            if stream is not None:
                reader = threading.Thread(target=self._read, args=(stream, kind), daemon=True)
                self.readers.append(reader)
                reader.start()
        if self.live:
            threading.Thread(target=self._write_live, daemon=True).start()
        threading.Thread(target=self._wait, daemon=True).start()

    def followup(self, text):
        if self.listening or not self.live or self.stopping or self.proc.poll() is not None:
            raise OSError("Live session closed.")
        if not isinstance(text, str) or not text.strip() or len(text) > 1024 or not text.isprintable():
            raise ValueError("Invalid live request.")
        self.outbox.put(text)

    def request_wake(self, turn):
        if (not self.listening or not self.live or self.stopping or self.proc.poll() is not None
                or type(turn) is not int or not 0 < turn < 2**31):
            return False
        self.outbox.put((_WAKE, turn))
        return True

    def grant_focus(self, owner):
        if (not self.allow_activation or self.stopping or self.proc.poll() is not None
                or type(owner) is not int or not 0 < owner < 0xffffffff):
            return False
        from .session_end import allow_focus
        allow_focus(self.proc, owner)
        self.outbox.put(_ACTIVATE)
        return True

    def _write_live(self):
        # A slow receiver must never block Tk or prevent Esc from stopping the job.
        with self.proc.stdin as pipe:
            while True:
                text = self.outbox.get()
                if self.proc.poll() is not None:
                    return
                if self.stopping or text is None:
                    item = {"op": "stop"}
                elif isinstance(text, tuple) and text[0] is _WAKE:
                    item = {"op": "wake", "turn": text[1]}
                elif text is _ACTIVATE:
                    item = {"op": "activate"}
                elif isinstance(text, tuple) and text[0] is _TEST_WORD:
                    item = {"op": "test_word", "word": text[1]}
                    if text[2]:
                        item["alternate"] = text[2]
                else:
                    item = {"op": "ask", "text": text}
                data = (json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8")
                try:
                    while data:
                        n = pipe.write(data)
                        if not n:
                            return
                        data = data[n:]
                except OSError:
                    return
                if item["op"] == "stop":
                    return

    def _read(self, stream, kind):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        with stream:
            while data := stream.read(4096):
                chunk = decoder.decode(data)
                self.events.put((kind, chunk))
                if kind == "out" and self.trace:
                    self.trace.feed(chunk)
            if tail := decoder.decode(b"", final=True):
                self.events.put((kind, tail))

    def _wait(self):
        code = self.proc.wait()
        if self.live:
            self.outbox.put(None)
        if self.stopping:
            self._stop_done.wait(6)
        for reader in self.readers:
            reader.join(1)
        if self.trace:
            self.trace.finish(code, self.stopping)
        if self.tty is not None:
            os.close(self.tty)
            self.tty = None
        if self.job:
            self.job.close()
        self.events.put(("done", code))

    def answer(self, text):
        if self.tty is not None and not self.stopping and self.proc.poll() is None:
            os.write(self.tty, (text + "\n").encode("utf-8"))

    def stop(self):
        if self.stopping or self.proc.poll() is not None:
            return
        self.stopping = True
        threading.Thread(target=self._interrupt, daemon=True).start()

    def _interrupt(self):
        try:
            if self.live:
                self.outbox.put(None)
                try:
                    self.proc.wait(.7)
                    return
                except subprocess.TimeoutExpired:
                    pass
            if os.name == "nt":
                from multiprocessing import get_context
                try:
                    helper = get_context("spawn").Process(target=_interrupt_console, args=(self.proc.pid,))
                    helper.start()
                    helper.join(2)
                except (OSError, RuntimeError):
                    pass
                try:
                    self.proc.wait(2.5)
                except subprocess.TimeoutExpired:
                    pass
                # A launcher may exit slightly before its child frees held keys.
                time.sleep(.35)
                if self.job:
                    self.job.close(terminate=True)
            else:
                group = self.proc.pid  # start_new_session makes this the process group ID
                for sig, grace in ((signal.SIGINT, 2.5), (signal.SIGTERM, .6), (signal.SIGKILL, 0)):
                    try:
                        os.killpg(group, sig)
                        end = time.monotonic() + grace
                        while time.monotonic() < end:
                            time.sleep(.05)
                            os.killpg(group, 0)
                    except ProcessLookupError:
                        break
        finally:
            self._stop_done.set()
