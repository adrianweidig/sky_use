"""Opt-in real Chromium interoperability check for the SkyUse page adapter.

Run with Playwright and its Chromium installed. Use --companion PYTHON for
the Python environment with the companion requirements. No existing profile,
browser session, platform window, desktop input or remote URL is used.
"""
from __future__ import annotations

import argparse
import asyncio
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "test" / "browser_e2e.py"
NOTE = "Résumé · 10 €"
PLAN = [{"op": "type", "target": 2, "text": NOTE}, {"op": "press", "target": 4}]
HTML = """<!doctype html><meta charset="utf-8"><title>SkyUse test note</title>
<style>input,button{padding:10px;margin:12px}body{font:18px system-ui}</style>
<input id="urgent" type="checkbox" aria-label="Urgent">
<input id="note" type="text" aria-label="Note">
<button id="reset">Reset</button><button id="save">Save</button>
<input type="password" aria-label="Private field">
<button hidden>Hidden action</button>
<output id="result">Empty</output><span id="events"></span>
<script>
const byId=id=>document.getElementById(id);
byId("reset").onclick=()=>byId("events").textContent+="reset ";
byId("urgent").onclick=()=>byId("events").textContent+="urgent ";
byId("note").oninput=()=>byId("events").textContent+="input ";
byId("save").onclick=()=>{
  byId("events").textContent+="save ";
  byId("result").textContent=byId("note").value;
};
</script>"""


class Fixture(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path != "/test":
            self.send_error(404)
            return
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


async def exercise():
    sys.path.insert(0, str(ROOT / "vendor" / "freefall" / "src"))
    from freefall.act.browser import bind
    from freefall.commands import Command, parse_line
    from freefall.config import Config
    from freefall.server.session import Session
    from freefall.types import Frame

    request = json.load(sys.stdin)
    grant = request["grant"]
    assert request["plan"] == PLAN and grant["origin"].startswith("http://127.0.0.1:")
    # A transport check: a checked plan is already available. No provider is called.
    cfg = Config(provider="ollama:fixture", decider="local", stt="off", browser_lane=grant)
    session = Session(cfg, ws=object())
    session.owner, session.capture_mode = True, "app"
    session.target_app, session.mode = grant["target_app"], "background"
    session.modes = {"background", "dry-run"}
    lane = bind(session)
    timings = []
    try:
        # Only the sequence and geometry are used. The adapter receives no desktop pixels.
        frame = session.ring.push(Frame(b"", 960, 720, session.clock.now()))
        for item in request["plan"]:
            start = time.perf_counter()
            table = await lane.read(frame, lambda: False)
            assert [v["title"] for v in table.elements.values()] == ["Urgent", "Note", "Reset", "Save"]
            assert table.page_only
            read = time.perf_counter()
            line = item["op"] + " #" + str(item["target"])
            if "text" in item:
                line += " " + json.dumps(item["text"], ensure_ascii=False)
            cmd = parse_line(line, elements=table)
            assert isinstance(cmd, Command)
            sent = await lane.act(cmd, frame, lambda: False)
            end = time.perf_counter()
            assert sent
            timings.append(dict(action=item["op"], scan_ms=round(1000*(read-start), 2),
                                dispatch_ms=round(1000*(end-read), 2)))
        await lane.check_current(lambda: False)
        print(json.dumps(timings))
    finally:
        await lane.close()


def run(args):
    from playwright.sync_api import sync_playwright
    plan = PLAN
    if args.actions:
        plan = json.loads(args.actions.read_text(encoding="utf-8"))
        if plan != PLAN:
            raise ValueError("This test accepts the exact two fixture actions only.")
    tmp = Path(tempfile.gettempdir())
    profile = tmp / ("skyuse-browser-" + uuid.uuid4().hex)
    profile.mkdir(mode=0o700)
    original = profile.stat()
    if profile.resolve().parent != tmp.resolve():
        raise ValueError("Unexpected temporary directory.")
    try:
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server, sync_playwright() as pw:
            origin = f"http://127.0.0.1:{server.server_port}"
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
            context = pw.chromium.launch_persistent_context(
                profile, headless=True, viewport=dict(width=960, height=720),
                args=["--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                      "--disable-extensions", "--disable-background-networking", "--disable-sync"],
                service_workers="block",
            )
            try:
                context.route("**/*", lambda route: route.continue_() if route.request.url == origin+"/test"
                              else route.abort())
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(origin+"/test")
                page.wait_for_selector("#note")
                assert len(context.pages) == 1
                own = context.new_cdp_session(page)
                target = own.send("Target.getTargetInfo")["targetInfo"]
                own.detach()
                assert target["url"] == origin+"/test" and target["type"] == "page"
                with (profile / "DevToolsActivePort").open("rb") as file:
                    port = int(file.readline(7))
                grant = dict(profile=str(profile), port=port, target_id=target["targetId"],
                             origin=origin, target_app="Chromium", expires_at=int(time.time())+60, allow_input=True)
                done = subprocess.run([str(args.companion), "-I", "-B", "-X", "utf8", str(SCRIPT), "--worker"],
                                      input=json.dumps({"plan": plan, "grant": grant}), text=True,
                                      encoding="utf-8", capture_output=True, timeout=30)
                if done.returncode:
                    raise RuntimeError(done.stderr[-1400:])
                assert page.locator("#result").inner_text() == NOTE
                assert page.locator("#events").inner_text().strip() == "input save"
                assert not page.locator("#urgent").is_checked()
                print(json.dumps({"chromium": context.browser.version, "checks": "ok",
                                  "actions": json.loads(done.stdout), "events": ["input", "save"]}))
            finally:
                context.close()
                server.shutdown()
    finally:
        if (profile.is_dir() and not profile.is_symlink() and profile.resolve().parent == tmp.resolve()
                and os.path.samestat(original, profile.stat())):
            shutil.rmtree(profile)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--companion", type=Path, default=sys.executable)
    parser.add_argument("--actions", type=Path)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.worker:
        asyncio.run(exercise())
    else:
        run(options)
