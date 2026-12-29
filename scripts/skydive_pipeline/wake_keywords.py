"""Derive exact keyword token sequences from an installed Sherpa vocabulary."""
from __future__ import annotations

from functools import lru_cache
import re

from .live_voice import valid_word


@lru_cache(maxsize=1)
def _vocabulary(path, stamp):
    if path.resolve() != path or not 1 <= stamp[1] <= 2_000_000:
        raise ValueError("invalid_vocabulary")
    vocab = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        token, number = line.rsplit(maxsplit=1)
        if re.fullmatch(r"[▁\w']+", token) and number.isdecimal():
            vocab[token] = int(number)
    return vocab


def encode(phrase, vocab):
    """Cover every character. Never drop an unknown syllable or import KWS directives."""
    if not valid_word(phrase):
        return ()
    result = []
    for word in phrase.replace("’", "'").replace("-", " ").split():
        for spelling in dict.fromkeys((word, word.upper(), word.lower())):
            text = "▁" + spelling
            # Find a complete segmentation, preferring fewer pieces and then
            # earlier vocabulary entries. Greedy matching can strand a suffix.
            paths = {0: (0, 0, ())}
            for end in range(1, len(text) + 1):
                candidates = [(count+1, cost+vocab[text[start:end]], pieces+(text[start:end],))
                              for start, (count, cost, pieces) in paths.items()
                              if text[start:end] in vocab]
                if candidates:
                    paths[end] = min(candidates)
            if len(text) in paths:
                result.extend(paths[len(text)][2])
                break
        else:
            return ()
    return tuple(result)


def tokens(root, phrase):
    path = root / "tokens.txt"
    info = path.stat()
    return encode(phrase, _vocabulary(path, (info.st_mtime_ns, info.st_size)))
