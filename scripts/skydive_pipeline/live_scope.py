"""Local-only consent for the exact, full bounds of a Live target."""
from contextlib import contextmanager
from contextvars import ContextVar
import re

SCREEN = re.compile(r"(?:monitor|desktop)-[a-f0-9]{16}")
_current = ContextVar("skyuse_live_whole_preview", default=None)


def validate_region(region, size, translate=str):
    if (len(region) != 4 or any(type(n) is not int for n in region)
            or len(size) != 2 or any(type(n) is not int or n < 8 for n in size)):
        raise ValueError(translate("Breite und Höhe müssen in ganzen Pixeln angegeben werden."))
    x, y, w, h = region
    if min(x, y) < 0 or min(w, h) < 8 or x + w > size[0] or y + h > size[1]:
        raise ValueError(translate("Der Ausschnitt muss mindestens 8 × 8 Pixel groß sein und im Fenster liegen."))
    if w * h > 4_000_000 or (w, h) == tuple(size):
        raise ValueError(translate("Wähle einen Teil des Fensters mit höchstens vier Millionen Pixeln."))
    return tuple(region)


def region(values, size, *, whole=False):
    if not whole:
        return validate_region(values, size)
    if (len(size) != 2 or any(type(n) is not int or n < 8 or n > 32768 for n in size)
            or size[0] * size[1] > 67_108_864 or list(values) != [0, 0, *size]
            or any(type(n) is not int for n in values)):
        raise ValueError("invalid_whole_source")
    return tuple(values)


@contextmanager
def permit_preview(state):
    """Only the in-process Live adapter calls this after its user-selected target is bound."""
    key = _current.set((state["window"], state["generation"], tuple(state["bounds"])))
    try:
        yield
    finally:
        _current.reset(key)


def permitted_size(values, *, marks=False):
    """Only for the early size gate. The backend still checks the current stream identity."""
    expected = _current.get()
    if expected is None or marks:
        return False
    try:
        region(values, expected[2][2:], whole=True)
    except (TypeError, ValueError):
        return False
    return True


def whole_preview(state, values, *, marks=False):
    if marks or _current.get() is None or not state.get("foreground"):
        return False
    if (state["window"], state["generation"], tuple(state["bounds"])) != _current.get():
        return False
    return permitted_size(values, marks=marks)


_GRANT = re.compile(
    r"(?:(?:ich (?:gebe|erteile) dir |du hast (?:jetzt )?|mit )?vollzugriff"
    r"|(?:i grant you |you have |with )?full access)"
    r"(?: (?:für diese sitzung|for this session|auf alle (?:ordner|fenster|anwendungen)(?:,? (?:und )?(?:unterordner|fenster|anwendungen|apps))*))?"
    r"(?:[.!?,: ]+|$)", re.I)


def split_grant(value):
    """Recognize an explicit leading scope in a user's own request, never inside dictated content."""
    match = _GRANT.match(value.strip())
    if not match:
        return False, value
    return True, value.strip()[match.end():].strip()
