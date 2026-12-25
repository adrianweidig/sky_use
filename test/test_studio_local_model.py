"""Local-server dialog checks. No real service, model, credentials or desktop involved."""
import argparse
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from skydive_pipeline import studio_i18n as i18n, studio_process as proc
from skydive_pipeline.studio_local_endpoint import (
    SERVERS, Target, default_url, endpoint, model_id, probe_environment, save_new,
)

DISPLAY = sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1"
EXAMPLE = Target("vllm", "http://127.0.0.1:8809/lab/v1", "fixture/vision-v1")


def profile(target):
    return (f'provider = "{target.provider}"\n'
            'decider = "local"\n'
            'stt = "whisper-local"\n'
            'dry_run = true\n'
            'key_envs = {}\n\n'
            '[base_urls]\n'
            f'{target.server} = "{target.url}"\n').encode()


def payload(target, **extra):
    return json.dumps({"server": target.server, "url": target.url, "provider": target.provider,
                       "text": {"status": "passed", "elapsed_ms": 24}, "passed": True,
                       "vision": {"status": "passed", "elapsed_ms": 31}, **extra})


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_numeric_loopback_and_public_presets_only(self):
        self.assertEqual(endpoint("http://localhost:11434"), default_url("ollama"))
        self.assertEqual(endpoint("https://[::1]:443/custom/v1/"), "https://[::1]/custom/v1")
        self.assertEqual(endpoint("http://127.0.0.1:80/"), "http://127.0.0.1/v1")
        self.assertEqual(endpoint(EXAMPLE.url), EXAMPLE.url)
        for url in ("http://example.invalid/v1", "http://localhost.invalid", "http://localhost./v1",
                    "https://name:pass@127.0.0.1", "http://localhost:0", "http://localhost:65536/v1",
                    "http://127.0.0.1/v1?a=b", "http://127.0.0.1/v1#part", "http://[::ffff:7f00:1]/v1",
                    "http://127.0.0.1:8000/%2e%2e/v1", "http://localhost/../v1",
                    "http://localhost/token_fake/v1", "http://localhost/path\\@host/v1",
                    "http://localhost/Users/demo/v1", "http://127.0.0.1/v1\n", "file:///v1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                endpoint(url)
        with self.assertRaises(ValueError):
            Target("unknown", EXAMPLE.url)
        for server in SERVERS:
            args = Target(server, default_url(server)).command(self.home)
            self.assertEqual(args, ["local-model", "--server", server, "--url",
                                    default_url(server), "--json", "--list"])
            self.assertNotIn("--model", args)

    def test_filter_model_ids_before_display_or_request(self):
        bad = ["", "sk-fake", "ghp_fake", "hf_fixture", "mock:cloud", "remote-cloud", "cloud",
               "http://127.0.0.1", "/tmp/file", "../model", "C:/users/fixture", "home/fixture",
               r"folder\name", "a\nb", "--flag", ["a"], "a"*257]
        for model in bad:
            with self.subTest(model=repr(model)), self.assertRaises(ValueError):
                model_id(model)
        listing = Target(EXAMPLE.server, EXAMPLE.url)
        for model in ("demo/vision:12b", "local-4bit", "repo/id@q4"):
            self.assertEqual(model_id(model), model)
        listed = listing.read(0, payload(listing, models=[*bad, "vision", "vision"]), self.home)
        self.assertEqual(listed, ["vision"])

    def test_probe_runner_does_not_inherit_config_keys_env_or_proxy(self):
        env = {"OPENAI_COMPATIBLE_API_KEY": "fixture secret", "FREEFALL_VLLM_BASE_URL": "https://example.invalid",
               "HTTP_PROXY": "fixture", "SSL_CERT_FILE": "fixture", "HOME": "private", "PATH": "fixture"}
        with patch.dict(os.environ, env, clear=True), patch.object(subprocess, "Popen", side_effect=OSError) as child:
            with self.assertRaises(ValueError):
                proc.Runner(EXAMPLE.command(self.home))
            with self.assertRaises(OSError):
                proc.Runner(EXAMPLE.command(self.home), local_home=str(self.home))
        self.assertEqual(child.call_count, 1)
        options = child.call_args.kwargs
        self.assertEqual(options["cwd"], str(self.home))
        self.assertEqual(options["env"]["HOME"], str(self.home))
        self.assertEqual(options["env"]["USERPROFILE"], str(self.home))
        self.assertFalse((set(env) - {"HOME"}) & set(options["env"]))
        self.assertNotIn("fixture secret", repr(child.call_args))
        self.assertNotIn("shell", options)
        self.assertEqual(options["stdin"], subprocess.DEVNULL)

    @unittest.skipUnless(DISPLAY and importlib.util.find_spec("freefall"), "isolated companion process")
    def test_isolated_child_has_a_new_home_and_no_private_working_directory(self):
        source = ROOT / "vendor" / "freefall" / "src"
        script = """
import os, pathlib, sys
assert pathlib.Path.cwd() == pathlib.Path.home()
assert "OPENAI_COMPATIBLE_API_KEY" not in os.environ and "HTTP_PROXY" not in os.environ
sys.path.insert(0,sys.argv.pop(1))
from freefall import local_model, cli
def listing(url):
    return ["fixture-model"]
local_model.discover = listing
raise SystemExit(cli.main())
"""
        target = Target("omlx", default_url("omlx"))
        args = target.command(self.home)
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-c", script, str(source), *args]
        with patch.object(proc, "command", return_value=cmd), patch.dict(os.environ, {
                "HTTP_PROXY": "fixture", "OPENAI_COMPATIBLE_API_KEY":"fixture"}):
            job = proc.Runner(args, local_home=str(self.home))
        data = ""
        try:
            while True:
                tag, chunk = job.events.get(timeout=12)
                if tag == "out":
                    data += chunk
                elif tag == "done":
                    self.assertEqual(0, chunk)
                    self.assertEqual(target.read(chunk, data, self.home), ["fixture-model"])
                    break
        finally:
            if job.proc.poll() is None:
                job.stop()
                job.proc.wait(timeout=6)

    def test_exact_results_require_both_checks_and_same_binding(self):
        src = self.home / "profile.toml"
        with self.assertRaises(ValueError):
            EXAMPLE.read(0, payload(EXAMPLE), self.home)
        src.write_bytes(profile(EXAMPLE))
        result = EXAMPLE.read(0, payload(EXAMPLE), self.home)
        self.assertEqual(result, (("passed", 24), ("passed", 31), profile(EXAMPLE)))
        for bad in ({"provider": "vllm:other"}, {"server":"ollama"}, {"url":"http://127.0.0.1:8888/v1"},
                    {"vision":{"status":"passed","elapsed_ms":True}}, {"passed":1}, {"error":"fixture"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                EXAMPLE.read(0, payload(EXAMPLE, **bad), self.home)
        failed = payload(EXAMPLE, passed=False, vision={"status":"mismatch","elapsed_ms":65})
        self.assertIsNone(EXAMPLE.read(1, failed, self.home)[2])
        for bad in (b'# private\n'+profile(EXAMPLE), profile(EXAMPLE)+b'secret="dummy"\n',
                    profile(EXAMPLE).replace(b"true",b"false"), profile(EXAMPLE).replace(b"true",b"1"),
                    profile(EXAMPLE).replace(b"8809",b"8888")):
            src.write_bytes(bad)
            with self.assertRaises(ValueError):
                EXAMPLE.read(0, payload(EXAMPLE), self.home)

    def test_no_replacement_or_other_destinations(self):
        name = self.home/"fresh.toml"
        save_new(name, profile(EXAMPLE))
        with self.assertRaises(FileExistsError):
            save_new(name, b"wrong")
        self.assertEqual(name.read_bytes(), profile(EXAMPLE))
        if os.name!="nt":
            self.assertEqual(name.stat().st_mode & 0o777, 0o600)
        for dest in (Path("relative.toml"), self.home/"a.json", self.home/"con.toml",
                     self.home/"x:alternate.toml", self.home/"folder"/".."/"test.toml"):
            with self.subTest(name=str(dest)), self.assertRaises(ValueError):
                save_new(dest, b"data")

    @unittest.skipIf(os.name=="nt", "symlink creation may require privileges")
    def test_no_link_targets(self):
        redirect = self.home / "link"
        redirect.symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(ValueError):
            save_new(redirect/"other.toml", b"fixture")
        self.assertFalse((self.home/"other.toml").exists())
        link = self.home / "link.toml"
        link.symlink_to(self.home/"absent")
        with self.assertRaises(ValueError):
            save_new(link, b"fixture")
        self.assertFalse((self.home/"absent").exists())

    @unittest.skipUnless(importlib.util.find_spec("freefall"), "requires companion")
    def test_actual_companion_json_and_saved_profile_agree_for_each_server(self):
        from freefall import local_model as cli
        parser = argparse.ArgumentParser()
        cli.add_parser(parser.add_subparsers())
        outcome = {"text":cli.Result("passed", 4), "vision":cli.Result("passed", 6)}
        for server in SERVERS:
            home = self.home / server
            home.mkdir()
            listing = Target(server, default_url(server))
            test = Target(server, default_url(server), EXAMPLE.model)
            with self.subTest(server=server), patch.dict(os.environ, probe_environment(str(home)), clear=True):
                with patch.object(cli, "discover", return_value=[test.model]) as discover, \
                     patch.object(cli, "check_pair", AsyncMock(return_value=outcome)) as check:
                    with redirect_stdout(io.StringIO()) as output:
                        code = cli.main(parser.parse_args(listing.command(home)))
                    self.assertEqual(listing.read(code, output.getvalue(), home), [test.model])
                    check.assert_not_awaited()
                    with redirect_stdout(io.StringIO()) as output:
                        code = cli.main(parser.parse_args(test.command(home)))
                    self.assertEqual(test.read(code, output.getvalue(), home)[2], profile(test))
                    discover.assert_called_once_with(test.url)
                    check.assert_awaited_once()
                    cfg = check.await_args.args[0]
                    self.assertEqual(cfg.key_envs, {})
                    self.assertEqual(cfg.base_url(server), test.url)


@unittest.skipUnless(DISPLAY, "Use only an isolated Xvfb fixture")
class LocalDialogTests(unittest.TestCase):
    def setUp(self):
        import skyuse_studio as studio
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")
        self.root = studio.tk.Tk()
        self.errors = []
        self.root.report_callback_exception = lambda *exc:self.errors.append(exc)
        self.jobs = []
        self.runner = Mock(side_effect=self.start)
        self.s = studio.Studio(self.root, platform="win32", runner=self.runner, auto_status=False)
        self.s.provider.set("existing:planner")
        self.s.companion = {"enabled":True}
        self.s.page = "settings"
        self.s.render()
        self.root.update()
        self.s.server_button.invoke()
        self.d = self.s.server_dialog
        self.root.update()

    def start(self, args, local_home):
        job = Mock(terminal=False, stopping=False, tty=None, events=queue.SimpleQueue())
        job.stop.side_effect = lambda:setattr(job,"stopping",True)
        job.home = Path(local_home)
        self.jobs.append(job)
        return job

    def tearDown(self):
        if self.s.server_dialog:
            if self.d.job:
                self.done(130)
            self.d.close()
        self.assertEqual(self.s.provider.get(), "existing:planner")
        self.root.destroy()
        self.assertFalse(self.errors, self.errors)
        self.assertFalse(any(job.home.exists() for job in self.jobs))

    def done(self, code, output=""):
        job = self.jobs[-1]
        job.events.put(("err", "hidden fixture detail"))
        job.events.put(("out", output))
        job.events.put(("done", code))
        end = time.monotonic() + 2
        while self.d.job and time.monotonic()<end:
            self.root.update()
            time.sleep(.005)
        self.assertIsNone(self.d.job)
        self.assertFalse(job.home.exists())
        self.assertNotIn("hidden fixture detail",self.s.log)

    def check_model(self):
        self.d.select_server("vllm")
        self.d.url.set(EXAMPLE.url)
        self.d.model.set(EXAMPLE.model)
        self.d.check.invoke()
        job = self.jobs[-1]
        (job.home/"profile.toml").write_bytes(profile(EXAMPLE))
        self.done(0,payload(EXAMPLE))

    def test_explicit_list_select_check_save_and_revoke(self):
        self.runner.assert_not_called()
        self.assertEqual(self.d.model.get(), "")
        self.assertFalse(self.d.check.enabled or self.d.save.enabled)
        self.d.select_server("vllm")
        self.d.url.set(EXAMPLE.url)
        self.d.list_models.invoke()
        self.assertIn("--list", self.runner.call_args.args[0])
        self.assertFalse(self.d.check.enabled)
        self.done(0,payload(EXAMPLE, models=["test-cloud",EXAMPLE.model]))
        self.assertEqual(self.d.ids.size(),1)
        self.assertEqual(self.d.model.get(), "")
        self.d.ids.selection_set(0)
        self.d.pick()
        self.assertEqual(self.d.model.get(), EXAMPLE.model)
        self.runner.assert_called_once()
        self.d.check.invoke()
        self.assertEqual(self.runner.call_args.args[0],EXAMPLE.command(self.jobs[-1].home))
        (self.jobs[-1].home/"profile.toml").write_bytes(profile(EXAMPLE))
        self.done(0,payload(EXAMPLE))
        self.assertTrue(self.d.save.enabled)
        self.assertEqual(self.d.checked, EXAMPLE)
        self.assertIn("31 ms",self.d.results[1]["text"])
        with tempfile.TemporaryDirectory() as work:
            fresh = Path(work).resolve()/"saved.toml"
            with patch("tkinter.filedialog.asksaveasfilename", return_value=str(fresh)):
                self.d.save.invoke()
            self.assertEqual(tomllib.loads(fresh.read_text("utf-8"))["base_urls"],{"vllm":EXAMPLE.url})
        self.assertEqual(self.runner.call_count,2)
        self.d.model.set("another")
        self.assertFalse(self.d.save.enabled)
        self.assertIsNone(self.d.content)
        self.d.url.set("http://127.0.0.1:7788/v1")
        self.assertEqual(self.d.model.get(),"")
        self.assertEqual(self.d.ids.size(),0)

    def test_failed_checks_and_edited_requests_do_not_enable_save(self):
        self.check_model()
        self.d.check.invoke()
        self.assertFalse(self.d.save.enabled)
        self.done(1, payload(EXAMPLE,passed=False,vision={"status":"timeout","elapsed_ms":500}))
        self.assertIn("Timed out",self.d.results[1]["text"])
        self.assertIsNone(self.d.checked)
        self.d.check.invoke()
        self.d.model.set("new-name")
        self.done(0,payload(EXAMPLE))
        self.assertFalse(self.d.save.enabled)

    def test_no_ambient_endpoint_or_raw_cli_errors(self):
        self.d.url.set("http://example.invalid/v1")
        self.d.list_models.invoke()
        self.runner.assert_not_called()
        self.d.url.set("http://localhost:8809")
        self.d.list_models.invoke()
        self.assertIn("http://127.0.0.1:8809/v1",self.runner.call_args.args[0])
        self.done(2,json.dumps({"error":"private fixture"}))
        self.assertNotIn("private fixture",self.d.message["text"])
        self.assertNotIn("private fixture",self.s.log)
        self.assertFalse(self.d.save.enabled)

    def test_stop_and_close_cancel_only_their_own_probe(self):
        self.d.list_models.invoke()
        self.d.cancel.invoke()
        self.jobs[-1].stop.assert_called_once_with()
        self.done(130)
        self.assertIs(self.s.server_dialog,self.d)
        self.d.list_models.invoke()
        self.d.close()
        self.jobs[-1].stop.assert_called_once_with()
        self.done(130)
        self.assertIsNone(self.s.server_dialog)
        self.assertIsNone(self.s.job)

    def test_disabled_companion_never_launches_diagnostic(self):
        self.d.close()
        self.s.companion = {}
        self.s.render()
        self.assertFalse(self.s.server_button.enabled)
        self.s.local_server()
        self.assertIsNone(self.s.server_dialog)
        self.runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
