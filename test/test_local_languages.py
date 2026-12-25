"""Local command and overlay contract across the Studio languages."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import companion_live, companion_overlay, studio_i18n, studio_commands
from skydive_pipeline.local_commands import parse

CASES = {
    "en": ('Click "Next"', 'Wait for "Name"', 'Type "Don’t change!"', 'Press "Enter"', 'Show "Next"', 'Cancel', 'Open Notes'),
    "de": ('Klicke auf „Next“', 'Warte auf „Name“', 'Tippe „Don’t change!“', 'Drücke „Eingabe“', 'Zeig mir „Next“', 'Stopp', 'Öffne Notes'),
    "fr": ('Clique sur «Next»', 'Attends «Name»', 'Saisis «Don’t change!»', 'Appuie sur «Entrée»', 'Montre «Next»', 'Arrête', 'Ouvre Notes'),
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

    def test_live_status_signals_have_six_locales(self):
        self.assertEqual(set(companion_overlay._LOCALES), set(CASES))
        for labels in companion_overlay._LABELS.values():
            self.assertEqual(len(labels), 6)
            self.assertTrue(all(labels))
        for lang in CASES:
            preview = companion_overlay.badge("verified", lang, False, False, 144)
            active = companion_overlay.badge("verified", lang, True, True, 144)
            self.assertEqual(preview.size, (420, 75))
            self.assertNotEqual(preview.tobytes(), active.tobytes())
            self.assertGreater(companion_overlay.caption("Text", lang, 144).height, 0)
