"""Translation regressions for every shipped Studio catalogue (no desktop)."""
import ast
from pathlib import Path
import string
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from skydive_pipeline import companion_live, live_voice, local_commands, studio_commands, studio_i18n
from skydive_pipeline.studio_strings import EN


def labels():
    result = set(EN.values())
    directory = SCRIPTS / "skydive_pipeline"
    for filename in [SCRIPTS / "skyuse_studio.py", directory / "live_feedback.py",
                     directory / "provider_routes.py", *sorted(directory.glob("studio*.py"))]:
        tree = ast.parse(filename.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id != "tr" or not node.args:
                continue
            de = node.args[0]
            if len(node.args) > 1:
                if isinstance(node.args[1], ast.Constant):
                    result.add(node.args[1].value)
            elif isinstance(de, ast.Constant):
                result.add(EN[de.value])
    return result


def fields(text):
    return [chunk[1:] for chunk in string.Formatter().parse(text) if chunk[1] is not None]


class LanguagePackTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())

    def test_visual_labels_do_not_join_details_with_middle_dots(self):
        for label in labels():
            self.assertNotIn(chr(183),label)
        for file in [SCRIPTS/"skyuse_studio.py",SCRIPTS.parent/"setup_studio.py",
                     *(SCRIPTS/"skydive_pipeline").glob("studio*.py")]:
            self.assertNotIn(chr(183),file.read_text(encoding="utf-8"),file.name)

    def catalogue(self, code):
        messages = studio_i18n._catalogue(code)
        self.assertEqual(set(messages), labels())
        for key, text in messages.items():
            self.assertTrue(text.strip(), key)
            self.assertEqual(fields(text), fields(key), key)
            self.assertEqual(text.count("\n"), key.count("\n"), key)
        studio_i18n.set_language(code)
        text = lambda value: studio_i18n.tr("", value)
        rect = (0, 0, 800, 600)
        self.assertEqual(studio_commands.application_search(text("Open Sky Notes")), "Sky Notes")
        self.assertEqual(local_commands.parse(text('Click "Next".'), rect), [
            dict(action="click", region=list(rect), via="ocr", target=text("Next"))])
        self.assertEqual(local_commands.parse(text('Press "Tab"'), rect), [dict(action="key", key="tab")])
        self.assertEqual(local_commands.parse(text("Scroll down"), rect),
                         [dict(action="wheel", ticks=-3, point=[400, 300])])
        for title, key in zip(("Next tab", "Previous tab"), local_commands.tab_keys()):
            self.assertEqual(local_commands.parse(text(title), rect), [dict(action="key", key=key)])
        self.assertTrue(companion_live._GUIDE.fullmatch(text('Show "Save"')))
        self.assertIn(text('Save'), text('Show "Save"'))
        self.assertIn(text('Page 2 of 4'), text('Sky Notes    Page 2 of 4'))
        stop = {"es": "Detener", "fr": "Arrêter", "it": "Ferma", "pt": "Parar", "zh": "停止"}[code]
        self.assertEqual(live_voice.decode_heard(stop, "SkyUse"), ("stop", ""))
        self.assertFalse(live_voice.valid_word(stop))
        for key in ("Stop on the bar or Esc in Studio ends the session.",
                    "Choose one to five words. Stop is reserved for ending the session."):
            self.assertIn(stop.casefold(), text(key).casefold())


def exercise(code):
    return lambda test: test.catalogue(code)


for locale in studio_i18n.LANGUAGES.keys() - {"en", "de"}:
    setattr(LanguagePackTests, "test_labels_" + locale, exercise(locale))
