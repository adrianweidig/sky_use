"""Audit the standalone exercise. Set SKYUSE_PRACTICE_BROWSER=chromium or msedge for UI checks."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import unittest

PAGE = Path(__file__).resolve().parents[1] / "docs" / "practice.html"
HTML = PAGE.read_text(encoding="utf-8")
SCRIPT = HTML.split("<script>")[1].split("</script>")[0]
LANGUAGES = ("en", "de", "es", "fr", "it", "pt", "zh")
BROWSER = os.getenv("SKYUSE_PRACTICE_BROWSER")


class Standalone(unittest.TestCase):
    def test_hash_and_no_network_or_storage(self):
        digest = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
        self.assertIn(f"default-src 'none'; script-src 'sha256-{digest}';", HTML)
        self.assertIn("connect-src 'none'", HTML)
        self.assertEqual(HTML.count("<script"), 1)
        self.assertNotRegex(SCRIPT, r"innerHTML|eval\(|fetch\(|XMLHttpRequest|sendBeacon|\.cookie|"
                                    r"localStorage|sessionStorage|indexedDB|clipboard|getUserMedia|WebSocket")
        self.assertIn('rel="noopener noreferrer"', HTML)

    def test_translations_use_the_labels_seen_in_the_note(self):
        block = SCRIPT.split("const copy = {", 1)[1].split("\n};", 1)[0]
        strings = json.loads("{" + re.sub(r"^  ([a-z]{2}): ", r'  "\1": ', block, flags=re.M) + "}")
        self.assertEqual(set(strings), set(LANGUAGES))
        for code, text in strings.items():
            with self.subTest(lang=code):
                self.assertEqual(text.keys(), strings["en"].keys())
                self.assertTrue(set(re.findall(r'data-i="(\w+)"', HTML)) <= text.keys())
                self.assertIn(f'<option value="{code}">', HTML)
                for key in ("tabs", "prompts", "run"):
                    self.assertEqual(len(text[key]), 3)
                for index in (0, 2):
                    self.assertIn(text["button"], text["prompts"][index])
                for key in ("literal", "saved"):
                    self.assertIn(text[key], text["prompts"][1])
                self.assertIn(text["literal"], text["targetHelp"])
                self.assertEqual(len(set(text["areas"])), 2)


@unittest.skipUnless(BROWSER, "Set SKYUSE_PRACTICE_BROWSER for the optional local Playwright check")
class Browser(unittest.TestCase):
    def test_file_only(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, channel=None if BROWSER == "chromium" else BROWSER)
            try:
                context = browser.new_context(offline=True, reduced_motion="reduce")
                errors = []
                context.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
                page = context.new_page()
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.set_default_timeout(4300)
                page.goto(PAGE.as_uri() + "?lang=de")
                self.assertEqual(page.locator("html").get_attribute("lang"), "de")
                for lang in LANGUAGES:
                    page.locator("#lang").select_option(lang)
                    page.locator('[data-step="2"]').click()
                    for width in (320, 375, 431, 600, 761, 940, 941, 1140, 1360):
                        page.set_viewport_size({"width": width, "height": 864})
                        self.assertFalse(page.evaluate("document.documentElement.scrollWidth>innerWidth"),
                                         (lang, width))
                page.locator("#lang").select_option("en")
                click = page.locator("#run").click
                page.locator('[data-step="0"]').click()
                click()
                page.wait_for_selector("#log .pass")
                self.assertTrue(page.locator("#first .save.mark").is_visible())
                self.assertEqual(page.locator("#clicks").text_content(), "0")
                click()
                click()
                page.wait_for_selector("#field.mark")
                page.keyboard.press("Escape")
                page.wait_for_timeout(1200)
                self.assertEqual(page.locator("#clicks").text_content(), "0")
                page.locator("#field").fill("My text")
                click()
                page.wait_for_selector("#log .warn")
                self.assertEqual(page.locator("#field").input_value(), "My text")
                page.locator("#reset").click()
                click()
                page.wait_for_selector("#log .pass")
                self.assertEqual(page.locator("#field").input_value(), "Launch day")
                self.assertEqual(page.locator("#first .state").text_content(), "Saved")
                self.assertEqual(page.locator("#clicks").text_content(), "1")
                click()
                for index in (1, 0):
                    page.locator("#reset").click()
                    click()
                    page.wait_for_selector("#options")
                    self.assertEqual(page.locator("#clicks").text_content(), "0")
                    page.locator("#options button").nth(index).click()
                    page.wait_for_selector("#log .pass")
                    self.assertEqual(page.locator(".state").nth(index).text_content(), "Saved")
                    self.assertEqual(page.locator(".state").nth(1-index).text_content(), "Draft")
                    self.assertEqual(page.locator("#clicks").text_content(), "1")
                with context.expect_page() as popup:
                    page.locator("#agent").click()
                note = popup.value
                note.wait_for_load_state()
                self.assertEqual(note.title(), "SkyUse Practice Note")
                self.assertFalse(note.locator("#run").is_visible())
                self.assertEqual(note.locator("#field").input_value(), "")
                note.locator("#field").fill("Launch day")
                self.assertEqual(note.locator("#first .state").text_content(), "Draft")
                note.locator("#first .save").click()
                self.assertEqual(note.locator("#first .state").text_content(), "Saved")
                note.reload()
                self.assertEqual(note.locator("#field").input_value(), "")
                self.assertFalse(errors)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
