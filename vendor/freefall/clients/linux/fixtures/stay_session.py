"""Loopback MCP → Rust → real GTK, only inside the Linux Xvfb fixture."""

import asyncio
import base64
import contextlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import socket
import sys
from PIL import Image

from freefall import mcp
from freefall.config import Config
from freefall.server import serve, socket_path


async def until(check, timeout=5.0):
    async with asyncio.timeout(timeout):
        while not check():
            await asyncio.sleep(0.025)


def element(lines, name):
    hits = [re.search(r"#([0-9]+)\b", line) for line in lines if f'"{name}"' in line]
    assert len(hits) == 1 and hits[0], (name, lines)
    return hits[0][0]


async def exercise(binary, port, target, sibling):
    def status(path):
        return json.loads(path.read_text(encoding="utf-8"))

    before = status(sibling)
    pid = status(target)["pid"]
    assert pid != before["pid"]
    assert Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0").count(os.fsencode(target)) == 1
    window = os.getenv("FREEFALL_E2E_WINDOW") == "1"
    extra = ["--window-title", "Freefall Fixture freefall-fixture"] if window else []
    proc = await asyncio.create_subprocess_exec(
        binary, "--stay", "20", "--private", f"pid:{pid}", "--mode", "background",
        "--brain", f"ws://127.0.0.1:{port}/v1/session", "--yes",
        *extra,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL,
    )
    bridge = mcp.Bridge()
    assert bridge.require_client
    log = bytearray()
    try:
        async with asyncio.timeout(12):
            while True:
                line = await proc.stdout.readline()
                log.extend(line)
                assert line, "client ended before --stay"
                if b"external driver ready:" in line:
                    break
            first = await bridge.call("observe")
            assert first["mode"] == "background" and first["jpeg"] and not first["tasks"]
            if window:
                image = Image.open(BytesIO(base64.b64decode(first["jpeg"])))
                assert image.size == (320, 240) and image.getbbox() is None
                assert "Other same-process button" not in str(first["elements"])
                assert not (Path.home() / ".freefall/client-consent.json").exists()
            name = element(first["elements"], "Name")
            await bridge.call("act", lines=[f'type {name} "Probe"'])
            await until(lambda: status(target)["name"] == "Probe")
            second = await bridge.call("observe")
            assert second["seq"] > first["seq"]
            button = element(second["elements"], "Press me")
            await bridge.call("act", lines=[f"press {button}"])
            await until(lambda: status(target)["pressed"] == 1)
            assert status(sibling)["pressed"] == before["pressed"] == 0
            assert status(sibling)["name"] == before["name"] == ""
            stop = await asyncio.create_subprocess_exec(
                binary, "stop", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            await stop.communicate()
            assert stop.returncode == 0
            assert await proc.wait() == 0
        print("PASS: local MCP observed private GTK elements, typed, observed again, pressed once and stopped.")
    finally:
        await bridge.close()
        if proc.returncode is None:
            proc.terminate()
        output, _ = await proc.communicate()
        if sys.exc_info()[0] or proc.returncode:
            print((log + output).decode("utf-8", "replace"), file=sys.stderr)


async def main():
    if os.environ.get("FREEFALL_LINUX_E2E") != "1" or os.environ.get("FREEFALL_E2E_INNER") != "1":
        raise SystemExit("use linux/scripts/e2e.sh")
    target, sibling = (Path(os.environ[key]) for key in ("FREEFALL_FIXTURE_STATUS", "FREEFALL_OTHER_STATUS"))
    root = Path.home().parent
    if target.parent != root or sibling.parent != root or not root.name.startswith("linux-e2e."):
        raise SystemExit("not a private fixture home")
    if ":" + (root / "display").read_text().strip() != os.environ.get("DISPLAY"):
        raise SystemExit("not on the fixture display")
    cfg = Config(provider="fake:demo", decider="local", stt="off", dry_run=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    os.environ["FREEFALL_PORT"] = str(port)
    os.environ["FREEFALL_MCP_REQUIRE_CLIENT"] = "1"
    path = Path(socket_path(port))
    assert not path.exists()
    server = asyncio.create_task(serve("127.0.0.1", port, cfg))
    try:
        await until(lambda: server.done() or path.exists())
        if server.done():
            await server
        await exercise(sys.argv[1], port, target, sibling)
    finally:
        server.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await server


if __name__ == "__main__":
    asyncio.run(main())
