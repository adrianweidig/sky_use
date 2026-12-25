"""Offline consent and stream binding checks. No application, planner, input or capture."""
import asyncio
import base64
from contextlib import redirect_stderr
from dataclasses import replace
from io import StringIO
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_pilot as pilot
from skydive_pipeline import live_scope, studio_commands as spec
from skydive_pipeline.label_wait import LabelGate, validate_label
from skydive_pipeline.vision_marks import validate_preview


SIZE = (3840, 2088)
AREA = [0, 0, *SIZE]
WINDOW = "22.10"
BASE = ["--window", WINDOW, "--text", 'Click "Sample"']
SHARE = ["--whole-window", "--share-window"]


class Scope(unittest.TestCase):
    task = spec.Task(text='Click "Sample"', window=WINDOW, app="Fixture", size=SIZE, whole_window=True)

    def test_explicit_option_accepts_only_full_window_and_uses_separate_grant(self):
        for area in ((), tuple(AREA)):
            plan = replace(self.task, region=area).plan(enabled=False, platform="win32")
            self.assertIn("3840 × 2088", plan.disclosure)
            self.assertIn("Fixture", plan.disclosure)
            self.assertIn("--whole-window", plan.args)
            self.assertIn("--share-window", plan.args)
            self.assertNotIn("--region", plan.args)
            opts = pilot.arguments(plan.args[1:])
            self.assertTrue(opts.whole_window and opts.share_window)
            self.assertFalse(opts.activate or opts.live or opts.allow_hosted)
            self.assertIsNone(opts.region)
            self.assertIsNotNone(pilot.local_plan(opts))

    def test_invalid_or_incompatible_consent_never_broadens_scope(self):
        for fields in (dict(whole_window=1), dict(whole_window=False, region=AREA),
                       dict(window="desktop-" + "0" * 16), dict(region=(10, 0, 80, 80)),
                       dict(size=(9_000, 9_000)), dict(size=(False, 50)), dict(size=()),
                       dict(engine=spec.FREEFALL, provider="local:fixture"),
                       dict(engine=spec.NATIVE, provider="local:fixture")):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(self.task, **fields).plan(enabled=True, platform="win32")

    def test_existing_crop_arguments_and_explicit_provider_consent_stay_separate(self):
        crop = replace(self.task, region=(12, 14, 200, 190), whole_window=False)
        plan = crop.plan(enabled=False, platform="win32")
        self.assertEqual(plan.args, ("pilot", "--window", WINDOW, "--region", "12", "14", "200", "190",
                                     "--text", self.task.text, "--decider", "local"))
        for grant in (False, True):
            task = replace(self.task, provider="sample:planner", allow_hosted=grant)
            plan = task.plan(enabled=True, platform="win32")
            self.assertEqual("--allow-hosted" in plan.args, grant)

    def test_cli_flags_are_explicit_and_exclusive_without_screen_targets(self):
        for args in ([], ["--share-window"], ["--whole-window"], ["--whole", "--share-window"],
                     ["--whole-window", "--share"], [*SHARE, "--region", "1", "2", "30", "40"],
                     [*SHARE, "--screen", "desktop-" + "0" * 16]):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                pilot.arguments([*BASE, *args])


