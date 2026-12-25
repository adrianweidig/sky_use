"""Instant commands: a small English grammar matched before any model call.

    open <app or folder>       -> open "<name>"
    scroll up|down [N] | নিচে/উপরে স্ক্রল করো | niche/upore scroll koro         -> scroll X Y 0 DY   (N notches of 3 lines, default 3)
    scroll down a [full] page | page down | scroll up 2 pages | half a page
                               -> scroll X Y 0 DY   (a page is 85% of the frame height)
    next tab | previous tab    -> press control+tab | press control+shift+tab
    zoom in | zoom out         -> press cmd+= | press cmd+-   (ctrl on Windows and Linux)
    find | open the find bar | go back | go forward | reload | new tab | undo
    (and Spanish: buscar en esta página, atrás, adelante, recargar, nueva pestaña, deshacer; Bangla: এই পেজে খোঁজো, পিছনে যাও, সামনে যাও, রিলোড করো, নতুন ট্যাব, আনডু করো)
                               -> press cmd+f | cmd+[ | cmd+] | cmd+r | cmd+t | cmd+z
                                  (ctrl+f, alt+left, alt+right, ctrl+r, ctrl+t, ctrl+z off macOS)
                                  all but undo only in a known browser (is_browser)
    Urdu and Roman Urdu, exact phrases only, the same commands:
    neeche/upar scroll karo, agla/pichla tab, zoom barhao/kam karo,
    is page par dhundo, wapas/aage jao, page refresh karo, naya tab kholo,
    undo karo, click karo, dobara, thoda aur, <app> kholo, likho <text>
    (نیچے/اوپر سکرول کرو، اگلا/پچھلا ٹیب، واپس/آگے جاؤ، نیا ٹیب کھولو، کلک کرو، دوبارہ)
    press <key chord>          -> press <chord>
    click | double click | right click | ক্লিক করো | ডাবল/রাইট ক্লিক   -> at the pointer
    type <text>                -> type "<text>"
    again | a little more      -> within 15 s of a scroll: the same scroll
                                  (a little more: half of it)
    another page | one more page -> the same scroll again within 15 s, else one page down

A match becomes ordinary command lines. The session runs them through the
safety gate and its mode (dry-run, background, drive) exactly like lines a
model wrote. Anything else, including a phrase that only looks like one of
these ("open the settings and turn on dark mode", "type a reply to Anna"),
returns None and goes to the model as before. No model, network or key is
needed for a match.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

from .act.keys import parse_combo
from .platforms import resolve_platform
from .commands import MAX_TYPE_CHARS, quote
from .commands import MAX_OPEN_CHARS as MAX_LINK_CHARS
from .open_links import instant_link, link_error
from .instant_ta import to_english as _tamil_to_english

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 120  # one scroll notch: 3 lines of 40 px in screenshot space
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_OPEN_CHARS = 60
PAGE_FRACTION = 0.85  # a page: this much of the frame height, so a little context stays
MAX_PAGES = 10

# Words that make a phrase a task for the model rather than an instant command.
_TASKY = re.compile(
    r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I
)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
_POLITE = re.compile(r"^(?:please\s+|zara\s+|hey\s+freefall[,\s]+|freefall[,\s]+|can you\s+|could you\s+)+", re.I)
# For trailing words (also app, folder and key below), match only the last
# separator and strip the rest. On a miss, \s+ retries at every space in a run.
_PLEASE_SUFFIX = re.compile(r"\splease[.!]*$", re.I)
_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.I,
)
_SCROLL_BN = re.compile(
    r"^(নিচে|উপরে|niche|upore)\s+(?:স্ক্রল|scroll)(?:\s+(?:করো|করুন|koro|korun))?$"
    r"|^(?:স্ক্রল|scroll)\s+(নিচে|উপরে|niche|upore)(?:\s+(?:করো|করুন|koro|korun))?$",
    re.I,
)

_NUM = {"a": 1, "one": 1, "1": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_PAGE_SCROLL = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?"
    r"(?:(half)\s+(?:a\s+|of\s+a\s+)?|(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+|whole\s+|entire\s+)?)"
    r"(?:page|screen)s?$",
    re.I,
)
_PAGE_KEY = re.compile(r"^page\s+(up|down)$", re.I)
_ANOTHER_PAGE = re.compile(r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$|^another(?:\s+one)?$", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_CLICK = re.compile(
    r"^(?:(double|right|ডাবল|রাইট)[\s-]+)?(?:click|ক্লিক)(?:\s+(?:here|there|it|that|করো|করুন|koro|korun))?$",
    re.I,
)
# Common app shortcuts, English, Spanish and Bangla (incl. Roman Bangla), by exact phrasing only: anything
# longer ("find Jev on this page", "go back to the inbox") goes to the model.
# Each is one key chord, so nothing is typed and no text field is involved.
_SHORTCUT_PHRASES = {
    "find": (
        r"find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?"
        r"|search\s+(?:on\s+)?(?:this|the)\s+page"
        r"|abr[ea]\s+(?:la\s+)?barra\s+de\s+b[uú]squeda|buscar\s+en\s+(?:la|esta)\s+p[aá]gina|(?:এই\s+)?পেজে\s+(?:খোঁজো|খুঁজুন|খুঁজো)|খোঁজার\s+বার\s+(?:খোলো|খুলুন)|(?:ei\s+)?page\s+e\s+(?:khujo|khujun)"
    ),
    "back": r"(?:go\s+)?back|go\s+back\s+a\s+page|(?:ir\s+)?atr[aá]s|vuelve\s+atr[aá]s|volver(?:\s+atr[aá]s)?|regresar|(?:পিছনে|পেছনে|আগের\s+পেজে)\s+যাও|(?:pichone|pichhone|ager\s+page\s+e)\s+jao",
    "forward": r"go\s+forward|(?:ir\s+)?adelante|avanzar|(?:সামনে|পরের\s+পেজে)\s+যাও|(?:samne|porer\s+page\s+e)\s+jao",  # a bare "forward" could mean an email
    "reload": (
        r"(?:reload|refresh)(?:\s+(?:the|this)\s+page)?"
        r"|(?:recarga|recargar|actualiza|actualizar)(?:\s+(?:la|esta)\s+p[aá]gina)?|(?:পেজ\s+)?রিলোড\s+(?:করো|করুন)|(?:page\s+)?reload\s+(?:koro|korun)"
    ),
    "new_tab": r"(?:open\s+)?(?:a\s+)?new\s+tab|(?:abr[ea]\s+)?(?:una\s+)?nueva\s+pesta[nñ]a|নতুন\s+ট্যাব(?:\s+(?:খোলো|খুলুন))?|notun\s+tab(?:\s+(?:kholo|khulun))?",
    "undo": r"undo(?:\s+(?:that|it|this))?|take\s+(?:that|it)\s+back|(?:mach(?:e)?\s+)?(?:das\s+)?rückgängig|zurücknehmen|deshac(?:er|e)(?:\s+eso)?|আনডু\s+(?:করো|করুন)|undo\s+(?:koro|korun)",
}
_SHORTCUT_PHRASES_PT = {
    "find": (
        r"(?:abr(?:a|e|ir)\s+(?:a\s+)?)?barra\s+de\s+(?:busca|pesquisa)"
        r"|(?:buscar|busque|procurar|procure|pesquisar|pesquise)\s+na\s+p[aá]gina"
    ),
    "back": r"volt(?:ar|e|a)(?:\s+(?:uma\s+)?p[aá]gina)?|p[aá]gina\s+anterior",
    "forward": r"avan[cç](?:ar|e|a)|avance|ir\s+para\s+frente",
    "reload": r"(?:recarreg(?:ar|ue|a)|atualiz(?:ar|e|a))(?:\s+(?:a|esta|essa)\s+p[aá]gina)?",
    "new_tab": r"(?:abr(?:a|e|ir)\s+)?(?:uma\s+)?nova\s+aba",
    "undo": r"desfaz(?:er)?(?:\s+(?:isso|isto))?|desfa[cç]a(?:\s+(?:isso|isto))?",
}
_SHORTCUT_PHRASES_PT["find"] += r"|(?:procurar|buscar|localizar|pesquisar)\s+n(?:a|esta)\s+p[aá]gina"
_SHORTCUT_PHRASES_PT["back"] += r"|voltar?\s+atr[aá]s|(?:voltar?|ir)\s+pr?a(?:ra)?\s+tr[aá]s"
_SHORTCUT_PHRASES_PT["forward"] += r"|ir\s+(?:(?:pra|para)\s+(?:a\s+)?frente|adiante)"
for _name, _rx in _SHORTCUT_PHRASES_PT.items():
    _SHORTCUT_PHRASES[_name] += "|" + _rx

_SHORTCUT_HI = {
    "find": r"is\s+page\s+par\s+(?:dhundho|dhundo|dhoondo)|इस\s+पेज\s+पर\s+(?:ढूंढो|ढूँढो)",
    "back": r"wapas\s+jao|वापस\s+जाओ",
    "forward": r"aage\s+jao|आगे\s+जाओ",
    "reload": r"page\s+refresh\s+karo|पेज\s+(?:रिफ्रेश|रिफ्रेस)\s+करो",
    "new_tab": r"naya\s+tab\s+kholo|नया\s+टैब\s+खोलो",
    "undo": r"undo\s+karo|अनडू\s+करो",
}
for _name, _rx in _SHORTCUT_HI.items():
    _SHORTCUT_PHRASES[_name] += "|" + _rx
_SHORTCUT = re.compile("^(?:" + "|".join(f"(?P<{name}>{rx})" for name, rx in _SHORTCUT_PHRASES.items()) + ")$", re.I)
# These keys mean something else outside a browser: cmd+r is Run in Xcode and
# Reply in Mail, cmd+[ outdents in code editors, cmd+t opens the Fonts panel
# in Mail, cmd+f finds in the source, not on a page. They run locally only
# when the app input goes to is a known browser; anywhere else (or when the
# brain does not know the app) the phrase goes to the model. Undo is global.
BROWSER_ONLY = frozenset({"find", "back", "forward", "reload", "new_tab", "close_tab"})
# Browser app names as the clients report them (macOS localizedName, the
# Windows and Linux target's name), lowercased, without ".exe".
_BROWSER_NAMES = frozenset(
    {
        "chrome",
        "msedge",
        "edge",
        "arc",
        "orion",
        "zen",
        "zen browser",
        "duckduckgo",
        "librewolf",
        "tor browser",
        "mullvad browser",
        "waterfox",
        "floorp",
        "vivaldi",
        "sigmaos",
        "dia",
        "comet",
        "thorium",
        "yandex",
        "whale",
        "naver whale",
        "epiphany",
        "gnome web",
        "konqueror",
    }
)
# Families with channels and editions: "Google Chrome Canary", "Firefox
# Developer Edition", "Safari Technology Preview", "Microsoft Edge Beta".
_BROWSER_FAMILY = re.compile(
    r"^(?:google\s+chrome|chromium|microsoft\s+edge|mozilla\s+firefox|firefox|safari|brave(?:\s+browser)?|opera)"
    r"(?:\s.*)?$"
)


def is_browser(app: str | None) -> bool:
    """True when `app` (a reported or target app name) is a known web browser."""
    if not isinstance(app, str):
        return False
    name = re.sub(r"\.exe$", "", app.strip().lower()).strip()
    return name in _BROWSER_NAMES or bool(_BROWSER_FAMILY.match(name))


def _shortcut_keys(name: str, platform: str | None) -> tuple[str, ...]:
    mac = resolve_platform(platform) == "macos"
    if name == "back":
        return ("cmd", "[") if mac else ("alt", "left")
    if name == "forward":
        return ("cmd", "]") if mac else ("alt", "right")
    if name == "close_tab":
        return ("cmd", "w") if mac else ("control", "w")
    key = {"find": "f", "reload": "r", "new_tab": "t", "undo": "z", "copy": "c", "paste": "v"}[name]
    return ("cmd" if mac else "control", key)


_REPEAT = re.compile(
    r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+going|keep\s+scrolling|scroll\s+more|more)"
    r"|((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$",
    re.I,
)


# Urdu and Roman Urdu, exact phrases only, like the Spanish shortcuts above:
# anything longer ("wapas inbox par jao", "agla tab kholo aur gmail kholo")
# goes to the model. Roman Urdu spelling varies, so the common spellings of
# each word are listed; the verb is usually last ("neeche scroll karo").
_UR_DOWN = r"(?:neeche|neechay|niche)"
_UR_UP = r"(?:upar|ooper|uper)"
_UR_KARO = r"(?:karo|kar\s+do|kardo)"
_URDU_SCROLL = re.compile(
    rf"^(?:({_UR_DOWN}|{_UR_UP})\s+scroll\s+{_UR_KARO}|scroll\s+({_UR_DOWN}|{_UR_UP})(?:\s+{_UR_KARO})?"
    r"|(نیچے|اوپر)\s+سکرول\s+کرو)$",
    re.I,
)
_URDU_PAGE = re.compile(
    rf"^(?:ek\s+page\s+({_UR_DOWN}|{_UR_UP})(?:\s+{_UR_KARO})?|ایک\s+صفحہ\s+(نیچے|اوپر))$",
    re.I,
)
_URDU_TAB = re.compile(r"^(?:(agla|pichla|pichhla)\s+tab|(اگلا|پچھلا)\s+ٹیب)$", re.I)
_URDU_ZOOM = re.compile(
    r"^(?:zoom\s+(barhao|barha\s+do|in\s+karo|kam\s+karo|out\s+karo)|زوم\s+(بڑھاؤ|کم\s+کرو))$",
    re.I,
)
_URDU_CLICK = re.compile(
    rf"^(?:(double|right)?\s*click\s+{_UR_KARO}|(ڈبل|رائٹ)?\s*کلک\s+کرو)$",
    re.I,
)
_URDU_REPEAT = re.compile(
    r"^(?:(dobara|phir\s+se|ek\s+baar\s+phir|دوبارہ|پھر\s+سے)|(thoda|thora)\s+aur|تھوڑا\s+اور)$", re.I
)
# The browser shortcuts in Urdu: same chords, same browser-only rule as
# _SHORTCUT_PHRASES (undo is global). "aage jao" is forward only in a browser.
_URDU_SHORTCUTS = {
    "find": r"is\s+page\s+par\s+(?:dhundo|dhoondo|talash\s+karo)|page\s+par\s+talash\s+karo|(?:اس\s+)?صفحے\s+پر\s+تلاش\s+کرو",
    "back": r"(?:wapas|peeche|peechay)\s+jao|(?:واپس|پیچھے)\s+جاؤ",
    "forward": r"(?:aage|aagay)\s+jao|آگے\s+جاؤ",
    "reload": rf"(?:page\s+)?refresh\s+{_UR_KARO}|dobara\s+load\s+{_UR_KARO}|(?:صفحہ\s+)?ریفریش\s+کرو",
    "new_tab": r"(?:naya|nayi)\s+tab(?:\s+kholo)?|نیا\s+ٹیب(?:\s+کھولو)?",
    "undo": rf"undo\s+{_UR_KARO}|انڈو\s+کرو",
}
_URDU_SHORTCUT = re.compile("^(?:" + "|".join(f"(?P<{name}>{rx})" for name, rx in _URDU_SHORTCUTS.items()) + ")$", re.I)


class InstantError(ValueError):
    """A matched command that cannot run here; the message is for the user."""


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | type | repeat
    text: str = ""  # open: the name; type: the text
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat: 1 = again, 0.5 = a little more
    pages: float = 0.0  # scroll: signed pages (down > 0); plan() turns it into pixels of the frame
    undo: bool = False  # press kind: the undo shortcut, resolved against the session's journal


def _quoted(s: str) -> str | None:
    s = s.strip()
    pairs = {('"', '"'), ("'", "'"), ("“", "”"), ("“", "“"), ("‘", "’"), ("„", "“"), ("«", "»"), ("「", "」")}
    if len(s) >= 2 and (s[0], s[-1]) in pairs:
        return s[1:-1]
    return None


_NOT_INSTANT = object()
_PT_POLITE = re.compile(
    r"^(?:por\s+favor[,\s]+|(?:voc(?:[eê]|e\u0302)\s+)?(?:pode|poderia|consegue)\s+|(?:ei|oi)[,\s]+freefall[,\s]+|freefall[,\s]+)+",
    re.I,
)
# One separator before "por favor", as _PLEASE_SUFFIX: a run of [,\s]+ would
# retry at every space of a long padded request.
_PT_PLEASE_SUFFIX = re.compile(r"[,\s]por\s+favor[.!]*$", re.I)
_PT_TASKY = re.compile(
    r"\b(?:e|ent[aã]o|depois|em|no|na|nos|nas|num|numa|para|pra|pro|com|sobre|at[eé]|que|se|antes|ap[oó]s|quando|onde|aos?|às?|y)\b"
    r"|[,;:!?]",
    re.I,
)
_PT_ARTICLE = re.compile(
    r"^(?:os?|as?|uma?|uns|umas|meus?|minhas?|est[ea]|ess[ea]|aquel[ea]|isto|isso|aquilo|el[ea]s?|nov[oa]|algu(?:m|ns|mas?))\b",
    re.I,
)
_PT_NOT_A_NAME = {"aba", "janela", "pasta", "aplicativo", "programa", "app"}
_PT_OPEN = re.compile(r"^(?:abr(?:a|e|ir))\s+(.+)$", re.I | re.S)
# "abre"/"abra"/"abrir" are Spanish too. An object that starts with a word
# Portuguese does not have ("abre una pestaña nueva", "abre la carpeta") is
# not a Portuguese command: leave it to the other grammars and the model.
_ES_OBJECT = re.compile(
    r"^(?:el|la|los|las|una|unos|unas|mis?|tus?|sus?|nuestr[oa]s?|otr[oa]s?|tod[oa]s\s+l[oa]s)\b", re.I
)
_PT_OPEN_PREFIX = re.compile(
    r"^(?:(?:o|a|os|as|meu|minha|meus|minhas)\s+)?(?:(?:aplicativo|app|programa|pasta)\s+(?:de\s+)?)?", re.I
)
_PT_TYPE = re.compile(r"^(?:digit(?:e|a|ar)|(escrev(?:a|e|er)))\s+(.+)$", re.I | re.S)
_PT_PRESS = re.compile(
    r"^(?:pression(?:e|a|ar)|apert(?:e|a|ar)|tecl(?:e|a|ar))\s+(?:(?:as?|os?)\s+(?!\+))?(?:teclas?\s+)?(.+)$",
    re.I | re.S,
)
_PT_KEYS = (
    (re.compile(r"\bseta\s+(?:para\s+|pra\s+)?cima\b", re.I), "up"),
    (re.compile(r"\bseta\s+(?:para\s+|pra\s+)?baixo\b", re.I), "down"),
    (re.compile(r"\bseta\s+(?:para\s+(?:a\s+)?|pra\s+)?esquerda\b", re.I), "left"),
    (re.compile(r"\bseta\s+(?:para\s+(?:a\s+)?|pra\s+)?direita\b", re.I), "right"),
    (re.compile(r"\bespa[cç]o\b", re.I), "space"),
)
# "desce", "desce a página". A number right after "a página" may name a page
# ("desce a página 3"), so that form is left to the model.
_PT_DOWN_UP = re.compile(
    r"^(?:(desc(?:e|a|er)|des[cç]a)|(sobe|suba|subir))\b(?:\s+a\s+(?:p[aá]gina|tela)\b(?!\s+\d))?", re.I
)
# "rola um pouco pra baixo" is read as "rola pra baixo um pouco".
_PT_AMOUNT_FIRST = re.compile(
    r"^(\S+(?:\s+a\s+(?:tela|p[aá]gina))?)\s+(um\s+pouco|um\s+pouquinho|bastante|muito|mais)"
    r"\s+((?:para|pra)\s+(?:baixo|cima))$",
    re.I,
)
_PT_PAGES = r"(meia|uma|duas|tr[eê]s|quatro|cinco|\d{1,2})\s+p[aá]ginas?"
_PT_SCROLL = re.compile(
    r"^(?:rol(?:e|a|ar)|desliz(?:e|a|ar))(?:\s+a\s+(?:tela|p[aá]gina))?\s+(?:para|pra)\s+(baixo|cima)"
    r"(?:\s+(\d{1,3})(?:\s+(?:vezes|passos|linhas))?"
    r"|\s+(um\s+pouco|um\s+pouquinho|bastante|muito|mais)"
    r"|\s+" + _PT_PAGES + r")?$",
    re.I,
)
_PT_NUM = {
    "meia": "half",
    "uma": "one",
    "duas": "two",
    "três": "three",
    "tres": "three",
    "quatro": "four",
    "cinco": "five",
}
_PT_AMOUNT = {
    "um pouco": "a bit",
    "um pouquinho": "a little bit",
    "bastante": "a lot",
    "muito": "a lot",
    "mais": "more",
}
_PT_FIXED = (
    (
        re.compile(r"^p[aá]gina\s+(?:para|pra)\s+(baixo|cima)$", re.I),
        lambda m: "page " + ("down" if m[1].lower() == "baixo" else "up"),
    ),
    (re.compile(r"^(?:pr[oó]xima|mais\s+uma)\s+(?:p[aá]gina|tela)$", re.I), lambda m: "another page"),
    (
        re.compile(r"^(?:(?:ir|v[aá])\s+(?:para|pra)\s+(?:a\s+)?)?(?:pr[oó]xima\s+aba|aba\s+seguinte)$", re.I),
        lambda m: "next tab",
    ),
    (re.compile(r"^(?:(?:ir|v[aá])\s+(?:para|pra)\s+(?:a\s+)?)?aba\s+anterior$", re.I), lambda m: "previous tab"),
    (
        re.compile(
            r"^(?:(?:d[aê]r?|d[eê])\s+)?mais\s+zoom$|^(?:aument(?:ar|e|a)|ampli(?:ar|e|a))\s+(?:o\s+)?zoom$", re.I
        ),
        lambda m: "zoom in",
    ),
    (
        re.compile(
            r"^(?:(?:d[aê]r?|d[eê])\s+)?menos\s+zoom$|^(?:diminu(?:ir|a|i)|reduz(?:ir|a|e))\s+(?:o\s+)?zoom$", re.I
        ),
        lambda m: "zoom out",
    ),
    (
        re.compile(
            r"^(?:(?:d[aê]r?|d[eê])\s+(?:um\s+)?)?(?:clique\s+duplo|duplo\s+clique|cli(?:que|ca|car)\s+duas\s+vezes)"
            r"(?:\s+(?:aqui|a[ií]|nisso))?$",
            re.I,
        ),
        lambda m: "double click",
    ),
    (
        re.compile(
            r"^(?:(?:d[aê]r?|d[eê])\s+(?:um\s+)?)?(?:clique|cli(?:que|ca|car))\s+(?:com\s+o\s+)?(?:bot[aã]o\s+)?direito"
            r"(?:\s+(?:aqui|a[ií]|nisso))?$",
            re.I,
        ),
        lambda m: "right click",
    ),
    (re.compile(r"^(?:cli(?:que|ca|car))(?:\s+(?:aqui|a[ií]|nisso|nele|nela))?$", re.I), lambda m: "click"),
    (
        re.compile(
            r"^(?:de\s+novo|outra\s+vez|novamente|mais\s+uma\s+vez|continu(?:e|a|ar)(?:\s+rolando)?|mais)$", re.I
        ),
        lambda m: "again",
    ),
    (
        re.compile(r"^(?:(?:mais\s+)?um\s+pou(?:co|quinho)\s+mais|mais\s+um\s+pou(?:co|quinho))$", re.I),
        lambda m: "a little more",
    ),
)


def _from_portuguese(request: str):
    """`request` rewritten to the English grammar, `request` itself when it is
    not a Portuguese instant command, or _NOT_INSTANT when it is a Portuguese
    command verb whose object reads like a task for the model."""
    text = _PT_POLITE.sub("", request)
    if text != request:
        text = text.rstrip(" ?")  # "você pode rolar para baixo?" is a request, not a question
    if please := _PT_PLEASE_SUFFIX.search(text):
        text = text[: please.start()].rstrip(" \t\u00a0,")
    if text != request and not text.strip():
        return request
    s = text.strip()
    # Dictation can send decomposed accents (NFD). Match on a composed copy;
    # the text "digite" types stays as it was sent.
    nfc = unicodedata.normalize("NFC", s)
    low = nfc.rstrip(" .!").strip().lower()
    if not low:
        return request
    # Shortcut phrases ("abra uma nova aba", "voltar") stay as they are: the
    # shortcut table matches them, gated to browsers.
    if _SHORTCUT.match(low.lstrip("¡¿").strip()):
        return low
    if m := _PT_TYPE.match(s):
        body = m[2].strip()
        # "escreva" also asks to compose ("escreva um poema"): literal only when quoted.
        if _quoted(body) is None and (
            m[1] or _PT_ARTICLE.match(body) or _PT_TASKY.search(unicodedata.normalize("NFC", body))
        ):
            return _NOT_INSTANT
        return "type " + body
    if m := _PT_PRESS.match(nfc.rstrip(" .!")):
        chord = m[1].strip()
        for rx, key in _PT_KEYS:
            chord = rx.sub(key, chord)
        return "press " + chord
    if m := _PT_OPEN.match(nfc.rstrip(" .!")):
        rest = m[1].strip()
        if _ES_OBJECT.match(rest):
            return request
        if _quoted(rest) is not None:
            original = _PT_OPEN.match(text.strip().rstrip(" .!"))
            return "open " + original[1].strip() if original is not None else _NOT_INSTANT
        if not any(c.isspace() for c in rest):  # one word: a link or an app
            if _PT_ARTICLE.fullmatch(rest) or rest.lower() in _PT_NOT_A_NAME:
                return _NOT_INSTANT
            # As sent: a final dot, an accent or a ’ may belong to the address.
            return "open " + text.split(maxsplit=1)[1].strip()
        name = _PT_OPEN_PREFIX.sub("", rest, count=1).strip()
        if not name or name.lower() in _PT_NOT_A_NAME or _PT_ARTICLE.match(name) or _PT_TASKY.search(name):
            return _NOT_INSTANT
        return "open " + name
    low = _PT_DOWN_UP.sub(lambda m: "rolar para " + ("baixo" if m[1] else "cima"), low, count=1)
    low = _PT_AMOUNT_FIRST.sub(r"\1 \3 \2", low)
    if m := _PT_SCROLL.match(low):
        direction = "down" if m[1] == "baixo" else "up"
        if m[2]:
            return f"scroll {direction} {m[2]}"
        if m[3]:
            return f"scroll {direction} " + _PT_AMOUNT[re.sub(r"\s+", " ", m[3])]
        if m[4]:
            n = _PT_NUM.get(m[4], m[4])
            if n == "half":
                return f"scroll {direction} half a page"
            return f"scroll {direction} {n} pages"
        return f"scroll {direction}"
    for rx, english in _PT_FIXED:
        if m := rx.match(low):
            return english(m)
    return request


_BR_NUM = {"uma": 1, "um": 1, "duas": 2, "dois": 2, "três": 3, "tres": 3, "quatro": 4, "cinco": 5}
_BR_NUM_WORDS = "|".join(map(re.escape, sorted(_BR_NUM, key=len, reverse=True)))
_BR_ARTICLE = re.compile(
    r"^(o|a|os|as|um|uma|meu|minha|este|esta|esse|essa|aquele|aquela|aquilo|isso|isto|novo|nova)\b",
    re.I,
)
_BR_TASKY = re.compile(
    r"\b(e|ent[aã]o|em|no|na|nos|nas|com|para|pra|de|do|da|por|sobre|at[eé]|se|que)\b|[,;:!?]",
    re.I,
)
_BR_SCROLL = re.compile(
    r"^(?:rolar|rola)\s+(?:para|pra)\s+(baixo|cima)"
    r"(?:\s+(?:por\s+)?(\d{1,3})(?:\s+(?:vezes|linhas|passos))?|\s+(um\s+pouco|pouco|muito))?$",
    re.I,
)
_BR_PAGE = re.compile(
    rf"^(?:(?:rolar|rola)\s+)?(?:(meia)\s+(?:p[aá]gina|tela)|"
    rf"(?:({_BR_NUM_WORDS}|\d{{1,2}})\s+(?:p[aá]gina|tela)s?|(?:p[aá]gina|tela))(?:\s+inteiras?)?)"
    rf"\s+(?:para|pra)\s+(baixo|cima)$"
    rf"|^(?:rolar|rola)\s+(?:para|pra)\s+(baixo|cima)\s+"
    rf"(?:(meia)\s+(?:p[aá]gina|tela)|({_BR_NUM_WORDS}|\d{{1,2}})\s+(?:p[aá]gina|tela)s?(?:\s+inteiras?)?)$",
    re.I,
)
_BR_ANOTHER_PAGE = re.compile(r"^(?:outra|mais\s+uma)\s+(?:p[aá]gina|tela)(?:\s+inteira)?$", re.I)
_BR_TAB = re.compile(
    r"^(?:(?:ir|mudar|trocar)\s+(?:para|pra)\s+)?(?:a\s+)?(pr[oó]xima\s+aba|aba\s+anterior)$",
    re.I,
)
_BR_ZOOM = re.compile(r"^(aumentar|diminuir|reduzir|tirar)\s+(?:o\s+)?zoom$", re.I)
_BR_CLICK = re.compile(
    r"^(?:(clique\s+duplo|duplo\s+clique|clique\s+direito|(?:clicar|clique)\s+com\s+(?:o\s+)?bot[aã]o\s+direito)"
    r"|(?:clicar|clique))(?:\s+(?:aqui|ali|nisso))?$",
    re.I,
)
_BR_REPEAT = re.compile(
    r"^(de\s+novo|mais\s+uma\s+vez|continuar(?:\s+rolando)?)$|^(mais\s+um\s+pouco|um\s+pouco\s+mais)$",
    re.I,
)



def _repeat_intent(
    last_scroll: tuple[float, int, int] | None,
    now: float | None,
    scale: float = 1.0,
) -> Intent | None:
    """Return a repeat intent when `last_scroll` is within the repeat window."""
    if last_scroll is None or now is None:
        return None
    t, dx, dy = last_scroll
    if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
        return Intent("repeat", dx=dx, dy=dy, scale=scale)
    return None


def _match_pt(
    low: str,
    *,
    last_scroll: tuple[float, int, int] | None,
    now: float | None,
    platform: str | None,
) -> Intent | None:
    """Match exact Brazilian Portuguese (pt-BR) instant phrases."""
    m = _BR_SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "baixo" else -1
        notches = DEFAULT_NOTCHES
        if m.group(2):
            notches = int(m.group(2))
            if not 1 <= notches <= MAX_NOTCHES:
                return None
        elif m.group(3):
            notches = 8 if m.group(3) == "muito" else 1
        return Intent("scroll", dy=sign * notches * NOTCH_PX)

    m = _BR_PAGE.match(low)
    if m:
        half = m.group(1) or m.group(5)
        count = m.group(2) or m.group(6)
        direction = m.group(3) or m.group(4)
        sign = 1 if direction == "baixo" else -1
        if half:
            return Intent("scroll", pages=sign * 0.5)
        n = (_BR_NUM[count] if count in _BR_NUM else int(count)) if count else 1
        if not 1 <= n <= MAX_PAGES:
            return None
        return Intent("scroll", pages=float(sign * n))

    if _BR_ANOTHER_PAGE.match(low):
        return _repeat_intent(last_scroll, now) or Intent("scroll", pages=1.0)

    m = _BR_TAB.match(low)
    if m:
        keys = ("control", "tab") if m.group(1).startswith(("próxima", "proxima")) else ("control", "shift", "tab")
        return Intent("press", keys=keys)

    m = _BR_ZOOM.match(low)
    if m:
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"
        return Intent("press", keys=(shortcut, "=") if m.group(1) == "aumentar" else (shortcut, "-"))

    m = _BR_CLICK.match(low)
    if m:
        special = m.group(1) or ""
        if "duplo" in special:
            return Intent("click", count=2)
        if "direito" in special:
            return Intent("click", button="right")
        return Intent("click")

    m = _BR_REPEAT.match(low)
    if m:
        return _repeat_intent(last_scroll, now, scale=0.5 if m.group(2) else 1.0)
    return None


_KO_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_KO_ENDS = " .!?。！？~…,，"
_KO_TAILS = sorted(
    {
        "해주시겠어요",
        "해주시겠습니까",
        "해주십시오",
        "해주세요",
        "해주실래요",
        "해줄래요",
        "주시겠어요",
        "주시겠습니까",
        "주십시오",
        "주세요",
        "주실래요",
        "해주실수있어요",
        "해주실수있어",
        "해줘요",
        "해줘",
        "해요",
        "하세요",
        "하십시오",
        "해라",
        "해",
        "줘요",
        "줘",
        "주라",
        "줄래요",
        "줄래",
        "세요",
        "으세요",
        "으십시오",
        "십시오",
        "부탁드립니다",
        "부탁드려요",
        "부탁드려",
        "부탁해요",
        "부탁해",
    },
    key=len,
    reverse=True,
)
_KO_TAIL = re.compile("(?:" + "|".join(map(re.escape, _KO_TAILS)) + ")$")
# The command's noun with its object particle (스크롤을 -> 스크롤).
_KO_PARTICLES = ("스크롤을", "페이지를", "탭을", "화면을", "창을")
_KO_COMMANDS: dict[str, tuple[str, ...]] = {
    "scroll_down": (
        "스크롤 아래",
        "스크롤 아래로",
        "스크롤 아래로 내려",
        "스크롤 아래로 내리",
        "스크롤 내려",
        "스크롤 내리",
        "스크롤 다운",
        "아래로 스크롤",
        "아래로 내려",
        "아래로 내리",
        "더 내려",
        "더 내리",
    ),
    "scroll_up": (
        "스크롤 위",
        "스크롤 위로",
        "스크롤 위로 올려",
        "스크롤 위로 올리",
        "스크롤 올려",
        "스크롤 올리",
        "스크롤 업",
        "위로 스크롤",
        "위로 올려",
        "위로 올리",
        "더 올려",
        "더 올리",
    ),
    "scroll_down_some": (
        "스크롤 조금 내려",
        "스크롤 조금만 내려",
        "스크롤 살짝 내려",
        "스크롤 살짝만 내려",
        "스크롤 아래로 조금 내려",
        "스크롤 아래로 조금만 내려",
        "스크롤 아래로 살짝 내려",
        "아래로 조금 내려",
        "아래로 조금만 내려",
        "아래로 살짝 내려",
        "조금 더 내려",
        "조금만 더 내려",
        "좀 더 내려",
        "좀만 더 내려",
        "살짝 더 내려",
    ),
    "scroll_up_some": (
        "스크롤 조금 올려",
        "스크롤 조금만 올려",
        "스크롤 살짝 올려",
        "스크롤 살짝만 올려",
        "스크롤 위로 조금 올려",
        "스크롤 위로 조금만 올려",
        "스크롤 위로 살짝 올려",
        "위로 조금 올려",
        "위로 조금만 올려",
        "위로 살짝 올려",
        "조금 더 올려",
        "조금만 더 올려",
        "좀 더 올려",
        "좀만 더 올려",
        "살짝 더 올려",
    ),
    "scroll_down_lot": (
        "스크롤 많이 내려",
        "스크롤 많이 아래로",
        "스크롤 아래로 많이 내려",
        "아래로 많이 내려",
        "많이 내려",
    ),
    "scroll_up_lot": (
        "스크롤 많이 올려",
        "스크롤 많이 위로",
        "스크롤 위로 많이 올려",
        "위로 많이 올려",
        "많이 올려",
    ),
    # Phrases like 맨 위로 / 맨 아래로 (go to the top or bottom of the page) are
    # deliberately absent: a scroll command cannot yet stop at the actual page
    # boundary, so they go to the planner until it can.
    "page_down": (
        "페이지 아래로",
        "페이지 아래",
        "페이지 아래로 내려",
        "페이지 내려",
        "페이지 내리",
        "페이지 다운",
        "한 페이지 아래로",
        "한 페이지 아래로 내려",
        "한 페이지 아래로 내리",
        "한 페이지 내려",
        "한 페이지 내리",
        "한 페이지 다운",
        "한 페이지 더 내려",
        "한 페이지 더 내리",
        "스크롤 한 페이지 내려",
        "스크롤 한 페이지 아래로",
        "스크롤 한 페이지 아래로 내려",
    ),
    "page_up": (
        "페이지 위로",
        "페이지 위",
        "페이지 위로 올려",
        "페이지 올려",
        "페이지 올리",
        "페이지 업",
        "한 페이지 위로",
        "한 페이지 위로 올려",
        "한 페이지 위로 올리",
        "한 페이지 올려",
        "한 페이지 올리",
        "한 페이지 업",
        "스크롤 한 페이지 올려",
        "스크롤 한 페이지 위로",
        "스크롤 한 페이지 위로 올려",
    ),
    "half_page_down": ("반 페이지 아래로", "반 페이지 내려", "반 페이지 내리", "반 페이지 다운"),
    "half_page_up": ("반 페이지 위로", "반 페이지 올려", "반 페이지 올리", "반 페이지 업"),
    "another_page": ("한 페이지 더", "한 화면 더"),
    "find": (
        "찾기",
        "페이지에서 찾기",
        "페이지 내 찾기",
        "페이지 안에서 찾기",
        "페이지에서 검색",
        "페이지 내 검색",
        "현재 페이지에서 찾기",
        "현재 페이지 찾기",
        "현재 페이지 검색",
        "이 페이지에서 찾기",
        "이 페이지 찾기",
        "화면에서 찾기",
        "찾기 열기",
        "찾기 창 열기",
        "페이지 찾기",
    ),
    "back": (
        "뒤로",
        "뒤로 가기",
        "뒤로 가",
        "뒤로 돌아가",
        "뒤로 돌아가기",
        "뒤로 이동",
        "이전 페이지",
        "이전 페이지로",
        "이전 페이지로 가",
        "이전 페이지로 이동",
        "이전 페이지로 돌아가",
        "이전 페이지로 돌아가기",
    ),
    "forward": ("앞으로", "앞으로 가기", "앞으로 가", "앞으로 이동"),
    "reload": (
        "새로고침",
        "새로고쳐",
        "새로고치",
        "리로드",
        "리프레시",
        "페이지 새로고침",
        "현재 페이지 새로고침",
        "이 페이지 새로고침",
        "페이지 리로드",
        "페이지 리프레시",
    ),
    "new_tab": (
        "새 탭",
        "새 탭 열기",
        "새 탭 열어",
        "새로운 탭",
        "새로운 탭 열기",
        "새로운 탭 열어",
    ),
    "close_tab": (
        "탭 닫기",
        "탭 닫아",
        "탭 닫",
        "현재 탭 닫기",
        "현재 탭 닫아",
        "이 탭 닫기",
        "이 탭 닫아",
        "활성 탭 닫기",
        "지금 탭 닫기",
    ),
    "undo": ("실행 취소", "실행취소", "되돌리기", "되돌려", "되돌리"),
    "copy": ("복사", "복사하기"),
    "paste": ("붙여넣기", "붙여넣어", "붙여넣"),
    "next_tab": ("다음 탭", "다음 탭으로", "다음 탭으로 가", "다음 탭으로 이동", "다음 탭 가", "다음 탭으로 가기"),
    "prev_tab": (
        "이전 탭",
        "이전 탭으로",
        "이전 탭으로 가",
        "이전 탭으로 이동",
        "이전 탭 가",
        "이전 탭으로 가기",
        "앞 탭",
        "앞 탭으로",
    ),
    "zoom_in": ("확대", "확대하기", "화면 확대", "페이지 확대", "줌 인", "크게 보기", "크기 확대"),
    "zoom_out": ("축소", "축소하기", "화면 축소", "페이지 축소", "줌 아웃", "작게 보기", "크기 축소"),
    "click": (
        "클릭",
        "클릭하기",
        "눌러",
        "여기 클릭",
        "여기를 클릭",
        "이거 클릭",
        "이것 클릭",
        "이걸 클릭",
        "저기 클릭",
        "그거 클릭",
        "그것 클릭",
        "여기 눌러",
        "이거 눌러",
    ),
    "double_click": ("더블클릭", "더블 클릭", "두 번 클릭", "두 번 눌러"),
    "right_click": (
        "우클릭",
        "우 클릭",
        "오른쪽 클릭",
        "오른쪽 버튼 클릭",
        "마우스 오른쪽 클릭",
        "우측 클릭",
    ),
    "repeat": (
        "다시",
        "다시 하기",
        "한 번 더",
        "다시 한 번",
        "계속",
        "계속 하기",
        "계속 스크롤",
        "이어서",
        "스크롤 더",
        "더 스크롤",
    ),
    "little_more": (
        "조금 더",
        "좀 더",
        "살짝 더",
        "약간 더",
        "조금만 더",
        "좀만 더",
        "살짝만 더",
        "스크롤 조금 더",
        "스크롤 좀 더",
    ),
}
_KO_PRESS = frozenset({"find", "back", "forward", "reload", "new_tab", "close_tab", "undo", "copy", "paste"})


def _ko_key(text: str) -> str:
    """Lookup key for a Korean phrase: no spacing, final punctuation or polite
    ending. Particles after the command's noun (스크롤을) and the softener 좀
    are dropped, but 좀 더 (a little more) keeps its 좀."""
    s = text.strip().rstrip(_KO_ENDS).strip()
    words = s.split()
    kept = []
    for i, word in enumerate(words):
        if word == "제발":
            continue
        if word == "좀":
            # 좀 더 (a little more) keeps its 좀, also when the polite tail is
            # attached to 더 (스크롤 좀 더해줘): strip the tail off the next word.
            nxt = _KO_TAIL.sub("", words[i + 1]) if i + 1 < len(words) else ""
            if nxt != "더":
                continue
        kept.append(word)
    key = "".join(kept)
    for particle in _KO_PARTICLES:
        key = key.replace(particle, particle[:-1])
    while (stripped := _KO_TAIL.sub("", key)) != key:
        key = stripped
    return key


_KO_LOOKUP = {_ko_key(phrase): tag for tag, phrases in _KO_COMMANDS.items() for phrase in phrases}


def _match_korean(
    text: str,
    *,
    platform: str | None,
    app: str | None,
    last_scroll: tuple[float, int, int] | None,
    now: float | None,
) -> Intent | None:
    """The intent for a Korean phrase, or None (send it to the model)."""
    tag = _KO_LOOKUP.get(_ko_key(text))
    if tag is None:
        return None
    if tag in _KO_PRESS:
        if tag in BROWSER_ONLY and not is_browser(app):
            return None
        return Intent("press", keys=_shortcut_keys(tag, platform), undo=tag == "undo")
    if tag == "next_tab":
        return Intent("press", keys=("control", "tab"))
    if tag == "prev_tab":
        return Intent("press", keys=("control", "shift", "tab"))
    if tag in {"zoom_in", "zoom_out"}:
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"
        return Intent("press", keys=(shortcut, "=") if tag == "zoom_in" else (shortcut, "-"))
    if tag == "scroll_down":
        return Intent("scroll", dy=DEFAULT_NOTCHES * NOTCH_PX)
    if tag == "scroll_up":
        return Intent("scroll", dy=-DEFAULT_NOTCHES * NOTCH_PX)
    if tag == "scroll_down_some":
        return Intent("scroll", dy=NOTCH_PX)
    if tag == "scroll_up_some":
        return Intent("scroll", dy=-NOTCH_PX)
    if tag == "scroll_down_lot":
        return Intent("scroll", dy=8 * NOTCH_PX)
    if tag == "scroll_up_lot":
        return Intent("scroll", dy=-8 * NOTCH_PX)
    if tag == "page_down":
        return Intent("scroll", pages=1.0)
    if tag == "page_up":
        return Intent("scroll", pages=-1.0)
    if tag == "half_page_down":
        return Intent("scroll", pages=0.5)
    if tag == "half_page_up":
        return Intent("scroll", pages=-0.5)
    if tag == "another_page":
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy)
        return Intent("scroll", pages=1.0)
    if tag in {"repeat", "little_more"}:
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy, scale=0.5 if tag == "little_more" else 1.0)
        return None
    if tag == "click":
        return Intent("click")
    if tag == "double_click":
        return Intent("click", count=2)
    if tag == "right_click":
        return Intent("click", button="right")
    return None


_SCROLL_HI = re.compile(
    r"^(neeche|niche|upar|uper|oopar|नीचे|ऊपर)\s+(?:scroll|स्क्रॉल|स्क्रोल)"
    r"\s+(?:karo|करो)$",
    re.I,
)
_SCROLL_HI_DOWN = frozenset({"neeche", "niche", "नीचे"})
_PAGE_HI = re.compile(
    r"^ek\s+page\s+(neeche|niche|upar|uper|oopar)$|^एक\s+पेज\s+(नीचे|ऊपर)$",
    re.I,
)
_TAB_HI = re.compile(
    r"^(agla|अगला)\s+(?:tab|टैब)$|^(pichla|pichhla|पिछला)\s+(?:tab|टैब)$",
    re.I,
)
_ZOOM_HI = re.compile(
    r"^(?:zoom|ज़ूम|जूम)\s+(badhao|बढ़ाओ|bada\s+karo|बड़ा\s+करो"
    r"|kam\s+karo|कम\s+करो|chota\s+karo|chhota\s+karo|छोटा\s+करो)$",
    re.I,
)
_ZOOM_HI_IN = frozenset({"badhao", "बढ़ाओ", "bada karo", "बड़ा करो"})
_CLICK_HI = re.compile(r"^(?:(double|right)[\s-]+)?click\s+karo$|^क्लिक\s+करो$", re.I)
# "<app> kholo": Hindi word order for opening an app ("chrome kholo").
# A plain suffix check, not a `.*` regex: two adjacent greedy matchers
# backtrack quadratically on long pasted inputs (test_padded_requests).
_KHOLO_SUFFIXES = ("kholo", "खोलो", "کھولو")


def _kholo_name(s: str, low: str) -> str | None:
    """The app name in "<app> kholo", or None when it is not that shape."""
    for suffix in _KHOLO_SUFFIXES:
        if low.endswith(suffix) and len(low) > len(suffix):
            head = s[: -len(suffix)]
            if head and head[-1].isspace():
                return head.strip()
    return None


def _open_name(name: str) -> Intent | None:
    """An `open` intent for an app/folder `name`, or None (send it to the model)."""
    name = re.sub(r"^(the|my)\s+", "", name, flags=re.I).strip()
    name = re.sub(r"\s(app|application)$", "", name, flags=re.I).strip()
    name = re.sub(r"\sfolder$", "", name, flags=re.I).strip()
    if (
        not name
        or len(name) > MAX_OPEN_CHARS
        or len(name.split()) > 4
        or not _OPEN_NAME.match(name)
        or _ARTICLE.match(name)
        or _TASKY.search(name)
        or name.lower() in {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
    ):
        return None
    return Intent("open", text=name)



# Only complete, unambiguous aliases. Dynamic app names and literal text go
# through the same parser and the same app, browser and confirmation checks.
_LOCAL_SIMPLE = {
    "scroll down": ("nach unten scrollen", "scrolle nach unten", "runterscrollen", "scroll runter",
                    "défile vers le bas", "descends", "向下滚动", "往下滚", "向下滑动"),
    "scroll up": ("nach oben scrollen", "scrolle nach oben", "hochscrollen", "scroll hoch",
                  "défile vers le haut", "remonte", "向上滚动", "往上滚", "向上滑动"),
    "scroll down a page": ("eine seite nach unten", "page suivante", "往下翻一页", "下一页"),
    "scroll up a page": ("eine seite nach oben", "page précédente", "往上翻一页", "上一页"),
    "find": ("auf dieser seite suchen", "seite durchsuchen", "chercher sur cette page", "在页面中查找"),
    "back": ("seite zurück", "eine seite zurück", "page en arrière", "返回上一页", "后退"),
    "go forward": ("seite vor", "eine seite vor", "page en avant", "前进"),
    "reload": ("seite neu laden", "neu laden", "aktualisiere die seite", "recharger la page", "刷新", "刷新页面"),
    "new tab": ("neuer tab", "neuen tab öffnen", "öffne einen neuen tab", "nouvel onglet", "新建标签页"),
    "next tab": ("nächster tab", "zum nächsten tab", "onglet suivant", "下一个标签页"),
    "previous tab": ("vorheriger tab", "zum vorherigen tab", "onglet précédent", "上一个标签页"),
    "click": ("klicken", "hier klicken", "klicke hier", "cliquer ici", "clique ici", "点击", "点击这里"),
    "double click": ("doppelklick", "doppelt klicken", "double clic", "双击"),
    "right click": ("rechtsklick", "rechts klicken", "clic droit", "右键点击"),
    "zoom in": ("vergrößern", "hineinzoomen", "agrandir", "放大"),
    "zoom out": ("verkleinern", "herauszoomen", "réduire", "缩小"),
    "undo": ("rückgängig", "mach das rückgängig", "annuler la dernière action", "撤销"),
    "again": ("noch einmal", "nochmal", "encore une fois", "再来一次", "dobara", "दोबारा"),
    "a little more": ("noch ein bisschen", "un peu plus", "再来一点", "thoda aur", "थोड़ा और"),
}
_LOCAL_ALIASES = {alias: english for english, variants in _LOCAL_SIMPLE.items() for alias in variants}


def _local_phrase(request: str) -> str:
    probe = re.sub(r"^(?:(?:hey\s+)?skyuse[,\s]+|bitte\s+|s'il te plaît[,\s]+|请\s*)", "", request, flags=re.I)
    key = " ".join(unicodedata.normalize("NFC", probe).lower().rstrip(" .!。！").split())
    if key in _LOCAL_ALIASES:
        return _LOCAL_ALIASES[key]
    # Do not translate the payload of a typing command, including punctuation.
    if match := re.fullmatch(r"(?:tippe|schreibe|saisis|tape|输入|键入)\s*(.+)", probe, re.I):
        if _quoted(match[1]) is not None:
            return "type " + match[1]
    if match := re.fullmatch(r"(?:(?:öffne|starte|ouvre)\s+|打开\s*)(\S+)", probe, re.I):
        return "open " + match[1]
    if match := re.fullmatch(r"(?:drücke|appuie sur|按下)\s*([\w+\-]{1,48})", probe, re.I):
        return "press " + match[1]
    return probe if request != probe and request.lower().startswith(("skyuse", "hey skyuse")) else request


def _urdu_match(
    low: str,
    *,
    last_scroll: tuple[float, int, int] | None,
    now: float | None,
    platform: str | None,
    app: str | None,
) -> tuple[bool, Intent | None]:
    """(matched, intent) for an Urdu/Roman Urdu phrase. Matched with no intent
    means the phrase is a browser shortcut outside a browser: it must not fall
    through to another reading, so the caller returns None for the model."""
    m = _URDU_SHORTCUT.match(low)
    if m and m.lastgroup:
        if m.lastgroup in BROWSER_ONLY and not is_browser(app):
            return True, None
        return True, Intent("press", keys=_shortcut_keys(m.lastgroup, platform), undo=m.lastgroup == "undo")
    m = _URDU_SCROLL.match(low)
    if m:
        word = m.group(1) or m.group(2) or m.group(3)
        down = word in ("نیچے",) or word.startswith(("neech", "niche"))
        return True, Intent("scroll", dy=(1 if down else -1) * DEFAULT_NOTCHES * NOTCH_PX)
    m = _URDU_PAGE.match(low)
    if m:
        word = m.group(1) or m.group(2)
        down = word == "نیچے" or word.startswith(("neech", "niche"))
        return True, Intent("scroll", pages=1.0 if down else -1.0)
    m = _URDU_TAB.match(low)
    if m:
        nxt = (m.group(1) or m.group(2)) in ("agla", "اگلا")
        return True, Intent("press", keys=("control", "tab") if nxt else ("control", "shift", "tab"))
    m = _URDU_ZOOM.match(low)
    if m:
        word = m.group(1) or m.group(2)
        zoom_in = word.startswith(("barha", "in", "بڑھ"))
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"
        return True, Intent("press", keys=(shortcut, "=" if zoom_in else "-"))
    m = _URDU_CLICK.match(low)
    if m:
        modifier = m.group(1) or m.group(2)
        if modifier in ("double", "ڈبل"):
            return True, Intent("click", count=2)
        if modifier in ("right", "رائٹ"):
            return True, Intent("click", button="right")
        return True, Intent("click")
    m = _URDU_REPEAT.match(low)
    if m:
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return True, Intent("repeat", dx=dx, dy=dy, scale=0.5 if m.group(2) or "تھوڑا" in low else 1.0)
        return True, None  # "dobara" with no scroll just before: the model decides
    return False, None


def match(
    text: str,
    *,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    platform: str | None = None,
    app: str | None = None,
) -> Intent | None:
    """The instant command `text` asks for, or None (send it to the model).

    `last_scroll` is (time, dx, dy) of the last scroll that ran in this
    session; "again" and "a little more" match only within 15 s of it.
    `platform` (session.create; None: the brain's own OS): zoom uses ctrl off macOS.
    `app` is the app input goes to (the target app, else the frontmost app
    the client reports; None: unknown). Find, back, forward, reload and new
    tab match only when it is a known browser (BROWSER_ONLY).
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    # Do this before stripping sentence punctuation: a final dot or ! may
    # belong to the address. Keep multi-part requests on the planner path.
    request = _POLITE.sub("", text.strip())
    if please := _PLEASE_SUFFIX.search(request):
        request = request[: please.start()].rstrip().removesuffix(",")
    request = _local_phrase(request)
    translated = _from_portuguese(request)
    if translated is _NOT_INSTANT:
        return None
    request = translated
    if match_open := re.fullmatch(r"open\s+(.+)", request, re.I):
        rest = match_open[1]
        quoted = _quoted(rest)
        if quoted is not None or not any(c.isspace() for c in rest):
            link = instant_link(quoted or rest)
            # A dictated sentence ends in a full stop: "Open Amazon.com."
            # Retry an unquoted bare name without one trailing period, and
            # keep the result only when it is an https link to a host with a
            # real TLD. Quoted addresses and anything with a path, query or
            # fragment keep the period, which may belong to the address.
            # App names win: "Notes." and "Safari.app." are no host, so they
            # stay app names below. The retry runs before accepting a
            # scheme-like reading ("example.org:8443." reads as a scheme).
            if (
                quoted is None
                and rest.endswith(".")
                and not any(c in rest for c in "/#?")
                and (link is None or not link.startswith("https://"))
            ):
                retry = instant_link(rest[:-1])
                if retry is not None and retry.startswith("https://"):
                    link = retry
            if link:
                return Intent("open", text=link)
    s = request.rstrip(" .!").strip()
    if not s:
        return None
    low = s.lower()
    # Split the verb on any whitespace run, not just a literal space: pasted
    # or dictated text may carry a tab or nonbreaking space after the verb
    # ("press\tcmd+t"), which must not send the command to the model (#422).
    verb_match = re.match(r"^(\S+)(?:\s+(.*))?$", s, re.S)
    if verb_match is None:
        return None
    verb = verb_match.group(1).lower()
    rest = (verb_match.group(2) or "").strip()

    # Quoted words are text to act on, never a shortcut ("search 'undo'").
    if not any(q in s for q in "\"'“”‘«»"):
        # Dictation and some keyboards send decomposed accents ("atra" plus a
        # combining acute), which the phrases below never match. Normalise
        # only this copy: the text that gets typed must stay as it was sent.
        m = _SHORTCUT.match(unicodedata.normalize("NFC", low).lstrip("¡¿").strip())
        if m and m.lastgroup:
            if m.lastgroup in BROWSER_ONLY and not is_browser(app):
                # Not here, and not as anything else either: "open the find
                # bar" must not become `open "find bar"`.
                return None
            return Intent("press", keys=_shortcut_keys(m.lastgroup, platform), undo=m.lastgroup == "undo")
        # Urdu phrases are short; the length cap keeps padded pastes fast.
        matched, intent = (
            _urdu_match(low, last_scroll=last_scroll, now=now, platform=platform, app=app)
            if len(low) <= 64
            else (False, None)
        )
        if matched:
            return intent

    if verb in ("type", "likho", "लिखो", "لکھو") and rest:
        q = _quoted(rest)
        if q is not None:
            body = q
        elif rest[0] in "\"'“‘„«「" or rest[-1] in "\"'”’“»」":
            return None
        else:
            # Unquoted: literal text only when it does not read like a task
            # ("type a reply to Anna" goes to the model; quote it to type it).
            body = rest
            if _ARTICLE.match(body) or _TASKY.search(body):
                return None
        if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
            return None
        return Intent("type", text=body)

    if verb == "open" and rest:
        return _open_name(rest)

    name = _kholo_name(s, low)
    if name is not None:
        # A longer "open X in a new tab" phrase is a planner task.
        if re.search(r"\b(?:notun|naya|nayi|agla)\s+tab\b|\bkholo\b", name, re.I):
            return None
        opened = _open_name(name)
        if opened is not None:
            return opened

    m = _SCROLL_HI.match(low)
    if m:
        sign = 1 if m.group(1) in _SCROLL_HI_DOWN else -1
        return Intent("scroll", dy=sign * DEFAULT_NOTCHES * NOTCH_PX)

    m = _PAGE_HI.match(low)
    if m:
        direction = m.group(1) or m.group(2)
        return Intent("scroll", pages=1.0 if direction in _SCROLL_HI_DOWN else -1.0)

    m = _TAB_HI.match(low)
    if m:
        keys = ("control", "tab") if m.group(1) else ("control", "shift", "tab")
        return Intent("press", keys=keys)

    m = _ZOOM_HI.match(low)
    if m:
        word = re.sub(r"\s+", " ", m.group(1)).strip()
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"  # ctrl on Windows and Linux
        return Intent("press", keys=(shortcut, "=") if word in _ZOOM_HI_IN else (shortcut, "-"))

    m = _CLICK_HI.match(low)
    if m:
        modifier = m.group(1)
        if modifier == "double":
            return Intent("click", count=2)
        if modifier == "right":
            return Intent("click", button="right")
        return Intent("click")

    m = _SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        notches = DEFAULT_NOTCHES
        if m.group(2):
            notches = int(m.group(2))
            if not 1 <= notches <= MAX_NOTCHES:
                return None
        elif m.group(3):
            word = m.group(3)
            notches = 8 if "lot" in word else DEFAULT_NOTCHES if word == "more" else 1
        return Intent("scroll", dy=sign * notches * NOTCH_PX)

    m = _SCROLL_BN.match(low)
    if m:
        sign = 1 if (m.group(1) or m.group(2)) in {"নিচে", "niche"} else -1
        return Intent("scroll", dy=sign * DEFAULT_NOTCHES * NOTCH_PX)
    m = _PAGE_SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        if m.group(2):
            return Intent("scroll", pages=sign * 0.5)
        n = _NUM.get(m.group(3)) or int(m.group(3))
        if not 1 <= n <= MAX_PAGES:
            return None
        return Intent("scroll", pages=float(sign * n))

    m = _PAGE_KEY.match(low)
    if m:
        return Intent("scroll", pages=1.0 if m.group(1) == "down" else -1.0)

    if _ANOTHER_PAGE.match(low):
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy)
        if low.startswith("another") and "page" not in low and "screen" not in low:
            return None  # a bare "another" means nothing without a scroll just before
        return Intent("scroll", pages=1.0)

    m = _TAB.match(low)
    if m:
        keys = ("control", "tab") if m.group(1) == "next" else ("control", "shift", "tab")
        return Intent("press", keys=keys)

    m = _ZOOM.match(low)
    if m:
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"  # ctrl on Windows and Linux
        return Intent("press", keys=(shortcut, "=") if m.group(1) == "in" else (shortcut, "-"))

    if verb == "press" and rest:
        chord = re.sub(r"^(the\s+)", "", rest, flags=re.I)
        chord = re.sub(r"\s(key|keys)$", "", chord, flags=re.I).strip()
        words = chord.replace("+", " ").split()
        if not words or len(words) > 5:
            return None
        combo = parse_combo("+".join(words))
        if combo is None:
            return None
        return Intent("press", keys=tuple(combo))


    if _KO_HANGUL.search(s) and not any(q in s for q in "\"'“”‘«»"):
        return _match_korean(s, platform=platform, app=app, last_scroll=last_scroll, now=now)
    english = _tamil_to_english(s)
    if english and english != low:
        return match(english, last_scroll=last_scroll, now=now, platform=platform, app=app)
    if pt := _match_pt(low, last_scroll=last_scroll, now=now, platform=platform):
        return pt

    m = _CLICK.match(low)
    if m:
        modifier = m.group(1)
        if modifier in {"double", "ডাবল"}:
            return Intent("click", count=2)
        if modifier in {"right", "রাইট"}:
            return Intent("click", button="right")
        return Intent("click")

    m = _REPEAT.match(low)
    if m and last_scroll is not None and now is not None:
        t, dx, dy = last_scroll
        if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
            return Intent("repeat", dx=dx, dy=dy, scale=0.5 if m.group(2) else 1.0)
    return None


