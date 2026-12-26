"""MCP discovery only. Use an isolated core install and scripted stdio replies."""
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import venv

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from skydive_pipeline import self_benchmark as bench


def invoke(home, *args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = bench.cli(home, list(args))
    return code, out.getvalue(), err.getvalue()


def catalog(names):
    return {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in sorted(names)]}


def reply(number, result):
    return json.dumps({"jsonrpc": "2.0", "id": number, "result": result}).encode() + b"\n"


HELLO = {"protocolVersion": bench.PROTOCOL, "serverInfo": {"name": "skyuse", "version": bench.__version__},
         "capabilities": {"tools": {}}}


class InstalledBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = cls.enterClassContext(tempfile.TemporaryDirectory(prefix="SkyUse Übung "))
        cls.home = Path(work).resolve() / "SkyUse"
        venv.EnvBuilder(with_pip=False, symlinks=os.name != "nt").create(cls.home / "pipeline-venv")
        for path in ("skyuse_indicator.py", "skyuse_stdio.py", "skyuse_managed_update.py", "skyuse_update.py",
                     "skyuse_profiles.py", "skydive_pipeline/__init__.py", "skydive_pipeline/session_access.py"):
            target = cls.home / "scripts" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SCRIPTS / path, target)

    def test_real_core_server_in_an_isolated_home(self):
        script = self.home / "scripts/skytools.py"
        shutil.copyfile(SCRIPTS / "skytools.py", script)
        with patch.dict(os.environ, {"DISPLAY": "dummy", "TOKEN": "secret-fixture"}), \
                patch.object(subprocess, "Popen", wraps=subprocess.Popen) as start:
            code, out, err = invoke(self.home, "--samples", "20", "--json")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(start.call_count, 1)
        self.assertEqual(start.call_args.args[0], [
            str(self.home / "pipeline-venv" / bench.PY), "-I", "-B", "-X", "utf8", str(script)])
        self.assertFalse(start.call_args.kwargs["shell"])
        self.assertTrue(set(start.call_args.kwargs["env"]) <= {"SystemRoot", "SystemDrive", "WINDIR", "XDG_SESSION_TYPE"})
        self.assertNotIn(str(self.home), out)
        self.assertNotIn("secret-fixture", out)
        result = json.loads(out)
        self.assertEqual(result["skyuse_version"], bench.__version__)
        self.assertEqual(result["tool_count"], {"win32": 11, "linux-wayland": 7}.get(bench._platform(), 10))
        self.assertGreater(result["startup_initialize_ms"], 0)
        self.assertEqual(len(result["roundtrips_ns"]), 20)
        self.assertTrue(0 < result["median_ms"] <= result["p95_ms"])
        self.assertRegex(result["catalog_sha256"], "^[a-f0-9]{64}$")
        self.assertEqual({p.name for p in self.home.iterdir()}, {"scripts", "pipeline-venv"})

    def test_unresponsive_fixture_stops_without_a_partial_score(self):
        (self.home / "scripts/skytools.py").write_text("import sys\nsys.stdin.buffer.read()\n", encoding="utf-8")
        with patch.object(bench, "TIMEOUT", .2):
            code, out, err = invoke(self.home, "--json")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("timed out", json.loads(out)["error"])
        self.assertNotIn("median", out)