class Window:
    token = "b" * 24

    def __init__(self):
        self.state = dict(window=WINDOW, foreground=True, generation=4, bounds=[-80, 7, *SIZE])
        self._input_owner = object()
        self.calls = []
        self.error = False
        self.frame = 22

    def check(self):
        pass

    def invoke(self, name, **args):
        self.calls.append((name, args, live_scope.whole_preview(self.state, AREA)))
        if name == "skyuse_windows":
            return dict(windows=[dict(self.state, app="Fixture")])
        if name == "skyuse_start":
            return dict(session=self.token, stream=self.state)
        assert args["session"] == self.token
        if name == "skyuse_status":
            return self.state
        if name == "skyuse_observe" and args.get("verify_goal"):
            assert args["region"] == AREA and "preview" not in args
            seen = args.get("after_frame") is not None
            return dict(stream=self.state, goal_reached=seen, verification=dict(
                matched=seen, matches=int(seen), source="ocr", frame=self.frame if seen else 20))
        if name == "skyuse_observe":
            validate_preview(args)
            if self.error:
                raise ValueError("fixture")
            return dict(stream=self.state, _preview_jpeg=base64.b64encode(b"fixture"),
                        preview=dict(anchor="c" * 16, frame=10, width=1024, height=557,
                                     mimeType="image/jpeg", region=args["region"]))
        assert name == "skyuse_run" and "goal_region" not in args
        rows = []
        for step in args["plan"]:
            if step["action"] == "wait_label":
                validate_label(step, accessibility="uia")
                LabelGate(args["plan"], lambda: self.state, None, None, None)
                rows.append(dict(action="wait_label", applied=False, matched=True, matches=1, source="ocr"))
            else:
                rows.append(dict(action=step["action"], applied=args["apply"], input_frame=21))
        return dict(stream=self.state, steps=rows)


