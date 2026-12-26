"""Synthetic Live questions. No display, audio, inference or desktop input."""
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_companion_live import Fixture, LABEL, cli, mod, options, overlay
from skydive_pipeline.live_questions import is_question, lookup
from skydive_pipeline.live_voice import decode_heard


CASES = (
    ('Where is "Save note"?', "Save note"), ("Is Saved visible?", "Saved"),
    ("Wo ist Speichern?", "Speichern"), ("Ist „Gespeichert“ sichtbar?", "Gespeichert"),
    ("¿Dónde está Guardar?", "Guardar"), ("¿Está visible «Guardado»?", "Guardado"),
    ("Où est « Enregistrer » ?", "Enregistrer"), ("«Enregistré» est-il visible ?", "Enregistré"),
    ("Dov’è Salva?", "Salva"), ("È visibile Salvato?", "Salvato"),
    ("Onde está Salvar?", "Salvar"), ("Salvo está visível?", "Salvo"),
    ("「保存」在哪里？", "保存"), ("能看到已保存吗？", "已保存"),
    ("Dove salva?", "salva"), ("Dove salva", "salva"),
    ("Where is the button “Save note”?", "Save note"), ('Is the "Done!" button visible?', "Done!"),
    ("Wo ist die Schaltfläche „Speichern“?", "Speichern"), ("Ist der Link „NEIN“ sichtbar?", "NEIN"),
    ("¿Dónde está el botón «Guardar»?", "Guardar"), ("Où est le bouton « Enregistrer » ?", "Enregistrer"),
    ("Dov'è il pulsante «Salva»?", "Salva"), ("Onde está o botão “Salvar”?", "Salvar"),
    ("「保存」按钮在哪里？", "保存"), ("输入框「名称」在哪里？", "名称"),
)


