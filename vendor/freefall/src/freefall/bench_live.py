"""`freefall bench live`: Live mode vs the planner loop on FixtureApp.

Each run: fresh FixtureApp (opened in the background, never activated), the
headless `freefall` client in background mode limited to FixtureApp, an
in-process brain, and a scripted spoken request from a WAV generated with
macOS `say` (no microphone). The WAV goes through the same binary audio path a
client mic uses. Completion is verified independently by reading FixtureApp's
labels over AX with `freefall read`.

Clocks (all on the brain's session clock):
  speech start / end   first and last voiced 20 ms frame of the WAV as sent
  first action         first acknowledged mutating command (click/type/press)
  verified             opened-label reads "Opened Jev result 2"

For the first action the run also keeps where its time went:
  frame                the frame it was planned on reached the brain (capture)
  decided              the brain had the command (model response)
  posted               the client posted the input (estimated from a frame's clock offset)
  acked                the client's result reached the brain

The decision and acknowledgement use the same clock. Frame delivery delay
can shift the estimated input time, affecting both parts of that interval.

`--clients headless,overlay` runs the same requests with the client's
companion overlay on (the overlay the app shows) and without it.
"""

from __future__ import annotations

import array
import asyncio
import json
import math
import shutil
import statistics
import struct
import subprocess
import tempfile
import threading
import time
import wave
from contextlib import AsyncExitStack, suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .audio.sources import resample
from .config import Config
from .console import pad
from .typed_text import scrub, scrub_obj
from .decide.base import decision_cost

if TYPE_CHECKING:
    from websockets.asyncio.server import Server

    from .server import Hub

# A person pauses between the two instructions; `say` needs the pause spelled out.
REQUEST = "Search for Jev, J E V. [[slnc 800]] Then open the second result."
REQUEST_TEXT = "Search for Jev, J E V. Then open the second result."
EXPECT_SEARCH = "Results for Jev"
EXPECT_OPEN = "Opened Jev result 2"
HEADER = struct.Struct(">BdI")
WIRE_RATE = 24_000
CHUNK_S = 0.04
CLIENTS = ("headless", "overlay")  # the headless client, and the same client with the app's companion overlay


async def _close_client_log(stream) -> None:
    # Submit now, even when cancellation is already unwinding startup. A
    # second cancellation cannot drop the close while it waits for a worker.
    closed = asyncio.get_running_loop().run_in_executor(None, stream.close)
    try:
        await asyncio.shield(closed)
    except asyncio.CancelledError:
        closed.add_done_callback(lambda f: None if f.cancelled() else f.exception())
        raise


async def _open_client_log(path: Path):
    # Cancelling to_thread cannot stop an open already in progress. Transfer
    # ownership under a short lock. Neither side holds the lock during I/O.
    lock = threading.Lock()
    cancelled = False
    pending = None

    def open_log():
        nonlocal pending
        stream = path.open("w", encoding="utf-8")
        with lock:
            if not cancelled:
                pending = stream
                return stream
        stream.close()

    try:
        return await asyncio.to_thread(open_log)
    except asyncio.CancelledError:
        with lock:
            cancelled = True
        if pending is not None:
            await _close_client_log(pending)
        raise


@dataclass
class RunResult:
    mode: str
    run: int
    client: str = "headless"
    ok: bool = False
    speech_start: float | None = None
    speech_end: float | None = None
    first_action: float | None = None
    search_done: float | None = None
    verified: float | None = None
    end_to_first_ms: float | None = None  # speech end -> first action (negative: before you finish)
    start_to_first_ms: float | None = None
    action_to_verified_ms: float | None = None
    end_to_verified_ms: float | None = None
    first_frame: float | None = None  # where the first action's time went (see the module doc)
    first_decided: float | None = None
    first_posted: float | None = None
    first_acked: float | None = None
    frame_to_decided_ms: float | None = None  # capture -> model response
    decided_to_posted_ms: float | None = None  # input dispatch on the client
    posted_to_acked_ms: float | None = None
    frames_to_model: int = 0
    active_s: float = 0.0
    frames_per_min: float = 0.0
    cost_usd: float | None = 0.0
    cost_per_min: float | None = 0.0
    model_calls: int = 0
    decisions: int = 0
    grounder_calls: int = 0
    guard_passed: int = 0
    guard_blocked: int = 0
    guard_held: int = 0
    guard_tripped: str | None = None
    actions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def decided_to_acked_ms(self) -> int | None:
        """Use the two recorded session timestamps without changing the raw run format."""
        if self.first_decided is None or self.first_acked is None:
            return None
        return round((self.first_acked - self.first_decided) * 1000)


