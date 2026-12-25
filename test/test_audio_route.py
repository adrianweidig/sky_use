"""PortAudio metadata and isolated input stream doubles. No devices opened."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
from skydive_pipeline import audio_route as route, microphone


class SharedRoute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from freefall.audio import sources
        except ModuleNotFoundError:
            # The core CI install deliberately omits the optional speech stack.
            sources = SimpleNamespace(CHUNK_MS=30, resample=lambda pcm, src, dst: pcm[:960],
                                      mic_chunks=Mock(side_effect=AssertionError))
            self.enterContext(patch.dict(sys.modules, {"freefall.audio.sources": sources}))
        names = ("MME", "Windows WASAPI")
        self.hosts = [dict(name=name, default_input_device=2*i, default_output_device=2*i+1,
                           devices=[2*i,2*i+1]) for i, name in enumerate(names)]
        self.devices = [dict(index=i, hostapi=i//2, name=("Conference speakers for testing A" if i%2 else "Test mic"),
                             default_samplerate=48000., max_input_channels=int(i%2==0),
                             max_output_channels=int(i%2==1), default_low_input_latency=.005, default_high_input_latency=.02,
                             default_low_output_latency=.005, default_high_output_latency=.03) for i in range(4)]
        self.devices[1]["name"] = self.devices[1]["name"][:31]
        self.sd = Mock()
        self.sd.RawInputStream = MagicMock()
        self.sd.query_hostapis.side_effect = lambda i=None: self.hosts if i is None else self.hosts[i]
        self.sd.query_devices.side_effect = lambda i=None,kind=None: self.devices[
            (0 if kind == "input" else 1) if i is None else i]
        self.sd.PortAudioError = OSError
        self.enterContext(patch.dict(sys.modules, {"sounddevice": self.sd}))
        self.enterContext(patch.object(route.sys, "platform", "win32"))
        self.enterContext(patch.dict(os.environ))
        for k in ("SKYUSE_MIC_DEVICE", "SKYUSE_MIC_DEVICE_KEY"):
            os.environ.pop(k,None)

    def test_com_ownership_is_local_to_the_stream_thread(self):
        import ctypes
        with patch.object(ctypes, "WinDLL", create=True) as load:
            api = load.return_value
            for result, releases in ((0, 1), (1, 1), (-2147417850, 0)):
                api.reset_mock()
                api.CoInitializeEx.return_value = result
                with self.assertRaisesRegex(RuntimeError, "stream failure"), route.device_thread():
                    api.CoInitializeEx.assert_called_once_with(None, 2)
                    api.CoUninitialize.assert_not_called()
                    raise RuntimeError("stream failure")
                self.assertEqual(api.CoUninitialize.call_count, releases)
            load.assert_called_with("ole32.dll", winmode=0x800)
            api.CoInitializeEx.return_value = -1
            with self.assertRaises(OSError), route.device_thread():
                self.fail("unexpected initialization")
            api.CoUninitialize.assert_not_called()

    def test_same_windows_default_and_supported_shared_format_only(self):
        self.assertEqual(route.shared_default(self.sd, "input"), self.devices[2])
        self.assertEqual(route.output_options(self.sd, 22050)["device"],3)
        self.sd.WasapiSettings.assert_called_once_with(auto_convert=True)
        self.sd.check_output_settings.side_effect = OSError()
        self.assertEqual(route.output_options(self.sd, 22050), {})
        self.sd.RawOutputStream.assert_not_called()
        self.devices[2]["name"] = "Unrelated"
        self.assertIsNone(microphone._quick_default())
        with patch.object(route.sys, "platform", "linux"):
            self.assertEqual(route.output_options(self.sd, 22050),{})

    def test_ambiguous_names_and_stale_defaults_do_not_switch_device(self):
        self.devices.append(dict(self.devices[2],index=4))
        self.hosts[1]["devices"].append(4)
        self.assertIsNone(microphone._quick_default())
        self.hosts[1]["devices"].pop()
        self.hosts[0]["default_input_device"] = -1
        self.assertIsNone(microphone._quick_default())

    async def test_native_rate_stream_closes_and_pinned_input_takes_priority(self):
        stream = self.sd.RawInputStream.return_value.__enter__.return_value = Mock()
        stream.active, stream.read_available = True, 1440
        stream.read.return_value = (bytes(2880),False)
        for expected in [2,0]:
            if expected == 0:
                os.environ.update(SKYUSE_MIC_DEVICE="0",
                                  SKYUSE_MIC_DEVICE_KEY=microphone.input_key(self.devices[0],"MME"))
            with microphone.quick_capture():
                src = microphone.pcm16(16000)
                self.assertEqual(len(await anext(src)),960)
                await src.aclose()
            self.assertFalse(microphone._quick.get())
            self.sd.RawInputStream.assert_called_once_with(device=expected,samplerate=48000,channels=1,
                                                           dtype="int16",latency="low",blocksize=1440)
            self.sd.RawInputStream.return_value.__exit__.assert_called_once()
            self.sd.RawInputStream.reset_mock()

    async def test_device_denial_never_tries_another_endpoint(self):
        self.sd.RawInputStream.side_effect = OSError("permission")
        with microphone.quick_capture(), self.assertRaises(OSError):
            await anext(microphone.pcm16(16000))
        self.sd.RawInputStream.assert_called_once()
