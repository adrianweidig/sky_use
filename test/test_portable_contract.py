"""Headless MCP contract checks. No platform backend, screen or model is used."""
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from types import SimpleNamespace
import unittest


PORTABLE = ("darwin", "linux")
CORE = {"windows", "memory", "status", "start", "inspect", "observe", "run", "control", "stop"}
TOKEN = "ab" * 12
REGION = [5, 6, 70, 40]
IMAGE = "c3ludGhldGljLWltYWdl"
RUN = dict(session=TOKEN, plan=[dict(action="move", target="Test")])
CONTROL = dict(session=TOKEN, region=REGION, allowed=["x"],
               options=[dict(keys=["x"], description="Test")])


def probe(target):
    """Run before the first skytools import in a separate interpreter per OS."""
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS"):
        os.environ.pop(key, None)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    sys.platform = target
    platform.system = lambda: {"darwin": "Darwin", "linux": "Linux", "win32": "Windows"}[target]
    blocked = []

    def deny_access(event, args):
        if (event.startswith(("socket.", "subprocess.", "ctypes.dlopen", "os.startfile"))
                or event in ("os.system", "os.exec", "os.posix_spawn")
                or event == "import" and args[0].split(".")[0] in
                {"AppKit", "Quartz", "Xlib", "tkinter", "pynput", "pyautogui"}):
            blocked.append(event)
            raise AssertionError(f"Unexpected system access during MCP contract check: {event}")

    sys.addaudithook(deny_access)
    import skytools
    init = skytools.reply({"method": "initialize"})
    tools = skytools.reply({"method": "tools/list"})["tools"]

    # Inject a hostile picture even when the caller did not request one.
    # Only the public reply path may release a preview to the client.
    forwarded = []

    def backend(name, args):
        forwarded.append([name, args])
        result = {"_preview_jpeg": IMAGE}
        if args.get("timeout_ms") == 9:
            result["error"] = "Synthetic failure"
        return result

    def ensure(ok, text):
        if not ok:
            raise ValueError(text)

    sys.modules["skyportable"] = SimpleNamespace(invoke=backend)
    sys.modules["engine"] = SimpleNamespace(ensure=ensure, window_id=lambda _: None)
    sys.modules["sky"] = SimpleNamespace(client=lambda token, req: backend("legacy", req),
                                         start=lambda **args: backend("legacy", args))
    cases = {}

    def call(key, tool, **args):
        forwarded.clear()
        params = dict(name="skyuse_" + tool, arguments=args)
        reply = skytools.reply(dict(method="tools/call", params=params))
        cases[key] = dict(reply=reply, forwarded=forwarded.copy())

    if target in PORTABLE:
        call("no_goal", "start", window="110.22")
        call("no_session", "observe", preview=True, region=REGION)
        for tool, args in (("run", RUN), ("control", CONTROL)):
            call(tool + "_missing", tool, **args)
            call(tool + "_integer", tool, **args, apply=1)
            call(tool + "_dry", tool, **args, apply=False)
            call(tool + "_apply", tool, **args, apply=True)
        call("guarded","run",session=TOKEN,plan=RUN["plan"]*2,apply=True,guard_region=REGION)
        call("bad_guard","run",**RUN,apply=True,guard_region=REGION)
        for key, args in {
            "default": {}, "off": dict(preview=False, region=REGION),
            "crop": dict(preview=True, region=REGION),
            "error": dict(preview=True, region=REGION, timeout_ms=9),
            "no_region": dict(preview=True),
            "combined": dict(preview=True, region=REGION, assess="Test"),
        }.items():
            call(key, "observe", session=TOKEN, **args)
    print(json.dumps(dict(init=init, tools=tools, cases=cases, blocked=blocked)))


