"""No audio devices or speech output. Real Tk controls run only on a disposable Xvfb."""
import json
import os
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

from skydive_pipeline import live_voice, studio_i18n, studio_meter as meter, studio_process, studio_voice as ui
from skydive_pipeline.studio_theme import Theme

KEY = "a" * 64


def job(*_, **_options):
    return SimpleNamespace(events=queue.SimpleQueue(), stop=Mock())


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        v = self.v = meter.Meter.__new__(meter.Meter)
        v.owner, v.top, v.start, v.stop, v.status, v.draw = Mock(), Mock(), Mock(), Mock(), Mock(), Mock()
        v.owner.s.runner.side_effect = job
        v.owner.closed = False
        v.owner.meter = v
        v.args = meter.command((0, KEY))
        v.wake, v.word, v.modes = False, "", (Mock(), Mock())
        v.owner.alternate.get.return_value = ""
        v.offer = Mock()
        v.offer.get.return_value = False
        v.show_option = Mock()
        v.job = v.timer = v.interrupted = None
        v.closed = v.closing = v.close_owner = v.shutdown = False

    def send(self, *events):
        for event in events:
            self.v.job.events.put(event)
        self.v.poll()

    def test_device_pair_required_even_for_index_zero(self):
        self.assertEqual(self.v.args, ["voice", "--test-input", "--stdio", "--mic-device", "0", "--mic-device-key", KEY])
        self.assertEqual(meter.command(None), ["voice", "--test-input", "--stdio"])
        for bad in ((-1, KEY), (True, KEY), (3, ""), (3, "a" * 63), (None, KEY)):
            with self.assertRaises(ValueError):
                meter.command(bad)

    def test_known_signal_requires_a_complete_result_and_process_exit(self):
        self.v.begin()
        self.send(("out", '{"lev'), ("out", 'el":54}\r\n{"level":3}\n{"res'), ("err", "private"))
        self.v.draw.assert_called_with(54)
        self.send(("out", 'ult":"signal"}\n'))
        self.assertIsNotNone(self.v.job)
        self.send(("done", 0))
        self.assertIsNone(self.v.job)
        self.assertIn("Signal detected", self.v.status.configure.call_args.kwargs["text"])
        self.assertNotIn("private", str(self.v.status.configure.call_args_list))

    def test_rejects_malformed_and_oversized_worker_events(self):
        for bad in ('{"level":-1}', '{"level":101}', '{"level":true}', '{"level":2.5}',
                    '{"level":1,"level":3}', '{"level":0,"audio":"data"}', '{"result":"unknown"}',
                    '{"result":"quiet"}\n{"level":3}', '{}', 'true', '[]', '{}'*64, ' ' * 5000):
            with self.subTest(bad=bad[:25]), self.assertRaises(ValueError):
                meter.Levels().feed(bad + "\n")
        for payload, rc in (('{"result":"signal"}\n', 0), ('{"level":50}\n', 0),
                            ('{"level":62}\n{"result":"signal"}\n', 1),
                            ('{"level":33}\n{"result":"signal"}\n{', 0)):
            obj = meter.Levels()
            obj.feed(payload)
            self.assertEqual(obj.finish(rc), "unavailable")

    def test_close_cancels_only_own_test_and_waits_for_terminal_event(self):
        v = self.v
        v.begin()
        own = v.job
        v.close(close_owner=True, shutdown=True)
        v.close()
        v.begin()
        v.owner.close.assert_not_called()
        v.owner.s.runner.assert_called_once()
        own.stop.assert_called_once()
        self.send(("out", '{"level":99}\n{"result":"signal"}\n'), ("done", 0))
        v.owner.close.assert_called_once_with(shutdown=True)
        self.assertIsNone(v.owner.meter)
        self.assertNotIn("Signal detected", str(v.status.configure.call_args_list))

    def test_phrase_test_requires_both_evidence_and_exit_status(self):
        events = '{"level":46}\n{"stage":"recognizing"}\n'
        for result in ("matched", "missed"):
            parser = meter.Levels(wake=True)
            source = events + json.dumps({"result": result}) + "\n"
            for byte in source:
                parser.feed(byte)
            self.assertEqual(parser.finish(0), result)
            self.assertEqual(parser.finish(1), "failed")
            with self.assertRaises(ValueError):
                meter.Levels().feed(source)
        for payload in ('{"result":"matched"}\n', '{"level":45}\n{"result":"matched"}\n',
                        '{"stage":"recognizing"}\n', '{"level":12}\n{"result":"signal"}\n',
                        events + '{"level":25}\n', events + '{"text":"audio"}\n',
                        events + '{"result":"missed","detail":"private"}\n'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                meter.Levels(wake=True).feed(payload)

    def test_recognizer_test_cannot_change_modes_or_execute(self):
        v = self.v
        v.note = Mock()
        v.owner.s.stt.get.return_value = "parakeet:v3"
        v.owner.hear.get.return_value = "de"
        v.owner.word.get.return_value = "Abendlicht"
        v.choose(True)
        v.owner.s.runner.assert_not_called()
        v.begin()
        args = v.owner.s.runner.call_args.args[0]
        self.assertIn("--test-wake", args)
        self.assertNotIn("Abendlicht", args)
        self.assertEqual(v.owner.s.runner.call_args.kwargs, {"test_word": "Abendlicht", "test_alternate": ""})
        v.choose(False)
        self.assertTrue(v.wake)
        self.send(("out", '{"level":52}\n{"stage":"recognizing"}\n'))
        self.assertIn("Microphone off", v.status.configure.call_args.kwargs["text"])
        self.send(("out", '{"result":"matched"}\n'), ("done", 0))
        self.assertIn("recognized", v.status.configure.call_args.kwargs["text"])
        v.owner.s.runner.assert_called_once()
        self.assertIsNone(v.job)
        v.choose(False)
        self.assertFalse(v.wake)

    def test_invalid_keyword_or_remote_model_never_opens_input(self):
        v = self.v
        v.note = Mock()
        for keyword, model in (("Ferma", "parakeet:v3"), ("Abendlicht", "hosted")):
            v.owner.s.stt.get.return_value = model
            v.owner.hear.get.return_value = "auto"
            v.owner.word.get.return_value = keyword
            v.choose(True)
            v.begin()
            v.owner.s.runner.assert_not_called()
            v.start.set_enabled.assert_called_with(False)

    def test_spelling_preview_requires_an_opt_in_and_only_one_similar_name(self):
        prefix = '{"level":46}\n{"stage":"recognizing"}\n'
        accepted = '{"variant":"Arora"}\n'
        p = meter.Levels(wake=True, suggest_for="Aurora")
        p.feed(prefix + accepted + '{"result":"missed"}\n')
        self.assertEqual((p.finish(0), p.variant), ("missed", "Arora"))
        with self.assertRaises(ValueError):
            meter.Levels(wake=True).feed(prefix + accepted)
        for event in (accepted, prefix + accepted * 2, prefix + '{"variant":"Aurora"}\n',
                      prefix + '{"variant":"Arora text"}\n', prefix + '{"variant":"Moonlight"}\n',
                      prefix + '{"variant":{"name":"Arora"}}\n'):
            with self.subTest(event=event), self.assertRaises(ValueError):
                meter.Levels(wake=True, suggest_for="Aurora").feed(event)

    def test_child_unmap_does_not_stop_but_hiding_dialog_does(self):
        v = self.v
        v.begin()
        v._hidden(SimpleNamespace(widget=v.stop))
        v.job.stop.assert_not_called()
        v._hidden(SimpleNamespace(widget=v.top))
        v.job.stop.assert_called_once()
        self.send(("done", 0))
        self.assertIn("Test stopped", v.status.configure.call_args.kwargs["text"])
        v.top.winfo_viewable.return_value = False
        v.begin()
        v.owner.s.runner.assert_called_once()

    def test_deadline_and_bad_output_stop_without_accepting_late_success(self):
        for bad in (False, True):
            v = self.v
            v.begin()
            if bad:
                self.send(("out", '{"level":500}\n'))
            else:
                v.deadline = 0
                v.poll()
            v.job.stop.assert_called_once()
            self.send(("out", '{"level":44}\n{"result":"signal"}\n'), ("done", 0))
            self.assertIn("No access", v.status.configure.call_args.kwargs["text"])

    def test_busy_and_failed_start_are_not_reported_as_silence(self):
        v = self.v
        v.begin()
        self.send(("out", '{"result":"busy"}\n'), ("done", 1))
        self.assertIn("Another session", v.status.configure.call_args.kwargs["text"])
        v.owner.s.runner.side_effect = OSError("private")
        v.begin()
        self.assertIn("No access", v.status.configure.call_args.kwargs["text"])
        self.assertIsNone(v.job)

    def test_old_device_is_never_replaced_by_default(self):
        dialog = ui._Dialog.__new__(ui._Dialog)
        dialog.job = dialog.meter = None
        dialog._active = dialog._ready = Mock(return_value=True)
        dialog.status, dialog.device, dialog.devices = Mock(), Mock(), {}
        dialog.device.get.return_value = (0, KEY)
        with patch.object(meter, "Meter") as make:
            dialog.open_meter()
            make.assert_not_called()
            dialog.device.box.focus_set.assert_called_once()


@unittest.skipUnless(sys.platform == "win32", "Native Windows process groups")
class WindowsLifetime(unittest.TestCase):
    def test_only_the_input_test_is_linked_to_the_owning_handle(self):
        # Use a harmless sleeper instead of opening any real device.
        sleeper = [sys.executable, "-I", "-B", "-c", "import time; time.sleep(20)"]
        for mode, linked in (("--list", False), ("--test-input", True)):
            with self.subTest(mode=mode), patch.object(studio_process, "command", return_value=sleeper):
                worker = studio_process.Runner(["voice", mode])
                try:
                    self.assertIsNone(worker.proc.poll())
                    worker.job.close()
                    if linked:
                        worker.proc.wait(3)
                    else:
                        self.assertIsNone(worker.proc.poll())
                finally:
                    if worker.proc.poll() is None:
                        worker.proc.terminate()
                    worker.proc.wait(3)


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires isolated Xvfb")
class MeterWindow(unittest.TestCase):
    def test_test_is_deliberate_esc_restores_settings_and_shutdown_waits(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("765x630+0+0")
        root.update()
        for scale, code in ((1, "de"), (1.25, "es"), (1.5, "fr"), (1.5, "pt"), (1.5, "zh"),
                            (1.5, "it"), (2, "en")):
            with self.subTest(scale=scale, code=code):
                studio_i18n.set_language(code)
                theme = Theme(root)
                theme.scale = scale
                theme.cache.clear()
                studio = SimpleNamespace(root=root, t=theme, d=theme.d, platform="linux", job=None, closing=False,
                                         close=Mock(), runner=Mock(side_effect=job),
                                         companion={"enabled": True, "local_stt": True},
                                         stt=tk.StringVar(root, "parakeet:v3"))
                live = SimpleNamespace(s=studio, voice=live_voice.Voice(), device=0,
                                       device_key=KEY, voice_changed=Mock())
                ui.open_dialog(live)
                d = live.voice_dialog
                root.update()
                d.after_cancel(d.timer)
                d.job.events.put(("out", json.dumps({"voices": [], "inputs": [
                    {"index": 0, "name": "Source " + "x" * 95, "key": KEY, "host": "USB"}]})))
                d.job.events.put(("done", 0))
                d.poll()
                d.word.set("Aurora")
                root.update()
                self.assertLessEqual(d.winfo_reqwidth(), theme.d(770))
                def click(btn):
                    self.assertTrue(btn.winfo_viewable())
                    btn.event_generate("<ButtonPress-1>", x=8, y=8)
                    btn.event_generate("<ButtonRelease-1>", x=8, y=8)
                    root.update()
                click(d.test_input)
                test = d.meter
                self.assertEqual(studio.runner.call_count, 1)
                self.assertEqual(studio.runner.call_args.args[0], ["voice", "--list"])
                self.assertLessEqual(test.top.winfo_reqwidth(), theme.d(470))
                click(test.start)
                self.assertEqual(studio.runner.call_args.args[0], meter.command((0, KEY)))
                test.top.after_cancel(test.timer)
                test.job.events.put(("out", '{"level":55}\n'))
                test.poll()
                self.assertEqual(test.bar.itemcget(test.ticks[0], "fill"), meter.GREEN)
                test.top.event_generate("<Escape>")
                root.update()
                test.job.stop.assert_called_once()
                self.assertIs(d.meter, test)
                test.top.after_cancel(test.timer)
                test.job.events.put(("done", 1))
                test.poll()
                root.update()
                self.assertIsNone(d.meter)
                self.assertEqual(d.word.get(), "Aurora")
                self.assertIs(d.grab_current(), d)
                click(d.test_input)
                test = d.meter
                click(test.modes[1])
                self.assertIn("Aurora", test.status.cget("text"))
                self.assertIsNone(test.job)
                click(test.start)
                self.assertTrue(test.wake)
                self.assertIn("--test-wake", studio.runner.call_args.args[0])
                self.assertNotIn("Aurora", studio.runner.call_args.args[0])
                self.assertEqual(studio.runner.call_args.kwargs["test_word"], "Aurora")
                self.assertTrue(all(not b.enabled for b in test.modes))
                self.assertNotIn("--suggest-spelling", studio.runner.call_args.args[0])
                test.top.after_cancel(test.timer)
                test.job.events.put(("out", '{"level":62}\n{"stage":"recognizing"}\n{"result":"missed"}\n'))
                test.job.events.put(("done", 0))
                test.poll()
                root.update()
                click(test.option)
                click(test.start)
                self.assertIn("--suggest-spelling", studio.runner.call_args.args[0])
                test.top.after_cancel(test.timer)
                test.job.events.put(("out", '{"level":62}\n{"stage":"recognizing"}\n'
                                            '{"variant":"Arora"}\n{"result":"missed"}\n'))
                test.job.events.put(("done", 0))
                test.poll()
                root.update()
                self.assertEqual(d._read().alternate, "")
                click(test.option_button)
                self.assertEqual(d._read().alternate, "Arora")
                self.assertEqual(live.voice.alternate, "")
                click(test.start)
                self.assertEqual(studio.runner.call_args.kwargs["test_alternate"], "Arora")
                self.assertNotIn("Arora", studio.runner.call_args.args[0])
                self.assertNotIn("--suggest-spelling", studio.runner.call_args.args[0])
                test.top.after_cancel(test.timer)
                test.job.events.put(("out", '{"level":51}\n{"stage":"recognizing"}\n{"result":"matched"}\n'))
                test.job.events.put(("done", 0))
                test.poll()
                root.update()
                click(test.remove_button)
                self.assertEqual(d._read().alternate, "")
                click(test.start)
                d.close(shutdown=True)
                test.job.stop.assert_called_once()
                studio.close.assert_not_called()
                test.top.after_cancel(test.timer)
                test.job.events.put(("done", 1))
                test.poll()
                studio.close.assert_called_once()
                self.assertIsNone(live.voice_dialog)


if __name__ == "__main__":
    unittest.main()
