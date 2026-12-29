"""Recognize one exact local OCR label. Never turn a question into an action."""
from __future__ import annotations

import re

from .live_scope import split_grant
from .local_commands import _QUOTED, _VERBS


SHOW = r"show(?: me)?|zeig(?:e)?(?: mir)?|montre(?:[- ]moi)?|muestra|muéstrame|mostre|mostra(?:mi)?|显示|指出"
GUIDE = re.compile(rf'(?:{SHOW})(?: +|(?<=[一-鿿])){_QUOTED}[.。]?', re.I)
_WHERE = (r"where(?: +is|['’]s| +can +I +find)|wo +(?:ist|finde +ich)|d[oó]nde +(?:est[aá]|se +encuentra)|"
          r"o[uù] +(?:est|se +trouve)|dov(?:['’][eè]|e +(?:[eè]|si +trova))|onde +(?:est[aá]|fica)|"
          # Speech may omit the copula in "dov'è". Require a separate label
          # and never reinterpret an incomplete "dove si trova" as one.
          r"dove(?= +)(?! +(?:[eè]|si +trova)\b)")
_FRONT = rf"{SHOW}|{_WHERE}|se +ve|si +vede|(?:es|est[aá]|[eèé]) +(?:visible|vis[ií]vel|visibile)"
_BACK = r"(?:est(?:-il|-elle)? +visible|[eè] +visibile|(?:est[aá]|[eé]) +vis[ií]vel|est[aá] +visible)"
_ZH_FRONT = r"(?:能否看到|能看到|可以看到|看得见|是否能看到|是否可以看到)"
_ZH_BACK = r"(?:在哪(?:里|儿)?|是否可见|可见吗|看得见吗|能看到吗)"
# An explicit purpose gives the speech recognizer a grammatical cue for an
# infinitive. Keep its actual words, including accents. This is a label lookup
# only. OCR cannot establish whether a match has a particular control role.
_PURPOSE = (
    r"the +(?:button|command) +(?:to|for)|"
    r"(?:die +(?:schaltfläche|taste)|der +(?:knopf|button|befehl)) +(?:für|zum)|"
    r"el +(?:botón|comando) +para|(?:le +bouton|la +commande) +pour|"
    r"il +(?:pulsante|bottone|tasto|comando) +per|o +(?:botão|comando) +para"
)
_FORMS = tuple(re.compile(pattern, re.I) for pattern in (
    rf"(?:{_WHERE}) +(?:{_PURPOSE}) +(.+)",
    r"用于(.+?)的按钮在哪里",
    rf"(?:{_FRONT})(?: +|(?<=[一-鿿]))(.+)",
    r"(?:is|ist|es|est[aá]|[éè]) +(.+) +(?:sichtbar|visible|vis[ií]vel|visibile)",
    rf"(?:est-ce +que +)?(.+) +{_BACK}",
    rf"{_ZH_FRONT}(.+?)吗?",
    rf"(.+?){_ZH_BACK}",
))
# Recognize the intent even when the complete form failed, e.g. a missing
# label or a second instruction after the question. Never delegate the rest.
_RESERVED = re.compile(
    rf"^(?:(?:{_FRONT})(?!\w)|显示|指出|{_ZH_FRONT})|{_ZH_BACK}|"
    rf"\b{_BACK}\b|^(?:is|ist|es|est[aá]|[éè]|est-ce +que)\b.*(?:sichtbar|visible|vis[ií]vel|visibile)", re.I)
_ACTION = re.compile(rf"(?:{_VERBS}|enter|gib|schreib|gõ)(?!\w)", re.I)
_POLITE = re.compile(r"^(?:please|bitte|por favor|s['’]il vous plaît|per favore)[, ]+|^请[， ]*", re.I)
_MULTIPLE = re.compile(
    r'[?？!！。;；,，:"„“”«»「」]|\.(?: |$)|(?<!\S)(?:or|oder|o|ou|oppure|and|und|y|et|e|'
    r'then|dann|danach|luego|después|puis|ensuite|poi|depois|então)(?!\S)|或者|还是|然后|接着|以及|并且', re.I)