def _scaled(v: int, k: float) -> int:
    """`v` times `k`, at least one 40 px line, same direction."""
    if not v:
        return 0
    return int(math.copysign(max(40, round(abs(v) * k)), v))


def plan(intent: Intent, width: int, height: int, pointer: tuple[int, int] | None = None) -> list[str]:
    """Command lines for `intent` on a frame of `width` x `height` pixels.

    `pointer` is the user's pointer in that frame's pixels, or None when it
    is unknown or outside the frame. Scrolls land at the pointer when known
    (the pointer then does not jump), else at the frame centre. A click
    needs the pointer.
    """
    if width <= 0 or height <= 0:
        raise InstantError("no screen frame yet")
    if pointer is not None and not (0 <= pointer[0] < width and 0 <= pointer[1] < height):
        pointer = None
    x, y = pointer if pointer is not None else (width // 2, height // 2)
    k = intent.kind
    if k == "scroll":
        dy = intent.dy
        if intent.pages:
            dy = int(math.copysign(max(NOTCH_PX, round(abs(intent.pages) * height * PAGE_FRACTION)), intent.pages))
        return [f"scroll {x} {y} {intent.dx} {dy}"]
    if k == "repeat":
        return [f"scroll {x} {y} {_scaled(intent.dx, intent.scale)} {_scaled(intent.dy, intent.scale)}"]
    if k == "press":
        return ["press " + "+".join(intent.keys)]
    if k == "type":
        return ["type " + quote(intent.text)]
    if k == "open":
        if error := link_error(intent.text):
            raise InstantError(error)
        if len(intent.text) > MAX_LINK_CHARS:
            raise InstantError(f"open address exceeds {MAX_LINK_CHARS} characters")
        return ["open " + quote(intent.text)]
    if k == "click":
        if pointer is None:
            raise InstantError(
                "Point at what to click, then hold the talk keys and say “click”: "
                "the pointer is not over the screen Freefall sees."
            )
        if intent.count == 2:
            return [f"double {x} {y}"]
        return [f"click {x} {y}" + (" right" if intent.button == "right" else "")]
    raise InstantError(f"unknown instant command {k!r}")


def pointer_in_frame(gx: float, gy: float, frame, displays: dict) -> tuple[int, int] | None:
    """Global Quartz point -> pixels of `frame`, or None when outside it.

    A cropped frame (target-app capture) carries `region` [x, y, w, h] in
    global points; a whole-display frame maps through its display's origin
    and size from `session.create`.
    """
    if not (isinstance(gx, (int, float)) and isinstance(gy, (int, float)) and math.isfinite(gx) and math.isfinite(gy)):
        return None
    region = frame.meta.get("region")
    if isinstance(region, list) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region):
        ox, oy, w_pt, h_pt = region
    else:
        d = displays.get(frame.meta.get("display"))
        if not d:
            return None
        try:
            ox, oy = float(d["origin"][0]), float(d["origin"][1])
            w_pt, h_pt = float(d["width_pt"]), float(d["height_pt"])
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    if not (w_pt > 0 and h_pt > 0):
        return None
    lx, ly = gx - ox, gy - oy
    if not (0 <= lx < w_pt and 0 <= ly < h_pt):
        return None
    return int(lx * frame.width / w_pt), int(ly * frame.height / h_pt)
