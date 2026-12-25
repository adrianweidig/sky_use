"""Local wake-test CLI boundary with synthetic stdin. No speech or microphone access."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import skyuse_voice as cli
from skydive_pipeline import microphone_level, studio_process


class ProbeCLI(unittest.TestCase):
    def test_phrase_header_is_bounded_and_leaves_stop_for_the_cancel_reader(self):
        stop = b'{"op":"stop"}\n'
        header = json.dumps({"op": "test_word", "word": "Hör mal"}, ensure_ascii=False).encode()
        with patch.object(cli.os, "read") as read:
            stream = io.BytesIO(header + b"\n" + stop)
            read.side_effect = lambda _, n: stream.read(n)
            self.assertEqual(cli._read_test_word(55), ("Hör mal", ""))
            self.assertEqual(stream.read(), stop)
        for payload in (stop, header, b"x" * 512, b'\xff\n', b'{"op":"ask","word":"please"}\n',
                        b'{"word":"okay","op":"test_word","word":"okay"}\n',
                        b'{"op":"test_word","word":"stop"}\n', b'{"op":"test_word","word":["x"]}\n'):
            with self.subTest(payload=payload[:20]), patch.object(cli.os, "read") as read:
                stream = io.BytesIO(payload)
                read.side_effect = lambda _, n: stream.read(n)
                with self.assertRaises(ValueError):
                    cli._read_test_word(55)

    def test_probe_needs_local_recognizer_and_a_valid_word(self):
        with patch.object(microphone_level, "check_phrase") as phrase, \
                patch.object(microphone_level, "check") as level, contextlib.redirect_stderr(io.StringIO()), \
                contextlib.redirect_stdout(io.StringIO()):
            for args in (["--test-wake"], ["--test-input", "--stt", "parakeet:v3"],
                         ["--test-wake", "--test-input", "--stt", "parakeet:v3"],
                         ["--test-wake", "--stt", "hosted"]):
                with self.assertRaises(SystemExit):
                    cli.main(args)
            args = ["--test-wake", "--stt", "parakeet:v3"]
            self.assertEqual(cli.main(args + ["--wake-word", "Stopp"]), 1)
            self.assertEqual(cli.main(args + ["--mic-device", "1"]), 1)
            with patch.object(cli, "_read_test_word", side_effect=ValueError), \
                    patch.object(cli.sys, "stdin") as source:
                source.fileno.return_value = 55
                self.assertEqual(cli.main(args + ["--stdio"]), 1)
            phrase.assert_not_called()
            level.assert_not_called()

    def test_plain_cli_reports_fixed_events_only(self):
        def probe(device, key, emit, **kwargs):
            self.assertIsNone(device)
            self.assertEqual(kwargs, {"word":"Aurora", "hear":"de", "stt":"parakeet:v3",
                                      "alternate":"", "suggest":False, "stdio":False})
            emit(level=34)
            emit(stage="recognizing")
            return "missed"
        with patch.object(microphone_level, "check_phrase", side_effect=probe), \
                patch.object(cli, "speak") as speak, contextlib.redirect_stdout(io.StringIO()) as out:
            code = cli.main(["--test-wake", "--wake-word", "Aurora", "--stt", "parakeet:v3",
                             "--speech-language", "de"])
        speak.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), '{"level":34}\n{"stage":"recognizing"}\n{"result":"missed"}\n')

    def test_studio_handoff_uses_a_bounded_private_pipe_not_argv(self):
        try:
            from skydive_pipeline.studio_meter import Levels
        except ImportError as exc:
            if exc.name not in ("tkinter", "_tkinter"):
                raise
            self.skipTest("Tk unavailable")
        sample = "Hör mal"
        args = ["voice", "--test-wake", "--stdio", "--stt", "parakeet:v3"]
        with self.assertRaises(ValueError):
            studio_process.Runner(args)
        with self.assertRaises(ValueError):
            studio_process.Runner(["voice", "--list"], test_word=sample)
        # Import the real CLI and intercept only the speech function in the child.
        program = """
import sys
sys.path.insert(0, sys.argv[1])
from skydive_pipeline import microphone_level
import skyuse_voice as cli
def probe(device, key, emit, **options):
    assert [ord(c) for c in options['word']] == [72,246,114,32,109,97,108]
    assert options['stdio'] is True
    emit(level=41)
    emit(stage='recognizing')
    return 'matched'
microphone_level.check_phrase = probe
raise SystemExit(cli.main(sys.argv[2:]))
"""
        command = [sys.executable, "-I", "-B", "-X", "utf8", "-c", program, str(SCRIPTS), *args[1:]]
        with patch.object(studio_process, "command", return_value=command):
            worker = studio_process.Runner(args, test_word=sample)
        self.addCleanup(worker.stop)
        self.assertNotIn(sample, str(worker.proc.args))
        self.assertFalse(worker.grant_focus(1))
        with self.assertRaises(OSError):
            worker.followup("Open a new task")
        events = Levels(wake=True)
        while True:
            kind, value = worker.events.get(timeout=15)
            if kind == "done":
                self.assertEqual(events.finish(value), "matched")
                break
            self.assertNotIn(sample, value)
            if kind == "out":
                events.feed(value)