# A control noun is only a wrapper around a single quoted label. Never
# remove articles or words from a plain label or guess what the user meant.
_EN_CONTROL = r"(?:button|link|tab|field|text +field|checkbox)"
_ZH_CONTROL = r"(?:按钮|链接|选项卡|输入框|复选框)"
_CONTROL = (
    rf"(?:the +)?{_EN_CONTROL}|"
    r"(?:(?:der|die|das|den) +)?(?:schaltfläche|button|knopf|taste|link|tab|registerkarte|feld|eingabefeld|kontrollkästchen)|"
    r"(?:(?:el|la) +)?(?:botón|enlace|pestaña|campo|casilla)|"
    r"(?:(?:le|la) +)?(?:bouton|lien|onglet|champ|case +à +cocher)|l['’]onglet|"
    r"(?:(?:il|la) +)?(?:pulsante|bottone|tasto|link|scheda|campo|casella)|"
    r"(?:(?:o|a) +)?(?:botão|link|aba|campo|caixa +de +seleção)"
)
_QUOTED_LABEL = re.compile(
    rf"(?:(?:{_CONTROL}) +|{_ZH_CONTROL} *)?{_QUOTED}|"
    rf"(?:the +)?{_QUOTED} +{_EN_CONTROL}|{_QUOTED} *{_ZH_CONTROL}", re.I)


def _label(value):
    value = value.strip()
    quoted = _QUOTED_LABEL.fullmatch(value)
    if quoted:
        value = next(token for token in quoted.groups() if token).strip()
    elif _MULTIPLE.search(value):
        return ""
    return value if 0 < len(value) <= 120 and value.isprintable() else ""


def lookup(text: str) -> str | None:
    """Return a label, '' for an invalid search, or None for a different request."""
    _, task = split_grant(text)
    task = _POLITE.sub("", task.strip().removeprefix("¿"))
    task = re.sub(r"[?？.。]$", "", task).strip()
    # Do not interpret text inside an explicit dictation or action as a question.
    if _ACTION.match(task):
        return None
    for form in _FORMS:
        match = form.fullmatch(task)
        if match:
            return _label(match[1])
    return "" if _RESERVED.search(task) else None


# Reserve requests for a visual description even if the planner is offline.
# An image question has no input path, including when a sentence adds an action.
_VISUAL = re.compile(
    r"^(?:bildfrage|bildanalyse|vision|screen question)\b|"
    r"^(?:was (?:siehst du|ist (?:hier|auf (?:dem|meinem) (?:bildschirm|bild))|"
    r"zeigt (?:das|dieses|mein|der) (?:fenster|bild|bildschirm))|"
    r"(?:beschreibe?|erkläre?) (?:mir )?(?:bitte )?(?:den |das |meinen |diesen |dieses )?"
    r"(?:bildschirm|bild|fenster|symbol|ausschnitt|fehler)|"
    r"was (?:bedeutet|ist) (?:das|der|die|dieser|diese|dieses) (?:\w+ ){0,2}"
    r"(?:symbol|icon|fehler|fehlermeldung|zeichen|hinweis|warnung|schaltfläche)|"
    r"wie (?:heißt|heisst) (?:dieser|dieses|diese|die|der|das) (?:schaltfläche|symbol|button|knopf|icon)|"
    r"gibt es (?:hier )?(?:eine[n]? )?(?:fehlermeldung|fehler|warnung)|"
    r"wo (?:ist|finde ich) (?:der |die )?(?:knopf|button|schaltfläche) zum \w+|"
    r"welche (?:farbe|form|symbole)|wo (?:ist|finde ich) (?:das |ein |der |die )?"
    r"(?:\w+ ){0,2}(?:symbol|icon|kreis|dreieck|quadrat)|"
    r"what (?:do you see|is (?:on (?:the |my )?screen|visible))|"
    r"describe (?:the |this |my )?(?:screen|window|image))\b", re.I)


def visual_question(text):
    if not isinstance(text, str):
        return False
    _, value = split_grant(text)
    return bool(_VISUAL.search(_POLITE.sub("", value.strip())))


def is_question(text: str) -> bool:
    """Only legacy, exactly quoted Show retains its explicit activation option."""
    if visual_question(text):
        return True
    label = lookup(text)
    return label is not None and not (label and GUIDE.fullmatch(text.strip()))
