"""Optional DOM reader for one explicitly identified local CDP page."""
from urllib.parse import urlsplit


# The private Freefall page lane (vendor/freefall/src/freefall/act/browser.py,
# MIT, Copyright (c) 2026 Freefall contributors) uses the same visibility,
# centre-hit and sensitive-field checks. This optional reader needs no companion.
SELECTOR = ("button, a[href], input, textarea, select, [role=button], [role=link], "
            "[role=tab], [role=checkbox], [role=radio], [role=menuitem]")
READ_LABELS = r"""(controls, bound) => {
    if (bound !== document || document.visibilityState !== "visible") return null;
    const secret = /password|passwort|kennwort|passcode|secret|credential|one.time|otp|cvc|cvv|cc-|card.number|token|payment|webauthn/i;
    const fields = "input,textarea,select,[contenteditable]";
    const caption = node => {
        if (!node || node.matches(fields) || node.querySelector(fields)) return "";
        return node.innerText || "";
    };
    const rows = [];
    for (const el of controls) {
        if (!el.isConnected || el.matches(":disabled") ||
            el.closest("[hidden],[inert],[aria-disabled=true],[aria-hidden=true],[contenteditable]") ||
            el.querySelector(fields)) continue;
        if (el.localName === "input" &&
            !["text","search","checkbox","radio","button","submit","reset"].includes(el.type)) continue;
        if (["type","autocomplete","name","id","placeholder","aria-label"].some(
                key => secret.test(el.getAttribute(key) || ""))) continue;
        const b = el.getBoundingClientRect();
        const x = b.left + b.width / 2, y = b.top + b.height / 2;
        if (b.width < 1 || b.height < 1 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
        let visible = true;
        for (let p = el; p; p = p.parentElement || p.getRootNode().host) {
            const css = getComputedStyle(p);
            if (css.visibility !== "visible" || +css.opacity === 0 || css.display === "none" ||
                (css.webkitTextSecurity && css.webkitTextSecurity !== "none")) {
                visible = false;
                break;
            }
        }
        if (!visible) continue;
        let hit = document.elementFromPoint(x,y);
        while (hit && hit.shadowRoot) {
            const inside = hit.shadowRoot.elementFromPoint(x,y);
            if (!inside || inside === hit) break;
            hit = inside;
        }
        if (!hit || (hit !== el && !el.contains(hit))) continue;
        const label = (el.getAttribute("aria-label") || caption(el.labels?.[0]) ||
            el.getAttribute("placeholder") || caption(el) || el.getAttribute("title") || "")
            .replace(/\s+/g," ").trim();
        if (!label || secret.test(label) || label.length > 200) continue;
        const role = el.getAttribute("role") || el.localName;
        rows.push({label, role: /^[a-z-]{1,32}$/.test(role) ? role : el.localName});
        if (rows.length > 200) return null;
    }
    return rows;
}"""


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
            # A reload can keep the URL but replace every element.
            self.document = self.page.evaluate_handle("() => document")
        except BaseException:
            self.driver.stop()
            raise

    def _check(self):
        same = [p for context in self.browser.contexts for p in context.pages if p.url == self.url]
        if same != [self.page] or self.page.is_closed():
            raise RuntimeError("Browserseite wurde gewechselt oder ist nicht mehr eindeutig.")

    def elements(self):
        from playwright.sync_api import Error
        self._check()
        try:
            rows = self.page.locator(SELECTOR).evaluate_all(READ_LABELS, self.document)
            self._check()
            if not self.page.evaluate("d => d === document", self.document):
                raise RuntimeError("Browserdokument wurde ersetzt.")
        except Error:
            raise RuntimeError("Browserdokument nicht mehr verfügbar. Erneut prüfen.") from None
        if not isinstance(rows, list) or len(rows) > 200:
            raise RuntimeError("Keine vollständige Liste sichtbarer Bedienelemente.")
        # Grounding only uses labels. CSS coordinates cannot authorize a Windows input.
        return rows

    def matching(self, label):
        from .grounding import normalize
        matches=[e for e in self.elements() if normalize(e["label"])==normalize(label)]
        if len(matches)>1:
            raise ValueError("DOM-Ziel ist mehrfach vorhanden.")
        return matches

    def close(self):
        # Disconnect the client without closing the user's browser.
        self.driver.stop()
