"""Fully specified, local-only commands for a single authorized window crop."""
import re
import sys

# No unconstrained prose, URL execution, substitution or splitting of quoted values.
# An incomplete sequence is refused as a whole before starting a desktop session.
_TYPING = frozenset({"type", "tippe", "schreibe", "escribe", "saisis", "tape", "digite", "digitar",
                     "scrivi", "digita", "输入", "键入"})
_PRESS = frozenset({"press", "drücke", "pulsa", "presiona", "appuie sur", "pressione", "premi", "按下"})
_WAIT = frozenset({"wait for", "warte auf", "espera a", "espera", "attends", "aguarde", "attendi", "aspetta", "等待"})
_CLICK = frozenset({"click", "klick", "klicke", "klick auf", "klicke auf", "haz clic en", "pulsa en",
                    "clique sur", "clique em", "clicca su", "clicca", "fai clic su", "点击", "单击"})
_VERBS = "|".join(re.escape(v) for v in sorted(_TYPING | _PRESS | _WAIT | _CLICK, key=lambda x: (-len(x), x)))
_QUOTED = r'(?:"([^"\r\n]+)"|„([^“\r\n]+)“|“([^”\r\n]+)”|«([^»\r\n]+)»|「([^」\r\n]+)」)'
_COMMAND = re.compile(
    rf'(?P<verb>{_VERBS})(?:[ \t]+|(?<=[一-鿿])){_QUOTED}'
    r'[ \t]*(?:\.(?:[ \t\r\n]+|$)|。[ \t\r\n]*|\r?\n[ \t\r\n]*|$)', re.I,
)
_VERB_PREFIX = re.compile(rf'^(?:{_VERBS})[ \t]*["„“«「]', re.I)
_KEY = {"strg": "ctrl", "steuerung": "ctrl", "umschalt": "shift", "eingabe": "enter",
        "leertaste": "space", "tabulator": "tab", "rücktaste": "backspace",
        "oben": "up", "unten": "down", "links": "left", "rechts": "right",
        "entrée": "enter", "entrer": "enter", "entrar": "enter", "intro": "enter",
        "espace": "space", "espacio": "space", "espaço": "space", "maj": "shift",
        "invio": "enter", "spazio": "space", "maiusc": "shift", "maiuscolo": "shift",
        "su": "up", "giù": "down", "sinistra": "left", "destra": "right",
        "回车": "enter", "空格": "space", "向上": "up", "向下": "down", "向左": "left", "向右": "right"}

_NEXT_TAB = {"next tab", "nächster tab", "siguiente pestaña", "pestaña siguiente", "onglet suivant",
             "scheda successiva", "próxima aba", "下一个标签页"}
_PREVIOUS_TAB = {"previous tab", "vorheriger tab", "pestaña anterior", "onglet précédent",
                 "scheda precedente", "aba anterior", "上一个标签页"}
_SCROLL = (
    r"scroll (?:(?P<up>up)|down)(?: (?P<size>a little|a bit|[0-9]{1,2} steps?))?",
    r"scroll (?P<size>[0-9]{1,2} steps?) (?:(?P<up>up)|down)",
    r"scrolle? (?:(?P<size>ein stück|ein wenig|etwas|[0-9]{1,2} schritte?) )?(?:(?P<up>nach oben|hoch)|nach unten|runter)",
    r"desplázate (?:(?P<size>un poco|[0-9]{1,2} pasos?) )?(?:hacia )?(?:(?P<up>arriba)|abajo)",
    r"fais défiler (?:(?P<size>un peu|[0-9]{1,2} crans?) )?vers le (?:(?P<up>haut)|bas)",
    r"scorri (?:(?P<size>un po['’]|[0-9]{1,2} pass[oi]) )?(?:(?P<up>verso l['’]alto|in alto|su)|verso il basso|in basso|giù)",
    r"role (?:(?P<size>um pouco|[0-9]{1,2} passos?) )?para (?:(?P<up>cima)|baixo)",
    r"向(?:(?P<up>上)|下)滚动(?P<size>一点|[0-9]{1,2}步)?",
)


def tab_keys():
    # On macOS portable "ctrl" is Command. Never send the app switcher.
    control = "control" if sys.platform == "darwin" else "ctrl"
    return control + "+tab", control + "+shift+tab"


def _phrase(text):
    return re.sub(r"[ \t]+", " ", re.sub(r"[.!。！]$", "", text.strip()).casefold())


def scroll_ticks(text):
    """Only one explicit vertical scroll. Positive detents move up."""
    value = _phrase(text)
    for pattern in _SCROLL:
        match = re.fullmatch(pattern, value)
        if match:
            size = match["size"]
            count = re.match(r"[0-9]+", size or "")
            if count and count[0].startswith("0"):
                return None
            ticks = int(count[0]) if count else (1 if size else 3)
            if ticks <= 12:
                return ticks if match["up"] else -ticks
    return None


def parse(text, region):
    """Match only explicit commands. An unmatched first line belongs to Freefall."""
    value, steps, pos = text.strip(), [], 0
    phrase = _phrase(value)
    if phrase in _NEXT_TAB or phrase in _PREVIOUS_TAB:
        forward, backward = tab_keys()
        return [dict(action="key", key=forward if phrase in _NEXT_TAB else backward)]
    ticks = scroll_ticks(value)
    if ticks is not None:
        # A preflight before whole-window selection has no dimensions yet.
        # Portal binds the real point to a fresh native preview before use.
        step = dict(action="wheel", ticks=ticks)
        if region:
            x, y, w, h = region
            step["point"] = [x + w // 2, y + h // 2]
        return [step]
    if re.match(r"(?:(?:scrolle?|desplázate|fais défiler|scorri|role)\b|向[上下]滚动)", phrase):
        raise ValueError("invalid_local_sequence")
    while pos < len(value):
        item = _COMMAND.match(value, pos)
        if item is None:
            if (steps or "\n" in value or "\r" in value
                    or _VERB_PREFIX.match(value)):
                raise ValueError("invalid_local_sequence")
            return None
        pos = item.end()
        verb = item["verb"].lower()
        body = next(part for part in item.groups()[1:] if part is not None)
        if not body.strip() or not body.isprintable():
            raise ValueError("invalid_local_sequence")
        if verb in _TYPING:
            step = dict(action="type", text=body)
        elif verb in _PRESS:
            keys = [_KEY.get(k.strip().lower(), k.strip().lower()) for k in body.split("+")]
            if not all(re.fullmatch("[a-z0-9]{1,16}", k) for k in keys):
                raise ValueError("invalid_local_sequence")
            step = dict(action="key", key="+".join(keys))
        else:
            if len(body) > 200:
                raise ValueError("invalid_local_sequence")
            wait = verb in _WAIT
            step = dict(action="wait_label" if wait else "click", via="ocr", region=list(region),
                        target=body.strip())
        if len(steps) >= 32:
            raise ValueError("invalid_local_sequence")
        if steps and steps[-1]["action"] != "wait_label" and step["action"] != "wait_label":
            raise ValueError("missing_local_condition")
        steps.append(step)
    if not any(s["action"] != "wait_label" for s in steps):
        raise ValueError("invalid_local_sequence")
    return steps
