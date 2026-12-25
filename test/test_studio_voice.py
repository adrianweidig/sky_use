"""Silent Live and listening settings tests. A real display is opt-in for the Linux fixture."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

import skyuse_voice
from skydive_pipeline import live_voice, studio_i18n, studio_voice as ui
from skydive_pipeline.studio_theme import Theme


VOICE = live_voice.Voice(word="Aurora", answer="I'm here.", hear="de", language="en",
                         name="Test One", rate=-3, volume=63, wait=8, mode="ack")
FIRST, SECOND = (0, "a" * 64), (5, "b" * 64)
LIST = {"voices": [{"name": "Test One", "language": "en"}, {"name": "Test Two", "language": "fr"}],
        "inputs": [{"index": 0, "key": FIRST[1], "name": "Input", "host": "USB", "default": True},
                   {"index": 5, "key": SECOND[1], "name": "Input", "host": "Test", "default": False}]}


def _job():
    return SimpleNamespace(events=queue.SimpleQueue(), stop=Mock())


class VoiceDialogTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.save = self.enterContext(patch.object(live_voice, "save"))
        self.play = self.enterContext(patch.object(skyuse_voice, "speak", new_callable=AsyncMock, return_value=True))
        self.job = _job()
        self.studio = SimpleNamespace(job=None, closing=False, runner=Mock(return_value=self.job),
                                      companion={"enabled": True, "local_stt": True}, install=Mock())
        d = self.d = ui._Dialog.__new__(ui._Dialog)
        self.live = SimpleNamespace(voice=live_voice.Voice(), device=None, s=self.studio,
                                    voice_changed=Mock(), voice_dialog=d)
        d.live, d.s, d._w = self.live, self.studio, ".voice"
        d.job = d.timer = None
        d.closed = False
        d.after = Mock(return_value="scheduled")
        d.after_cancel, d.destroy, d.lift = Mock(), Mock(), Mock()
        d.status, d.preview, d.refresh, d.entry, d.default = Mock(), Mock(), Mock(), Mock(), Mock()
        for field in ("word", "alternate", "answer", "hear", "name", "mode", "rate", "volume", "wait"):
            setattr(d, field, Mock())
            getattr(d, field).get.return_value = getattr(VOICE, field)
        d.output, d.device = Mock(), Mock()
        d.output.get.return_value, d.device.get.return_value = VOICE.language, FIRST
        d.devices = ui._catalog(LIST)[1]

    def finish(self, payload=LIST, code=0):
        self.job.events.put(("err", "private diagnostic"))
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        for part in (raw[:5], raw[5:]):
            self.job.events.put(("out", part))
        self.job.events.put(("done", code))
        self.d.poll()
        self.assertNotIn("private diagnostic", str(self.d.status.configure.call_args))

    def test_open_only_lists_metadata_and_does_not_replace_an_existing_dialog(self):
        ui.open_dialog(self.live)
        self.d.lift.assert_called_once_with()
        self.studio.runner.assert_not_called()
        self.live.voice_dialog = None
        with patch.object(ui, "_Dialog", return_value=self.d) as factory:
            self.studio.job = object()
            ui.open_dialog(self.live)
            factory.assert_not_called()
            self.studio.job = None
            ui.open_dialog(self.live)
            factory.assert_called_once_with(self.live)
        self.studio.runner.assert_called_once_with(["voice", "--list"])
        self.d.start(preview=True)
        self.d.poll()
        self.assertEqual(self.d.after.call_count, 2)
        self.d.name.get.return_value = "Test Two"
        self.finish()
        self.assertEqual(self.d.name.replace.call_args.args[1], "Test Two")
        self.assertEqual(self.d.device.replace.call_args.args[1], FIRST)
        self.assertEqual(self.studio.runner.call_count, 1)
        self.save.assert_not_called()
        self.play.assert_not_awaited()

    def test_unique_metadata_and_unavailable_choices_never_remap_silently(self):
        bad = {"voices": [*LIST["voices"], LIST["voices"][0], None, {"name": "broken"}],
               "inputs": [*LIST["inputs"], LIST["inputs"][0], dict(LIST["inputs"][1], index=True)]}
        names, devices = ui._catalog(bad)
        self.assertEqual(names, {"Test Two": "Test Two (Français)"})
        self.assertEqual(list(devices), [SECOND])
        self.assertIn("Unavailable", self.d._names(names, "Test One")["Test One"])
        self.assertIn("unavailable", self.d._inputs(devices, FIRST)[FIRST])
        self.assertEqual(self.d._inputs(devices, None)[None], "Default microphone")
        with patch.object(ui.ttk, "Combobox") as box:
            choice = ui._Choice(None, Mock(), self.d._inputs(devices, FIRST), FIRST)
            box.return_value.current.assert_called_once_with(2)
            box.return_value.current.return_value = 2
            self.assertEqual(choice.get(), FIRST)
            box.return_value.current.return_value = -1
            with self.assertRaises(ValueError):
                choice.get()

    def test_microphones_use_names_first_and_keep_exact_device_tokens(self):
        extra = (8, "c" * 64)
        alone = (11, "d" * 64)
        items = [*LIST["inputs"], dict(index=8, key=extra[1], name="Input", host="USB"),
                 dict(index=11, key=alone[1], name="Desk microphone", host="USB")]
        devices = ui._catalog(dict(LIST, inputs=items))[1]
        self.assertEqual(list(devices), [FIRST, SECOND, extra, alone])
        self.assertEqual(devices[alone], "Desk microphone")
        self.assertEqual([devices[k] for k in (FIRST, SECOND, extra)], ["Input (1)", "Input (2)", "Input (3)"])
        self.assertNotEqual(devices[FIRST], devices[extra])
        for token, label in devices.items():
            self.assertFalse(label.startswith(str(token[0])))
            self.assertNotIn(token[1], label)
        self.assertEqual(ui._catalog(dict(LIST, inputs=items[::-1]))[1], devices)
        self.assertEqual(self.d._inputs(None, FIRST, "Desk microphone")[FIRST], "Desk microphone")
        self.assertIn("Unavailable", self.d._inputs({}, FIRST, "Desk microphone")[FIRST])
        alias = dict(items[0], name="Default microphone")
        aliases = self.d._inputs(ui._catalog(dict(LIST, inputs=[alias]))[1], FIRST)
        self.assertNotEqual(aliases[FIRST], aliases[None])

    def test_long_and_colliding_menu_labels_keep_the_full_selection_accessible(self):
        start, end = "Conference microphone " * 2, " for recording" * 3
        options = {None: "Default microphone", FIRST: start + "left" + end, SECOND: start + "right" + end}
        theme = Mock(d=int)
        theme.f.return_value.measure.side_effect = lambda text: len(text) * 7
        with patch.object(ui.tk, "Frame"), patch.object(ui.ttk, "Combobox") as combo:
            combo.return_value.current.return_value = 2
            choice = ui._Choice(None, theme, options, SECOND, detail=True)
            self.assertEqual(choice.get(), SECOND)
            self.assertEqual(len(set(choice.shown)), len(options))
            self.assertTrue(all(len(item) * 7 <= 258 for item in choice.shown))
            self.assertIn("…", choice.shown[1])
            self.assertTrue(choice.shown[1].endswith("recording"))
            choice.detail.configure.assert_called_with(text=options[SECOND])
            combo.return_value.current.return_value = 0
            choice._explain()
            choice.detail.pack_forget.assert_called_once()
            self.assertIsNone(choice.get())
        labels = ui._menu_labels(["Same", "same", "same (2)"], len, 40)
        self.assertEqual(len({label.casefold() for label in labels}), 3)

    def test_context_and_unsaved_draft_do_not_change_settings_on_cancel(self):
        self.assertIn("listening mode", ui._title("listen"))
        self.assertIn("Live", ui._title("live"))
        self.assertIs(ui._initial_voice(self.live), self.live.voice)
        self.live.edit_voice = object()
        self.assertIs(ui._initial_voice(self.live), self.live.voice)
        self.live.edit_voice = VOICE
        self.assertIs(ui._initial_voice(self.live), VOICE)
        self.d.close()
        self.assertEqual(self.live.voice, live_voice.Voice())
        self.assertIs(self.live.edit_voice, VOICE)
        self.live.voice_changed.assert_not_called()
        self.save.assert_not_called()
        self.studio.runner.assert_not_called()

    def test_listening_accepts_saved_voice_before_refresh(self):
        self.studio.page = "listen"
        self.studio.listener = Mock()
        calls = []
        self.studio.listener.accept_voice.side_effect = lambda voice: calls.append(("accept", voice))
        self.live.voice_changed.side_effect = lambda: calls.append(("refresh", self.live.voice))
        self.d.save()
        self.assertEqual(calls, [("accept", VOICE), ("refresh", VOICE)])
        self.save.assert_called_once_with(VOICE)

    def test_preview_uses_real_cli_parser_with_silent_output_and_unsaved_values(self):
        self.d.answer.get.return_value = "--list"
        self.d.start(preview=True)
        self.d.start(preview=True)
        self.assertEqual(self.studio.runner.call_count, 1)
        args = self.studio.runner.call_args.args[0]
        self.assertEqual(args[:4], ["voice", "--preview", "--lang", "en"])
        self.assertNotIn("--mic-device", args)
        with redirect_stdout(io.StringIO()) as out, patch.object(skyuse_voice, "inputs") as devices:
            self.assertEqual(skyuse_voice.main(args[1:]), 0)
            devices.assert_not_called()
        self.play.assert_awaited_once_with("--list", replace(VOICE, answer="--list"), "en")
        self.finish(out.getvalue())
        self.assertEqual(self.d.status.configure.call_args.kwargs["text"], "Reply played.")
        self.save.assert_not_called()
        self.live.voice_changed.assert_not_called()

    def test_invalid_or_off_never_previews_and_bad_settings_never_save(self):
        for field, value in (("word", "Stopp"), ("word", "A"), ("answer", "<markup>"),
                             ("answer", "a" * 101), ("wait", 2), ("volume", 101), ("rate", -7)):
            with self.subTest(field=field), patch.object(getattr(self.d, field), "get", return_value=value):
                self.d.start(preview=True)
                self.d.save()
        self.d.mode.get.return_value = "off"
        self.d.start(preview=True)
        self.studio.runner.assert_not_called()
        self.save.assert_not_called()
        self.live.voice_changed.assert_not_called()

    def test_save_while_listing_persists_only_preferences_and_cancels_the_list(self):
        self.studio.page = "live"
        self.studio.listener = Mock()
        self.d.start()
        self.d.save()
        self.save.assert_called_once_with(VOICE)
        self.assertNotIn("device", vars(self.save.call_args.args[0]))
        self.assertEqual((self.live.voice, self.live.device), (VOICE, 0))
        self.assertEqual((self.live.device_key, self.live.device_name), (FIRST[1], "Input (1)"))
        self.studio.listener.accept_voice.assert_not_called()
        self.assertNotIn(FIRST[1], repr(self.save.call_args))
        self.live.voice_changed.assert_called_once_with()
        self.job.stop.assert_called_once_with()
        self.d.after_cancel.assert_called_once_with("scheduled")
        self.assertIsNone(self.live.voice_dialog)
        self.d.save()
        self.live.voice_changed.assert_called_once_with()

    def test_failed_save_keeps_draft_open_and_original_session_unchanged(self):
        self.save.side_effect = PermissionError("private path")
        self.d.save()
        self.assertEqual((self.live.voice, self.live.device), (live_voice.Voice(), None))
        self.assertNotIn("private path", self.d.status.configure.call_args.kwargs["text"])
        self.d.destroy.assert_not_called()
        self.live.voice_changed.assert_not_called()

    def test_missing_packages_offer_confirmed_setup_instead_of_inventory_or_preview(self):
        self.d.device.get.return_value = None
        for config in ({}, {"enabled": True, "local_stt": False}):
            self.studio.companion = config
            self.d.start()
            self.d.start(preview=True)
            self.d.preview.set_enabled.assert_called_with(False)
            self.assertIn("Set up local speech", self.d.status.configure.call_args.kwargs["text"])
        self.studio.runner.assert_not_called()
        self.play.assert_not_awaited()
        self.studio.install.assert_not_called()
        self.d.setup_speech()
        self.save.assert_called_once_with(VOICE)
        self.studio.install.assert_called_once_with(local=True)
        self.assertIsNone(self.live.voice_dialog)

    def test_invalid_inventory_still_allows_system_default(self):
        self.studio.runner.side_effect = OSError("private path")
        self.d.start()
        self.assertIn("save", self.d.status.configure.call_args.kwargs["text"])
        choices, selected = self.d.device.replace.call_args.args
        self.assertEqual(selected, FIRST)
        self.assertIn("Unavailable", choices[FIRST])
        self.assertNotIn(SECOND, choices)
        self.studio.runner.side_effect = None
        for payload, code in (("not json", 0), ({"voices": {}}, 0), (LIST, 1)):
            self.d.start()
            self.finish(payload, code)
            self.assertIn("save", self.d.status.configure.call_args.kwargs["text"])
        self.d.device.get.return_value = None
        self.d.save()
        self.save.assert_called_once_with(VOICE)
        self.assertIsNone(self.live.device)
        self.assertEqual((self.live.device_key, self.live.device_name), ("", ""))

    def test_reused_input_index_requires_a_fresh_choice(self):
        replacement = dict(LIST["inputs"][0], key="c" * 64)
        self.d.start()
        self.finish(dict(LIST, inputs=[replacement]))
        choices, selected = self.d.device.replace.call_args.args
        self.assertEqual(selected, FIRST)
        self.assertIn("Unavailable", choices[FIRST])
        self.assertIn("Input (1)", choices[FIRST])
        self.assertEqual(choices[0, replacement["key"]], "Input")
        self.d.save()
        self.save.assert_not_called()
        self.d.destroy.assert_not_called()
        self.assertNotIn(FIRST[1], str(self.d.status.configure.call_args))
        self.d.device.get.return_value = (0, replacement["key"])
        self.d.save()
        self.assertEqual((self.live.device, self.live.device_key), (0, replacement["key"]))

    def test_missing_and_invalid_keys_are_absent_from_choices(self):
        rows = [dict(index=1, name="Input", host="USB"),
                dict(index=2, name="Input", host="USB", key="X" * 64),
                dict(index=3, name="Input", host="USB", key="a" * 63)]
        self.assertEqual(ui._catalog(dict(LIST, inputs=rows))[1], {})

    def test_timeout_cancel_and_late_poll_leave_other_session_alone(self):
        self.d.start()
        self.d.deadline = 0
        self.d.poll()
        self.job.stop.assert_called_once_with()
        self.d.preview.set_enabled.assert_called_with(True)
        self.d.name.replace.reset_mock()
        self.job = self.studio.runner.return_value = _job()
        self.d.start(preview=True)
        other = self.live.voice_dialog = Mock()
        self.d.close()
        self.d.poll()
        self.job.stop.assert_called_once_with()
        self.assertIs(self.live.voice_dialog, other)
        self.d.name.replace.assert_not_called()
        self.save.assert_not_called()

    def test_italian_default_and_preview_keep_recognition_and_voice_choices(self):
        self.assertEqual(ui._LANGS["it"], studio_i18n.LANGUAGES["it"])
        names, _ = ui._catalog(dict(voices=[dict(name="Example", language="it")], inputs=[]))
        self.assertEqual(names["Example"], "Example (Italiano)")
        self.d.answer.get.return_value = ""
        self.d.output.get.return_value = "auto"
        with patch.object(ui, "language", return_value="it"):
            self.d._default()
            self.assertIn("Ti ascolto.", self.d.default.configure.call_args.kwargs["text"])
            self.d.start(preview=True)
        args = self.studio.runner.call_args.args[0]
        self.assertEqual(args[:4], ["voice", "--preview", "--lang", "it"])
        self.assertEqual(args[args.index("--speech-language") + 1], VOICE.hear)
        self.assertEqual(args[args.index("--voice-language") + 1], "auto")
        self.assertIn("--voice-name=" + VOICE.name, args)
        self.save.assert_not_called()
        self.play.assert_not_awaited()

    def test_localized_defaults_and_model_limits(self):
        self.assertIn("detects", ui._hint("parakeet:v3"))
        self.assertNotIn("Parakeet", ui._hint("parakeet:v3"))
        self.assertNotIn("Whisper", ui._hint("whisper:turbo"))
        self.assertIn("French", ui._hint("canary:180m-flash"))
        studio_i18n.set_language("de")
        self.assertIn("Lauschmodus", ui._title("listen"))
        self.d.output.get.return_value = "auto"
        self.d._default()
        self.assertIn("Ja, ich höre.", self.d.default.configure.call_args.kwargs["text"])
        self.d.output.get.return_value = "it"
        self.d._default()
        self.assertIn("Ti ascolto.", self.d.default.configure.call_args.kwargs["text"])
        self.assertIn("Französisch", ui._hint("canary:180m-flash"))


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires the isolated Studio Xvfb display")
class IsolatedVoiceWindow(unittest.TestCase):
    def test_scaled_controls_mouse_preview_and_keyboard_save(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("735x610+0+0")
        root.update()
        save = self.enterContext(patch.object(live_voice, "save"))
        for scale, code in ((1, "de"), (1.25, "en"), (1.5, "de"), (2, "en")):
            with self.subTest(scale=scale):
                studio_i18n.set_language(code)
                theme = Theme(root)
                theme.scale = scale
                theme.cache.clear()
                s = SimpleNamespace(root=root, t=theme, d=theme.d, platform="linux", job=None, closing=False,
                                    runner=Mock(side_effect=lambda args: _job()), companion={"enabled": True, "local_stt": True},
                                    stt=tk.StringVar(root, "parakeet:v3"))
                live = SimpleNamespace(s=s, voice=VOICE, device=0, device_key=FIRST[1], voice_changed=Mock())
                ui.open_dialog(live)
                d = live.voice_dialog
                root.update()
                d.after_cancel(d.timer)
                d.job.events.put(("out", json.dumps(LIST)))
                d.job.events.put(("done", 0))
                d.poll()
                root.update()
                self.assertEqual(d._read(), VOICE)
                self.assertEqual(d.device.get(), FIRST)
                self.assertLessEqual(d.winfo_reqheight(), theme.d(610))
                self.assertLessEqual(d.winfo_reqwidth(), theme.d(735))
                for choice in (d.hear, d.device, d.name, d.output, d.mode):
                    self.assertGreater(choice.box.winfo_width(), theme.d(260))
                    self.assertGreater(choice.box.winfo_height(), theme.d(16))
                self.assertGreater(d.preview.winfo_width(), theme.d(60))
                d.preview.event_generate("<ButtonPress-1>", x=8, y=8)
                d.preview.event_generate("<ButtonRelease-1>", x=8, y=8)
                self.assertEqual(s.runner.call_args.args[0][:2], ["voice", "--preview"])
                playing = d.job
                d.entry.focus_force()
                root.update()
                d.entry.event_generate("<Control-Return>")
                root.update()
                save.assert_called_with(VOICE)
                live.voice_changed.assert_called_once_with()
                playing.stop.assert_called_once_with()
                self.assertIsNone(live.voice_dialog)


if __name__ == "__main__":
    unittest.main()
