"""Drive real Studio controls in Xvfb. Only SkyUse can edit the note."""

import json
import math
import os
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

if (
    os.environ.get("SKYUSE_ISOLATED_XVFB") != "1"
    or not Path("/.dockerenv").is_file()
    or not __debug__
    or os.getuid() == 0
):
    raise SystemExit("Use the disposable offline recorder container.")
import tkinter as tk

from skyuse import Desktop
from skyuse_studio import Studio, set_language
from Xlib import XK, X, display, error
from Xlib.ext import shape, xtest

E = Path(os.environ["SKYUSE_EVIDENCE_OUT"])
W, H = 1920, 1080
root = tk.Tk()
set_language("en")
root.tk.call("tk", "scaling", 1.45)
s = Studio(root, auto_status=False)
root.geometry("1182x804+44+112")
s.go("live")
live = s.live
with Desktop() as d:
    rows = d.invoke("skyuse_windows", titles=True)["windows"]
    (window,) = [w for w in rows if w["window"].endswith("." + sys.argv[1]) and w.get("title") == "Sky Notes"]
print(window, flush=True)
_, _, w, h = window["bounds"]
assert (w, h) == (620, 804)
live.bind(window, (w, h), (40, 312, 540, 332))
bg = tk.Toplevel(root)
bg.overrideredirect(True)
bg.geometry("1920x1080+0+0")
c = tk.Canvas(bg, width=W, height=H, bg="#090d1a", highlightthickness=0)
c.pack()


def text(x, y, value, size=17, fg="#edf2ff", anchor="w", bold=False):
    return c.create_text(
        x, y, text=value, font=("Inter", -size, "bold" if bold else "normal"), fill=fg, anchor=anchor
    )


def rounded(x, y, r, b, rr, color):
    points = [
        x + rr,
        y,
        r - rr,
        y,
        r,
        y,
        r,
        y + rr,
        r,
        b - rr,
        r,
        b,
        r - rr,
        b,
        x + rr,
        b,
        x,
        b,
        x,
        b - rr,
        x,
        y + rr,
        x,
        y,
    ]
    c.create_polygon(points, smooth=1, splinesteps=30, fill=color, outline="")


for left, right in ((44, 1226), (1256, 1876)):
    rounded(left - 3, 109, right + 3, 919, 4, "#303a55")
text(44, 55, "SkyUse", 34, bold=True)
text(186, 55, "Live", 34, "#ff8bc7", bold=True)
c.create_line(282, 36, 282, 76, fill="#364059", width=2)
text(307, 55, "From draft to saved note", 25, "#c4cfe6")
c.create_oval(1463, 50, 1476, 63, fill="#78e2cd", outline="")
text(1491, 56, "LOCAL OCR", 16, "#a5e8dc", bold=True)
text(1620, 56, "MIC OFF", 16, "#aab8d5", bold=True)
rounded(1744, 33, 1877, 79, 16, "#1c2740")
timer = text(1810, 56, "00 : 00", 20, "#edf2ff", "center", True)
c.create_line(44, 958, 1876, 958, fill="#27334a", width=1)
step = text(48, 1014, "01", 33, "#ff8bc7", bold=True)
text(97, 1017, "/ 05", 20, "#8495ba")
heading = text(180, 996, "", 25, bold=True)
sub = text(180, 1034, "", 19, "#b7c5df")
keys = []
for n in range(5):
    keys.append(c.create_line(1571 + n * 63, 1015, 1620 + n * 63, 1015, fill="#394565", width=7, capstyle="round"))


def card(i, title, detail):
    c.itemconfigure(step, text=f"{i:02}")
    c.itemconfigure(heading, text=title)
    c.itemconfigure(sub, text=detail)
    for j, key in enumerate(keys):
        c.itemconfigure(key, fill=("#ff84bf" if j == i - 1 else "#6addc8" if j < i - 1 else "#384360"))


card(1, "Choose what SkyUse may do", "One window is selected. Allow focus and input for this session.")
root.update()
bg.lower()
root.lift()
root.focus_force()
root.update()
assert root.winfo_width() == 1182 and root.winfo_height() == 804, root.winfo_geometry()
print("studio", root.winfo_geometry(), "theme scale", s.t.scale)
disp = display.Display()


def position(x, y):
    xtest.fake_input(disp, X.MotionNotify, x=int(x), y=int(y))
    disp.flush()


def press(typ, key):
    xtest.fake_input(disp, typ, key)
    disp.flush()


def keycode(key):
    key = disp.keysym_to_keycode(XK.string_to_keysym(key))
    assert key
    return key


