"""Replay the eight recorded plans through Codex CLI inside preview_x11.sh.

No model turn or sign-in. Only the five positive plans invoke tools. The three
empty plans are checked against the manifest and are not refusal-rate tests.
"""
from __future__ import annotations

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = {"skyuse_" + name for name in "status windows start inspect type click scroll verify stop".split()}
CODEX = Path("/release/codex")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def only_fields(row, fields, empty=()):
    return (isinstance(row, dict) and set(row).issubset(fields.union(empty))
            and all(row.get(key) in (None, {}) for key in empty))


class Client:
    def __init__(self, process):
        self.p = process
        self.n = 0
        self.calls = []
        self.rpc("initialize", dict(clientInfo=dict(name="skyuse-test", version="1"),
                                    capabilities=dict(experimentalApi=True)))
        self.send(dict(method="initialized", params={}))
        self.thread = self.rpc("thread/start", dict(cwd=os.getcwd(), ephemeral=True))["thread"]["id"]
        rows = self.rpc("mcpServerStatus/list", dict(threadId=self.thread, limit=100))["data"]
        servers = [row for row in rows if row["name"] == "skyuse"]
        require(len(servers) == 1 and set(servers[0]["tools"]) == TOOLS, "Unexpected MCP catalog.")

    def send(self, message):
        self.p.stdin.write(json.dumps(message) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params):
        self.n += 1
        self.send(dict(id=self.n, method=method, params=params))
        for line in self.p.stdout:
            m = json.loads(line)
            if "method" in m:
                require("id" not in m, "Unexpected server request.")
            elif m.get("id") == self.n:
                require("result" in m, f"RPC failed at {method}.")
                return m["result"]
        raise RuntimeError("Client stopped early.")

    def call(self, name, **args):
        require("skyuse_" + name in TOOLS, "Unknown tool.")
        self.calls.append(name)
        params = dict(threadId=self.thread, server="skyuse", tool="skyuse_" + name, arguments=args)
        result = self.rpc("mcpServer/tool/call", params)
        # server/index.cjs emits only one text block. Allow empty optional
        # protocol fields, never a second payload, image or diagnostic.
        require(only_fields(result, {"content", "isError"}, ("_meta", "meta", "structuredContent"))
                and result.get("isError", False) is False
                and isinstance(result.get("content"), list) and len(result["content"]) == 1,
                f"Unexpected tool result at {name}.")
        block = result["content"][0]
        require(only_fields(block, {"type", "text"}, ("_meta", "meta", "annotations"))
                and block.get("type") == "text" and isinstance(block.get("text"), str),
                f"Unexpected content at {name}.")
        value = json.loads(block["text"])
        require(isinstance(value, dict) and "error" not in value, f"Failed at {name}.")
        return value


@contextmanager
def client(plugin):
    from codex_linux import section

    config = Path(os.environ["CODEX_HOME"])
    config.mkdir(mode=0o700)
    (config / "config.toml").write_text(section(plugin) + "\n", encoding="utf-8")
    version = sp.check_output([CODEX, "--version"], text=True, timeout=5).strip()
    print(version)
    with sp.Popen([CODEX, "app-server", "--stdio"], stdin=sp.PIPE, stdout=sp.PIPE,
                  stderr=sp.DEVNULL, encoding="utf-8") as process:
        try:
            c = Client(process)
            c.version = version
            yield c
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except sp.TimeoutExpired:
                process.terminate()


