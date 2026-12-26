"""Direct navigation with a synthetic window, no screen, companion or input."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import portable_input
import skyuse_pilot as pilot
from skydive_pipeline import live_scope
from skydive_pipeline.local_commands import parse, scroll_ticks


REGION = [11, 25, 281, 163]
WINDOW = "11.22"


class Navigation(unittest.TestCase):
    def test_explicit_scroll_in_each_language(self):
        examples = {
            -3: ("Scroll nach unten", "Scroll 3 Schritte nach unten.", "scroll down",
                 "Desplázate hacia abajo", "Fais défiler vers le bas", "Scorri verso il basso",
                 "Role para baixo", "向下滚动。"),
            1: ("Scrolle ein Stück nach oben!", "scroll up a little", "Desplázate un poco hacia arriba",
                "Fais défiler un peu vers le haut", "Scorri un po’ verso l’alto",
                "Role um pouco para cima", "向上滚动一点"),
            12: ("Scroll 12 Schritte nach oben", "scroll up 12 steps", "scroll 12 steps up", "向上滚动12步"),
            -1: ("scroll down a little", "scroll down 1 step"),
        }
        for ticks, commands in examples.items():
            for text in commands:
                with self.subTest(text=text):
                    self.assertEqual(scroll_ticks(text), ticks)
                    self.assertEqual(parse(text, REGION), [dict(action="wheel", point=[151, 106], ticks=ticks)])

    def test_never_extracts_an_action_from_a_sentence_or_literal(self):
        for text in ("scroll down 0 steps", "Scroll 13 Schritte nach oben", "scroll up -1 step",
                     "scroll 03 steps up", "scroll down and click", 'scroll down. Press "Tab"',
                     "scroll down\nscroll up", "向上滚动100步", "scroll left", "scroll down?"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "invalid_local_sequence"):
                self.assertIsNone(scroll_ticks(text))
                parse(text, REGION)
        for text in ("Don't scroll down", "next tab then close", "up", "nochmal"):
            self.assertIsNone(scroll_ticks(text))
            self.assertIsNone(parse(text, REGION))
        self.assertEqual(parse('Type "scroll down"', REGION), [dict(action="type", text="scroll down")])

    def test_only_tab_navigation_chords_are_added(self):
        with patch.object(sys, "platform", "linux"):
            for text in ("Next tab", "Nächster Tab", "Siguiente pestaña", "Onglet suivant",
                         "Scheda successiva", "Próxima aba", "下一个标签页"):
                step, = parse(text, REGION)
                self.assertEqual(step, dict(action="key", key="ctrl+tab"))
                portable_input.validate(step)
            back, = parse("Vorheriger Tab", REGION)
            self.assertEqual(back["key"], "ctrl+shift+tab")
            portable_input.validate(back)
            for key in ("alt+tab", "cmd+tab", "ctrl+w", "control+tab"):
                with self.assertRaises(ValueError):
                    portable_input.validate(dict(action="key", key=key))


class Window:
    token = "test"

    def __init__(self, whole=False):
        self._input_owner = object()
        self.state = dict(window=WINDOW, generation=4, foreground=True, bounds=[-50, 20, 3840, 2160])
        self.view = dict(anchor="a"*16, mimeType="image/jpeg", frame=12,
                         region=[0, 0, 3840, 2160] if whole else REGION,
                         width=1024 if whole else 281, height=576 if whole else 163)
        self.row = dict(source="preview", action="wheel", input_frame=13,
                        point=[1921, 1081] if whole else [151, 106])
        self.runs = []
        self.changed = {}
        self.reply = {}

    def check(self):
        pass

    def invoke(self, name, **args):
        if name == "skyuse_start":
            assert args["window"] == WINDOW and not args["activate"]
            return dict(session=self.token, stream=self.state)
        assert args["session"] == self.token
        if name == "skyuse_status":
            return self.state
        if name == "skyuse_observe":
            assert args["preview"]
            if args["region"] == [0, 0, 3840, 2160]:
                assert live_scope.whole_preview(self.state, args["region"])
            return dict(stream={**self.state, **self.changed}, preview=self.view)
        assert name == "skyuse_run"
        step, = args["plan"]
        portable_input.validate(step)
        self.runs.append((args["apply"], step))
        return dict(stream=self.state, steps=[dict(self.row, applied=args["apply"])]) | self.reply


class DirectScroll(unittest.TestCase):
    def portal(self, *, whole=False, live=True):
        area = ["--whole-window", "--share-window"] if whole else ["--region", *map(str, REGION)]
        opts = pilot.arguments(["--window", WINDOW, "--text", "Scroll ein Stück nach oben",
                                "--core-only", *area, *(["--live"] if live else [])])
        self.assertIsNone(pilot.config(opts))
        return pilot.Portal(Window(whole), opts)

    def test_dry_run_uses_only_the_current_preview_and_has_no_follow_up(self):
        p = self.portal(live=False)
        result = asyncio.run(p.run(None, "Fixture"))
        self.assertEqual((result["route"], result["applied"]), ("local", 0))
        self.assertEqual(result["plan"], [dict(action="wheel", ticks=1, point=[140, 81])])
        self.assertEqual(p.desktop.runs, [(False, dict(action="wheel", ticks=1, point=[140, 81],
                                                       via="preview", anchor="a"*16, target="scroll up"))])
        self.assertNotIn("anchor", str(result))
        self.assertIsNone(p.posted_scroll)

    def test_live_receipt_uses_returned_physical_point_for_crop_and_scaled_whole(self):
        for whole, center, actual in ((False, [140, 81], (151, 106, 1)), (True, [512, 288], (1921, 1081, 1))):
            p = self.portal(whole=whole)
            result = asyncio.run(p.run(None, "Fixture"))
            self.assertEqual((result["outcome"], result["applied"]), ("completed", 1))
            self.assertEqual(p.desktop.runs[0][1]["point"], center)
            self.assertEqual(p.posted_scroll, actual)
            self.assertNotIn("point", str(result))
            self.assertFalse(live_scope.whole_preview(p.desktop.state, p.options.region))

    def test_changed_window_or_bad_anchor_stops_before_input(self):
        for change in (dict(window="12.23"), dict(generation=7), dict(foreground=False),
                       dict(bounds=[0, 20, 3840, 2160]), dict(read_only=True)):
            p = self.portal()
            p.desktop.changed = change
            with self.subTest(change=change), self.assertRaises(pilot.Halt):
                asyncio.run(p.run(None, "Fixture"))
            self.assertFalse(p.desktop.runs)
        for change in (dict(anchor="stale"), dict(width=0), dict(height=1025),
                       dict(region=[0, 0, 281, 163]), dict(frame=False)):
            p = self.portal()
            p.desktop.view.update(change)
            with self.subTest(change=change), self.assertRaises(pilot.Halt):
                asyncio.run(p.run(None, "Fixture"))
            self.assertFalse(p.desktop.runs)

    def test_native_refusal_never_retries_or_seeds_history(self):
        for code in ("preview_no_target", "preview_changed"):
            p = self.portal()
            p.desktop.reply = dict(code=code, steps=[], stopped=True, error="fixture",
                                   check_effect_before_retry=False)
            result = asyncio.run(p.run(None, "Fixture"))
            self.assertEqual((result["outcome"], result["reason"]), ("stopped", code))
            self.assertFalse(result["effect_unknown"] or result["check_effect_before_retry"])
            self.assertEqual(len(p.desktop.runs), 1)
            self.assertIsNone(p.posted_scroll)

    def test_missing_proof_or_target_change_never_seeds_history(self):
        for change in (dict(point=[0, 0]), dict(input_frame=None), dict(input_frame=11), dict(source="ocr")):
            p = self.portal()
            p.desktop.row.update(change)
            asyncio.run(p.run(None, "Fixture"))
            self.assertIsNone(p.posted_scroll)
        p = self.portal()
        p.desktop.reply = dict(stream=dict(p.desktop.state, generation=9))
        with self.assertRaisesRegex(pilot.Halt, "target_changed"):
            asyncio.run(p.run(None, "Fixture"))
        self.assertIsNone(p.posted_scroll)
        self.assertEqual(len(p.desktop.runs), 1)


if __name__ == "__main__":
    unittest.main()