def key(key, hold=0.037):
    k = keycode(key)
    press(X.KeyPress, k)
    yield hold
    press(X.KeyRelease, k)
    yield 0.024


def move(x, y):
    now = disp.screen().root.query_pointer()
    distance = math.hypot(now.root_x - x, now.root_y - y)
    frames = round(14 + min(distance / 35, 21))
    for k in range(frames):
        t = (k + 1) / frames
        u = t * t * (3 - 2 * t)
        position(now.root_x + (x - now.root_x) * u, now.root_y + (y - now.root_y) * u)
        yield 0.016


def click(x, y):
    assert x < 1226 and 112 < y < 916, (x, y)
    yield from move(x, y)
    yield 0.1
    press(X.ButtonPress, 1)
    yield 0.081
    press(X.ButtonRelease, 1)
    yield 0.17


def aim(widget, relative=0.5):
    return (
        widget.winfo_rootx() + round(widget.winfo_width() * relative),
        widget.winfo_rooty() + widget.winfo_height() // 2,
    )


def control(name):
    for w in live.locked:
        if w.text == name:
            return w
    raise LookupError(name)


def enter(sentence):
    yield from click(*aim(live.entry, 0.17))
    assert root.focus_get() == live.entry, root.focus_get()
    for char in sentence:
        shift = char == '"' or char.isupper()
        if shift:
            press(X.KeyPress, keycode("Shift_L"))
        yield from key({'"': "apostrophe", " ": "space"}.get(char, char.lower()), 0.024)
        if shift:
            press(X.KeyRelease, keycode("Shift_L"))
        yield 0.014
    assert live.text.get() == sentence, (live.text.get(), sentence)
    yield 0.54


def approve():
    for path in (".__tk__messagebox.yes", ".__tk__messagebox.button.yes"):
        if int(root.tk.call("winfo", "exists", path)):

            def get(attr, path=path):
                return int(root.tk.call("winfo", attr, path))

            yield from click(get("rootx") + get("width") // 2, get("rooty") + get("height") // 2)
            return
    raise AssertionError(root.tk.call("winfo", "children", "."))


def notebook():
    return [json.loads(v) for v in Path(os.environ["SKYUSE_NOTE_LOG"]).read_text().splitlines() if v]


def overlays():
    out = []
    for win in disp.screen().root.query_tree().children:
        try:
            a = win.get_attributes()
            if a.map_state == X.IsViewable and a.override_redirect:
                geo = win.get_geometry()
                if (geo.width, geo.height) in ((280, 50), (80, 80)):
                    assert not win.shape_get_rectangles(shape.SK.Input).rectangles
                    out.append([geo.width, geo.x, geo.y])
        except error.BadWindow:
            continue
    return sorted(out)


log = []


def mark(name, extra=None):
    line = {"t": round(time.monotonic() - begun, 3), "event": name, "extra": extra}
    log.append(line)
    print(line, flush=True)


def events():
    data = []
    for line in s.parts.get("out", "").splitlines():
        try:
            data.append(json.loads(line))
        except ValueError:
            pass
    return data


def wait_for(status, n):
    start = time.monotonic()
    while time.monotonic() - start < 9:
        if not s.job and time.monotonic() - start > 0.6:
            raise RuntimeError((s.status.cget("text"), s.log[-800:]))
        payloads = events()
        if payloads:
            answer = payloads[-1]
            if answer.get("status") == status and answer.get("requests") == n:
                if status == "found" and [r[0] for r in overlays()] != [80, 280]:
                    yield 0.05
                    continue
                mark(status, {"data": answer, "overlays": overlays()})
                return
        yield 0.03
    raise TimeoutError((status, n, s.log[-1200:], notebook()))


def submit(i, request, goal):
    yield from enter(request)
    yield from move(*aim(live.action, 0.8))
    assert live.ready and live.action.enabled and not live.pending, live.state.cget("text")
    mark("request " + str(i))
    press(X.ButtonPress, 1)
    yield 0.064
    press(X.ButtonRelease, 1)
    yield from wait_for(goal, i)


def tour():
    yield 0.84
    yield from click(*aim(control("Bring to front"), 0.08))
    yield from click(*aim(control("Mouse and keyboard"), 0.07))
    assert live.activate.get() and live.apply.get() and not live.mic.get()
    yield 0.24
    card(2, "Find the save button", "A local text match places a pink marker on the selected app.")
    yield from enter('Show "Save note"')
    yield from click(*aim(live.action))
    mark("consent")
    yield 2.45
    mark("approve")
    yield from approve()
    yield from wait_for("found", 1)
    yield 2.32
    card(3, "Type into the focused field", "A follow-up reuses the window and the permissions you approved.")
    yield from submit(2, 'Type "Launch day"', "applied")
    assert notebook()[-1].get("title") == "Launch day", notebook()
    yield 1.65
    card(4, "Save the note", "SkyUse locates the button, clicks it and returns control.")
    yield from submit(3, 'Click "Save note"', "applied")
    assert notebook()[-1].get("event") == "saved", notebook()
    yield 1.78
    card(4, "Check the result", "Live finds “Saved” in the same window using local OCR.")
    yield from submit(4, 'Show "Saved"', "found")
    yield 2.5
    card(5, "Press Esc to end Live", "The pointer and live badge disappear. Studio resets the permissions.")
    yield 1.1
    with Desktop() as observer:
        assert observer.io.foreground() == int(window["window"].split(".")[0])
    rounded(1410, 983, 1517, 1044, 12, "#ff84bf")
    text(1463, 1014, "Esc", 25, "#171c32", "center", True)
    start = time.monotonic()
    keyid = keycode("Escape")
    press(X.KeyPress, keyid)
    mark("esc")
    gone = False
    released = False
    done = False
    for _ in range(200):
        if not gone and not overlays():
            gone = True
            mark("overlay hidden")
        if not s.job and not done:
            done = True
            mark("studio idle")
        if not released and time.monotonic() - start > 0.2:
            press(X.KeyRelease, keyid)
            released = True
        if done and gone and released:
            break
        yield 0.012
    result = json.loads(s.log.strip().splitlines()[-1])
    mark("ended", {"data": result, "counts": live.counters.cget("text"), "overlays": overlays()})
    assert not s.job and not overlays() and not any(f.get() for f in (live.activate, live.apply, live.mic))
    assert (result["reason"], result["requests"], result["applied"]) == ("manual_stop", 4, 2)
    assert [n["title"] for n in notebook() if n["event"] == "saved"] == ["Launch day"]
    yield 2.75
    mark("complete")


position(169, 292)


def clock():
    secs = int(time.monotonic() - begun)
    c.itemconfigure(timer, text=f"{secs // 60:02} : {secs % 60:02}")
    root.after(100, clock)


proc = None
ok = False


def start():
    global proc, begun
    proc = subprocess.Popen(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "x11grab",
            "-draw_mouse",
            "1",
            "-framerate",
            "30",
            "-video_size",
            "1920x1080",
            "-i",
            os.environ["DISPLAY"],
            "-an",
            "-vcodec",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "12",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(E / "skyuse-live.mp4"),
        ],
        stdin=subprocess.DEVNULL,
    )
    begun = time.monotonic()
    clock()
    tick()