def descriptions(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == "description" and isinstance(value, str):
                yield value
            yield from descriptions(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from descriptions(item)


class PortableContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = {}
        cls.tools = {}
        for target in ("win32", *PORTABLE):
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", __file__, "--probe", target],
                                  stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                                  timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode:
                raise AssertionError(f"Headless {target} discovery failed: {proc.stderr}")
            data = cls.probes[target] = json.loads(proc.stdout)
            cls.tools[target] = {tool["name"]: tool for tool in data["tools"]}

    def test_headless_discovery_offers_only_supported_tools(self):
        for target in PORTABLE:
            with self.subTest(target=target):
                data, tools = self.probes[target], self.tools[target]
                self.assertEqual(data["blocked"], [])
                self.assertEqual(len(tools), len(data["tools"]))
                self.assertFalse({"skyuse_demo", "skyuse_pipeline"} & tools.keys())
                self.assertFalse({"skyuse_" + name for name in CORE} - tools.keys())

    def test_instructions_and_tool_descriptions_match_platform(self):
        unsupported = re.compile(r"\b(?:Windows|HWND|UIA)\b|skyuse_(?:demo|pipeline)\b", re.I)
        for target in PORTABLE:
            with self.subTest(target=target):
                data = self.probes[target]
                text = [data["init"].get("instructions", ""), *descriptions(data["tools"])]
                self.assertEqual(sorted(set(unsupported.findall("\n".join(text)))), [])
                plan = self.tools[target]["skyuse_run"]["inputSchema"]["properties"]["plan"]
                self.assertNotIn("uia", plan["items"]["properties"].get("via", {}).get("enum", []))

    def test_required_fields_and_safety_constraints_match_windows(self):
        for target in PORTABLE:
            for name in sorted(CORE):
                with self.subTest(target=target, tool=name):
                    key = "skyuse_" + name
                    reference = self.tools["win32"][key]["inputSchema"]
                    schema = self.tools[target][key]["inputSchema"]
                    self.assertEqual(set(schema["required"]), set(reference["required"]))
                    self.assertFalse(schema["additionalProperties"])
                    for field in ("goal", "session", "preview", "region", "apply"):
                        def rules(value):
                            return {k: v for k, v in value["properties"].get(field, {}).items()
                                    if k != "description"}
                        self.assertEqual(rules(schema), rules(reference), field)

    def test_missing_fields_or_unsafe_preview_never_reach_backend(self):
        for target in PORTABLE:
            for key in ("no_goal", "no_session", "no_region", "combined", "run_missing",
                        "control_missing", "run_integer", "control_integer"):
                with self.subTest(target=target, case=key):
                    case = self.probes[target]["cases"][key]
                    self.assertTrue(case["reply"]["isError"])
                    self.assertEqual(case["forwarded"], [])

    def test_explicit_apply_flag_is_forwarded_unchanged(self):
        for target in PORTABLE:
            for tool, args in (("run", RUN), ("control", CONTROL)):
                for suffix, apply in (("_dry", False), ("_apply", True)):
                    with self.subTest(target=target, tool=tool, apply=apply):
                        case = self.probes[target]["cases"][tool + suffix]
                        self.assertFalse(case["reply"]["isError"])
                        self.assertEqual(case["forwarded"], [["skyuse_" + tool, dict(args, apply=apply)]])

    def test_guard_does_not_load_a_native_library_or_authorize_a_picture(self):
        for target in PORTABLE:
            data=self.probes[target]
            good=data["cases"]["guarded"]
            self.assertFalse(good["reply"]["isError"])
            self.assertEqual(len(good["reply"]["content"]),1)
            self.assertEqual(good["forwarded"][0][1]["guard_region"],REGION)
            self.assertFalse(data["cases"]["bad_guard"]["forwarded"])

    def test_only_successful_explicit_observe_crop_returns_an_image(self):
        for target in PORTABLE:
            for key, case in self.probes[target]["cases"].items():
                with self.subTest(target=target, case=key):
                    reply = case["reply"]
                    if key in ("default", "off", "crop", "error"):
                        self.assertEqual(reply["isError"], key == "error")
                    text, *images = reply["content"]
                    self.assertEqual(text["type"], "text")
                    self.assertNotIn(IMAGE, text["text"])
                    self.assertNotIn("_preview_jpeg", text["text"])
                    expected = [dict(type="image", mimeType="image/jpeg", data=IMAGE)] if key == "crop" else []
                    self.assertEqual(images, expected)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        probe(sys.argv[2])
    else:
        unittest.main()