class DiscoveryChecks(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_exact_profiles_and_optional_complete_companion(self):
        scripts = self.home / "scripts"
        scripts.mkdir()
        for platform, size in (("win32", 11), ("linux-x11", 10), ("linux-wayland", 7), ("darwin", 10)):
            expected, = bench._expected(self.home, platform)
            self.assertEqual(len(expected), size)
        (scripts / "demo.py").touch()
        (scripts / "skyuse_freefall_mcp.py").touch()
        (self.home / "companion").mkdir()
        (self.home / "companion/current.json").touch()
        expected = bench._expected(self.home, "win32")
        core, full = expected
        self.assertEqual((len(core), len(full)), (12, 21))
        self.assertIn("skyuse_demo", core)
        self.assertEqual(len(bench._catalog(catalog(full), expected)), 21)
        for invalid in (core - {"skyuse_stop"}, core | {"freefall_stop"}, core | {"other"},
                        list(core) + ["skyuse_start"]):
            self.assertRaises(bench.BenchmarkError, bench._catalog, catalog(invalid), expected)

    def test_serial_wire_and_percentiles_exclude_start_and_warmups(self):
        tools = catalog(bench.CORE)
        wire = reply(1, HELLO) + b"".join(reply(n, tools) for n in range(2, 27))
        requests = BytesIO()
        fake = SimpleNamespace(stdin=requests, stdout=BytesIO(wire), wait=lambda: 0)
        ticks = [123_000_000]
        for ms in [500] * 5 + list(range(1, 21)):
            ticks.extend([ticks[-1], ticks[-1] + ms * 1_000_000])
        with patch.object(bench, "perf_counter_ns", side_effect=ticks), patch.object(requests, "close"):
            report = bench._exchange(fake, 0, "darwin", (bench.CORE,), 20)
        messages = [json.loads(line) for line in requests.getvalue().splitlines()]
        self.assertEqual([msg["method"] for msg in messages],
                         ["initialize", "notifications/initialized"] + ["tools/list"] * 25)
        self.assertEqual([msg["id"] for msg in messages if "id" in msg], list(range(1, 27)))
        self.assertEqual(report["startup_initialize_ms"], 123)
        self.assertEqual((report["median_ms"], report["p95_ms"]), (10.5, 19.0))
        self.assertEqual(report["roundtrips_ns"], [ms * 1_000_000 for ms in range(1, 21)])

    def test_invalid_server_version_protocol_id_schema_and_drift(self):
        tools, changed = catalog(bench.CORE), catalog(bench.CORE)
        changed["tools"][0]["description"] = "changed"
        invalid = catalog(bench.CORE)
        invalid["tools"][0]["inputSchema"]["type"] = "string"
        for reason, wire in (
            ("mismatch", reply(1, {**HELLO, "serverInfo": {"name": "skyuse", "version": "0.0.0"}})),
            ("mismatch", reply(1, {**HELLO, "protocolVersion": "other"})),
            ("Unexpected", reply(True, HELLO)), ("Unexpected", reply(2, HELLO)),
            ("Invalid MCP tool", reply(1, HELLO) + reply(2, invalid)),
            ("changed", reply(1, HELLO) + reply(2, tools) + reply(3, changed)),
            ("Unexpected", b'{"jsonrpc":"2.0","id":1,"error":{"message":"secret-fixture"}}\n'),
            ("oversized", b" " * (bench.MAX_REPLY + 1) + b"\n"),
        ):
            fake = SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(wire))
            with self.assertRaisesRegex(bench.BenchmarkError, reason) as caught:
                bench._exchange(fake, 0, "darwin", (bench.CORE,), 20)
            self.assertNotIn("secret-fixture", str(caught.exception))

    def sample(self, version, ms):
        platform = bench._platform()
        count = len(bench._expected(self.home, platform)[0])
        return bench._report(version, platform, count, "a" * 64, 80_000_000, [ms * 1_000_000] * 20)

    def test_compare_matches_the_workload_and_keeps_paths_out(self):
        base = self.home / "private-baseline.json"
        base.write_text(json.dumps(self.sample("3.9.9", 8)), encoding="utf-8")
        options = ("--compare", str(base), "--samples", "20")
        with patch.object(bench, "_measure", side_effect=lambda *_: self.sample(bench.__version__, 5)):
            code, out, err = invoke(self.home, *options, "--json")
            self.assertEqual((code, err), (0, ""), out)
            self.assertEqual(json.loads(out)["comparison"]["current_minus_previous_ms"]["median"], -3)
            self.assertNotIn(base.name, out)
            code, out, err = invoke(self.home, *options)
            self.assertEqual((code, err), (0, ""))
            for term in ("tools/list", "initialize", "3.9.9", "p95", "-3.000 ms"):
                self.assertIn(term, out)
            base.write_text(json.dumps({**self.sample("3.9.9", 8), "catalog_sha256": "b" * 64}), encoding="utf-8")
            self.assertEqual(invoke(self.home, *options)[0], 1)

    def test_reject_foreign_reports_and_remote_or_invalid_arguments_before_launch(self):
        base = self.home / "private-baseline.json"
        clean = self.sample(bench.__version__, 4)
        with patch.object(bench, "_measure", side_effect=AssertionError("unexpected launch")):
            for change in ({"method": "windows-click"}, {"samples": 21}, {"p95_ms": 99},
                           {"platform": "other"}, {"command": "private"}, {"warmup": 0},
                           {"roundtrips_ns": [True] * 20}, {"startup_initialize_ms": float("nan")}):
                base.write_text(json.dumps({**clean, **change}), encoding="utf-8")
                code, out, err = invoke(self.home, "--compare", str(base), "--samples", "20", "--json")
                self.assertEqual((code, err), (1, ""))
                self.assertNotIn("private", out)
            for name in (r"\\example.invalid\share\input.json", "https://example.invalid/input.json", str(self.home)):
                self.assertEqual(invoke(self.home, "--compare", name)[0], 1)
            for count in ("19", "201"):
                self.assertEqual(invoke(self.home, "--samples", count)[0], 1)


if __name__ == "__main__":
    unittest.main()
