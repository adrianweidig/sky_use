"""Use the real CLI parser, substituting only the capture loop. No user desktop."""
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import studio_bound_planner as bp, studio_commands as spec, studio_freefall as worker

TARGET = bp.Target("vllm", "http://127.0.0.1:8387/v1", "demo")


def plan(target=TARGET, **change):
    task = dict(engine=spec.FREEFALL, text="Identify the first button", provider=target.provider)
    task.update(change)
    return spec.Task(**task).plan(enabled=True, platform="win32", bound=target)


class BoundLaunch(unittest.TestCase):
    def test_isolated_launch_for_text_and_local_speech(self):
        for source in (spec.TEXT, spec.MIC):
            task = plan(source=source)
            self.assertFalse(task.interactive)
            self.assertIn(TARGET.url, task.disclosure)
            self.assertIn("--dry-run", task.args)
            with patch.dict(os.environ, {"HTTP_PROXY": "unused", "FREEFALL_PROVIDER": "other"}):
                env = bp.job_environment(task.args, TARGET)
            self.assertNotIn("HTTP_PROXY", env)
            self.assertNotIn("FREEFALL_PROVIDER", env)
            self.assertIn(bp.MARKER, env)
        self.assertTrue(plan(mode=spec.LIVE).interactive)

    def test_reject_unbound_switches_and_external_transcription(self):
        args = plan().args
        for action in (("--config", "another.toml"), ("--live",), ("--no-confirm",), ("--yes-live",),
                       ("--voice",), ("--no-tap",), ("--decider", "remote")):
            with self.assertRaises(ValueError):
                bp.job_environment((*args[:-4], *action, *args[-4:]), TARGET)
        for changes in (dict(source=spec.MIC, stt="other:model"), dict(provider="vllm:other"),
                        dict(decider="other:name"), dict(allow_hosted=True)):
            with self.assertRaises(ValueError):
                plan(**changes)
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            worker.run(args[1:])
        with patch.dict(os.environ, bp.job_environment(args, TARGET), clear=True):
            with self.assertRaises(ValueError):
                worker.run((*args[1:-1], "http://127.0.0.1:8386/v1"))


@unittest.skipUnless(importlib.util.find_spec("freefall"), "Requires the optional companion")
class Worker(unittest.TestCase):
    def test_full_screen_keeps_exact_endpoint_no_profile_or_fallback(self):
        from freefall import cli, providers
        original = (cli._config_from_args, providers.get_provider)
        observed = []

        async def capture(args, cfg):
            self.assertTrue(cfg.dry_run and cfg.confirmations)
            self.assertFalse(cfg.fallback or cfg.allowed_providers or cfg.key_envs)
            self.assertIsNone(cfg.api_key("vllm"))
            self.assertEqual(cfg.base_url("vllm"), TARGET.url)
            self.assertEqual(cfg.stt, "off")
            observed.append(providers.get_provider(args.provider, cfg).name)
            with self.assertRaises(ValueError):
                providers.get_provider("vllm:other", cfg)
            return 0

        args = plan().args
        with (patch.dict(os.environ, bp.job_environment(args, TARGET), clear=True),
              patch.object(cli, "load_config", side_effect=AssertionError),
              patch.object(cli, "_run_async", new=capture), patch("freefall.typed_text.scrub_console")):
            self.assertEqual(worker.run(args[1:]), 0)
        self.assertEqual(len(observed), 1)
        self.assertEqual((cli._config_from_args, providers.get_provider), original)

    def test_original_live_confirmation_aborts_before_capture(self):
        from freefall import cli
        args = plan(mode=spec.LIVE).args
        with (patch.dict(os.environ, bp.job_environment(args, TARGET), clear=True),
              patch.object(cli, "_run_async", side_effect=AssertionError),
              patch("freefall.typed_text.scrub_console"),
              patch("freefall.safety.terminal.ask_line", return_value="no") as prompt):
            self.assertEqual(worker.run(args[1:]), 2)
            prompt.assert_called_once()

    def test_protected_worker_uses_the_bound_adapter(self):
        from freefall import cli, providers
        from skydive_pipeline import protected_planner as protected
        token = "b"*32
        client = object()

        async def check(args, cfg):
            self.assertIs(providers.get_provider(args.provider, cfg), client)
            return 0

        with (patch.object(protected, "current", return_value=token) as current,
              patch.object(protected, "adapter", return_value=client) as adapter,
              patch("freefall.typed_text.scrub_console"), patch.object(cli, "_run_async", new=check)):
            target = protected.checked(protected.CHAT, token)
            args = plan(target).args
            with patch.dict(os.environ, bp.job_environment(args, target), clear=True):
                self.assertEqual(worker.run(args[1:]), 0)
                current.return_value = "c"*32
                with self.assertRaises(ValueError):
                    worker.run(args[1:])
                adapter.assert_called_once_with(target)
