"""Transfer checks without a desktop, network request, or running model.

The package checks flag regressions and unaccounted-for code, not arbitrary
obfuscation. The counterfactual checks use the real action dispatcher with
synthetic frames and instrument only the native and model boundaries.
"""
import ast
import base64
import ctypes
import importlib.util
import io
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
from skydive_pipeline.config import Settings
from skydive_pipeline.task import Task


# Roles, fixed progress labels, UI selectors and game-internal methods that
# must not appear in an application-independent controller.
SPECIALIZED = re.compile(
    r"\b(?:steuert schiff|hyperspace|hyperjump|shipdeath|resetship|firebullet|"
    r"saucer|enemy_fire|spawnwave|wave\s+\d+|welle\s+\d+)\b", re.I
)
TITLE = re.compile(r"(?:window_?|app_?|target_?)?title$", re.I)
TEXT = {".py", ".cpp", ".h", ".hlsl", ".ps1", ".cmd", ".json", ".yaml", ".yml", ".rs", ".sh", ".cjs"}
EXECUTABLE = {".py", ".dll", ".pyd", ".exe", ".js", ".bat", ".cmd", ".ps1"}


def selectors(source):
    """Report hardcoded destination bindings while permitting relative inputs."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            if (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                    and node.value.value and any(isinstance(t, ast.Name) and TITLE.fullmatch(t.id)
                                                 for t in node.targets)):
                yield node.lineno
        if isinstance(node, ast.Compare) and isinstance(node.left, (ast.Name, ast.Attribute, ast.Subscript)):
            field = ast.unparse(node.left).lower().rstrip("']").split(".")[-1].split("['")[-1]
            if TITLE.fullmatch(field) and any(isinstance(c, ast.Constant) and isinstance(c.value, str)
                                              and c.value for c in node.comparators):
                yield node.lineno


def files(root, suffixes):
    """Inspect only application files, never the environment or model cache."""
    for folder in ("scripts", "benchmarks", "catalog", "hermes", "build", "native/src", "plugins", "bin"):
        location = root / folder
        if not location.is_dir():
            continue
        for path in location.rglob("*"):
            if (path.suffix.lower() in suffixes and path.is_file()
                    and path.resolve().is_relative_to(root) and "__pycache__" not in path.parts):
                yield path


class TransferAudit(unittest.TestCase):
    def test_detector_catches_hidden_window_binding(self):
        self.assertEqual(list(selectors('APP_TITLE = "Example"')), [1])
        self.assertEqual(list(selectors('if row["title"] == "Example": pass')), [1])
        self.assertEqual(list(selectors('if row["title"] == expected: pass')), [])

    def check_package(self, root):
        issues = []
        for path in files(root, TEXT):
            source = path.read_text(encoding="utf-8-sig")
            relative = path.relative_to(root).as_posix()
            if SPECIALIZED.search(source):
                issues.append(relative + " (specific policy vocabulary)")
            if path.suffix == ".py":
                for line in selectors(source):
                    issues.append(f"{relative}:{line} (fixed window binding)")
        self.assertFalse(issues, issues)

    def test_current_package(self):
        self.check_package(ROOT)
        # Native helpers must be reviewable, including untracked build outputs.
        cpp = {p.stem for p in files(ROOT, {".cpp"}) if p.stem!="features"}
        rust=ROOT/"native/src/lib.rs"
        self.assertIn("skyuse_vision_abi",rust.read_text(encoding="utf-8"))
        cpp.add("features")
        hidden = [p.relative_to(ROOT).as_posix() for p in files(ROOT, {".dll"})
                  if re.sub(r"-\d+$", "", p.stem) not in cpp]
        self.assertFalse(hidden, hidden)

    def test_installed_package(self):
        if "LOCALAPPDATA" not in os.environ:
            self.skipTest("No Windows installation")
        target = (Path(os.environ["LOCALAPPDATA"]) / "SkyUse").resolve()
        if not (target / "managed-install.json").is_file():
            self.skipTest("No managed installation")
        self.check_package(target)
        changed = []
        for path in files(target, EXECUTABLE):
            rel = path.relative_to(target)
            original = ROOT / rel
            if not original.is_file() or path.read_bytes() != original.read_bytes():
                changed.append(rel.as_posix())
        for path in files(ROOT, {".py"}):
            rel = path.relative_to(ROOT)
            if rel.parts[0] == "scripts" and not (target / rel).is_file():
                changed.append(rel.as_posix() + " (missing)")
        self.assertFalse(changed, changed)


def engine_fixture():
    spec = importlib.util.spec_from_file_location("_transfer_engine", SCRIPTS / "engine.py")
    engine = importlib.util.module_from_spec(spec)
    with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **k: Mock()):
        spec.loader.exec_module(engine)
    engine.dll.sky_watch.return_value = 0

    def pid(hwnd, pointer):
        pointer._obj.value = 42

    def process(handle, flags, buf, size):
        buf.value = "fixture.exe"
        return True

    engine.U.GetWindowThreadProcessId.side_effect = pid
    engine.K.QueryFullProcessImageNameW.side_effect = process
    return engine


class DecisionCausality(unittest.TestCase):
    def exercise(self, choice, confidence=.98, *, swap=False, changed=False):
        engine = engine_fixture()
        engine.task = Task("Choose a destination", Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")), "Ready")
        labels = ["East", "West"] if swap else ["West", "East"]
        controls = [dict(role="button", label=label, box=[x, 30, 60, 30])
                    for label, x in zip(labels, (10, 160))]
        im = Image.new("RGB", (240, 90), "navy")
        draw = ImageDraw.Draw(im)
        for item in controls:
            x, y, w, h = item["box"]
            draw.rectangle((x,y,x+w,y+h), fill="white")
            draw.text((x+5,y+5),item["label"],fill="black")
        payload = io.BytesIO()
        im.save(payload, format="JPEG")
        encoded = base64.b64encode(payload.getvalue()).decode("ascii")
        sent = []

        def native(cmd, **params):
            if cmd == "send":
                sent.append((params["kind"], params["x"], params["y"]))
                return {}
            if cmd in ("arm","disarm","forget"):
                return {}
            return {"stats":dict(window="37.42", foreground=True, generation=1, frames=7, bounds=[0,0,240,90]),
                    "controls":dict(targets=controls), "vision":dict(frame=7, jpeg=encoded),
                    "pin":dict(frame=7), "compare":dict(change=.9 if changed else 0.,contrast=40,frame=8)}[cmd]

        probs = {k: (confidence if k == choice else (1-confidence)/2) for k in ("T0","T1","NONE")}
        reply = {"answers":{"target":dict(choice=choice,confidence=confidence,probabilities=probs)}}
        with patch.object(engine, "native", side_effect=native), \
                patch("skydive_pipeline.decision.post", return_value=reply) as post:
            result = engine.run([dict(action="click", via="decision", target="Destination")], True)
        post.assert_called_once()
        endpoint, route, body = post.call_args.args
        self.assertEqual(endpoint.url,engine.task.settings.decision.url)
        self.assertEqual(route,"/v1/systemone")
        self.assertEqual(body["state"]["goal"],engine.task.goal)
        self.assertEqual(body["images"],["data:image/jpeg;base64," + encoded])
        return sent, result, body

    def test_same_frame_different_vote_changes_applied_target(self):
        first, a, fa = self.exercise("T0")
        second, b, fb = self.exercise("T1")
        self.assertEqual(fa, fb)
        self.assertEqual(first, [("click", 40, 45)])
        self.assertEqual(second, [("click", 190, 45)])
        self.assertEqual([a["steps"][0]["label"], b["steps"][0]["label"]],["West","East"])
        moved, c, _ = self.exercise("T1",swap=True)
        self.assertEqual(moved, second)
        self.assertEqual(c["steps"][0]["label"],"West")

    def test_no_candidate_low_confidence_or_changed_screen_never_sends(self):
        for choice,confidence,changed in (("NONE",.99,False),("T1",.5,False),("T0",.99,True)):
            with self.subTest(choice=choice):
                sent, result, _ = self.exercise(choice,confidence,changed=changed)
                self.assertEqual(sent,[])
                self.assertIn("error",result)


class ContinuousDecision(unittest.TestCase):
    """Use a fixed observation and vary only the trusted model output."""
    def setUp(self):
        from skydive_pipeline.control import authorized_keys
        self.select = authorized_keys
        self.options = {"A":("q",), "B":("j","k")}
        self.allowed = {"q","j","k"}

    @staticmethod
    def answer(name):
        return {"choice":name,"confidence":.97,
                "probabilities":{name:.97, ("B" if name=="A" else "A"):.03}}

    def test_vote_and_runtime_key_mapping_control_the_same_input(self):
        for mapping in (self.options, {"A":("j","k"),"B":("q",)}):
            with self.subTest(mapping=mapping):
                for code in ("A","B"):
                    self.assertEqual(self.select(self.answer(code),mapping,self.allowed,150),mapping[code])

    def test_weak_conflicting_unknown_or_stale_predictions_release_all_keys(self):
        good=self.answer("A")
        cases = [
            (None, 0), ({}, 0), (self.answer("Z"),0),
            (dict(good,confidence=.15),20), (dict(good,confidence=float("nan")),20),
            (dict(good,probabilities={"A":.5,"B":.5}),10),
            (dict(good,probabilities={"A":.01,"B":.99}),10),
            (dict(good,probabilities={"A":.98}),10),
            (dict(good,probabilities={"A":.99,"B":float("nan")}),10),
            (good,501), (good,-1), (good,float("nan")), (good,float("inf"))
        ]
        for answer,age in cases:
            with self.subTest(answer=answer,age=age):
                self.assertEqual(self.select(answer,self.options,self.allowed,age,500),())

    def test_no_partial_chord_or_stop_override(self):
        self.assertEqual(self.select(self.answer("B"),self.options,{"q","j"},35),())
        for stop in ("STOP","WAIT","SAFETY_BLOCK"):
            with self.subTest(stop=stop):
                options=dict(self.options,**{stop:("q",)})
                self.assertEqual(self.select(self.answer(stop),options,self.allowed,10),())



if __name__=="__main__":
    unittest.main()