async def _run(*args: str, check: bool = False) -> None:
    proc = await asyncio.create_subprocess_exec(*args)
    returncode = await proc.wait()
    if check and returncode:
        raise subprocess.CalledProcessError(returncode, args)


# ------------------------------------------------------------------ audio
def replay_packets(byte_count: int, rate: int, tail_s: float):
    """Monotonic deadlines for already recorded PCM16 including a short last packet."""
    if rate < 1 or byte_count < 0 or byte_count % 2:
        raise ValueError("need whole PCM16 samples and a positive rate")
    step = max(1, int(rate * CHUNK_S)) * 2
    for start in range(0, byte_count, step):
        end = min(start + step, byte_count)
        yield start, end, end / (2 * rate), False
    stop = byte_count + int(rate * tail_s) * 2
    for start in range(byte_count, stop, step):
        end = min(start + step, stop)
        yield start, end, end / (2 * rate), True


def make_wav(text: str, out: Path) -> Path:
    aiff = out.with_suffix(".aiff")
    subprocess.run(["say", "-o", str(aiff), text], check=True)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{WIRE_RATE}", "-c", "1", str(aiff), str(out)], check=True)
    aiff.unlink(missing_ok=True)
    return out


def read_wav(path: Path) -> tuple[bytes, int]:
    """Use the wire rate for both speech timing and playback."""
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("need 16-bit mono WAV")
        return resample(w.readframes(w.getnframes()), w.getframerate(), WIRE_RATE), WIRE_RATE


