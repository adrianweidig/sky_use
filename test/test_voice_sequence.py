"""Wake-gated direct commands through Listener and Portal, up to the native boundary."""
import asyncio
from contextlib import nullcontext
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "test")]
import skyuse_dictate as dictate
import skyuse_listen as cli
from skydive_pipeline import companion_live, live_listener, voice_guard
from test_live_desktop import FIRST, GRANT, SECOND, Source


class VoiceSequence(unittest.IsolatedAsyncioTestCase):
    async def test_activate_click_type_then_reject_changed_foreground_without_planner(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home,
                                     APPDATA=home, XDG_CONFIG_HOME=home, XDG_STATE_HOME=home,
                                     SKYUSE_STUDIO_PID="123"))
        desktop = Source()
        app_id = "a" * 16
        confirmations = AsyncMock(return_value=True)
        decision = SimpleNamespace(confirms_app=confirmations)
        self.enterContext(patch.dict(sys.modules, {
            "skyuse": SimpleNamespace(Desktop=lambda: desktop), "sky": SimpleNamespace(K=Mock()),
            "skyuse_decision_bridge": SimpleNamespace(SkyUseDecider=lambda: decision),
            "freefall": None, "skyuse_pilot_session": None,
        }))
        self.enterContext(patch.object(companion_live, "sys", SimpleNamespace(platform="win32")))
        self.enterContext(patch.object(voice_guard, "stop_guard", return_value=nullcontext()))
        planner = self.enterContext(patch.object(live_listener.Portal, "_new_session", side_effect=AssertionError))
        with patch.object(sys, "platform", "win32"):
            opts = cli.arguments(["--mic", "--lang", "de", "--wake-word", "SkyUse",
                                  "--speak", "off", "--decider", "skyuse", *GRANT])
        self.assertIsNone(opts.provider)
        events, probes, sent = [], [], []

        def foreground():
            return next(row["window"] for row in desktop.rows if row["active"])

        def invoke(name, **args):
            # The named app already has one background window. Its identity
            # must be checked again after the real dispatcher requests focus.
            if name == "skyuse_apps":
                self.assertEqual(args, dict(query="HiddenNotes"))
                return dict(unique=True, matches=[dict(name="HiddenNotes", score=100,
                                                       launchable=True, id=app_id)])
            if name == "skyuse_windows" and "app_id" in args:
                self.assertEqual(args["app_id"], app_id)
                probes.append(foreground())
                return dict(windows=[desktop.rows[1].copy()], matched_by="local_app_index")
            if name == "skyuse_run":
                sent.append((foreground(), desktop.state["window"], args["plan"]))
            return desktop._invoke(name, **args)

        desktop.invoke.side_effect = invoke
        self.enterContext(patch.object(voice_guard, "foreground", side_effect=foreground))
        blocked = "SkyUse, gib folgenden Text ein: „Nicht eingeben“"
        turns = iter(("SkyUse, Öffne HiddenNotes", "Klicke auf Nachricht",
                      "SkyUse, klicke auf Nachricht", "SkyUse, gib folgenden Text ein: „Guten Tag“",
                      blocked, "Stopp"))

        async def transcribe(_):
            report, session = dictate._mic_status.get()
            self.assertTrue(session._active)
            self.assertIsNone(desktop.token)
            report("listening")
            report("speech")
            report("transcribing")
            text = next(turns)
            if text == blocked:
                # Speech began in HiddenNotes, but now another window owns focus.
                desktop.rows[0]["active"], desktop.rows[1]["active"] = True, False
                desktop.state.update(window=FIRST, generation=3, bounds=desktop.rows[0]["bounds"])
            return text

        with patch.object(dictate, "transcribe", side_effect=transcribe) as heard:
            worker = live_listener.Listener(opts, events.append)
            result = await asyncio.wait_for(worker.run(), 2)

        self.assertEqual(result["reason"], "voice_stop", events)
        self.assertEqual((heard.await_count, result["requests"], result["applied"]), (6, 4, 3))
        confirmations.assert_awaited_once_with("Öffne [APP]", "open_app")
        planner.assert_not_called()
        self.assertEqual(probes, [FIRST, SECOND])
        self.assertTrue(any(e.get("reason") == "window_focused" and e["status"] == "applied" for e in events))
        self.assertEqual(sent, [
            (FIRST, FIRST, [dict(action="focus", window=SECOND)]),
            (SECOND, SECOND, [dict(action="click", via="ocr", target="Nachricht", region=[0, 0, 830, 620])]),
            (SECOND, SECOND, [dict(action="type", text="Guten Tag")]),
        ])
        self.assertTrue(all(call["apply"] for call in desktop.calls("skyuse_run")))
        self.assertEqual([s["window"] for s in desktop.calls("skyuse_start")], [FIRST, SECOND, SECOND])
        self.assertEqual(sum(e.get("reason") == "target_not_in_foreground" for e in events), 1)
        self.assertEqual(len(desktop.calls("skyuse_stop")), 3)
        self.assertIsNone(desktop.token)
        self.assertIsNone(worker.controller)
        desktop.frames.assert_not_called()
        self.assertFalse(desktop.calls("skyuse_observe"))


if __name__ == "__main__":
    unittest.main()
