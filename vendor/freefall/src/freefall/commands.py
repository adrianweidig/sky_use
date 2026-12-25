"""Line-command grammar, incremental parser and validation.

One command per line; a line is executed as soon as its newline arrives.

    move X Y            click X Y [left|right|middle] [xN]     double X Y
    drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
    press KEY[+KEY]     hold KEY | release KEY                  wait MS
    hold mouse [left|right|middle] | release mouse
    inspect X Y W H     say "short spoken reply"                done "summary"
    task add "..." | task activate ID | task done ID | note "..."
    point "Click the Apply button"   (hand one mouse step to the pointer lane)
    open "Safari" | open "Downloads"  (open or bring forward an app, or open a
                                       folder; the client resolves the name)
    menu "File > Export as PDF…"      (press an item in the app's menu bar by
                                       its path; only clients with the `menu`
                                       capability get it)
    inspect menu                      (list the app's menus and their items;
                                       the client's answer is the next turn's
                                       feedback)
    copy X Y W H        (copy that part of the screenshot to the clipboard as
                         an image; the brain crops the frame, the client only
                         puts the picture on the clipboard)
    press #N | click #N  type #N "text"  focus #N   (act on element N of the
                                                     accessibility table)
    point X Y ["label"] | point #N ["label"]        (Guide: show, never act)
    data csv|json|markdown "..."   (data read off the screen for the user to
                                    copy or save; checked in extract.py,
                                    never sent to the client as a command)
    circle X Y R    arrow X1 Y1 X2 Y2    highlight X Y W H    clear
    box, ellipse, line, stroke, step, label, card, text, pen, marker, erase,
    answer                                          (drawings and the answer
                                                     card on the overlay, see
                                                     draw.py; an `ink ` prefix
                                                     is accepted)
    call SERVER.TOOL {"arg": "value"}   (tool lane, tool_lane.py: one MCP
                                         tool call, its arguments as one
                                         JSON object on the same line; runs
                                         in the brain, never sent to a client.
                                         A command only for a parser created
                                         with `calls=True`, prose otherwise)

Coordinates are screenshot pixels. Element lines are valid only when the
parser has the element table the model was shown (`elements=`); the id must
be in it. They carry no coordinates: the client acts on the element itself. The parser is lenient with what models
actually write: bullets, numbering, backticks, code fences, commas between
numbers, `click(10, 20)` and smart quotes are accepted. Prose lines that do
not start with a verb are ignored (kept in `LineParser.prose`). A reasoning
model's inline thinking (`<think>` to `</think>`) is skipped whole: the lines
written inside it never run.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Union

from . import draw, extract
from .act.keys import MODIFIERS, normalize_key, parse_combo
from .open_links import link_error
from .typed_text import remember as remember_typed

# Characters that type as Return: line feed and carriage return, Enter
# (U+0003), the other line breaks Python splits lines on (vertical tab, form
# feed, file/group/record separators, next line) and the Unicode line and
# paragraph separators. Shared with the safety gate and the Rust parser.
LINE_BREAKS = frozenset("\n\r\x03\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
LINE_BREAK_REASON = "line break in command; write one command per line"

# Every drawing verb (draw.py); the `ink ` prefix takes any of them.
INK_VERBS = draw.DRAW_VERBS
VERBS = {
    "move",
    "click",
    "double",
    "drag",
    "scroll",
    "type",
    "press",
    "hold",
    "release",
    "wait",
    "inspect",
    "say",
    "done",
    "task",
    "note",
    "point",
    "focus",
    "open",
    "menu",
    "ink",
    "copy",
    "data",
} | INK_VERBS
VERB_ALIASES = {
    "doubleclick": "double",
    "double_click": "double",
    "dblclick": "double",
    "rightclick": "click",
    "right_click": "click",
    "mouse_move": "move",
    "hover": "move",
    "key": "press",
    "hotkey": "press",
    "keypress": "press",
    "sleep": "wait",
    "finish": "done",
    "write": "type",
} | draw.DRAW_ALIASES
# Commands that change the outside world (used by safety and timing).
# Element commands (internal verbs; the wire line is `press #N`, `type #N "..."`,
# `focus #N`). They act on an accessibility element by its id in the table.
ELEMENT_VERBS = {"el_press", "el_type", "el_focus"}
MUTATING = {"click", "double", "drag", "type", "press", "hold", "scroll", "open", "menu", "copy"} | ELEMENT_VERBS
POINTER = {"move", "click", "double", "drag", "scroll", "inspect"}
# Mouse drawing in one turn, enforced by the brain where lines run (not only
# said in the prompt): at most this many strokes (a `drag` line, or a `hold
# mouse` ... `release mouse` path), and at most this many `move` points while
# the button is held. Past either, the rest of the turn is skipped (a release
# that lets go of a held button still runs) and the model goes on next turn.
MAX_STROKES_PER_TURN = 6
MAX_STROKE_POINTS = 40
# Rectangles of the screenshot: X Y W H.
RECT_VERBS = {"inspect", "highlight", "copy"}
# Guide mode shows, it never acts: `point X Y` (point_at), `point #N`
# (el_point), drawings and the answer card only draw on the client's overlay.
SHOW_VERBS = {"point_at", "el_point"} | draw.ALL_DRAW_VERBS
# Element-id lines the client resolves in its table (acting or not).
ELEMENT_REF_VERBS = ELEMENT_VERBS | {"el_point"} | draw.ELEMENT_DRAW_VERBS
# Lines with screenshot coordinates (grid conversion, stale checks).
COORD_VERBS = POINTER | {"point_at", "circle", "arrow", "highlight", "copy"}
# Everything Guide mode lets through. Anything else (including `open`) is
# refused in code (brain and client), so a verb added later is refused until
# it is listed here.
STRING_VERBS = {"type", "say", "done", "note", "point", "open", "menu"}
GUIDE_VERBS = {"say", "done", "note", "task", "wait", "inspect", "data"} | SHOW_VERBS
MAX_WAIT_MS = 10_000
MIN_COPY_PX = 8  # copy X Y W H: smaller than this is a slip, not a picture
MAX_TYPE_CHARS = 2_000
# How many lines one act call may carry. Every caller that hands lines to the
# brain goes through SessionBrain.raw, so the cap lives here and each caller
# reads the same number instead of carrying its own.
MAX_ACT_LINES = 12
MAX_POINT_CHARS = 200
MAX_OPEN_CHARS = 200
MAX_MENU_CHARS = 200
MAX_MENU_DEPTH = 6  # menu bar title plus up to five nested items
MAX_LABEL_CHARS = 120
MAX_ELEMENT_ID = 100_000
MAX_CALL_CHARS = 4_000  # a `call` line's JSON arguments
_CALL = re.compile(r"([A-Za-z0-9_-]{1,32})\.([A-Za-z0-9_./-]{1,128})(?:\s+(.*))?$", re.S)
_ELEMENT = re.compile(r"#(\d{1,6})\b(.*)$", re.S)


def menu_path(text: str) -> list[str] | None:
    """`File > Export as PDF…` as its items, or None when it is not a path:
    at least the menu title and one item, at most MAX_MENU_DEPTH, none empty.
    The client matches each item case-insensitively, ignoring a trailing
    ellipsis, so the path is kept as written."""
    if not text.isprintable() or len(text) > MAX_MENU_CHARS:
        return None
    parts = [p.strip() for p in text.split(">")]
    if not 2 <= len(parts) <= MAX_MENU_DEPTH or not all(parts):
        return None
    return parts


def quote(text: str) -> str:
    """Double-quoted, with the escapes `_unquote` (and the Swift parser) read."""
    s = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
    return f'"{s}"'


NAME_KEYS = ("title", "label", "placeholder", "help", "id")


def element_name(el: dict) -> str:
    """The element's visible name: title, label, placeholder, help (tooltip),
    then id."""
    for k in NAME_KEYS:
        v = el.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def element_role(el: dict) -> str:
    """AXButton -> button, AXTextField -> textfield."""
    r = str(el.get("role") or "")
    return (r[2:] if r.startswith("AX") else r).lower() or "element"


def element_describe(el: dict) -> str:
    """`button "Send"`; an unnamed element by its nearest named ancestor
    (`button in "Message actions"`). Untrusted app text, name capped at 80."""
    name = element_name(el)
    if name:
        return f"{element_role(el)} {quote(name[:80])}"
    ancestor = el.get("ancestor")
    if isinstance(ancestor, str) and ancestor.strip():
        return f"{element_role(el)} in {quote(ancestor.strip()[:80])}"
    return element_role(el)


def element_names(el: dict) -> list[str]:
    """Every name the element goes by, for the safety gate's name floor: all
    of title, label, placeholder, help and id (an icon button titled "🗑"
    may have id "delete-button"), and the nearest named ancestor when the
    element has no name of its own."""
    out = [v.strip() for k in NAME_KEYS if isinstance(v := el.get(k), str) and v.strip()]
    if not out and isinstance(a := el.get("ancestor"), str) and a.strip():
        out.append(a.strip())
    return out


def element_dialog(el: dict) -> str:
    """The title and text of the dialog, sheet or alert the element
    sits in (`Delete "Report 12"? This cannot be undone.`), or ""."""
    d = el.get("dialog")
    return d.strip() if isinstance(d, str) else ""


def command_element(cmd: "Command") -> dict | None:
    return cmd.args.get("element") if cmd.verb in ELEMENT_REF_VERBS else None


def element_text(cmd: "Command") -> str:
    """What an element id stands for: `button "Send"` (name capped at 80
    characters), or "" for other commands. Role and name come from the
    target app, so callers treat this as untrusted app text."""
    el = command_element(cmd)
    return element_describe(el) if el else ""


def visible_controls(text: str) -> str:
    """Render control and format characters visibly for prompts and logs, so a
    carriage return or line separator cannot rewrite what the user reads."""
    out: list[str] = []
    for ch in text:
        if ch not in LINE_BREAKS and unicodedata.category(ch) not in ("Cc", "Cf"):
            out.append(ch)
            continue
        code = ord(ch)
        if ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif code <= 0xFF:
            out.append(f"\\x{code:02x}")
        elif code <= 0xFFFF:
            out.append(f"\\u{code:04x}")
        else:
            out.append(f"\\U{code:08x}")
    return "".join(out)


def describe_command(cmd: "Command") -> str:
    """The line plus what an element id stands for, for the confirmation pill
    and logs: `press #12 (button "Send")`. Control characters are visible."""
    what = element_text(cmd)
    return visible_controls(f"{cmd.raw} ({what})" if what else cmd.raw)


@dataclass
class Command:
    verb: str
    args: dict[str, Any]
    raw: str
    index: int = 0
    # The line as the model wrote it, when `raw` was rewritten (coordinates
    # converted from the model's grid). Shown back to that model.
    source: str | None = None

    def summary(self) -> str:
        return self.raw

    @property
    def as_written(self) -> str:
        return self.source or self.raw


@dataclass
class Rejected:
    raw: str
    reason: str
    index: int = 0


Parsed = Union[Command, Rejected]

_PREFIX = re.compile(r"^\s*(?:[-*•>]+\s*|\d+[.)]\s+|`+)?")
_NUM = r"-?\d+(?:\.\d+)?"
_SMART = {"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"}
_SMART_OPEN = "“„‘"
# Verbs whose lines read every smart quote as a plain one: they carry no
# text, or (open) a name or link, where a curly quote is a slip and a link
# with one in it is refused as before.
_PLAIN_QUOTE_VERBS = {
    "move",
    "click",
    "double",
    "drag",
    "scroll",
    "press",
    "hold",
    "release",
    "wait",
    "inspect",
    "copy",
    "focus",
    "open",
}


def _unquote(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1]
        out, i = [], 0
        while i < len(s):
            ch = s[i]
            if ch == "\\" and i + 1 < len(s):
                nxt = s[i + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\"}.get(nxt, "\\" + nxt))
                i += 2
                continue
            out.append(ch)
            i += 1
        return "".join(out)
    return s


PATH_HINT = r"ambiguous Windows path: double the backslashes, e.g. C:\\temp\\notes.txt"


def _ambiguous_path(text: str) -> bool:
    """A decoded path must never silently type a Return or Tab in a file dialog."""
    return any(c in "\t\r\n" for c in text) and (
        text.startswith("\\") or bool(re.search(r"[a-zA-Z]:[\\\t\r\n]", text))
    )


def _unterminated_quote(text: str) -> bool:
    """True when `text` opens a quote that never closes (a cut-off line)."""
    s = text.strip()
    if not s or s[0] not in "\"'":
        return False
    i = 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == s[0]:
            return False
        i += 1
    return True


def _quote_kind(ch: str) -> str | None:
    return ch if ch in "\"'" else _SMART.get(ch)


def _smart_delimiters(line: str) -> str:
    """Write the smart quotes around a line's text as plain ones and keep the
    rest as written: in `type "It’s „gut“"` the curly quotes are text to type.

    The opening quote is the line's first quote, when it starts a word; the
    closing one is the last quote of the same kind (double or single). A lone
    smart opening quote still opens a string, so a cut-off `type “abc` stays
    unterminated, and an escaped smart quote (`\\”`) is an escaped plain
    quote. Lines without text (`press ’`) and `open` lines still read every
    smart quote as a plain one."""
    head = _PREFIX.sub("", line.strip(), count=1)
    word = re.match(r"[A-Za-z_]+", head)
    verb = word.group(0).lower() if word else ""
    if VERB_ALIASES.get(verb, verb) in _PLAIN_QUOTE_VERBS:
        return "".join(_SMART.get(ch, ch) for ch in line)
    out = list(line)
    slashes = 0
    for i, ch in enumerate(line):
        if ch in _SMART and slashes % 2:
            out[i] = _SMART[ch]
        slashes = slashes + 1 if ch == "\\" else 0
    first = next((i for i, ch in enumerate(line) if _quote_kind(ch)), None)
    if first is None or not (first == 0 or line[first - 1].isspace() or line[first - 1] in ":(,"):
        return "".join(out)
    kind = _quote_kind(line[first])
    if kind is None:
        return "".join(out)
    last = max(i for i, ch in enumerate(line) if _quote_kind(ch) == kind)
    if last > first:
        out[first] = out[last] = kind
    elif line[first] in _SMART_OPEN:
        out[first] = kind
    return "".join(out)


def _trailing_after_quote(text: str) -> bool:
    """True when a quoted string closes and more text follows on the line.

    A model that drops the newline between commands writes
    `open "Google Chrome"wait 1000`. The whole tail must not become the app
    name. Single quotes stay lenient for an apostrophe inside the name, so
    they only count when the tail starts with another command verb.
    """
    s = text.strip()
    if not s or s[0] not in "\"'":
        return False
    i = 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == s[0]:
            tail = s[i + 1 :].strip()
            if not tail:
                return False
            if s[0] == '"':
                return True
            word = re.match(r"[A-Za-z_]+", tail)
            return bool(word and (word.group(0).lower() in VERBS or word.group(0).lower() in VERB_ALIASES))
        i += 1
    return False


def _clean(line: str) -> str:
    s = _smart_delimiters(line).strip()
    s = _PREFIX.sub("", s, count=1)
    s = s.rstrip("`").strip()
    # click(10, 20) / click 10,20 -> click 10 20
    s = re.sub(r"^([A-Za-z_]+)\((.*)\)\s*;?$", r"\1 \2", s)
    return s


def _text_after_quote(text: str) -> bool:
    """True when `text` opens a quote, closes it, then goes on: `"hello" press
    enter`. Typing that line as written would type the quotes and the next
    command; a quote that only closes at the end (`'it's fine'`) is one text."""
    s = text.strip()
    return bool(s) and s[0] in "\"'" and not _unterminated_quote(s) and s[-1] != s[0]


def _extra(tokens: list[str]) -> str:
    """Why a line that goes on after a complete command is refused. Running
    only the first command would show the whole line as done."""
    return f"unexpected {' '.join(tokens)!r} after the command; write one command per line"


EXTRA_QUOTED = "text after the closing quote; write one command per line"


def _nums(tokens: list[str], n: int) -> list[int] | None:
    if len(tokens) < n:
        return None
    out = []
    for t in tokens[:n]:
        if not re.fullmatch(_NUM, t):
            return None
        value = float(t)
        if not -(2**31) <= value <= 2**31 - 1:
            return None
        out.append(round(value))
    return out


def _label(tail: str) -> str | None:
    """An optional quoted label after a point: "" when absent, None when the
    tail is not one short quoted string."""
    tail = tail.strip()
    if tail.startswith(":"):
        tail = tail[1:].strip()
    if not tail:
        return ""
    if not (len(tail) >= 2 and tail[0] in "\"'" and tail[-1] == tail[0]):
        return None
    text = " ".join(_unquote(tail).split())
    if len(text) > MAX_LABEL_CHARS or not text.isprintable():
        return None
    return text


def _element_line(verb, verb_raw, verb_word, rest, raw, index, elements, elements_only=False):
    """`press #N`, `click #N`, `type #N "text"`, `focus #N`, `point #N "label"`."""

    def bad(reason: str) -> Rejected:
        return Rejected(raw=raw, reason=reason, index=index)

    m = _ELEMENT.match(rest)
    if not m:
        return None if verb_word[0].isupper() else bad(f"{verb} needs #N (an element id from the table)")
    n, tail = int(m.group(1)), m.group(2).strip()
    if not 1 <= n <= MAX_ELEMENT_ID:
        return bad(f"no element #{n} in the table")
    text = None
    label = None
    if verb == "point":
        label = _label(tail)
        if label is None:
            return bad('point #N takes an optional quoted label: point #N "label"')
        kind = "el_point"
    elif verb in {"press", "click"}:
        if verb_raw in {"rightclick", "right_click"} or tail:
            return bad("press #N takes no options; use coordinates for right or multiple clicks")
        kind = "el_press"
    elif verb == "focus":
        if tail:
            return bad("focus #N takes no options")
        kind = "el_focus"
    else:
        if tail.startswith(":"):
            tail = tail[1:].strip()
        if not (len(tail) >= 2 and tail[0] in "\"'" and tail[-1] == tail[0]):
            return bad('type #N needs quoted text: type #N "text"')
        text = _unquote(tail)
        if _ambiguous_path(text):
            return Rejected(raw="type #N [private]", reason=PATH_HINT, index=index)
        if not text:
            return bad("type needs text")
        if len(text) > MAX_TYPE_CHARS:
            return bad(f"type text longer than {MAX_TYPE_CHARS} chars")
        kind = "el_type"
    if elements is None:
        if elements_only:
            return bad(
                "no element table this turn, and coordinates are refused in this mode; "
                "say with say that no control is available"
            )
        return bad("no element table this turn; use coordinates")
    el = elements.get(n)
    if not isinstance(el, dict):
        return bad(f"no element #{n} in the table")
    if el.get("enabled") is False and (kind not in {"el_focus", "el_point"} or el.get("source") == "page"):
        return bad(f"element #{n} is disabled")
    if el.get("source") == "text" and kind not in {"el_press", "el_point"}:
        return bad(f"element #{n} is OCR text. It cannot be focused or typed into.")
    if kind == "el_type" and el.get("can_type") is False:
        return bad(f"type #{n} is unavailable: the client cannot insert text in this element")
    args: dict[str, Any] = {"el": n, "element": el, "table": getattr(elements, "table", None)}
    if kind == "el_point":
        args["label"] = label or element_name(el)[:MAX_LABEL_CHARS]
        line = f"point #{n}" + (f" {quote(label)}" if label else "")
    elif text is None:
        line = f"{'focus' if kind == 'el_focus' else 'press'} #{n}"
    else:
        args["text"] = text
        remember_typed(text)  # written down only as its length (typed_text.py)
        line = f"type #{n} {quote(text)}"
    return Command(kind, args, line, index, source=raw if raw != line else None)


def _unquoted_line_break(text: str) -> bool:
    """Return whether a line break occurs outside a quoted argument."""
    quote = ""
    escaped = False
    for ch in text:
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in LINE_BREAKS:
            return True
    return False


def _unique_keys(pairs: list) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("duplicate key")
    return out


def _bad_constant(name: str):
    raise ValueError(name)


def _call_line(verb_word: str, rest: str, raw: str, index: int) -> Parsed | None:
    """`call SERVER.TOOL {json}`. The arguments must be one JSON object (none:
    `{}`). `raw` becomes the line with the JSON written compactly: what a
    confirmation shows is exactly what is sent. Whether the tool exists and
    is allowed is the brain's check, not the parser's."""

    def bad(reason: str) -> Rejected:
        return Rejected(raw=raw, reason=reason, index=index)

    m = _CALL.match(rest)
    if not m:
        # "Call the bank about the rate." is prose.
        return (
            None if verb_word[0].isupper() else bad('call needs SERVER.TOOL and a JSON object: call fx.rate {"a": 1}')
        )
    server, tool, text = m.group(1), m.group(2), (m.group(3) or "{}").strip()
    if len(text) > MAX_CALL_CHARS:
        return bad(f"call arguments longer than {MAX_CALL_CHARS} chars")
    try:
        arguments = json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_bad_constant)
    except (ValueError, RecursionError):
        arguments = None
    if not isinstance(arguments, dict):
        return bad("call arguments must be one JSON object on the same line, each key once")
    try:
        sent = json.dumps(arguments, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except ValueError:  # 1e999 parses to inf: shown as Infinity, sent as null
        return bad("call arguments hold a number that is too large")
    line = f"call {server}.{tool} " + sent
    if not line.isprintable():
        return bad("call arguments contain invisible characters")
    args = {"server": server, "tool": tool, "arguments": arguments}
    return Command("call", args, line, index, source=raw if raw != line else None)


def parse_line(
    line: str,
    *,
    width: int | None = None,
    height: int | None = None,
    index: int = 0,
    elements=None,
    elements_only: bool = False,
    calls: bool = False,
) -> Parsed | None:
    """Parse one line. Returns None for blank lines and prose.

    `elements`: the element table the model was shown this turn (anything
    with `.get(n) -> dict`, optionally `.table` for its id). Without it,
    element lines are rejected so the model falls back to coordinates,
    unless `elements_only` (Linux Background), where it is told to say so.
    `calls`: the brain offers tools this turn (tool lane). Without it a line
    that starts with `call` is prose, as it was before the lane existed.
    """
    s = _clean(line)
    if not s or s.startswith("#") or s.startswith("//"):
        return None
    if _unquoted_line_break(s):
        return Rejected(raw=s, reason=LINE_BREAK_REASON, index=index)
    # Keep the single-line match so direct callers also drop quoted LF.
    m = re.match(r"([A-Za-z_]+)\b(.*)$", s)
    if not m:
        return None
    verb = m.group(1).lower()
    rest = m.group(2).strip()
    verb_raw = verb
    verb = VERB_ALIASES.get(verb, verb)
    if getattr(elements, "page_only", False) and (
        verb not in {"say", "wait", "done"} and not (verb in {"focus", "press", "click", "type"} and rest.startswith("#"))
    ):
        return Rejected(raw=verb, reason="browser: use an enabled page #N only, or say what is missing", index=index)
    if verb == "call" and calls:
        return _call_line(m.group(1), rest, s, index)
    if verb not in VERBS:
        return None
    # A capitalised prose sentence like "Move the mouse to..." has no numbers;
    # treat verb lines that clearly aren't commands as prose, not errors.
    raw = s

    def bad(reason: str) -> Rejected:
        return Rejected(raw=raw, reason=reason, index=index)

    def extra(tokens: list[str]) -> Rejected | None:
        # "Press Enter to submit the form" is prose, like "Type the query...";
        # a line with numbers ("Move 10 20 click 30 40") is a command.
        if verb in {"press", "hold", "release"} and m.group(1)[0].isupper():
            return None
        return bad(_extra(tokens))

    def in_bounds(x: int, y: int) -> bool:
        if width is None or height is None:
            return x >= 0 and y >= 0
        return 0 <= x < width and 0 <= y < height

    verb_word = m.group(1)
    if verb == "ink":
        ink = re.match(r"([A-Za-z_]+)\b(.*)$", rest)
        shape = ink.group(1).lower() if ink else ""
        sub_verb = draw.DRAW_ALIASES.get(shape, shape)
        if ink is None or sub_verb not in INK_VERBS:
            return None if verb_word[0].isupper() else bad("ink needs a shape: box, circle, arrow, line, pen, clear...")
        verb, rest = sub_verb, ink.group(2).strip()

    if verb == "focus" or (verb in {"press", "click", "type", "point"} and rest.startswith("#")):
        return _element_line(verb, verb_raw, m.group(1), rest, raw, index, elements, elements_only)

    if verb == "point" and re.match(_NUM, rest):
        # Guide mode: show a place (the pointer overlay flies there with a label).
        pm = re.match(rf"({_NUM})[\s,]+({_NUM})(.*)$", rest, re.S)
        xy = _nums([pm.group(1), pm.group(2)], 2) if pm else None
        if pm is None or xy is None:
            return bad('point needs X Y: point X Y "label"')
        if not in_bounds(*xy):
            return bad(f"point {xy[0]},{xy[1]} outside screenshot")
        label = _label(pm.group(3))
        if label is None:
            return bad('point X Y takes an optional quoted label: point X Y "label"')
        return Command("point_at", {"x": xy[0], "y": xy[1], "label": label}, raw, index)

    if verb in INK_VERBS:
        return draw.parse(verb, verb_word, rest, raw, index, in_bounds, (width, height), elements, Command)

    if verb == "data":
        # data csv "a,b\n1,2": a format tag, then the data as one quoted string.
        dm = re.match(r"([A-Za-z]+)\s*:?\s*(.*)$", rest, re.S)
        fmt = extract.normalize_format(dm.group(1)) if dm else None
        if dm is None or fmt is None:
            return None if verb_word[0].isupper() else bad('data needs a format: data csv|json|markdown "..."')
        body = dm.group(2).strip()
        if _unterminated_quote(body):
            return bad("data line cut off (unterminated quote): write fewer rows per data line")
        if not (len(body) >= 2 and body[0] in "\"'" and body[-1] == body[0]):
            return bad(f'data needs the data in quotes: data {fmt} "..." (\\n between rows)')
        text = _unquote(body)
        if not text.strip():
            return bad("data needs text")
        if len(text) > extract.MAX_DATA_CHARS:
            return bad(f"data line longer than {extract.MAX_DATA_CHARS} chars: write more data lines")
        # The full text belongs to the result only, never the command journal.
        return Command("data", {"format": fmt, "text": text}, f"data {fmt} [private]", index)

    if verb in STRING_VERBS:
        quoted = len(rest) >= 2 and rest[0] in "\"'" and rest[-1] == rest[0]
        if not quoted and m.group(1)[0].isupper():
            return None  # "Type the query into..." is prose, not a command
        if rest.startswith(":"):
            rest = rest[1:].strip()
        if _unterminated_quote(rest):
            return bad("unterminated quoted string")
        if verb == "open" and _trailing_after_quote(rest):
            return bad("open takes one quoted name and nothing after it: send one command per line")
        if _text_after_quote(rest):
            return bad(EXTRA_QUOTED)
        text = _unquote(rest)
        if verb == "type" and _ambiguous_path(text):
            return Rejected(raw="type [private]", reason=PATH_HINT, index=index)
        if verb in {"type"} and not text:
            return bad("type needs text")
        if verb == "type" and len(text) > MAX_TYPE_CHARS:
            return bad(f"type text longer than {MAX_TYPE_CHARS} chars")
        if verb == "point" and not (text.strip() and len(text) <= MAX_POINT_CHARS and text.isprintable()):
            return bad(f"point needs one short instruction (1-{MAX_POINT_CHARS} printable chars)")
        if verb == "open":
            if not (text.strip() and len(text) <= MAX_OPEN_CHARS and text.isprintable()):
                return bad(f"open needs an app, folder or link (1-{MAX_OPEN_CHARS} printable chars)")
            if error := link_error(text):
                return bad(error)
        if verb == "type":
            remember_typed(text)  # written down only as its length (typed_text.py)
        if verb == "menu":
            path = menu_path(text)
            if path is None:
                return bad(
                    f'menu needs a path: menu "File > Export as PDF…" (2-{MAX_MENU_DEPTH} items, up to {MAX_MENU_CHARS} chars)'
                )
            return Command(verb, {"text": text, "path": path}, raw, index)
        return Command(verb, {"text": text}, raw, index)

    # A quoted suffix cannot hide a break in a command that takes no text.
    if verb != "task" and any(ch in LINE_BREAKS for ch in rest):
        return bad(LINE_BREAK_REASON)
    tokens = [t for t in re.split(r"[\s,]+", rest) if t]

    if verb in {"move", "double"}:
        xy = _nums(tokens, 2)
        if xy is None:
            return bad(f"{verb} needs X Y") if tokens and re.match(_NUM, tokens[0]) else None
        if tokens[2:]:
            return extra(tokens[2:])
        if not in_bounds(*xy):
            return bad(f"point {xy[0]},{xy[1]} outside screenshot")
        return Command(verb, {"x": xy[0], "y": xy[1]}, raw, index)

    if verb == "click":
        xy = _nums(tokens, 2)
        if xy is None:
            return bad("click needs X Y") if tokens and re.match(_NUM, tokens[0]) else None
        if not in_bounds(*xy):
            return bad(f"point {xy[0]},{xy[1]} outside screenshot")
        button = "right" if verb_raw in {"rightclick", "right_click"} else "left"
        count = 1
        for t in tokens[2:]:
            tl = t.lower()
            if tl in {"left", "right", "middle"}:
                button = tl
            elif re.fullmatch(r"x[1-3]", tl):
                count = int(tl[1:])
            elif VERB_ALIASES.get(tl, tl) in VERBS:
                return extra(tokens[tokens.index(t) :])
            else:
                return bad(f"unknown click option {t!r}")
        if not 1 <= count <= 3:
            return bad("click count must be 1-3")
        return Command("click", {"x": xy[0], "y": xy[1], "button": button, "count": count}, raw, index)

    if verb == "drag":
        v = _nums(tokens, 4)
        if v is None:
            return bad("drag needs X1 Y1 X2 Y2")
        if tokens[4:]:
            return extra(tokens[4:])
        if not (in_bounds(v[0], v[1]) and in_bounds(v[2], v[3])):
            return bad("drag point outside screenshot")
        return Command("drag", {"x1": v[0], "y1": v[1], "x2": v[2], "y2": v[3]}, raw, index)

    if verb == "scroll":
        v = _nums(tokens, 4)
        if v is None:
            return bad("scroll needs X Y DX DY")
        if tokens[4:]:
            return extra(tokens[4:])
        if not in_bounds(v[0], v[1]):
            return bad("scroll point outside screenshot")
        return Command("scroll", {"x": v[0], "y": v[1], "dx": v[2], "dy": v[3]}, raw, index)

    if verb == "inspect" and [t.lower() for t in tokens] == ["menu"]:
        # Internal verb menu_list; the wire line stays `inspect menu`.
        return Command("menu_list", {}, "inspect menu", index, source=raw if raw != "inspect menu" else None)

    if verb == "inspect":
        v = _nums(tokens, 4)
        if v is None:
            return bad("inspect needs X Y W H")
        if tokens[4:]:
            return extra(tokens[4:])
        if v[2] <= 0 or v[3] <= 0:
            return bad("inspect needs positive W H")
        return Command("inspect", {"x": v[0], "y": v[1], "w": v[2], "h": v[3]}, raw, index)

    if verb == "copy":
        v = _nums(tokens, 4)
        if v is None:
            return bad("copy needs X Y W H")
        if tokens[4:]:
            return extra(tokens[4:])
        if v[2] < MIN_COPY_PX or v[3] < MIN_COPY_PX:
            return bad(f"copy needs W and H of at least {MIN_COPY_PX}")
        if not in_bounds(v[0], v[1]):
            return bad("copy region starts outside screenshot")
        return Command("copy", {"x": v[0], "y": v[1], "w": v[2], "h": v[3]}, raw, index)

    if verb == "press":
        if not tokens:
            return bad("press needs KEY[+KEY]")
        combo = parse_combo(rest.replace(" ", "")) if "+" in rest else parse_combo(tokens[0])
        if combo is None:
            return bad(f"unknown key in {rest!r}")
        if "+" not in rest and tokens[1:]:
            return extra(tokens[1:])
        return Command("press", {"keys": combo}, raw, index)

    if verb in {"hold", "release"}:
        if not tokens:
            return bad(f"{verb} needs KEY")
        if tokens[0].lower() == "mouse":
            # hold mouse [left|right|middle] / release mouse: press or release a
            # button at the current pointer (pair with move for drags).
            button = tokens[1].lower() if len(tokens) > 1 else "left"
            if button not in {"left", "right", "middle"}:
                return bad(f"unknown mouse button {tokens[1]!r}")
            if tokens[2:]:
                return extra(tokens[2:])
            return Command(verb, {"key": "mouse", "button": button, "modifier": False}, raw, index)
        key = normalize_key(tokens[0])
        if tokens[1:] and (key is not None or tokens[0].lower() == "all"):
            return extra(tokens[1:])
        if key is None:
            if verb == "release" and tokens[0].lower() == "all":
                return Command("release", {"key": "all"}, raw, index)
            return bad(f"unknown key {tokens[0]!r}")
        return Command(verb, {"key": key, "modifier": key in MODIFIERS}, raw, index)

    if verb == "wait":
        v = _nums(tokens, 1)
        if v is None:
            return bad("wait needs MS")
        if tokens[1:] and [t.lower() for t in tokens[1:]] != ["ms"]:
            return extra(tokens[1:])
        if not 0 <= v[0] <= MAX_WAIT_MS:
            return bad(f"wait must be 0-{MAX_WAIT_MS} ms")
        return Command("wait", {"ms": v[0]}, raw, index)

    if verb == "task":
        sub, _, tail = rest.partition(" ")
        sub = sub.lower()
        if sub == "add":
            if _unterminated_quote(tail):
                return bad("unterminated quoted string")
            if _text_after_quote(tail):
                return bad(EXTRA_QUOTED)
            text = _unquote(tail)
            if not text:
                return bad("task add needs text")
            return Command("task", {"op": "add", "text": text}, raw, index)
        if sub in {"activate", "done"}:
            tid = tail.strip().strip('"')
            if not re.fullmatch(r"[0-9]{1,18}", tid):
                return bad(f"task {sub} needs a numeric ID")
            return Command("task", {"op": sub, "id": int(tid)}, raw, index)
        return bad("task needs add|activate|done")

    return None


# --------------------------------------------------------------- coordinates
# How a model writes X and Y. "pixels": screenshot pixels (the grammar's
# native space). "norm1000": a 0-1000 grid over the screenshot, x then y,
# used by Gemini and Qwen3-VL. Lines in "norm1000" are
# validated on the grid, then converted to the frame's pixels (the whole
# display or the app crop, whichever the frame is) and rewritten, so the
# safety gate, the logs and the client only ever see pixels.
PIXELS, NORM1000 = "pixels", "norm1000"
COORDINATE_SPACES = (PIXELS, NORM1000)
GRID = 1000


def grid_to_px(value: int, size: int) -> int:
    """0-1000 grid -> [0, size - 1] pixels (same rule as Gemini computer use)."""
    v = max(0, min(GRID - 1, value))
    return max(0, min(size - 1, int(v / GRID * size)))


def grid_len_to_px(value: int, size: int) -> int:
    """A width or height on the grid -> pixels, at least 1."""
    return max(1, round(max(0, min(GRID, value)) / GRID * size))


def format_command(cmd: Command) -> str:
    """Canonical line for a pointer command (used after a coordinate change)."""
    if cmd.verb in draw.ALL_DRAW_VERBS:
        return draw.format_line(cmd)
    a = cmd.args
    if cmd.verb in {"move", "double"}:
        return f"{cmd.verb} {a['x']} {a['y']}"
    if cmd.verb == "click":
        tail = f" {a['button']}" + (f" x{a['count']}" if a["count"] > 1 else "")
        return f"click {a['x']} {a['y']}{tail}"
    if cmd.verb == "drag":
        return f"drag {a['x1']} {a['y1']} {a['x2']} {a['y2']}"
    if cmd.verb == "scroll":
        return f"scroll {a['x']} {a['y']} {a['dx']} {a['dy']}"
    if cmd.verb in RECT_VERBS:
        return f"{cmd.verb} {a['x']} {a['y']} {a['w']} {a['h']}"
    if cmd.verb == "point_at":
        return f"point {a['x']} {a['y']}" + (f" {quote(a['label'])}" if a.get("label") else "")
    if cmd.verb == "circle":
        return f"circle {a['x']} {a['y']} {a['r']}"
    if cmd.verb == "arrow":
        return f"arrow {a['x1']} {a['y1']} {a['x2']} {a['y2']}"
    return cmd.raw


def grid_to_frame(cmd: Command, width: int, height: int) -> Parsed:
    """Convert a command written on the 0-1000 grid to frame pixels.

    Points, inspect and highlight sizes are scaled; a circle's radius is
    scaled by the mean of the frame's width and height (the grid stretches
    the two axes differently). Scroll amounts (DX DY) stay as they are, since
    the grammar defines them as an amount to scroll, not a place.
    """
    if cmd.verb in draw.ALL_DRAW_VERBS:
        return draw.to_frame(cmd, width, height)
    if cmd.verb not in COORD_VERBS:
        return cmd
    a = dict(cmd.args)
    for kx, ky in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
        if kx in a:
            a[kx], a[ky] = grid_to_px(a[kx], width), grid_to_px(a[ky], height)
    if cmd.verb in RECT_VERBS:
        a["w"], a["h"] = grid_len_to_px(a["w"], width), grid_len_to_px(a["h"], height)
    if cmd.verb == "circle":
        a["r"] = grid_len_to_px(a["r"], round((width + height) / 2))
    out = Command(cmd.verb, a, cmd.raw, cmd.index, source=cmd.raw)
    out.raw = format_command(out)
    return out


# A reasoning model's thinking, when the reply text carries it between
# THINK_OPEN and THINK_CLOSE instead of a separate reasoning field: a model
# that writes both tags itself (Qwen3 in thinking mode) on a server that does
# not split the thinking out (vLLM started without a reasoning parser, LM
# Studio when reasoning is not separated), or a host that returns the whole
# output. There the model talks to itself: it drafts lines for later turns,
# writes lines it then decides against, and writes done before anything is
# done. None of that is its reply.
# Not covered: a chat template that puts THINK_OPEN in the prompt (DeepSeek
# R1, QwQ-32B). Such a reply starts inside the thinking and carries only
# THINK_CLOSE; its lines have run by the time that tag arrives, so it is read
# as before.
THINK_OPEN, THINK_CLOSE = "<think>", "</think>"
THINK_UNCLOSED = (
    "the reply ended inside this thinking block, so nothing after it ran. Keep the thinking short, "
    f"close it with {THINK_CLOSE}, then write the command lines"
)


@dataclass
class LineParser:
    """Feed streamed text; get complete, validated commands back immediately.

    `width`/`height` are the frame's pixel size. With `space="norm1000"` the
    model's numbers are read on a 0-1000 grid and converted to that size.
    """

    width: int | None = None
    height: int | None = None
    buffer: str = ""
    count: int = 0
    in_fence: bool = False
    thinking: bool = field(default=False, init=False)  # inside a thinking block (THINK_OPEN): not the reply
    prose: list[str] = field(default_factory=list)
    space: str = PIXELS
    elements: Any = None  # the element table shown to the model this turn
    elements_only: bool = False  # coordinates refused too (Linux Background)
    calls: bool = False  # `call SERVER.TOOL {json}` is a command (the brain offers tools this turn)
    displays: dict[int, tuple[int, int]] | None = None  # multi-display: index -> frame (w, h)

    def __post_init__(self) -> None:
        if self.space not in COORDINATE_SPACES:
            raise ValueError(f"unknown coordinate space {self.space!r}; use one of {COORDINATE_SPACES}")
        if self.space == NORM1000 and not (self.width and self.height and self.width > 0 and self.height > 0):
            # Without the frame size, grid points cannot be converted and
            # would reach the client as if they were pixels.
            raise ValueError(f"{NORM1000} needs the frame width and height, got {self.width}x{self.height}")

    def feed(self, chunk: str) -> list[Parsed]:
        self.buffer += chunk
        out: list[Parsed] = []
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            out.extend(self._line(line))
        return out

    def flush(self) -> list[Parsed]:
        line, self.buffer = self.buffer, ""
        out = self._line(line) if line.strip() else []
        if self.thinking:
            # The reply ended inside its thinking (cut off at the output
            # limit, or never closed). Nothing of the block ran; the model is
            # told why, like for any other line it cannot use.
            self.thinking = False
            out.append(Rejected(raw=THINK_OPEN, reason=THINK_UNCLOSED, index=self.count))
            self.count += 1
        return out

    def _line(self, line: str) -> list[Parsed]:
        while self.thinking or line.lstrip().startswith(THINK_OPEN):
            # Thinking is skipped whole: not run, not rejected, not prose.
            # Text after the closing tag on the same line is read as a line.
            end = line.find(THINK_CLOSE)
            self.thinking = end < 0
            if self.thinking:
                return []
            line = line[end + len(THINK_CLOSE) :]
        stripped = line.strip()
        if stripped.startswith("```"):
            self.in_fence = not self.in_fence
            rest = stripped.lstrip("`").strip()
            # ```text  -> language tag, ignore; ```click 1 2``` -> command
            if not rest or re.fullmatch(r"[A-Za-z0-9_-]+", rest) and rest.lower() not in VERBS:
                return []
            line = rest
        display: int | None = None
        dm = re.match(r"^d(\d{1,2})[:\s]+(.+)$", line.strip(), re.I)
        if dm:
            after = dm.group(2)
            first = re.match(r"([A-Za-z_]+)\b", after)
            v = first.group(1).lower() if first else ""
            v = VERB_ALIASES.get(v, v)
            if v in VERBS or v in INK_VERBS:
                display = int(dm.group(1))
                if not self.displays or display not in self.displays or not 1 <= display <= 8:
                    self.count += 1
                    return [
                        Rejected(raw=line.strip(), reason=f"no display {display} in this turn", index=self.count - 1)
                    ]
                line = after
        w: int | None
        h: int | None
        if display is not None:
            assert self.displays is not None  # The display was checked against this turn's geometry above.
            w, h = self.displays[display]
        else:
            w, h = self.width, self.height
        if self.space == NORM1000:
            # Validate on the grid (0..1000 inclusive), then convert.
            p = parse_line(
                line,
                width=GRID + 1,
                height=GRID + 1,
                index=self.count,
                elements=self.elements,
                elements_only=self.elements_only, calls=self.calls,
            )
            if isinstance(p, Command):
                assert w is not None and h is not None  # Required by __post_init__ for NORM1000.
                p = grid_to_frame(p, w, h)
        else:
            p = parse_line(
                line,
                width=w,
                height=h,
                index=self.count,
                elements=self.elements,
                elements_only=self.elements_only, calls=self.calls,
            )
        if isinstance(p, Command) and display is not None:
            p.args["display"] = display
            p.source = f"d{display} {p.as_written}"
        if p is None:
            if stripped:
                self.prose.append(stripped)
            return []
        self.count += 1
        return [p]


def parse_all(
    text: str, *, width: int | None = None, height: int | None = None, space: str = PIXELS, elements=None
) -> list[Parsed]:
    p = LineParser(width=width, height=height, space=space, elements=elements)
    return p.feed(text) + p.flush()


def coordinate_space(provider, override: str | None = None) -> str:
    """The space a planner writes coordinates in: `override` (config) when it
    names a space, else the provider's own `coordinate_space`, else pixels."""
    if override and override != "auto":
        if override not in COORDINATE_SPACES:
            raise ValueError(f"unknown coordinate space {override!r}; use auto or one of {COORDINATE_SPACES}")
        return override
    space = getattr(provider, "coordinate_space", PIXELS)
    return space if space in COORDINATE_SPACES else PIXELS


def model_space(model: str) -> str:
    """Convention by model id, for adapters that serve many vendors' models."""
    model = model.lower()
    # Qwen3-VL, Qwen3.5 and Holo3 (H Company's Qwen3.5 fine-tune, e.g.
    # holo-3.1) point on a 0-1000 grid. Qwen2.5-VL uses pixels.
    name = model.rsplit("/", 1)[-1]
    if re.match(r"(?:qwen3-vl|qwen3\.5|holo-?3(?:\.\d+)?)(?:$|[:-])", name):
        return NORM1000
    return NORM1000 if "gemini" in model else PIXELS
