"""Optional DOM reader for one explicitly identified local CDP page."""
from urllib.parse import urlsplit


class BrowserDOM:
    def __init__(self, endpoint, page_url):
        u = urlsplit(endpoint)
        if (u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1")
                or u.username or u.password or u.query or u.fragment):
            raise ValueError("CDP muss eine lokale HTTP-Adresse sein.")
        if not page_url:
            raise ValueError("Eine eindeutige Seitenadresse ist erforderlich.")
        from playwright.sync_api import sync_playwright
        self.driver = sync_playwright().start()
        try:
            self.browser = self.driver.chromium.connect_over_cdp(endpoint, timeout=3000)
            matches = [p for c in self.browser.contexts for p in c.pages if p.url == page_url]
            if len(matches) != 1:
                raise ValueError("Die angegebene Browserseite ist nicht eindeutig geöffnet.")
            self.page = matches[0]
            self.url = page_url
        except BaseException:
            self.driver.stop()
            raise

    def elements(self):
        if self.page.url != self.url:
            raise RuntimeError("Browserseite wurde gewechselt.")
        # DOM coordinates are CSS viewport pixels. Grounding uses these only for
        # labels; physical clicks are always resolved again through Windows UIA.
        return self.page.locator("button:visible, a:visible, input:visible, [role=button]:visible").evaluate_all(
            """els => els.slice(0,200).map(e => ({
                label: (e.getAttribute('aria-label') || e.innerText ||
                        e.getAttribute('placeholder') || '').trim().slice(0,200),
                role: e.getAttribute('role') || e.tagName.toLowerCase()
            })).filter(e => e.label)""")

    def matching(self, label):
        from .grounding import normalize
        matches=[e for e in self.elements() if normalize(e["label"])==normalize(label)]
        if len(matches)>1:
            raise ValueError("DOM-Ziel ist mehrfach vorhanden.")
        return matches

    def close(self):
        # Disconnect the client without closing the user's browser.
        self.driver.stop()
