"""Synthetic client for Freefall Live #71 / #85. No model or external endpoint."""
import asyncio
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import re
import sys
import time


def require_private_display():
    """Only trust a local Xvfb started alongside us by this xvfb-run invocation."""
    disp = re.fullmatch(r":([0-9]+)", os.getenv("DISPLAY", ""))
    if not (
        __debug__
        and sys.flags.isolated
        and sys.platform == "linux"
        and Path("/.dockerenv").is_file()
        and os.getuid() != 0
        and not os.getenv("WAYLAND_DISPLAY")
        and not Path("/dev/snd").exists()
        and not Path("/dev/input").exists()
        and set(os.listdir("/sys/class/net")) == {"lo"}
        and disp
    ):
        raise SystemExit("Use the offline Docker launcher in run.sh.")

    number = disp.group(1)
    pid = int(Path(f"/tmp/.X{number}-lock").read_text().strip())
    proc = Path("/proc") / str(pid)
    args = (proc / "cmdline").read_bytes().decode().strip("\0").split("\0")
    options = set(zip(args, args[1:]))
    status = (proc / "status").read_text().splitlines()
    parent = next(int(line.split()[1]) for line in status if line.startswith("PPid:"))
    authority = os.environ.get("XAUTHORITY", "")
    if not (
        (proc / "exe").resolve() == Path("/usr/bin/Xvfb")
        and proc.stat().st_uid == os.getuid()
        and parent == os.getppid()
        and args[1] == disp.group()
        and ("-nolisten", "tcp") in options
        and ("-auth", authority) in options
        and Path(authority).is_file()
        and Path(authority).stat().st_uid == os.getuid()
        and Path(f"/tmp/.X11-unix/X{number}").is_socket()
    ):
        raise SystemExit("Could not verify the private Xvfb server.")


if __name__ != "__main__":
    raise ImportError("Standalone probe, not a test suite module.")
require_private_display()
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vendor/freefall/src"))

import tkinter as tk
import mss
from PIL import Image
from Xlib import X, display
from Xlib.ext import xtest

from freefall.config import Config
from freefall.decide.base import Answer
from freefall.live import LiveAgent, Resolver
from freefall.live.fake import FakeLiveBackend
from freefall.live.resolve import AX_POLL_S
from freefall.server.session import HEADER, Session


W, H = 650, 310
RESULT = "The square is green"
COLOR = {"idle": (92, 92, 92), "pending": (244, 164, 24), "ready": (28, 180, 90)}