def voiced_span(pcm: bytes, rate: int, threshold_db: float = -40.0) -> tuple[float, float]:
    """(first, last) voiced second, from 20 ms RMS frames."""
    a = array.array("h")
    a.frombytes(pcm)
    step = max(1, rate // 50)
    first, end = None, 0
    for i in range(0, len(a), step):
        seg = a[i : i + step]
        rms = math.sqrt(sum(x * x for x in seg) / len(seg)) / 32768
        if rms > 0 and 20 * math.log10(rms) > threshold_db:
            if first is None:
                first = i
            end = i + len(seg)
    if first is None:
        return 0.0, len(a) / rate
    return first / rate, end / rate


# ------------------------------------------------------------- accounting
class GuardTripped(RuntimeError):
    """A frame showed content outside FixtureApp: stop the whole bench."""


class CountingDecider:
    """Wraps a decider to count calls and images (for the cost estimate)."""

    def __init__(self, inner, counter: dict):
        self.inner = inner
        self.name = getattr(inner, "name", "decider")
        self.counter = counter

    def __getattr__(self, attr):
        # Preserve the wrapped decider's capabilities and binding checks.
        return getattr(self.inner, attr)

    async def decide(self, questions, **kw):
        self.counter["calls"] += 1
        if not getattr(self.inner, "text_only", False):
            self.counter["images"] += len(kw.get("images") or ())
        return await self.inner.decide(questions, **kw)


# ------------------------------------------------------------------ bench
class Bench:
    def __init__(self, cfg: Config, *, freefall: Path, fixture: Path, out_dir: Path, log=print):
        self.cfg = cfg
        self.freefall = freefall
        self.fixture = fixture
        self.out_dir = out_dir
        self.log = log
        self.hub: Hub | None = None
        self.port = 0
        self.server: Server | None = None
        self.planner_scripts: list[str] = []

    async def read_label(self, ident: str) -> str:
        p = await asyncio.create_subprocess_exec(
            str(self.freefall),
            "read",
            "--app",
            "FixtureApp",
            "--id",
            ident,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await p.communicate()
        return out.decode().strip()

    async def _verify_labels(self, result: RunResult, clock, guard, timeout_s: float) -> None:
        """Only observations completed within the same polling budget count (#2511)."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if guard.tripped:
                raise GuardTripped(guard.tripped)
            if result.search_done is None:
                label = await self.read_label("result-label")
                if time.monotonic() >= deadline:
                    return
                if label == EXPECT_SEARCH:
                    result.search_done = clock.now()
            opened = await self.read_label("opened-label")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if opened == EXPECT_OPEN:
                result.verified = clock.now()
                result.ok = True
                return
            await asyncio.sleep(min(0.05, remaining))

    async def calibrate(self) -> list[str]:
        """Scripts for the offline planner (`fake:fixture`): the fake model
        cannot see, so its two turns use FixtureApp's real AX positions,
        measured once by searching locally (freefall act, background mode)."""

        async def locate(ident: str, *, in_app_frame: bool = False) -> str:
            args = [str(self.freefall), "locate", "--app", "FixtureApp", "--id", ident]
            if in_app_frame:
                args.append("--in-app-frame")
            p = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await p.communicate()
            xy = out.decode(errors="replace").split()
            if p.returncode != 0 or len(xy) != 2 or not all(v.isascii() and v.isdecimal() for v in xy):
                raise RuntimeError(f"calibration failed: no FixtureApp coordinates for {ident}")
            return " ".join(xy)

        await self.fixture_up()
        # Local act uses display pixels. The brain receives a crop of FixtureApp.
        display_field = await locate("search-field")
        p = await asyncio.create_subprocess_exec(
            str(self.freefall),
            "act",
            "--mode",
            "background",
            "--app",
            "FixtureApp",
            f"click {display_field}",
            'type "Jev"',
            "press enter",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        if await p.wait() != 0:
            raise RuntimeError("calibration failed: the native client could not prepare FixtureApp")
        await asyncio.sleep(0.5)
        # Probe.act can print command failures without exiting nonzero.
        if await self.read_label("result-label") != EXPECT_SEARCH:
            raise RuntimeError("calibration failed: FixtureApp did not show the expected search result")
        field = await locate("search-field", in_app_frame=True)
        second = await locate("result-2", in_app_frame=True)
        return [f'click {field}\ntype "Jev"\npress enter\n', f'click {second}\ndone "opened the second result"\n']

    async def start_brain(self) -> None:
        from websockets.asyncio.server import serve

        from .server import Hub

        self.hub = Hub(self.cfg)
        self.server = await serve(self.hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None])
        sock = next(iter(self.server.sockets or ()), None)
        if sock is None:
            self.server.close()
            raise RuntimeError("The benchmark server did not bind a local socket")
        self.port = sock.getsockname()[1]

    async def fixture_up(self) -> None:
        await _run("pkill", "-x", "FixtureApp")
        await asyncio.sleep(0.5)
        await _run("open", "-g", "-n", str(self.fixture), check=True)
        for _ in range(40):
            await asyncio.sleep(0.25)
            if (await self.read_label("opened-label")) == "Nothing opened":
                return
        raise RuntimeError("FixtureApp did not come up (Accessibility permission for this terminal?)")

    def client_args(self, client: str = "headless") -> list[str]:
        args = [
            str(self.freefall),
            "connect",
            "--brain",
            f"ws://127.0.0.1:{self.port}",
            "--mode",
            "background",
            "--target-app",
            "FixtureApp",
            "--capture",
            "app",
            "--confirm",
            "yes",
            "--fps",
            "4",
        ]
        if client == "overlay":
            args.append("--overlay")  # the companion the app shows, flying to each action
        elif client not in CLIENTS:
            raise ValueError(f"unknown client {client!r} ({', '.join(CLIENTS)})")
        return args

    async def client_up(self, log_path: Path, client: str = "headless"):
        hub = self.hub
        if hub is None:
            raise RuntimeError("Start the benchmark brain before connecting a client")
        before = set(hub.sessions)
        async with AsyncExitStack() as startup:
            fh = await _open_client_log(log_path)
            startup.push_async_callback(_close_client_log, fh)
            proc = await asyncio.create_subprocess_exec(
                *self.client_args(client),
                stdout=fh,
                stderr=subprocess.STDOUT,
            )

            async def reap():
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()

            startup.push_async_callback(reap)
            for _ in range(100):
                await asyncio.sleep(0.1)
                new = set(hub.sessions) - before
                if new:
                    s = new.pop()
                    if await s.ring.wait_first(8):
                        startup.pop_all()  # run_one now owns the client and log
                        return proc, s, fh
                    break
        log = await asyncio.to_thread(log_path.read_text, encoding="utf-8", errors="replace")
        if "no capturable window" in log:
            raise RuntimeError(
                "FixtureApp is not on screen (another Space?): the client captures nothing, so the bench cannot run"
            )
        raise RuntimeError(f"freefall did not connect or send frames (see {log_path})")

    async def stream_audio(self, s, pcm: bytes, rate: int, *, tail_s: float, stop: asyncio.Event) -> None:
        """Send the WAV in 40 ms chunks at real-time pace, then silence."""
        t0 = time.monotonic()
        for seq, (start, end, due, in_tail) in enumerate(replay_packets(len(pcm), rate, tail_s), 1):
            if stop.is_set():
                return
            # A capture device cannot deliver a packet before the last sample exists.
            delay = t0 + due - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
                if stop.is_set():
                    return
            chunk = bytes(end - start) if in_tail else pcm[start:end]
            s.media(HEADER.pack(2, s.clock.now(), seq) + chunk)

    async def run_one(
        self,
        mode: str,
        i: int,
        pcm: bytes,
        rate: int,
        span: tuple[float, float],
        *,
        live_provider: str,
        planner: str,
        timeout_s: float,
        client: str = "headless",
    ) -> RunResult:
        import freefall.server.session as session_mod

        from .telemetry import Telemetry, read_run

        r = RunResult(mode, i, client)
        counter = {"calls": 0, "images": 0}
        orig = session_mod.get_decider

        def counting_decider(spec: str, config: Config | None = None) -> CountingDecider:
            return CountingDecider(orig(spec, config), counter)

        session_mod.get_decider = counting_decider
        orig_provider = session_mod.get_provider
        if planner.startswith("fake:fixture"):
            from .providers.fake import FakeProvider

            def fixture_provider(spec: str, config: Config | None = None) -> FakeProvider:
                return FakeProvider("fixture", script=self.planner_scripts)

            session_mod.get_provider = fixture_provider
        original_planner = self.cfg.provider
        self.cfg.provider = planner
        tag = mode if client == "headless" else f"{mode}-{client}"
        try:
            await self.fixture_up()
            proc, s, fh = await self.client_up(self.out_dir / f"freefall-{tag}-{i}.log", client)
        except BaseException:
            session_mod.get_decider = orig
            session_mod.get_provider = orig_provider
            self.cfg.provider = original_planner
            raise
        tele = None
        guard = None
        watchdog = None
        try:
            guard = await assert_private(s)
            watchdog = asyncio.create_task(guard_watchdog(s, guard))
            (self.out_dir / f"frame-{tag}-{i}.jpg").write_bytes(s.ring.newest().jpeg)  # what the model will see
            if mode == "planner":
                tele = s.telemetry = Telemetry(self.out_dir / "runs", s.clock)
            else:
                await s.live_start(live_provider)
                agent = s.live  # Keep this run's metrics even if the provider disconnects.
                await asyncio.sleep(1.5)  # let the first frames reach the model
            stop = asyncio.Event()
            t0 = s.clock.now()
            r.speech_start, r.speech_end = t0 + span[0], t0 + span[1]
            tail = timeout_s if mode == "live" else 0.0
            audio = asyncio.create_task(self.stream_audio(s, pcm, rate, tail_s=tail, stop=stop))
            if mode == "planner":
                await audio
                await s.receive(json.dumps({"type": "input.audio.end", "data": {}}))
            await self._verify_labels(r, s.clock, guard, timeout_s)
            stop.set()
            if guard.tripped:
                raise GuardTripped(guard.tripped)
            acted = [a for a in s.acted if a[0] >= t0]
            r.actions = [a[2] for a in acted]
            if acted:
                r.first_action = acted[0][0]
            first_marks(r, [a for a in s.action_times if a["acked_t"] >= t0])
            end = r.verified or s.clock.now()
            r.active_s = round(end - r.speech_start, 2)
            mins = max(r.active_s, 1e-3) / 60
            if mode == "live":
                summ = agent.summary()
                r.frames_to_model = agent.metrics.frames_sent
                r.model_calls = len(agent.metrics.tool_calls)
                g = agent.resolver.grounder
                r.grounder_calls = g.calls if g else 0
                r.cost_usd = summ["cost_usd"]
                if r.cost_usd is not None and g and g.calls:
                    from .live.base import PRICES

                    gm = PRICES.get(g.spec.split(":", 1)[-1], PRICES["gemini-3.5-flash-lite"])
                    r.cost_usd += (g.input_tokens * gm["in_image"] + g.output_tokens * gm["out_text"]) / 1e6
                r.notes += [f"usage {summ['usage']}", f"resolver {summ['resolver']}"] + [
                    f"error {e}" for e in summ["errors"]
                ]
                (self.out_dir / f"trace-{tag}-{i}.json").write_text(
                    json.dumps(scrub_obj(agent.trace), indent=1, default=lambda o: scrub(str(o))), encoding="utf-8"
                )
                audio.cancel()
                await asyncio.gather(audio, return_exceptions=True)
            else:
                if s.job:
                    await asyncio.wait({s.job}, timeout=1)
                if tele is None or tele.path is None:
                    raise RuntimeError("Planner benchmark requires a telemetry log")
                tele.close()
                from .live.base import PRICES, STT_PER_MIN

                pm = PRICES.get(planner.split(":", 1)[-1], PRICES["gemini-3.5-flash-lite"])
                ev = read_run(tele.path)
                turns = [e for e in ev if e["type"] == "turn_done"]
                tin = sum(e.get("input_tokens") or 0 for e in turns)
                tout = sum(e.get("output_tokens") or 0 for e in turns)
                r.model_calls = len(turns)
                r.frames_to_model = len(turns) * self.cfg.frames_per_turn
                stt_model = self.cfg.stt.split(":", 1)[-1]
                r.cost_usd = (tin * pm["in_image"] + tout * pm["out_text"]) / 1e6 + len(pcm) / 2 / rate / 60 * (
                    0.0 if self.cfg.stt.startswith("fake") else STT_PER_MIN.get(stt_model, 0.003)
                )
                r.notes.append(f"planner tokens in={tin} out={tout} turns={len(turns)}")
                if s.last_error:
                    r.notes.append(f"error {s.last_error}")
            r.decisions = counter["calls"]
            paid_decider = self.cfg.decider.split(":", 1)[0] in {"openai", "openai-decisions", "decisions"}
            if r.cost_usd is not None:
                r.cost_usd = round(r.cost_usd + (decision_cost(counter) if paid_decider else 0.0), 5)
            r.frames_per_min = round(r.frames_to_model / mins, 1)
            r.cost_per_min = None if r.cost_usd is None else round(r.cost_usd / mins, 4)
            if r.first_action is not None:
                r.end_to_first_ms = round((r.first_action - r.speech_end) * 1000)
                r.start_to_first_ms = round((r.first_action - r.speech_start) * 1000)
                if r.verified is not None:
                    r.action_to_verified_ms = round((r.verified - r.first_action) * 1000)
            if r.verified is not None:
                r.end_to_verified_ms = round((r.verified - r.speech_end) * 1000)
        except GuardTripped as exc:
            r.guard_tripped = str(exc)
            r.notes.append(f"GuardTripped: {exc}")
        finally:
            session_mod.get_decider = orig
            session_mod.get_provider = orig_provider
            self.cfg.provider = original_planner

            async def stop_client():
                if proc.returncode is not None:
                    r.notes.append(f"freefall exited early with code {proc.returncode}")
                with suppress(ProcessLookupError):
                    proc.terminate()
                try:
                    async with asyncio.timeout(5):
                        await proc.wait()
                except (TimeoutError, asyncio.CancelledError) as exc:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
                    if isinstance(exc, asyncio.CancelledError):
                        raise

            async with AsyncExitStack() as cleanup:
                # Stop the session and reap the client even if reporting fails.
                cleanup.push_async_callback(_close_client_log, fh)
                cleanup.push_async_callback(stop_client)
                cleanup.push_async_callback(s.stop, False)
                if watchdog is not None:
                    watchdog.cancel()
                    await asyncio.gather(watchdog, return_exceptions=True)
                if s.live is not None:
                    await s.live_stop()
                if guard is not None:
                    r.guard_passed, r.guard_blocked, r.guard_held = guard.passed, guard.blocked, guard.held
                    r.notes.append(
                        f"guard passed={guard.passed} held={guard.held} blocked={guard.blocked} "
                        f"worst={guard.worst:.3%} sizes={sorted(guard.by_size)}"
                    )
                    path = self.out_dir / f"guard-{tag}-{i}.json"
                    await asyncio.to_thread(path.write_text, json.dumps(guard.log), encoding="utf-8")
        return r


def first_marks(r: RunResult, times: list[dict]) -> None:
    """Fill where the first action's time went from the session's marks."""
    if not times:
        return
    a = times[0]
    r.first_frame, r.first_decided, r.first_posted, r.first_acked = (
        a.get("frame_t"),
        a.get("decided_t"),
        a.get("posted_t"),
        a.get("acked_t"),
    )

    def gap(x, y):
        return round((y - x) * 1000) if x is not None and y is not None else None

    r.frame_to_decided_ms = gap(r.first_frame, r.first_decided)
    # The client post time is mapped using a frame that may have taken
    # longer to reach us than the acknowledgement. Keep the raw estimate,
    # but omit both splits if it falls outside the session-clock interval.
    # Allow one nanosecond for floating-point error at a tie.
    posted = r.first_posted
    if posted is not None and (
        (r.first_decided is not None and posted < r.first_decided - 1e-9)
        or (r.first_acked is not None and posted > r.first_acked + 1e-9)
    ):
        r.notes.append("First input timing split omitted because the estimated post is outside the action interval.")
        posted = None
    r.decided_to_posted_ms = gap(r.first_decided, posted)
    r.posted_to_acked_ms = gap(posted, r.first_acked)


async def assert_private(s):
    """Install the per-frame guard before any model sees a frame: from now on
    every frame showing anything outside FixtureApp's window rects is dropped
    at ingest, and the frames already in the ring must pass too. Returns the
    guard (its counts go in the run result). See freefall/privacy.py."""
    from .privacy import FrameGuard

    els = await s.ax_query() or []
    if not els or not s.ax_windows or not s.ax_frame:
        raise RuntimeError("no FixtureApp elements or windows over AX; refusing to send frames")
    guard = FrameGuard(s.ax_windows, size=tuple(s.ax_frame))
    s.frame_guard = guard  # installed first, so no frame slips in between
    held = s.ring.latest(64)
    if not held or not all(guard(f.jpeg) for f in held):
        raise GuardTripped(guard.tripped or "a held frame does not match FixtureApp's window rects")
    return guard


async def guard_watchdog(s, guard, poll: float = 0.05) -> None:
    """Trip the guard when held frames last too long even if no new frame
    arrives, and end Live and tasks at once when it trips."""
    while not guard.held_too_long():
        await asyncio.sleep(poll)
    if not s.guard_stopped:
        s.guard_stopped = True
        await s.stop_for_guard()


def median(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def p95(xs):
    """Nearest-rank 95th percentile (with under 20 runs: the slowest)."""
    xs = sorted(x for x in xs if x is not None)
    return xs[max(0, math.ceil(0.95 * len(xs)) - 1)] if xs else None


def spread(values) -> str:
    """'median / p95 (n)' over the runs that have the value."""
    vs = [v for v in values if v is not None]
    return f"{_fmt(median(vs))} / {_fmt(p95(vs))} ({len(vs)})" if vs else "-"


def success_rate(rs) -> str:
    return f"{sum(r.ok for r in rs)}/{len(rs)} ({100 * sum(r.ok for r in rs) / len(rs):.0f}%)" if rs else "-"


def summary(results: list[RunResult]) -> list[dict]:
    """Per mode and client: runs, success rate, median and p95 of each latency."""
    out = []
    keys = (
        "end_to_first_ms",
        "start_to_first_ms",
        "action_to_verified_ms",
        "end_to_verified_ms",
        "frame_to_decided_ms",
        "decided_to_acked_ms",
        "decided_to_posted_ms",
        "posted_to_acked_ms",
    )
    for col in _columns(results):
        rs = [r for r in results if _col(r) == col]
        row = {
            "mode": rs[0].mode,
            "client": rs[0].client,
            "runs": len(rs),
            "verified": sum(r.ok for r in rs),
            "success_rate": round(sum(r.ok for r in rs) / len(rs), 3),
            "failed_runs": [r.run for r in rs if not r.ok],
        }
        for k in keys:
            vs = [getattr(r, k) for r in rs if getattr(r, k) is not None]
            row[k] = {"n": len(vs), "median": median(vs), "p95": p95(vs)}
        out.append(row)
    return out


def _col(r: RunResult) -> str:
    return r.mode if r.client == "headless" else f"{r.mode} ({r.client})"


def _progress(r: RunResult, i: int) -> str:
    """One line per run. The mode and client come first in a column of their
    own, padded by the columns a terminal draws rather than by characters, so
    the numbers stay in line whatever the name is."""
    cost = "cost unknown" if r.cost_usd is None else f"${r.cost_usd:.4f}"
    return (
        f"{pad(_col(r), 18)} run {i:>2}: {'OK ' if r.ok else 'FAIL'} end->act {_fmt(r.end_to_first_ms)} ms, "
        f"act->verified {_fmt(r.action_to_verified_ms)} ms, end->verified {_fmt(r.end_to_verified_ms)} ms, "
        f"frame->decided {_fmt(r.frame_to_decided_ms)} ms, decided->posted {_fmt(r.decided_to_posted_ms)} ms, "
        f"frames/min {r.frames_per_min}, {cost}, guard held {r.guard_held} "
        f"blocked {r.guard_blocked} | {'; '.join(r.actions)[:120]}"
    )


def _columns(results: list[RunResult]) -> list[str]:
    seen = list(dict.fromkeys(_col(r) for r in results))
    return sorted(seen, key=lambda c: (not c.startswith("live"), "(" in c, c))


def table(results: list[RunResult]) -> str:
    rows = [
        ("Runs verified (success rate)", success_rate),
        ("Speech end -> first action (ms), median / p95 (n)", lambda rs: spread(r.end_to_first_ms for r in rs)),
        ("Speech start -> first action (ms), median / p95 (n)", lambda rs: spread(r.start_to_first_ms for r in rs)),
        ("First action -> verified (ms), median / p95 (n)", lambda rs: spread(r.action_to_verified_ms for r in rs)),
        ("Speech end -> verified (ms), median / p95 (n)", lambda rs: spread(r.end_to_verified_ms for r in rs)),
        ("First action: capture -> model response (ms)", lambda rs: spread(r.frame_to_decided_ms for r in rs)),
        ("First action decision to acknowledgement (ms)", lambda rs: spread(r.decided_to_acked_ms for r in rs)),
        (
            "First action, model response -> input posted (estimated ms)",
            lambda rs: spread(r.decided_to_posted_ms for r in rs),
        ),
        (
            "First action, input posted -> result back (estimated ms)",
            lambda rs: spread(r.posted_to_acked_ms for r in rs),
        ),
        ("Frames to the model per minute", lambda rs: _fmt(median(r.frames_per_min for r in rs), 1)),
        ("Model calls (tool calls / planner turns)", lambda rs: _fmt(median(r.model_calls for r in rs), 1)),
        ("Decisions calls", lambda rs: _fmt(median(r.decisions for r in rs), 1)),
        ("Cost per run (USD, paid-tier prices)", lambda rs: _cost_median([r.cost_usd for r in rs])),
        ("Cost per active minute (USD)", lambda rs: _cost_median([r.cost_per_min for r in rs])),
        ("Frames checked by the guard (total)", lambda rs: str(sum(r.guard_passed + r.guard_blocked for r in rs))),
        ("Frames held by the guard, new size (total)", lambda rs: str(sum(r.guard_held for r in rs))),
        ("Frames blocked by the guard (total)", lambda rs: str(sum(r.guard_blocked for r in rs))),
    ]
    cols = _columns(results)
    head = "| Over runs (median unless stated) | " + " | ".join(cols) + " |"
    sep = "|---|" + "---:|" * len(cols)
    lines = [head, sep]
    for name, fn in rows:
        lines.append(f"| {name} | " + " | ".join(fn([r for r in results if _col(r) == c]) for c in cols) + " |")
    failed = [f"{_col(r)} run {r.run}: {'; '.join(r.notes)[:160] or 'not verified'}" for r in results if not r.ok]
    if failed:
        lines += ["", "Failed runs (all kept in results.json):"] + [f"  {f}" for f in failed]
    return "\n".join(lines)


def _cost_median(values: list[float | None]) -> str:
    return "unknown" if None in values else _fmt(median(values), 4)


def _fmt(v, nd=0):
    if v is None:
        return "-"
    return f"{v:.{nd}f}" if nd else f"{v:.0f}"


async def bench_live(args, cfg: Config) -> int:
    root = Path(__file__).resolve().parents[2]
    freefall = Path(args.freefall or root / "app/build/freefall-client")
    fixture = Path(args.fixture or root / "app/build/FixtureApp.app")
    for p in (freefall, fixture):
        if not await asyncio.to_thread(p.exists):
            print(f"missing {p}: build with `FREEFALL_CONFIG=debug app/scripts/bundle.sh`")
            return 2
    clients = [c.strip() for c in getattr(args, "clients", "headless").split(",") if c.strip()]
    if unknown := [c for c in clients if c not in CLIENTS]:
        print(f"unknown client {unknown[0]!r} for --clients ({', '.join(CLIENTS)})")
        return 2
    out_dir = Path(args.out_dir or await asyncio.to_thread(tempfile.mkdtemp, prefix="freefall-bench-"))
    await asyncio.to_thread(out_dir.mkdir, parents=True, exist_ok=True)
    wav = Path(args.wav) if args.wav else await asyncio.to_thread(make_wav, REQUEST, out_dir / "request.wav")
    pcm, rate = await asyncio.to_thread(read_wav, wav)
    span = voiced_span(pcm, rate)
    print(f"request: {wav} ({len(pcm) / 2 / rate:.2f} s, voiced {span[0]:.2f}-{span[1]:.2f} s)")
    # Offline: fake models, fake STT, local decider, no grounder. Nothing
    # leaves the machine; this measures Freefall's own pipeline.
    if args.live_provider.startswith("fake"):
        cfg.grounder = ""
    if args.planner.startswith("fake"):
        cfg.stt = "fake:" + REQUEST_TEXT
    if args.live_provider.startswith("fake") and args.planner.startswith("fake") and not args.decider:
        cfg.decider = "local"
    bench = Bench(cfg, freefall=freefall, fixture=fixture, out_dir=out_dir)
    bench.planner_scripts = await bench.calibrate() if args.planner.startswith("fake:fixture") else []
    await bench.start_brain()
    results: list[RunResult] = []
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    tripped = None
    try:
        for i in range(1, args.runs + 1):
            if tripped:
                break
            for mode, client in [(m, c) for c in clients for m in modes]:
                if tripped:
                    break
                try:
                    r = await bench.run_one(
                        mode,
                        i,
                        pcm,
                        rate,
                        span,
                        live_provider=args.live_provider,
                        planner=args.planner,
                        timeout_s=args.timeout,
                        client=client,
                    )
                except Exception as exc:
                    r = RunResult(mode, i, client, notes=[f"{type(exc).__name__}: {exc}"[:300]])
                results.append(r)
                print(_progress(r, i))
                for n in r.notes:
                    if "error" in n.lower() or not r.ok:
                        print(f"           {n[:200]}")
                if r.guard_tripped:
                    tripped = f"{_col(r)} run {i}: {r.guard_tripped}"
                    print(f"FRAME GUARD TRIPPED ({tripped}); stopping the whole bench")
                    break
                await asyncio.sleep(args.pause)
    finally:
        await _run("pkill", "-x", "FixtureApp")
        if bench.server is not None:
            bench.server.close()
    print()
    print(table(results))
    out = out_dir / "results.json"
    await asyncio.to_thread(
        out.write_text,
        json.dumps(scrub_obj({"summary": summary(results), "runs": [asdict(r) for r in results]}), indent=1),
        encoding="utf-8",
    )
    print(f"\nraw results: {out}")
    if args.json:
        await asyncio.to_thread(shutil.copy, out, args.json)
    if tripped:
        print(f"\nFRAME GUARD TRIPPED: {tripped}. The bench stopped; nothing after that frame reached a model.")
        return 3
    return 0 if all(r.ok for r in results) else 1
