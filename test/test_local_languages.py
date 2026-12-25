"""Local command and overlay contract across the Studio languages."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_voice
from risk import category, plan_warning
from skydive_pipeline import companion_live, companion_overlay, studio_i18n, studio_commands
from skydive_pipeline.local_commands import parse

CASES = {
    "en": ('Click "Next"', 'Wait for "Name"', 'Type "Don’t change!"', 'Press "Enter"', 'Show "Next"', 'Cancel', 'Open Notes'),
    "de": ('Klicke auf „Next“', 'Warte auf „Name“', 'Tippe „Don’t change!“', 'Drücke „Eingabe“', 'Zeig mir „Next“', 'Stopp', 'Öffne Notes'),
    "fr": ('Clique sur «Next»', 'Attends «Name»', 'Saisis «Don’t change!»', 'Appuie sur «Entrée»', 'Montre «Next»', 'Arrête', 'Ouvre Notes'),
    "it": ('Clicca su «Next»', 'Attendi «Name»', 'Scrivi «Don’t change!»', 'Premi «Invio»', 'Mostra «Next»', 'Ferma', 'Apri Notes'),
    "es": ('Haz clic en «Next»', 'Espera a «Name»', 'Escribe «Don’t change!»', 'Pulsa «Intro»', 'Muestra «Next»', 'Detener', 'Abre Notes'),
    "pt": ('Clique em “Next”', 'Aguarde “Name”', 'Digite “Don’t change!”', 'Pressione “Entrar”', 'Mostre “Next”', 'Parar', 'Abra Notes'),
    "zh": ('点击「Next」', '等待「Name」', '输入「Don’t change!」', '按下「回车」', '显示「Next」', '停止', '打开Notes'),
}


class CommandLanguageTests(unittest.TestCase):
    def test_exact_plans_match_and_literals_survive(self):
        scope = [10, 15, 320, 188]
        self.assertEqual(set(CASES), set(studio_i18n.LANGUAGES))
        for lang, (click, wait, type_, key, show, stop, launch) in CASES.items():
            with self.subTest(lang=lang):
                self.assertEqual(parse("\n".join([click, wait, type_]), scope), [
                    dict(action="click", via="ocr", region=scope, target="Next"),
                    dict(action="wait_label", via="ocr", region=scope, target="Name"),
                    dict(action="type", text="Don’t change!"),
                ])
                self.assertEqual(parse(key, scope), [dict(action="key", key="enter")])
                self.assertTrue(companion_live._GUIDE.fullmatch(show))
                self.assertEqual(studio_commands.application_search(launch), "Notes")
                self.assertIsNone(companion_live.spoken(click))
                self.assertEqual(companion_live.spoken("SkyUse, " + click), click)
                with self.assertRaises(companion_live.Halt):
                    companion_live.spoken(stop)
                with self.assertRaises(ValueError):
                    parse(type_[:-1], scope)
                with self.assertRaises(ValueError):
                    parse(click + "\n" + type_, scope)
                with self.assertRaises(ValueError):
                    parse(click + "\n" + "do more", scope)

    def test_italian_commands_preserve_quotes_and_refuse_unclear_chains(self):
        area = [0, 0, 800, 600]
        self.assertEqual(parse('Premi «Maiusc+Giù»', area), [dict(action="key", key="shift+down")])
        self.assertEqual(parse('Fai clic su «Salva»', area)[0]["target"], "Salva")
        self.assertEqual(companion_live.spoken("SkyUse, clicca su Salva."), 'clicca su "Salva"')
        self.assertEqual(companion_live.spoken("SkyUse, mostrami Salva."), 'mostrami "Salva"')
        self.assertEqual(companion_live.spoken("SkyUse, digita «Ciao, poi premi Invio!»"),
                         'Type «Ciao, poi premi Invio!»')
        for request in ("scrivi Ada poi premi Invio", "scrivi Ada e clicca su Avanti",
                        "scrivi Ada nella finestra Note"):
            with self.assertRaises(companion_live.Halt):
                companion_live.spoken("SkyUse, " + request)
        for request in ("Apri Note e avvia Paint", "Apri Note poi invia", "Apri https://example.invalid"):
            self.assertIsNone(studio_commands.application_search(request))
        for stop in ("Interrompi!", "Ferma.", "SkyUse, fermati", "Annulla"):
            with self.assertRaises(companion_live.Halt):
                companion_live.spoken(stop)

    def test_italian_preview_respects_the_voice_selection_without_a_device(self):
        for locale, reply in (("auto", "Ti ascolto."), ("de", "Ja, ich höre.")):
            with patch.object(skyuse_voice, "speak", return_value=True) as say, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(skyuse_voice.main(["--preview", "--lang", "it", "--voice-language", locale]), 0)
            self.assertTrue(json.loads(output.getvalue())["ok"])
            say.assert_awaited_once()
            self.assertEqual(say.await_args.args[0], reply)
            self.assertEqual(say.await_args.args[2], "it")

    def test_localized_controls_keep_their_ordinary_checks(self):
        for effect, labels in {
            "delete": ("Elimina", "Supprimer", "Eliminar", "Excluir", "删除文件"),
            "send": ("Invia", "Envoyer", "Enviar", "Publicar", "发送"),
            "pay": ("Acquista ora", "Payer", "Comprar", "Pagar", "立即付款"),
            "system": ("Spegni", "Éteindre", "Apagar el equipo", "Desligar", "关机"),
        }.items():
            for label in labels:
                with self.subTest(label=label):
                    plan = [dict(action="wait_label", target=label), dict(action="click", target=label)]
                    warning = plan_warning(plan, windows=True, apply=True)
                    self.assertEqual(warning["critical_steps"], [dict(step=2, effect=effect)])
                    self.assertEqual(warning["steps"], [])
                    self.assertNotIn(label, repr(warning))
        for label in ("Avanti", "Annuler", "Guardar", "Próximo", "下一步", "Fattura", "Salva"):
            self.assertIsNone(category(label))

    def test_live_status_signals_have_all_locales(self):
        self.assertEqual(set(companion_overlay._LOCALES), set(CASES))
        for labels in (*companion_overlay._LABELS.values(), companion_overlay._DRIVE,
                       companion_overlay._GUIDE, companion_overlay._HINT):
            self.assertEqual(len(labels), len(CASES))
            self.assertTrue(all(labels))
        for lang in CASES:
            preview = companion_overlay.badge("verified", lang, False, False, 144)
            active = companion_overlay.badge("verified", lang, True, True, 144)
            self.assertEqual(preview.size, (420, 75))
            self.assertNotEqual(preview.tobytes(), active.tobytes())
            self.assertGreater(companion_overlay.caption("Text", lang, 144).height, 0)