flow = tour()


def tick():
    global ok
    try:
        delay = next(flow)
    except StopIteration:
        ok = True
        root.quit()
    else:
        root.after(round(1000 * delay), tick)


def fail(*exc):
    traceback.print_exception(*exc)
    root.quit()


root.report_callback_exception = fail
root.after(400, start)
root.mainloop()
if proc:
    if proc.poll() is not None:
        raise RuntimeError("The screen recorder stopped before Studio.")
    proc.send_signal(signal.SIGINT)
    if proc.wait(8) not in (0, 255):
        raise RuntimeError("The screen recorder could not finalize its file.")
    E.joinpath("events.json").write_text(
        json.dumps({"log": log, "fixture": [dict(n, t=round(n["t"] - begun, 3)) for n in notebook()]}, indent=2)
    )
if s.job:
    s.stop()
root.destroy()
disp.close()
if not ok:
    raise SystemExit(1)
movie = E / "skyuse-live.mp4"
metadata = json.loads(
    subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,pix_fmt,width,height,avg_frame_rate:format=duration,size",
            "-of",
            "json",
            str(movie),
        ]
    )
)
assert len(metadata["streams"]) == 1
video = metadata["streams"][0]
assert (video["codec_name"], video["width"], video["height"], video["pix_fmt"]) == ("h264", 1920, 1080, "yuv420p")
assert abs(float(metadata["format"]["duration"]) - log[-1]["t"]) < 1.5
stamp = next(item["t"] for item in reversed(log) if item["event"] == "found") + 1
subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(movie), "-f", "null", "-"], check=True)
subprocess.run(
    [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        str(stamp),
        "-i",
        str(movie),
        "-vf",
        "scale=1280:-2:flags=lanczos",
        "-frames:v",
        "1",
        "-compression_level",
        "9",
        str(E / "skyuse-live.png"),
    ],
    check=True,
)
print(json.dumps(metadata), flush=True)