class Window:
    """Only these local, synthetic Tk buttons can receive test clicks."""
    def __init__(self):
        self.x = display.Display()
        self.cap = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        self.root = t = tk.Tk()
        t.title("Neutral X11 probe")
        t.geometry(f"{W}x{H}+115+105")
        t.resizable(False, False)
        self.square = tk.Frame(t, borderwidth=0, highlightthickness=0)
        self.square.place(x=20, y=20, width=70, height=70)
        self.paint("idle")
        self.buttons = {}
        self.add("Amber", 20, 118)
        self.add("Violet", 20, 215)
        self.clicks, self.press = [], []
        t.bind_all("<ButtonPress-1>", self.pressed)
        t.update()
        self.start = time.monotonic()

    def elapsed(self):
        return round(1000 * (time.monotonic() - self.start), 2)

    def paint(self, state):
        self.square.configure(bg="#%02x%02x%02x" % COLOR[state])

    def add(self, name, x, y):
        b = tk.Button(self.root, text=name, command=lambda: self.clicked(name))
        self.buttons[name] = b
        b.place(x=x, y=y, width=142, height=55)
        return b

    def pressed(self, event):
        name = next((k for k, b in self.buttons.items() if b is event.widget), "unexpected")
        self.press.append((name, self.elapsed()))

    def clicked(self, name):
        self.clicks.append((name, self.elapsed()))
        if name == "Amber":
            self.buttons[name].place_configure(x=450)
            self.paint("pending")
        elif name == "Indigo":
            self.buttons["Violet"].place_configure(x=425)

    def controls(self):
        self.root.update()
        return [dict(id=str(b.winfo_id()), role="button", n=i, title=name,
                     x=b.winfo_x(), y=b.winfo_y(), w=b.winfo_width(), h=b.winfo_height())
                for i, (name, b) in enumerate(self.buttons.items(), 1)
                if b.winfo_viewable()]

    def pixels(self):
        self.root.update()
        assert (self.root.winfo_width(), self.root.winfo_height()) == (W, H)
        left, top = self.root.winfo_rootx(), self.root.winfo_rooty()
        # Grab only this client area. All pixels stay in memory.
        shot = self.cap.grab(dict(left=left, top=top, width=W, height=H))
        out = io.BytesIO()
        Image.frombytes("RGB", shot.size, shot.rgb).save(out, "JPEG", quality=90)
        return out.getvalue()

    def click(self, x, y):
        matches = [r for r in self.controls()
                   if (r["x"] + r["w"] // 2, r["y"] + r["h"] // 2) == (x, y)]
        assert len(matches) == 1, "Stale, ambiguous or non-button coordinates"
        name = matches[0]["title"]
        b = self.buttons[name]
        px, py = self.root.winfo_rootx() + x, self.root.winfo_rooty() + y
        assert self.root.winfo_containing(px, py) is b
        size = len(self.clicks)
        for event, details in [(X.MotionNotify, dict(x=px, y=py)),
                               (X.ButtonPress, dict(detail=1)),
                               (X.ButtonRelease, dict(detail=1))]:
            assert self.root.winfo_containing(px, py) is b
            xtest.fake_input(self.x, event, **details)
            self.x.sync()
            self.root.update()
        assert [r[0] for r in self.press[size:]] == [name]
        assert [r[0] for r in self.clicks[size:]] == [name], "No matching Tk click to acknowledge"
        return name

    def close(self):
        self.root.destroy()
        self.cap.close()
        self.x.close()


class Client:
    """An in-process wire endpoint with real Xvfb input and a named widget table."""
    def __init__(self, window):
        self.window = window
        self.seq, self.queries = 0, []
        self.pending, self.release = asyncio.Event(), asyncio.Event()
        self.missing = asyncio.Event()
        self.searching = False
        self.colors, self.sent = [], []
        self.s = Session(Config(provider="fake:", decider="local", live_provider="fake:",
                                stt="fake:", grounder="", log_sessions=False), ws=self)

    async def receive(self, kind, **data):
        await self.s.receive(json.dumps(dict(type=kind, data=data)))

    async def frame(self):
        self.seq += 1
        await self.s.receive(HEADER.pack(1, self.s.clock.now(), self.seq) + self.window.pixels())
        assert self.s.ring.newest().seq == self.seq
        await self.receive("ax.elements", table=f"neutral-{self.seq}", frame_seq=self.seq,
                           frame=[W, H], elements=self.window.controls())

    async def send(self, raw):
        e = json.loads(raw)
        kind, data = e["type"], e["data"]
        if kind == "ax.query":
            rows = self.window.controls()
            self.queries.append((self.window.elapsed(), [r["title"] for r in rows]))
            if self.searching and "Indigo" not in self.queries[-1][1]:
                self.missing.set()
            await self.receive("ax.result", query_id=data["query_id"], elements=rows, frame=[W, H])
        elif kind == "computer.commands":
            item, = data["cmds"]
            assert item["mode"] == "background" and self.s.target_app == "Neutral X11 probe"
            m = re.fullmatch(r"click (\d+) (\d+)", item["line"])
            assert m and not item.get("confirmed") and item["cmd_id"] not in [r[0] for r in self.sent]
            x, y = map(int, m.groups())
            name = self.window.click(x, y)
            self.sent.append((item["cmd_id"], name, x, y))
            await self.receive("computer.command.results", results=[dict(
                cmd_id=item["cmd_id"], ok=True, at=self.s.clock.now())])
            await self.frame()
        elif kind.startswith("confirm."):
            raise AssertionError("This neutral probe never answers confirmation prompts")

    async def decide(self, questions, *, images):
        """Deterministic local oracle, not the risk gate or a trained model."""
        q, = questions
        frame, = images
        assert q.instructions == RESULT and frame is self.s.ring.newest()
        with Image.open(io.BytesIO(frame.jpeg)) as img:
            sample = img.getpixel((55, 55))
        color, = [name for name, rgb in COLOR.items()
                  if all(abs(a - b) <= 6 for a, b in zip(sample, rgb))]
        self.colors.append((color, frame.seq))
        if color == "pending":
            self.pending.set()
            await self.release.wait()
        probability = {"idle": 0.02, "pending": 0.50, "ready": 0.98}[color]
        return [Answer("check", "predicate", probability=probability)]


async def wait_observation(event, task):
    waiter = asyncio.create_task(event.wait())
    try:
        done, _ = await asyncio.wait((waiter, task), timeout=3, return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            raise AssertionError(f"Operation finished before observation: {task.result()!r}")
        assert waiter in done, "Timed out waiting for fixture observation"
    finally:
        waiter.cancel()


async def probe(c):
    w, s = c.window, c.s
    await s.create(dict(modes=["background"], mode="background", capture="app",
                        target_app="Neutral X11 probe", platform="linux",
                        capabilities=["ax.query", "ax.elements"]))
    resolver = Resolver(s.ax_query, None, s.ring.newest, elements=s.elements, ring=s.ring)
    a = s.live = LiveAgent(s, FakeLiveBackend(), resolver, c)
    await c.frame()
    amber = (await a.tool_find("Amber"))["ref"]
    violet = (await a.tool_find("Violet"))["ref"]
    first, second = f"click @{amber}", f"click @{violet}"
    w.buttons["Amber"].place_configure(x=235)
    await c.frame()
    first_task = asyncio.create_task(a.tool_act([first], expected=RESULT))

    async def pump():
        while not c.pending.is_set() and not first_task.done():
            await asyncio.sleep(.035)
            if not c.pending.is_set():
                await c.frame()

    frames = asyncio.create_task(pump())
    await wait_observation(c.pending, first_task)
    await frames
    assert s.acting_owner is first_task and a.act_lock.locked()
    concurrent = asyncio.create_task(a.tool_act([second]))
    await asyncio.sleep(0)
    assert not concurrent.done()
    busy = await s.live_act(["click 91 242"])
    assert busy[0].startswith("busy:") and len(w.clicks) == 1
    c.release.set()
    action, queued = await asyncio.gather(first_task, concurrent)
    assert action["ran"] and not action["ok"] and not action["verified"], action
    assert "inconclusive" in action["error"]
    assert c.sent[0][1:] == ("Amber", 306, 145)
    assert not queued["ok"] and not queued["done"] and "awaits a check" in queued["error"]
    retry = await a.tool_act([first])
    assert not retry["ok"] and not retry["done"] and "awaits a check" in retry["error"]
    assert len(c.sent) == len(w.press) == len(w.clicks) == 1
    w.paint("ready")
    await c.frame()
    verified = await a.tool_check()
    assert verified["verified"] and not a.pending_click
    assert [r[0] for r in c.colors] == ["idle", "pending", "ready"]
    assert c.colors[0][1] < c.colors[1][1] < c.colors[2][1]

    # Different case. Once checked, two independent calls may serialize legitimately.
    c.searching = True
    mark = len(c.queries)
    late = asyncio.create_task(a.tool_act(['click @"Indigo"']))
    await wait_observation(c.missing, late)
    after = asyncio.create_task(a.tool_act([second]))
    await asyncio.sleep(.025)
    assert not late.done() and not after.done() and len(c.sent) == 1
    w.add("Indigo", 210, 118)
    await c.frame()
    added_ms = w.elapsed()
    result, other = await asyncio.gather(late, after)
    assert result["ok"] and other["ok"], (result, other)
    assert [r[1:] for r in c.sent] == [
        ("Amber", 306, 145), ("Indigo", 281, 145), ("Violet", 496, 242)]
    assert [r[0] for r in w.clicks] == [r[0] for r in w.press] == ["Amber", "Indigo", "Violet"]
    miss_ms, initial = c.queries[mark]
    assert "Indigo" not in initial
    wake_ms = next(t for t, names in c.queries[mark+1:] if "Indigo" in names)
    assert wake_ms >= added_ms
    c.searching = False

    # Same text, role and final geometry, new widget identity.
    old = w.buttons["Violet"]
    old.place_forget()
    replacement = w.add("Violet", 425, 215)
    await c.frame()
    assert old.winfo_id() != replacement.winfo_id()
    rejected = await a.tool_act([second])
    assert not rejected["ok"] and not rejected["done"] and "target changed" in rejected["error"], rejected
    assert len(c.sent) == len(w.clicks) == len(w.press) == 3
    assert s.acting_owner is None and not s.acting and not a.act_lock.locked() and not s.pending
    return dict(
        guest=f"linux-{platform.machine()}-xvfb", transport="in-process", result="pass",
        click_ms=w.clicks, centers=[r[1:] for r in c.sent], colors_and_frame_seq=c.colors,
        session_contention="busy", pending_queue="refused", pending_retry="refused",
        first_only_before_green=True, later_independent_calls="serialized",
        replacement="refused", missing_to_repeat_query_ms=round(wake_ms - miss_ms, 2),
        frame_to_repeat_query_ms=round(wake_ms - added_ms, 2), poll_interval_ms=AX_POLL_S*1000,
        frames=c.seq, queries=len(c.queries), unique_acks=len(c.sent))


async def main():
    window = Window()
    c = Client(window)
    try:
        await asyncio.sleep(.12)
        async with asyncio.timeout(10):
            summary = await probe(c)
    finally:
        await c.s.close()
        window.close()
    print("SKYUSE_PROBE " + json.dumps(summary, separators=(",", ":")))


with subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as wm:
    try:
        time.sleep(.45)
        if wm.poll() is not None:
            raise SystemExit("Openbox did not start.")
        asyncio.run(main())
    finally:
        wm.terminate()