class WholeWindow(unittest.TestCase):
    def setUp(self):
        self.d = Window()
        self.opts = pilot.arguments([*BASE, *SHARE])

    def portal(self, *, borrowed=False, crop=False):
        if crop:
            self.opts = pilot.arguments([*BASE, "--region", "0", "0", "200", "100"])
        pilot.select_window(self.opts, self.d)
        desktop = self.d
        if borrowed:
            from skydive_pipeline.companion_live import _BoundDesktop
            self.opts.studio_live = True
            del self.opts.share_window
            opts = SimpleNamespace(whole_window=True, window=WINDOW, region=AREA, apply=self.opts.live)
            self.d.live = SimpleNamespace(state=Mock(return_value=self.d.state), check=self.d.check,
                                          token=self.d.token, opts=opts, desktop=self.d, screen=False, hud=Mock())
            desktop = _BoundDesktop(self.d.live)
        portal = pilot.Portal(desktop, self.opts)
        portal.begin(dict(session=self.d.token, stream=self.d.state))
        # A repeated frame exercises the checks without loading optional Freefall.
        portal.last_frame = 10
        frame = SimpleNamespace(jpeg=b"fixture", seq=1, width=1024, height=557)
        portal.session = SimpleNamespace(ring=SimpleNamespace(newest=lambda: frame))
        return portal

    def test_preview_authority_only_inside_one_verified_request(self):
        portal = self.portal()
        self.assertEqual(self.opts.region, AREA)
        self.assertEqual(portal.capture().jpeg, b"fixture")
        self.assertEqual([(n, allowed) for n, _, allowed in self.d.calls],
                         [("skyuse_windows", False), ("skyuse_status", False), ("skyuse_observe", True)])
        self.assertFalse(live_scope.whole_preview(self.d.state, AREA))
        with self.assertRaises(ValueError):
            validate_preview(dict(preview=True, region=AREA))
        self.d.error = True
        with self.assertRaisesRegex(ValueError, "fixture"):
            portal.capture()
        self.assertFalse(live_scope.whole_preview(self.d.state, AREA))

    def test_previously_bound_window_and_foreground_are_required_for_every_capture(self):
        portal = self.portal()
        for change in (dict(generation=5), dict(foreground=False), dict(window="44.55"),
                       dict(bounds=[-81, 7, *SIZE]), dict(read_only=True), dict(is_screen=True)):
            with self.subTest(change=change), patch.dict(self.d.state, change), self.assertRaises(pilot.Halt):
                portal.capture()
        self.opts.share_window = False
        with self.assertRaises(pilot.Halt):
            portal.capture()
        self.assertFalse(any(n == "skyuse_observe" for n, _, _ in self.d.calls))

    def test_user_crop_has_no_new_permission_or_additional_status_round_trip(self):
        self.portal(crop=True).capture()
        self.assertEqual([(n, allowed) for n, _, allowed in self.d.calls],
                         [("skyuse_windows", False), ("skyuse_observe", False)])

    def test_full_rectangle_alone_and_screens_do_not_authorize_preview(self):
        self.opts.whole_window, self.opts.region = False, AREA
        with self.assertRaises(ValueError):
            pilot.Portal(self.d, self.opts).begin(dict(session=self.d.token, stream=self.d.state))
        self.opts.whole_window = True
        self.d.state.update(is_screen=True)
        with self.assertRaises(pilot.Halt):
            pilot.Portal(self.d, self.opts).begin(dict(session=self.d.token, stream=self.d.state))

    def test_explicit_wait_is_atomic_and_final_confirmation_is_on_a_later_frame(self):
        self.opts.text = 'Click "First". Wait for "Second". Type "Sample".'
        self.opts.live, self.opts.success_label = True, "Ready"
        result = asyncio.run(pilot.Portal(self.d, self.opts).run(None, "Fixture"))
        self.assertTrue(result["verified"])
        self.assertEqual((result["actions"], result["applied"], result["conditions"]), (2, 2, 1))
        calls = [(args, allowed) for name, args, allowed in self.d.calls if name == "skyuse_run"]
        self.assertEqual(len(calls), 1)
        args, permitted = calls[0]
        self.assertTrue(permitted)
        self.assertEqual(args["plan"][0]["region"], AREA)
        self.assertEqual(args["plan"][1]["region"], AREA)
        self.assertEqual(self.d.calls[-1][1]["after_frame"], 21)
        self.assertFalse(self.d.calls[-1][2])
        with self.assertRaises(ValueError):
            validate_label(args["plan"][1], accessibility="uia")

    def test_borrowed_live_window_checks_the_host_without_granting_a_screen(self):
        self.opts.live, self.opts.success_label = True, "Ready"
        portal = self.portal(borrowed=True)
        portal.capture()
        portal.started = 0
        result = portal.direct(pilot.local_plan(self.opts))
        self.assertTrue(result["verified"])
        self.assertTrue(self.d.live.state.called)
        self.assertFalse(any(n == "skyuse_status" for n, _, _ in self.d.calls))
        self.assertEqual([n for n, _, allowed in self.d.calls if allowed], ["skyuse_observe"])

    def test_internal_live_marker_without_a_matching_host_cannot_grant_a_window(self):
        self.opts.studio_live = True
        self.opts.share_window = False
        with self.assertRaisesRegex(pilot.Halt, "permission_changed"):
            pilot.Portal(self.d, self.opts).begin(dict(session=self.d.token, stream=self.d.state))
        self.assertFalse(self.d.calls)

    def test_planner_step_in_borrowed_live_window_uses_post_input_observation(self):
        self.opts.live, self.opts.success_label = True, "Ready"
        portal = self.portal(borrowed=True)
        portal.session.pending, portal.session.stopping = {"sample"}, False
        portal.frames.append((1, portal.session.ring.newest()))
        command = SimpleNamespace(verb="press", args={"keys": ["tab"]})
        modules = {"freefall.commands": SimpleNamespace(Command=SimpleNamespace, parse_line=Mock(return_value=command)),
                   "freefall.server.dispatch": SimpleNamespace(stale=Mock(return_value=False))}
        with patch.dict(sys.modules, modules):
            asyncio.run(portal.dispatch(dict(cmd_id="sample", mode="drive", seq=1, frame_seq=1, line="fixture")))
        self.assertTrue(portal.verified)
        self.assertEqual((portal.applied, portal.after_input), (1, 21))
        self.assertEqual(self.d.calls[-1][1]["after_frame"], 21)
        self.assertEqual([n for n, _, allowed in self.d.calls if allowed], ["skyuse_observe"])

    def test_same_frame_cannot_confirm_a_later_effect_or_trigger_a_second_input(self):
        self.opts.live, self.opts.success_label = True, "Ready"
        self.d.frame = 21
        with self.assertRaisesRegex(pilot.Halt, "unverified_label"):
            asyncio.run(pilot.Portal(self.d, self.opts).run(None, "Fixture"))
        self.assertEqual(sum(name == "skyuse_run" for name, _, _ in self.d.calls), 1)
