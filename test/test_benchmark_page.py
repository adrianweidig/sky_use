"""Rebuild the public comparison. Set SKYUSE_PRACTICE_BROWSER for the browser checks."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import benchmark_page as page
finally:
    sys.path.remove(str(Path(__file__).resolve().parents[1] / "tools"))

BROWSER = os.getenv("SKYUSE_PRACTICE_BROWSER")


class Published(unittest.TestCase):
    def test_static_pages_match_the_paired_archives(self):
        data = page.series()
        for lang, name in page.PATHS.items():
            body = (page.OUT / name).read_text(encoding="utf-8")
            self.assertEqual(body, page.page(lang, data))
            self.assertEqual(body.count("<circle "), 52)
            self.assertEqual(body.count('scope="row"'), 55)
            self.assertEqual(body.count('class="choices"'), 1)
            self.assertIn(page.number(70.1137, lang, 2) + "</td>", body)
            self.assertEqual(body.count("<table>"), 3)
            self.assertIn(page.number(1083.46, lang, 2) + "</td>", body)
            self.assertIn(page.number(154.297, lang, 3) + "</td>", body)
            schema = re.search(r'<script type="application/ld\+json">(.+?)</script>', body)[1]
            digest = base64.b64encode(hashlib.sha256(schema.encode()).digest()).decode()
            self.assertIn(f"'sha256-{digest}'", body)
            for record, (key, files) in zip(json.loads(schema), page.RAW.items(), strict=True):
                self.assertEqual(record["inLanguage"], lang)
                self.assertTrue(record["url"].endswith("#" + key))
                self.assertEqual([x["contentUrl"] for x in record["distribution"]],
                                 [page.SOURCE + file for file in files])
            self.assertNotRegex(body, r'(?:src|stylesheet" href)="https?:')


@unittest.skipUnless(BROWSER, "Set SKYUSE_PRACTICE_BROWSER=msedge or chromium with Playwright")
class Browser(unittest.TestCase):
    def test_plot_selection_order_language_and_no_script(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            options = {} if BROWSER == "chromium" else {"channel": BROWSER}
            browser = pw.chromium.launch(headless=True, **options)
            errors = []
            for scripts in [False, True]:
                tab = browser.new_page(offline=True, java_script_enabled=scripts, reduced_motion="reduce")
                tab.set_default_timeout(3500)
                tab.on("pageerror", lambda e: errors.append(str(e)))
                tab.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                tab.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
                for name in page.PATHS.values():
                    url = (page.OUT / name).as_uri()
                    tab.goto(url + "#advice")
                    tab.evaluate("document.fonts.ready")
                    self.assertEqual(tab.locator("article:visible").count(), 1 if scripts else 3)
                    self.assertEqual(tab.locator("select:visible").count(), int(scripts))
                    self.assertTrue(tab.locator("#advice").is_visible())
                    for key in page.RAW:
                        link = tab.locator(f'nav a[href="#{key}"]')
                        link.focus()
                        tab.keyboard.press("Enter")
                        self.assertTrue(tab.locator("#" + key).is_visible())
                        if scripts:
                            self.assertEqual(tab.locator(".choice").is_visible(), key == "advice")
                            self.assertTrue(tab.url.endswith("#" + key))
                            self.assertTrue(tab.locator("header [hreflang]").get_attribute("href").endswith("#" + key))
                            select = tab.locator("select:visible")
                            rows = tab.locator("article:visible .board tbody tr")
                            gaps = lambda: rows.evaluate_all("rows => rows.map(row => Number(row.dataset.gap))")
                            base = gaps()
                            for mode, expected in [("gap", sorted(base, reverse=True)), ("small", sorted(base)), ("order", base)]:
                                select.select_option(mode)
                                self.assertEqual(gaps(), expected)
                        for width in (320, 360, 390, 568, 768, 840, 1024, 1440):
                            tab.set_viewport_size({"width": width, "height": 812})
                            with self.subTest(width=width, key=key, name=name, scripts=scripts):
                                self.assertEqual(tab.evaluate("document.documentElement.scrollWidth"), width)
                                self.assertTrue(tab.locator("#" + key + " td.plot").first.bounding_box()["width"] > 95)
                                self.assertTrue(tab.evaluate("""Array.from(document.querySelectorAll('td,nav a'))
                                    .every(el => el.scrollWidth <= el.clientWidth + 1)"""))
                    if scripts:
                        tab.go_back()
                        tab.wait_for_selector("#advice:visible")
                        tab.locator("header [hreflang]").click()
                        self.assertNotEqual(tab.url.split("#")[0], url)
                        self.assertTrue(tab.locator("#advice").is_visible())
                tab.close()
            browser.close()
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
