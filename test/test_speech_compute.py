"""Bounded local audio frames and real subprocess lifetimes. No devices or models."""
import asyncio
from io import BytesIO
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import speech_compute as kernels


class Protocol(unittest.TestCase):
    def test_fragmented_and_out_of_scope_requests_stop_before_loading(self):
        for data in (b'[false,"warm","unknown"]\n', b'[2,"decode","de"]\np',
                     b'[2,"decode","de"]\npp', b'[0,"warm","https://invalid"]\n',
                     b'[0,"run"]\n', b'[1,"render","x","x","de",0,10]\np',
                     b'[1234567,"decode","en"]\n', b"x" * 4097, b'[0,"warm"]'):
            with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                kernels._serve(BytesIO(data), BytesIO())

    def test_binary_frames_do_not_consume_the_next_answer(self):
        out = BytesIO()
        data = bytes(range(256)) * 20
        kernels._send(out, ["reply"], data)
        kernels._send(out, ["text"], b"")
        out.seek(0)
        self.assertEqual(kernels._receive(out, len(data)), (["reply"], data))
        self.assertEqual(kernels._receive(out, 1), (["text"], b""))
        with self.assertRaises(EOFError):
            kernels._receive(out, 1)

    def test_child_gets_no_credentials_or_device_and_no_user_text_in_arguments(self):
        marker = "skyuse-credential-marker"
        with patch.dict(os.environ, {"FREEFALL_API_KEY": marker, "SKYUSE_MIC_DEVICE": marker,
                                     "FREEFALL_MODELS_DIR": marker, "HTTP_PROXY": marker}), \
                patch.object(kernels.subprocess, "Popen") as start, \
                patch("skydive_pipeline.studio_process._WindowsJob"):
            worker = kernels.Worker()
            command, = start.call_args.args
            env = start.call_args.kwargs["env"]
            self.assertNotIn(marker, str(command) + str(env))
            self.assertEqual(command[1:5], ["-I", "-B", "-X", "utf8"])
            self.assertEqual(env["HF_HUB_OFFLINE"], "1")
            self.assertEqual(start.call_args.kwargs["stderr"], kernels.subprocess.DEVNULL)
            worker.close()


class PrivateWorker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.worker = kernels.Worker()
        self.process = self.worker.process
        self.addCleanup(self.worker.close)

    def closed(self):
        self.assertIsNone(self.worker.process)
        self.assertIsNotNone(self.process.poll())
        self.assertTrue(self.process.stdin.closed and self.process.stdout.closed)

    async def test_cancel_pending_reply_refuses_overlap_and_discards_the_pipe(self):
        pending = asyncio.Event()
        loop = asyncio.get_running_loop()

        def no_request(*args):
            loop.call_soon_threadsafe(pending.set)
        with patch.object(kernels, "_send", no_request):
            task = asyncio.create_task(self.worker._exchange(["render"], response=128))
            await asyncio.wait_for(pending.wait(), 2)
            with self.assertRaises(OSError):
                await self.worker._exchange(["render"], response=128)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.closed()
        with self.assertRaises(OSError):
            await self.worker._exchange(["render"], response=128)

    async def test_unexpected_child_exit_does_not_produce_a_reply(self):
        with self.assertRaises((OSError, EOFError)):
            await asyncio.wait_for(self.worker._exchange(["invalid"], response=128), 5)
        self.closed()

    async def test_no_decode_before_warm_or_with_a_different_model_or_rate(self):
        for pcm, rate in ((b"00", 16000), (b"x", 16000), (b"xx", 44100)):
            with self.assertRaises(ValueError):
                await self.worker.transcribe("whisper:small", pcm, rate, "en")
            self.worker.spec = "whisper:small"
        with self.assertRaises(ValueError):
            await self.worker.transcribe("parakeet:v3", b"xx", 16000, "en")
        self.worker.close()
        self.worker.close()
        self.closed()
