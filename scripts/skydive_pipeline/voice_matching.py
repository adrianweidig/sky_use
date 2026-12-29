"""Conservative comparisons of individual words. Callers apply their own consent rules."""

import unicodedata


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().replace("’", "'").split())


def one_edit(x, y):
    """One insertion, deletion, substitution or adjacent transposition."""
    if abs(len(x) - len(y)) > 1:
        return False
    if len(x) < len(y):
        x, y = y, x
    i = next((i for i in range(len(y)) if x[i] != y[i]), len(y))
    if len(x) != len(y):
        return x[i + 1:] == y[i:]
    if i == len(y):
        return False
    return (x[i + 1:] == y[i + 1:] or
            (i + 1 < len(y) and x[i:i + 2] == y[i:i + 2][::-1] and x[i + 2:] == y[i + 2:]))
