"""Optional local vocabulary. Never infer a different name from edit distance."""

from __future__ import annotations

import re
import unicodedata


def normalize_words(values: object) -> tuple[str, ...]:
    """Keep the first spelling, once. Errors must not include dictated terms."""
    if not isinstance(values, (tuple, list)) or len(values) > 64:
        raise ValueError("stt_custom_words must be a list of at most 64 words or phrases")
    words: dict[str, str] = {}
    length = 0
    for item in values:
        if not isinstance(item, str) or not item.isprintable() or not 1 <= len(item) <= 64:
            raise ValueError("each stt_custom_words entry must have 1–64 printable characters")
        word = unicodedata.normalize("NFC", " ".join(item.split()))
        if not any(ch.isalnum() for ch in word):
            raise ValueError("each stt_custom_words entry needs a letter or number")
        length += len(item)
        if length > 1024:
            raise ValueError("stt_custom_words must have at most 1024 characters in total")
        words.setdefault(word.casefold(), word)
    return tuple(words.values())


def canonical_spelling(text: str, words: tuple[str, ...]) -> str:
    """Restore case in standalone exact matches, keeping literal paths and commands intact."""
    if not text or not words:
        return text
    names = {word.casefold(): word for word in words}
    alternatives = "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))
    # Do not turn a substring in a name, path or URL into a different identifier.
    boundary = r"[\w+#@/\\-]"
    pattern = re.compile(rf"(?<!{boundary})(?:{alternatives})(?!{boundary})", re.IGNORECASE)

    def restore(match: re.Match[str]) -> str:
        before = text[match.start() - 1] if match.start() else ""
        after = text[match.end() : match.end() + 1]
        if before == "." or (after == "." and text[match.end() + 1 : match.end() + 2].isalnum()):
            return match.group()
        if any(unicodedata.category(ch).startswith("M") for ch in before + after):
            return match.group()
        return names.get(match.group().casefold(), match.group())

    return pattern.sub(restore, text)