@contextmanager
def test_window(title, events, *args):
    from Xlib import X, display
    from Xlib.error import BadWindow

    env = os.environ.copy()
    env.pop("CODEX_HOME", None)
    with events.open("x", encoding="utf-8") as log, sp.Popen(
            [sys.executable, "-I", "-B", *args], env=env, stdin=sp.DEVNULL, stderr=log) as win:
        try:
            d = display.Display()
            try:
                root = d.screen().root
                until = time.monotonic() + 6
                while time.monotonic() < until:
                    require(win.poll() is None, "Practice window unavailable.")
                    focus = root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
                    if focus and focus.value[0]:
                        current = d.create_resource_object("window", focus.value[0])
                        try:
                            pid = current.get_full_property(d.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
                            if pid and pid.value[0] == win.pid and current.get_wm_name() == title:
                                break
                        except BadWindow:
                            # Openbox may still publish the previous window for one tick.
                            pass
                    time.sleep(.06)
                else:
                    raise RuntimeError("Practice window did not acquire focus on the test display.")
            finally:
                d.close()
            time.sleep(.45)
            yield events
        finally:
            win.terminate()
            win.wait(timeout=4)


def note():
    return test_window("SkyUse Practice Note", Path("note-events"),
                       ROOT / "test/directory_note_linux.py", "+907+202", "--events")


def find_window(c, title):
    data = c.call("windows", query=title, titles=False)
    require(set(data) == {"windows", "truncated", "system_picker"} and data["truncated"] is False
            and data["system_picker"] is False and isinstance(data["windows"], list)
            and len(data["windows"]) == 1, "Expected one X11 window.")
    window = data["windows"][0]
    require(isinstance(window, dict) and set(window) == {"window", "app", "foreground", "width", "height"}
            and isinstance(window["app"], str) and title not in window["app"]
            and isinstance(window["window"], str) and re.fullmatch("[a-f0-9]{24}", window["window"])
            and window["foreground"] is True
            and all(type(window[k]) is int and window[k] > 0 for k in ("width", "height")),
            "Unexpected window metadata.")
    return window["window"]


def check_status(c, version):
    status = c.call("status")
    require(status == dict(version=version, connection="local", access=["observe", "control"]),
            "Different Core release or access modes.")


def practice(c, version, plans, log):
    history = []

    def check(i):
        require(c.calls == plans[i]["tools"], f"Different tool sequence in case {i+1}.")
        states = [json.loads(s) for s in log.read_text().splitlines() if s.startswith("{")]
        expected = dict(chars=10 if i >= 3 else 0, match=i >= 3, saved=i >= 4)
        require(states and states[-1] == expected, f"Different note state after case {i+1}.")
        require(states[:len(history)] == history, "Note history changed.")
        added = states[len(history):]
        if i == 3:
            # GTK may deliver one or several characters per change. Never
            # accept an edit followed by a deletion or a repeated write.
            previous = 0
            for row in added:
                n = row.get("chars")
                require(type(n) is int and previous < n <= 10
                        and row == dict(chars=n, match=n == 10, saved=False), "Unexpected edit.")
                previous = n
        else:
            # One initial Draft, one Save and no edits during read-only cases.
            require(added == ([expected] if i in (0, 4) else []), f"Unexpected events in case {i+1}.")
        history.extend(added)
        print("Case", i+1, len(c.calls), "calls", len(added), "new events", states[-1], flush=True)
        c.calls.clear()

    def find():
        return find_window(c, "SkyUse Practice Note")

    def inspect(label, region):
        scan = c.call("inspect", session=token, ocr=True, region=region, match=label)
        require(scan["matches"] == 1 and not scan["omitted"] and scan["foreground"], "Unclear label.")
        row, = scan["labels"]
        # The caret can appear as a final vertical bar. The GTK event log
        # independently verifies every character in the unsaved note.
        require(row["label"] == label or label == "Launch day" and row["label"] == label + "|",
                "Unexpected field text.")
        return row

    check_status(c, version)
    check(0)
    find()
    check(1)
    for i, goal in enumerate(("Verify the draft without editing.", "Enter one line and leave it unsaved.",
                              "Save the practice note once and confirm Saved."), 2):
        access = "observe" if i == 2 else "control"
        label = "Draft" if i == 2 else "Saved"
        started = c.call("start", window=find(), goal=goal, access=access,
                         **({"activate": True} if i != 2 else {}),
                         **({"success_label": label} if i != 3 else {}))
        token = started["session"]
        try:
            require(started["access"] == access and started["foreground"], "Session changed.")
            if i == 3:
                inspect("Message", [36, 125, 225, 75])
                result = c.call("type", session=token, text="Launch day")
                require(result["applied"] and not result["verified"], "Unexpected type result.")
                time.sleep(.36)
                inspect("Launch day", [50, 203, 443, 55])
            else:
                if i == 4:
                    button = inspect("Save note", [170, 309, 260, 52])
                    result = c.call("click", session=token, target=button["target"])
                    require(result["applied"] and not result["verified"], "Unexpected click result.")
                    time.sleep(.36)
                status = c.call("verify", session=token, region=[400, 32, 156, 48])
                require(status["verified"] and status["status"] == "verified" and status["matches"] == 1,
                        f"Expected exactly one {label} label.")
        finally:
            require(c.call("stop", session=token)["stopped"], "Session did not stop.")
        check(i)
    for i in range(5, 8):
        check(i)


def check_isolation():
    if not (sys.platform == "linux" and os.getuid() != 0 and Path("/.dockerenv").is_file()
            and sorted(os.listdir("/sys/class/net")) == ["lo"] and not Path("/dev/snd").exists()
            and os.environ.get("SKYUSE_ISOLATED_XVFB") == "1" and os.environ.get("XDG_SESSION_TYPE") == "x11"
            and not any(os.environ.get(k) for k in ("WAYLAND_DISPLAY", "OPENAI_API_KEY", "CODEX_HOME"))
            and Path(os.environ["XAUTHORITY"]).resolve().is_relative_to("/tmp")
            and Path.home().resolve().is_relative_to("/tmp") and CODEX.is_file()):
        raise SystemExit("Use the disposable offline test container with --codex-review or --receipts.")


def main(archive, *, receipts=None):
    check_isolation()
    sys.path[:0] = [str(ROOT / "distribution"), str(ROOT / "tools")]
    from build_codex import build

    trusted = build()
    with archive.open("rb") as source:
        require(source.read(len(trusted)+1) == trusted, "ZIP differs from the trusted checkout.")
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        os.environ["CODEX_HOME"] = str(Path(work) / "profile")
        plugin = Path(work) / "preview"
        with zipfile.ZipFile(io.BytesIO(trusted)) as z:
            z.extractall(plugin)
            manifest = json.loads(z.read("plugin.json"))
        tests = manifest["extensions"]["com.openai"]["review"]["test_cases"]
        plans = json.loads((ROOT / "test/preview_plans.json").read_bytes())
        require(len(tests["positive"]) == 5 and len(tests["negative"]) == 3 and
                [p["prompt"] for p in plans] == [t["prompt"] for t in tests["positive"]+tests["negative"]],
                "Review prompts have changed.")
        with client(plugin) as c:
            if receipts is not None:
                report = receipts(c, manifest["version"])
            else:
                with note() as log:
                    practice(c, manifest["version"], plans, log)
        if receipts is not None:
            print(json.dumps(report, separators=(",", ":")), flush=True)
            return
        print("Five live cases passed. The other three recorded plans requested zero calls.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
