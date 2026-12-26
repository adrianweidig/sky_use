"""Read the three evidence states through a local preview ZIP on Windows or a private Linux X server.

Usage from a trusted checkout with the matching SkyUse release installed and Node.js on PATH:
py -3.13 -I -B test/preview_evidence.py --observe SkyUse-Codex-preview.zip
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "distribution"))
from build_codex import build, require


WINDOWS = sys.platform == "win32"


def linux_panel():
    """Present three separated labels for OCR on the isolated X11 display."""
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    # X11 window discovery requires the owning PID, published by GTK.
    tag = "SkyUse-Panel-" + secrets.token_hex(8)
    root = Gtk.Window(title=tag)
    root.set_default_size(452, 324)
    root.move(80, 200)
    css = Gtk.CssProvider()
    css.load_from_data(b'window, label { background-color: white; color: black; font: bold 30px "DejaVu Sans"; }')
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    pane = Gtk.Fixed()
    root.add(pane)
    for pos, label in enumerate(("Proof location", "Spare", "Proof location")):
        widget = Gtk.Label(label=label)
        widget.set_size_request(412, 72)
        pane.put(widget, 20, 18 + 104 * pos)
    root.connect("destroy", Gtk.main_quit)
    root.show_all()
    GLib.io_add_watch(sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_HUP, lambda *_: root.destroy())
    GLib.timeout_add_seconds(70, root.destroy)
    GLib.timeout_add(350, lambda: print(f"{root.get_window().get_xid()}.{os.getpid()}", tag, flush=True))
    Gtk.main()


@asynccontextmanager
async def child(*args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NODE_")}
    p = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        env=env, creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0,
    )
    try:
        yield p
    finally:
        p.stdin.close()
        try:
            await asyncio.wait_for(p.wait(), 8)
        except TimeoutError:
            if p.returncode is None:
                p.kill()
            await p.wait()
            raise
        require(p.returncode == 0, "Test process interrupted.")


class Preview:
    def __init__(self, process):
        self.p = process
        self.seq = 0

    async def send(self, method, params, notify=False):
        self.seq += 1
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            msg["id"] = self.seq
        self.p.stdin.write((json.dumps(msg) + "\n").encode())
        await self.p.stdin.drain()
        if not notify:
            data = json.loads(await asyncio.wait_for(self.p.stdout.readline(), 35))
            require(data.get("id") == self.seq and "result" in data, "Unexpected MCP response.")
            return data["result"]

    async def call(self, tool, **params):
        require(tool in {"status", "windows", "start", "inspect", "verify", "stop"}, "Unexpected tool.")
        r = await self.send("tools/call", dict(name="skyuse_" + tool, arguments=params))
        value = json.loads(r["content"][0]["text"])
        if r.get("isError"):
            code = value.get("error", "unknown")
            raise RuntimeError(f"skyuse_{tool} failed ({code}).")
        return value

    async def check(self, panel, delayed=False):
        line = await asyncio.wait_for(panel.stdout.readline(), 5)
        handle, tag = line.decode("ascii").split()
        require(handle.split(".")[1] == str(panel.pid) and re.fullmatch(r"SkyUse-Panel-[a-f0-9]{16}", tag),
                "Unknown panel.")
        result = await self.call("windows", query=tag, titles=False)
        require(not result["truncated"] and len(result["windows"]) == 1, "Expected one test panel.")
        w = result["windows"][0]
        require("title" not in w and w["foreground"] is (not WINDOWS) and panel.returncode is None,
                "Test panel changed focus.")
        start = await self.call("start", window=w["window"], access="observe",
                                goal="Check the neutral labels without input.", success_label="Proof location")
        token = start["session"]
        try:
            require(start["access"] == "observe" and start["foreground"] is w["foreground"], "Unexpected access.")
            if delayed:
                # The default Windows source may recover only inside this crop.
                found = await self.call("inspect", session=token, match="Proof location",
                                        region=[12, 48, 203, 138])
                require(found["matches"] == 1 and not found["omitted"] and found["foreground"] is False
                        and found["labels"] == [dict(label="Proof location")]
                        and found.get("source") == "ocr" and found.get("fallback") == "uia_timeout",
                        "Expected one read-only OCR recovery after a confirmed UIA timeout.")
                print("uia_timeout", found["matches"], found["source"], flush=True)
                return
            found = await self.call("inspect", session=token, match="Proof location", ocr=not WINDOWS)
            require(found["matches"] == 2 and not found["omitted"] and found["foreground"] is w["foreground"] and
                    all("target" not in item for item in found["labels"]), "Expected two read-only labels.")
            # Windows UIA uses left, middle and right buttons. X11 OCR reads rows.
            empty, first = (([225, 48, 204, 138], [12, 48, 203, 138]) if WINDOWS else
                            ([12, 124, 424, 82], [12, 18, 424, 92]))
            for box, expected, count in ((empty, "not_observed", 0), (None, "uncertain", 2),
                                         (first, "verified", 1)):
                require(panel.returncode is None, "Panel closed.")
                v = await self.call("verify", session=token, **({"region": box} if box else {}))
                require(v.get("status") == expected and v["matches"] == count and
                        v["verified"] is (expected == "verified"), f"Expected {expected}.")
                print(expected, count, v["source"], flush=True)
        finally:
            require((await self.call("stop", session=token))["stopped"], "Reader did not stop.")


async def verify(archive, delayed=False):
    require(not delayed or WINDOWS, "Delayed UI Automation is a Windows test.")
    node = shutil.which("node.exe" if WINDOWS else "node")
    require(node, "Install Node.js 18 or later first.")
    trusted = build()
    with archive.open("rb") as f:
        require(f.read(len(trusted) + 1) == trusted, "ZIP differs from this checkout.")
    with tempfile.TemporaryDirectory() as work:
        with zipfile.ZipFile(io.BytesIO(trusted)) as z:
            version = json.loads(z.read("plugin.json"))["version"]
            z.extractall(work)
        async with child(node, "server/index.cjs", cwd=work) as server:
            client = Preview(server)
            hello = await client.send("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                                                        clientInfo=dict(name="skyuse-evidence", version="1")))
            server_info = hello["serverInfo"]
            require(server_info["name"] == "skyuse" and server_info["version"] == version,
                    "Preview server identity differs from the packaged manifest.")
            await client.send("notifications/initialized", {}, notify=True)
            tools = (await client.send("tools/list", {}))["tools"]
            status = await client.call("status")
            require(len(tools) == 9 and status["connection"] == "local", "Expected nine local preview tools.")
            require(status["version"] == version, f"Use SkyUse {version} for this release check.")
            print("SkyUse", status["version"], "with Codex preview", version, "and", len(tools), "tools", flush=True)
            fixture = HERE / "parallel_panel.py" if WINDOWS else Path(__file__).resolve()
            async with child(sys.executable, "-I", "-B", str(fixture),
                             "--evidence", *(["--delayed"] if delayed else []), cwd=work) as panel:
                await client.check(panel, delayed=delayed)
    print("Reader stopped. No focus or input requested.")


if __name__ == "__main__":
    if not WINDOWS:
        if not (sys.platform == "linux" and os.environ.get("SKYUSE_ISOLATED_XVFB") == "1"
                and Path("/.dockerenv").is_file() and sorted(os.listdir("/sys/class/net")) == ["lo"]
                and os.environ.get("XDG_SESSION_TYPE") == "x11" and not os.environ.get("WAYLAND_DISPLAY")):
            raise SystemExit("Use an isolated offline Xvfb container on Linux.")
        if sys.argv[1:] == ["--evidence"]:
            linux_panel()
            raise SystemExit(0)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--observe", type=Path, required=True, metavar="ARCHIVE")
    parser.add_argument("--delayed", action="store_true", help="Exercise a slow Windows provider and local OCR.")
    args = parser.parse_args()
    asyncio.run(verify(args.observe, delayed=args.delayed))