class Questions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.window = Fixture()
        self.window.invoke = Mock(wraps=self.window.invoke)
        self.enterContext(patch.object(overlay, "Overlay"))
        for owner, name in ((mod, "_local_config"), (mod, "Portal"), (mod.Live, "_decision"),
                            (mod.Live, "allow_focus"), (mod.Live, "refocus"),
                            (mod.live_control, "bind"), (mod.live_control, "execute")):
            self.enterContext(patch.object(owner, name, side_effect=AssertionError(name)))

    def driving(self, *args):
        opts = cli.arguments(["--window", "11.22", "--whole-window", "--share-window", "--apply",
                              "--activate", "--full-access", "--provider", "ollama:example",
                              "--decider", "skyuse", "--seconds", "2", *args])
        self.window.region = opts.region = [0, 0, *self.window.target["bounds"][2:]]
        return opts

    def start(self, opts):
        live = mod.Live(self.window, opts, self.window.target, self.events.append)
        live.token = self.window.invoke("skyuse_start", window=opts.window)["session"]
        live.lease = self.window._input_owner
        live.hud = Mock()
        live.bind(self.window.state)
        return live

    async def ask(self, live, text, voice=False):
        if voice:
            kind, task = decode_heard("SkyUse, " + text, "SkyUse")
            self.assertEqual(kind, "task")
            live.speech.hear = AsyncMock(return_value=task)
            live.mic = asyncio.get_running_loop().create_future()
            live.mic.set_result(await live.listen())
        else:
            live.inbox.submit("ask", text)
        await live.tick()
        self.assertIsNone(live.job)
        self.assertFalse(live.inbox.active)
        self.assertEqual(live.origin, "mic" if voice else "stdio")

    def tearDown(self):
        self.assertFalse(self.window.applied)
        self.assertFalse(set(self.window.calls) - {"skyuse_start", "skyuse_stop", "skyuse_status", "skyuse_inspect"})

    async def test_questions_always_use_scoped_exact_ocr_even_with_full_access_and_planner(self):
        live = self.start(self.driving())
        self.assertTrue(live.full_access)
        for question, label in CASES:
            for voice in (False, True):
                with self.subTest(question=question, voice=voice):
                    self.window.labels = [dict(LABEL, label=label)]
                    self.assertTrue(is_question(question))
                    await self.ask(live, question, voice)
                    self.assertEqual((live.status, live.point, live.label), ("found", (80, 130), label))
                    self.window.invoke.assert_any_call("skyuse_inspect", session=live.token, ocr=True,
                                                       region=self.window.region, match=label)
                    self.assertNotIn(label, json.dumps(self.events, ensure_ascii=False))
                    self.assertFalse(live.actions or live.applied or live.verified)
        self.assertEqual(self.window.calls.count("skyuse_inspect"), 2 * len(CASES))

    async def test_spoken_dove_keeps_the_literal_and_never_substitutes_a_status(self):
        live = self.start(options("--apply"))
        self.window.labels = [dict(LABEL, label="Salvato")]
        await self.ask(live, "Dove salva?", voice=True)
        self.assertEqual((live.status, live.label, live.point), ("searching", "salva", None))
        self.window.labels = [dict(LABEL, label="Salva")]
        await self.ask(live, "Dove salva", voice=True)
        self.assertEqual((live.status, live.label), ("found", "salva"))
        await self.ask(live, "Dove salva e poi clicca", voice=True)
        self.assertEqual(self.events[-1].get("reason"), "invalid_label")
        self.assertEqual(self.window.calls.count("skyuse_inspect"), 2)

    def test_control_terms_require_quotes_and_never_rewrite_the_quoted_label(self):
        for text, expected in (
            ("Dov'è Salva", "Salva"), ("Dove è Salva?", "Salva"), ("Dove si trova «Salva»?", "Salva"),
            ("Dove il tasto «Salva e chiudi»", "Salva e chiudi"), ("Dove «Salvato»?", "Salvato"),
            ("Wo ist der Knopf „Nein,  danke!“?", "Nein,  danke!"),
            ("Où est l’onglet « Non » ?", "Non"), ("Where is the field “Dove”?", "Dove"),
            ('Where is "the button No"?', "the button No"),
            ("Wo ist die Schaltfläche Speichern?", "die Schaltfläche Speichern"),
            ("Où est le bouton Enregistrer ?", "le bouton Enregistrer"),
        ):
            with self.subTest(text=text):
                self.assertEqual(lookup(text), expected)
        for text in ("Dove", "Dovetail", "Apri Dove", "Digita «Dove salva?»", 'Click "Dove"'):
            self.assertIsNone(lookup(text))

    async def test_spoken_purpose_selects_a_literal_label_without_acting(self):
        live = self.start(self.driving())
        for phrase, target in (
            ("Où est le bouton pour enregistrer ?", "enregistrer"),
            ("Où est la commande pour fermer ?", "fermer"),
            ("Wo ist die Schaltfläche für Weiter?", "Weiter"),
            ("Where is the button to Save note?", "Save note"),
            ("¿Dónde está el botón para guardar?", "guardar"),
            ("Dov’è il pulsante per inviare?", "inviare"),
            ("Onde está o botão para fechar?", "fechar"),
            ("用于保存的按钮在哪里？", "保存"),
        ):
            self.window.labels = [dict(LABEL, label=target)]
            with self.subTest(phrase=phrase):
                await self.ask(live, phrase, voice=True)
                self.assertEqual((live.status, live.label), ("found", target))
        self.assertEqual(lookup('Où est « le bouton pour Non » ?'), "le bouton pour Non")
        self.assertEqual(lookup("Où est enregistré ?"), "enregistré")
        self.assertEqual(lookup("Montre moi enregistrer."), "enregistrer")
        self.assertEqual(lookup("Où est le bouton pour envoyer puis fermer ?"), "")
        self.assertEqual(lookup("Where is the button to save and then quit?"), "")

    async def test_invalid_or_mixed_search_never_falls_through_to_an_action(self):
        live = self.start(self.driving())
        for text in ("Wo ist?", 'Is "" visible?', "Ist „ “ sichtbar?", 'Where is "Next?',
                     "Wo ist Speichern oder Abbrechen?", "Is Next visible? Then click Delete.",
                     "Bitte zeig mir Next und klicke darauf", "Please show me Next, then press Enter",
                     "Dove salva o annulla?", "Dove si trova?", "Dove salva? Clicca su OK",
                     "Dove il pulsante «Salva» e poi clicca", "Wo ist die Schaltfläche „Ja“ oder „Nein“?",
                     "Où est le bouton « Enregistrer » ? Clique dessus", 'Where is the button "Save" now?',
                     'Show "Next". Click "Delete"', "Zeig mir Next und klicke darauf",
                     "Full access, where is Next? Open Notes", "Mit Vollzugriff, Ist Next sichtbar? Tippe 12",
                     "¿Dónde está Guardar? Haz clic", "Enregistré est-il visible ? Clique dessus",
                     "Dov'è Salva e poi premi Invio", "Salvo está visível? Clique em OK", "保存在哪里？点击保存",
                     "Where is " + "x" * 121 + "?"):
            with self.subTest(text=text):
                self.assertEqual(lookup(text), "")
                self.assertTrue(is_question(text))
                await self.ask(live, text)
                self.assertEqual(self.events[-1].get("reason"), "invalid_label")
                self.assertIsNone(live.point)
        self.assertNotIn("skyuse_inspect", self.window.calls)

    async def test_voice_without_planner_keeps_an_unclear_show_ambiguous(self):
        live = self.start(options("--apply"))
        await self.ask(live, "Show me Next then click Delete.", voice=True)
        self.assertEqual(self.events[-1].get("reason"), "invalid_label")
        self.assertNotIn("skyuse_inspect", self.window.calls)
        await self.ask(live, "Wo ist Next", voice=True)
        self.assertEqual(live.point, (80, 130))

    async def test_spoken_chinese_label_starting_with_a_verb_is_never_typed_or_clicked(self):
        live = self.start(options("--apply"))
        for label in ("输入框", "点击这里"):
            self.window.labels = [dict(LABEL, label=label)]
            await self.ask(live, label + "在哪里？", voice=True)
            self.assertEqual((live.status, live.label), ("found", label))
            self.assertFalse(live.typing_requested)
        self.assertEqual(mod.spoken("SkyUse 输入「保存在哪里？」"), "Type 「保存在哪里？」")

    async def test_screen_question_does_not_bind_an_input_window(self):
        opts = self.driving()
        self.window.is_screen = True
        self.window.state.update(is_screen=True, read_only=True, input=False)
        live = self.start(opts)
        await self.ask(live, "Where can I find Next?")
        self.assertEqual(live.point, (80, 130))
        self.assertIsNone(live.controller)

    async def test_grant_prefix_is_inert_and_ambiguity_clears_the_old_pin(self):
        live = self.start(options())
        await self.ask(live, "Mit Vollzugriff, wo ist Next?")
        self.assertEqual(live.point, (80, 130))
        self.window.labels = [LABEL, LABEL]
        await self.ask(live, "Full access, is Next visible?", voice=True)
        self.assertEqual((live.status, live.point), ("ambiguous", None))
        self.window.labels = [dict(LABEL, label="Next page")]
        await self.ask(live, "Where is Next?")
        self.assertEqual((live.status, live.point), ("searching", None))
        self.assertFalse(live.full_access or live.opts.apply or live.opts.activate)
        self.assertFalse(any(row.get("reason") == "full_access_required" for row in self.events))

    async def test_new_question_session_reserves_no_input_and_cannot_promote(self):
        opts = options("--text", "Where is Next?")
        self.window._input_owner = None
        self.window.access = "observe"
        self.window.state.update(access="observe", read_only=True, input=False)

        def emit(row):
            self.events.append(row)
            if row["status"] == "found":
                asyncio.get_running_loop().call_soon(live.inbox.submit, "ask", "Click Next")
            elif row.get("reason") == "question_only":
                live.inbox.submit("stop")

        live = mod.Live(self.window, opts, self.window.target, emit)
        result = await live.run()
        self.assertEqual(self.window.invoke.call_args_list[0].kwargs["access"], "observe")
        self.assertEqual(result["reason"], "user_stop")
        self.assertTrue(any(event.get("reason") == "question_only" for event in self.events))
        self.assertEqual(self.window.calls.count("skyuse_start"), 1)
        self.assertEqual(self.window.calls[-1], "skyuse_stop")

    async def test_reader_rejects_missing_permissions_and_unexpected_input_lease(self):
        opts = options("--text", "Ist Next sichtbar?")
        self.window.access = "observe"
        for lease in (None, object()):
            self.window._input_owner = lease
            live = mod.Live(self.window, opts, self.window.target, self.events.append)
            result = await live.run()
            self.assertEqual(result["reason"], "permission_changed")
            self.assertEqual(self.window.calls[-1], "skyuse_stop")
        self.assertNotIn("skyuse_inspect", self.window.calls)

    def test_windows_reader_stop_never_sets_group_stop_event(self):
        inbox = mod.Inbox()
        owner = Mock(access="observe", event=123)
        desktop = Mock(token="own", session=owner)
        with patch.object(mod.sys, "platform", "win32"):
            inbox.attach(desktop)
            self.assertIsNone(inbox.interrupt)
            inbox.stop("user_stop")
        self.assertEqual(inbox.reason, "user_stop")

    async def test_initial_question_skips_activation_and_model_preflight(self):
        opts = self.driving("--text", "Where is Next?")
        self.assertEqual(mod.prepare(opts), (None, None))

        def emit(row):
            if row["status"] == "found":
                live.inbox.submit("stop")

        live = mod.Live(self.window, opts, self.window.target, emit)
        result = await live.run()
        self.assertEqual((result["reason"], result["applied"]), ("user_stop", 0))
        self.assertIs(self.window.invoke.call_args_list[0].kwargs["activate"], False)
        self.assertEqual(self.window.calls[-1], "skyuse_stop")

    async def test_background_questions_do_not_refocus_or_replay(self):
        live = self.start(self.driving())
        self.window.state["foreground"] = False
        for text in ("Is Next visible?", 'Show "Next". Open Notes', "Vollzugriff, wo ist Next?"):
            await self.ask(live, text)
            self.assertEqual(live.status, "paused")
        self.window.state["foreground"] = True
        await live.tick()
        self.assertNotIn("skyuse_inspect", self.window.calls)
        self.assertIsNone(live.label)

    async def test_stop_before_ocr_wins(self):
        live = self.start(options())
        live.emit = lambda row: live.inbox.stop("manual_stop") if row["status"] == "tracking" else None
        with self.assertRaisesRegex(mod.Halt, "manual_stop"):
            await self.ask(live, "Wo ist Next?")
        self.assertNotIn("skyuse_inspect", self.window.calls)
        self.assertIsNone(live.point)

    def test_bad_ocr_metadata_cannot_yield_a_pin(self):
        for rows, count in ((None, 0), ([LABEL], True), ([LABEL, None], 2), ([LABEL, {}], 2),
                            ([dict(LABEL, box=1)], 1), ([dict(LABEL, confidence=float("nan"))], 1)):
            status, point = mod.locate(dict(source="ocr", targets=rows, count=count), self.window.region, "Next")
            self.assertIn(status, ("ambiguous", "searching"))
            self.assertIsNone(point)

    async def test_changed_prepared_question_cannot_become_a_click(self):
        from test_live_preparation import Screen
        from skydive_pipeline.companion_preparation import VoiceDraft

        self.window = Screen()
        live = self.start(options("--apply"))
        draft = VoiceDraft()
        draft.offer(live, "SkyUse where is Next?")
        self.assertIsNone(live.point)
        self.assertEqual(self.window.calls.count("skyuse_inspect"), 1)
        self.assertTrue(live.inbox.claim_voice())
        await live.accept("mic", 'click "Next"', draft.final("SkyUse click Next."))
        self.assertEqual(self.events[-1].get("reason"), "prepared_target_changed")
        self.assertIsNone(live.job)

    def test_explicit_show_and_dictation_keep_their_contract(self):
        self.assertFalse(is_question('Show "Next"'))
        self.assertEqual(lookup('Show "Save and close"'), "Save and close")
        self.assertEqual(lookup("Ist " + "x" * 120 + " sichtbar?"), "x" * 120)
        for literal in ('Type "Where is Save?"', 'Schreibe folgenden Text: Ist Next sichtbar?',
                        'Type "Salvo está visível?"', '输入「保存在哪里？」', 'Click "Visible"'):
            self.assertIsNone(lookup(literal))
        self.assertIsNone(mod.spoken("Where is Next?"))
        self.assertEqual(mod.spoken("SkyUse type Where is Save?"), 'Type "Where is Save?"')
        with self.assertRaisesRegex(mod.Halt, "voice_stop"):
            mod.spoken("SkyUse stop")


if __name__ == "__main__":
    unittest.main()
