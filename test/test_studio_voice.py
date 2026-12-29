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
from unittest.mock import AsyncMock, Mock, call, patch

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
AI = "Supertonic 3 F5"
WITH_PACK = dict(LIST, voices=[*LIST["voices"], {"name": AI, "language": "mul"}])
INSTALL = ["voice", "--install-voices", "--accept-openrail"]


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

    def pack_dialog(self):
        dialog = self.d.pack_dialog = ui.pack.VoicePack.__new__(ui.pack.VoicePack)
        dialog.owner, dialog.installed = self.d, False
        dialog.accepted, dialog.check, dialog.setup, dialog.cancel, dialog.note = (Mock() for _ in range(5))
        dialog.accepted.get.return_value = True
        dialog.top = Mock()
        dialog.top.winfo_viewable.return_value = True
        dialog.top.destroy.side_effect = lambda: dialog._destroyed(SimpleNamespace(widget=dialog.top))
        self.d.winfo_viewable, self.d.grab_set, self.d.pack_button = Mock(return_value=True), Mock(), Mock()
        return dialog

    def test_voice_aliases_and_complete_translations_keep_stable_ids(self):
        self.assertEqual(set(ui.pack._LANGUAGES), set(studio_i18n.LANGUAGES))
        for key, values in ui.pack._LABELS.items():
            self.assertEqual(len(values), len(studio_i18n.LANGUAGES), key)
            self.assertTrue(all(value.strip() for value in values), key)
        for code in studio_i18n.LANGUAGES:
            with self.subTest(code=code):
                studio_i18n.set_language(code)
                names, _ = ui._catalog(WITH_PACK)
                self.assertEqual(names[AI], "Mira (" + ui.pack.label("voice") + ")")
                self.assertNotIn("mul", names[AI])
                self.assertNotIn(AI, self.d._names({}, AI)[AI])
                self.assertIn("401", ui.pack.label("download"))
                self.assertIn("Hugging Face", ui.pack.label("download"))
                self.assertIn("OpenRAIL-M", ui.pack.label("accept"))
        studio_i18n.set_language("de")
        self.assertEqual(ui.pack.display_name(AI), "Mira (KI-generierte Stimme)")
        self.assertEqual(ui.pack.display_name("Test Two"), "Test Two")
        ambiguous = dict(WITH_PACK, voices=[*WITH_PACK["voices"], {"name": AI, "language": "de"}])
        self.assertNotIn(AI, ui._catalog(ambiguous)[0])
        self.assertNotIn(AI, ui._catalog(dict(LIST, voices=[{"name": AI, "language": "en"}]))[0])

    def test_preview_identifies_the_actual_voice_and_saves_only_on_request(self):
        self.d.name.get.return_value = AI
        self.d.output.get.return_value = "nl"
        self.d._selection_note()
        self.assertIn("Mira (AI-generated voice)", self.d.status.configure.call_args.kwargs["text"])
        self.d.start(preview=True)
        self.assertIn("--voice-name=" + AI, self.studio.runner.call_args.args[0])
        self.assertIn("Mira (AI-generated voice)", self.d.status.configure.call_args.kwargs["text"])
        self.d.name.get.return_value = "Test Two"
        self.d._selection_note()
        self.finish({"ok": True})
        self.assertIn("Mira (AI-generated voice)", self.d.status.configure.call_args.kwargs["text"])
        self.save.assert_not_called()
        self.d.name.get.return_value = AI
        self.d.output.get.return_value = "pl"
        self.d.save()
        self.save.assert_called_once_with(replace(VOICE, name=AI, language="pl"))

    def test_unsupported_output_and_missing_voice_require_a_manual_choice(self):
        self.d.name.get.return_value = AI
        for ui_lang, output in (("en", "zh"), ("zh", "auto")):
            studio_i18n.set_language(ui_lang)
            self.d.output.get.return_value = output
            self.d._selection_note()
            self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label("unsupported"))
            self.d.start(preview=True)
            self.d.save()
        self.d.output.get.return_value = "it"
        self.d.voices = {}
        self.d.start(preview=True)
        self.d.save()
        self.d.name.replace.assert_not_called()
        self.studio.runner.assert_not_called()
        self.save.assert_not_called()
        self.d.name.get.return_value = ""
        self.d.output.get.return_value = "zh"
        self.d.save()
        self.save.assert_called_once_with(replace(VOICE, name="", language="zh"))

    def test_opening_voice_pack_and_license_never_installs_or_plays(self):
        self.d.output.get.return_value = "zh"
        with patch.object(ui.pack, "VoicePack") as form:
            self.studio.companion["local_stt"] = False
            self.d.open_pack()
            form.assert_not_called()
            self.studio.companion["local_stt"] = True
            self.d.open_pack()
            form.assert_called_once_with(self.d, False, False)
            self.d.pack_dialog = None
            self.d.voices = ui._catalog(WITH_PACK)[0]
            self.d.open_pack()
            form.assert_called_with(self.d, True, False)
        with patch.object(ui.pack.webbrowser, "open_new_tab") as browser:
            ui.pack._license()
            browser.assert_called_once_with(ui.neural_catalog.LICENSE_URL)
        self.studio.runner.assert_not_called()
        self.play.assert_not_awaited()

    def test_setup_checkbox_owns_its_trace_only_while_open(self):
        # A Tcl variable is enough to check trace lifetime without creating a Tk window.
        accepted = tk.BooleanVar(tk.Tcl(), False)
        owner = SimpleNamespace(t=Mock(), d=int)
        with patch.object(ui.pack.tk, "Toplevel") as top, patch.object(ui.pack.tk, "Frame"), \
                patch.object(ui.pack.tk, "BooleanVar", return_value=accepted), patch.object(ui.pack, "Button"), \
                patch.object(ui.pack, "center"):
            top.return_value.winfo_reqwidth.return_value = 420
            dialog = ui.pack.VoicePack(owner, installed=False, supported=True)
            dialog.setup.set_enabled.assert_called_with(False)
            accepted.set(True)
            dialog.setup.set_enabled.assert_called_with(True)
            accepted.set(False)
            dialog.setup.set_enabled.assert_called_with(False)
            self.assertEqual(len(accepted.trace_info()), 1)
            event, cleanup = dialog.check.bind.call_args.args
            self.assertEqual(event, "<Destroy>")
            cleanup(None)
            self.assertEqual(accepted.trace_info(), [])

    def test_explicit_setup_refreshes_once_and_keeps_both_draft_selections(self):
        dialog = self.pack_dialog()
        dialog.accepted.get.return_value = False
        dialog.begin()
        self.d.start(preview=True)
        self.d.open_meter()
        self.d.save()
        self.studio.runner.assert_not_called()
        dialog.accepted.get.return_value = True
        dialog.installed = True
        dialog.begin()
        self.studio.runner.assert_not_called()
        dialog.installed = False
        refresh = _job()
        self.studio.runner.side_effect = [self.job, refresh]
        with patch.object(ui, "monotonic", return_value=123):
            dialog.begin()
        self.assertEqual(self.d.deadline, 723)
        self.d.name.get.return_value = "Test Two"
        dialog.begin()
        self.studio.runner.assert_called_once_with(INSTALL)
        self.finish({"ok": True, "reason": "installed"})
        self.assertIsNone(self.d.pack_dialog)
        self.job.stop.assert_not_called()
        self.job = refresh
        self.finish(WITH_PACK)
        self.assertEqual(self.studio.runner.call_args_list, [call(INSTALL), call(["voice", "--list"])])
        names, selected = self.d.name.replace.call_args.args
        self.assertIn(AI, names)
        self.assertEqual(selected, "Test Two")
        self.assertEqual(self.d.device.replace.call_args.args[1], FIRST)
        self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label("installed"))
        self.save.assert_not_called()
        self.play.assert_not_awaited()
        self.live.voice_changed.assert_not_called()

    def test_failed_setup_never_refreshes_and_hides_diagnostics(self):
        for data, code in (({"ok": False, "reason": "unavailable"}, 1),
                           ({"ok": True, "reason": "other"}, 0), ("private detail", 0)):
            self.pack_dialog().begin()
            self.finish(data, code)
            self.assertIsNone(self.d.job)
            self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label("failed"))
        self.studio.runner.side_effect = OSError("private path")
        self.pack_dialog().begin()
        self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label("failed"))
        self.assertEqual(self.studio.runner.call_args_list, [call(INSTALL)] * 4)
        self.d.name.replace.assert_not_called()

    def test_setup_failure_only_surfaces_known_categories(self):
        for reason in ("runtime", "conflict", "private diagnostic", ["conflict"], "installed"):
            self.pack_dialog().begin()
            self.finish({"ok": True, "reason": reason}, 1)
            label = reason if reason in ("runtime", "conflict") else "failed"
            self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label(label))
        self.d.name.replace.assert_not_called()

    def test_setup_stop_timeout_and_shutdown_discard_late_success(self):
        for how in ("stop", "timeout", "shutdown"):
            self.job = self.studio.runner.return_value = _job()
            dialog = self.pack_dialog()
            dialog.begin()
            if how == "stop":
                dialog.close()
                dialog.close()
                self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label("stopped"))
                self.d.after_cancel.assert_called_once_with("scheduled")
                self.d.grab_set.assert_called_once()
            elif how == "timeout":
                self.d.deadline = 0
                self.d.poll()
                self.assertEqual(self.d.status.configure.call_args.kwargs["text"], ui.pack.label("failed"))
            else:
                self.studio.close = Mock()
                self.d.close(shutdown=True)
                self.studio.close.assert_called_once()
            self.job.stop.assert_called_once()
            self.finish({"ok": True, "reason": "installed"})
            self.assertIsNone(self.d.job)
        self.assertEqual(self.studio.runner.call_args_list, [call(INSTALL)] * 3)
        self.save.assert_not_called()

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
        self.assertIn("(unavailable)", self.d._names(names, "Test One")["Test One"])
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
        self.assertIn("(unavailable)", self.d._inputs({}, FIRST, "Desk microphone")[FIRST])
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
        self.assertEqual(ui._title("live"), ui._title("listen"))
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
        self.studio.listener.accept_voice.assert_called_once_with(VOICE)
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
        self.assertIn("(unavailable)", choices[FIRST])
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
        self.assertIn("(unavailable)", choices[FIRST])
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
        self.assertEqual(ui._title("live"), ui._title("listen"))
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
    def test_voice_pack_consent_keyboard_and_small_dialog_in_all_languages(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("735x610+0+0")
        root.update()
        save = self.enterContext(patch.object(live_voice, "save"))
        browser = self.enterContext(patch.object(ui.pack, "_license"))
        theme = Theme(root)
        for code in studio_i18n.LANGUAGES:
            with self.subTest(code=code):
                studio_i18n.set_language(code)
                s = SimpleNamespace(root=root, t=theme, d=theme.d, platform="linux", job=None, closing=False,
                                    runner=Mock(side_effect=lambda args: _job()), companion={"enabled": True, "local_stt": True},
                                    stt=tk.StringVar(root, "parakeet:v3"))
                live = SimpleNamespace(s=s, voice=replace(VOICE, language="auto"), device=None, voice_changed=Mock())
                ui.open_dialog(live)
                d = live.voice_dialog
                d.after_cancel(d.timer)
                d.job.events.put(("out", json.dumps(LIST)))
                d.job.events.put(("done", 0))
                d.poll()
                root.update()
                self.assertTrue(d.pack_button.winfo_viewable())
                self.assertGreaterEqual(d.pack_button.winfo_width(), d.pack_button.winfo_reqwidth())
                self.assertEqual(set(d.output.keys), {"auto", *live_voice.REPLY_LANGS})
                self.assertEqual(set(d.hear.keys), {"auto", *live_voice.LANGS})
                self.assertEqual(len(set(d.output.shown)), len(d.output.keys))
                for key in ("sv", "ja"):
                    d.output.box.current(d.output.keys.index(key))
                    d.output.box.event_generate("<<ComboboxSelected>>")
                    root.update()
                    self.assertIn(live_voice.SAY_YES[key], d.default.cget("text"))
                    self.assertEqual(d._read(), replace(live.voice, language=key))
                d.output.box.current(d.output.keys.index("auto"))
                d.output.box.event_generate("<<ComboboxSelected>>")
                root.update()
                d.pack_button.focus_force()
                root.update()
                d.pack_button.event_generate("<Return>")
                root.update()
                popup = d.pack_dialog
                self.assertIs(popup.top.grab_current(), popup.top)
                self.assertLessEqual(popup.top.winfo_width(), theme.d(490))
                self.assertLessEqual(popup.top.winfo_height(), theme.d(440))
                self.assertFalse(popup.setup.enabled)
                self.assertFalse(popup.accepted.get())
                popup.check.focus_force()
                root.update()
                popup.check.event_generate("<space>")
                root.update()
                self.assertTrue(popup.setup.enabled)
                s.runner.assert_called_once_with(["voice", "--list"])
                popup.setup.invoke()
                root.update()
                self.assertEqual(s.runner.call_args.args[0], INSTALL)
                worker = d.job
                popup.cancel.event_generate("<Escape>")
                root.update()
                worker.stop.assert_called_once()
                self.assertIsNone(d.pack_dialog)
                self.assertIs(d.grab_current(), d)
                self.assertEqual(d._read(), live.voice)
                d.close()
                root.update()
        browser.assert_not_called()
        save.assert_not_called()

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
