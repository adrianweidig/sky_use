"""Spelling suggestions for visible drafts. Never called by an input or recognition worker."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import unicodedata

from risk import category
from .live_scope import split_grant
from .voice_matching import one_edit

# A correction is never a way to repair a command, address, path or recipient.
_PROTECTED = re.compile(
    r"[@/\\:<>\[\]{}=]|(?:\b(?:e[-‑]?mail|mailto|postfach|adress\w*|empfänger|antworten|nachricht|"
    r"outlook|recipient|message|contact|kontakt|inbox|forward|bcc|ccn?|destinatari[oa]|indirizzo|"
    r"correo|mensaje|destinataire|courriel|mensagem|allegato|passwort|password|kennwort|secret|"
    r"vollzugriff|access|zugriff|send(?:e|en)?|schick(?:e|en)?|invia|enviar|envoyer|publier|"
    r"click|klicke?|drücke|press|clicca|premi|öffne|oeffne|open|avvia|apri|paga|lösche|delete)\b)"
    r"|邮件|收件人|地址|密码|[^\s]+\.[^\s.]+", re.I)
_TOKEN = re.compile(r"[^\W\d_]+")
# Limit comparisons to a whole, unquoted word. A sentence may end in punctuation.
_LEFT = " \t\n(¿¡"
_RIGHT = " \t\n),.!?…。！？"


@dataclass(frozen=True)
class Suggestion:
    start: int
    original: str = field(repr=False)
    replacement: str = field(repr=False)


def suggestions(text, words):
    """Only unambiguous single-word names. Keep the original text and offsets intact."""
    if (not text or not words or len(text) > 1024 or len(words) > 64 or _PROTECTED.search(text)
            or split_grant(text)[0] or category(text=text)):
        return ()
    names = {name.casefold(): name for name in words
             if 5 <= len(name) <= 48 and name.isalpha() and not _PROTECTED.search(name)
             and not category(text=name)}
    if not names:
        return ()
    candidates = []
    for token in _TOKEN.finditer(text):
        start, end = token.span()
        # Leave the first word of each instruction and quoted UI targets intact.
        if (not 5 <= end - start <= 48 or not start or text[start - 1] not in _LEFT
                or (end < len(text) and text[end] not in _RIGHT)):
            continue
        lead = text[:start].rstrip(" \t(")
        if not lead or lead[-1] in ".!?\n。！？":
            continue
        if any(c in lead.split("\n")[-1] for c in '"«“„「'):
            continue
        folded = unicodedata.normalize("NFC", token.group()).casefold()
        if folded in names:
            continue
        matches = [name for key, name in names.items() if one_edit(folded, key)]
        if len(matches) == 1:
            candidates.append(Suggestion(start, token.group(), matches[0]))
            if len(candidates) == 5:
                break
    return tuple(candidates)


def apply_selected(text, selected):
    """Apply just the checked spans to the unchanged draft, never to the desktop."""
    cursor = len(text)
    result = text
    for item in reversed(selected):
        end = item.start + len(item.original)
        if item.start < 0 or end > cursor or text[item.start:end] != item.original:
            return text
        result = result[:item.start] + item.replacement + result[end:]
        cursor = item.start
    if len(result) > 1024 or _PROTECTED.search(result) or split_grant(result)[0] or category(text=result):
        return text
    return result
