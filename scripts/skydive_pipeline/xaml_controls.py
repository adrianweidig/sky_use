"""Read accessible names from plain WinUI XAML and compare one SkyUse UIA scan.

No XAML object activation, live lookup, text values, clicks or target coordinates.
"""
from collections import Counter
from dataclasses import dataclass
import re
import xml.etree.ElementTree as ET

from .targets import controls

_PRESENTATION = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
_NAME = "{http://schemas.microsoft.com/winfx/2006/xaml}Name"
_ROLES = {_PRESENTATION + "Button": "button", _PRESENTATION + "TextBox": "field",
          _PRESENTATION + "ComboBox": "combobox"}
_ALIASES = {"input": "field", "combo": "combobox"}


@dataclass(frozen=True)
class Control:
    name: str
    role: str
    label: str


def catalog(xaml: bytes) -> tuple[Control, ...]:
    """One trusted, UTF-8 packaged surface. Only literal accessible names qualify."""
    if (type(xaml) is not bytes or len(xaml) > 1024 * 1024 or b"\0" in xaml
            or re.search(rb"<!\s*(DOCTYPE|ENTITY)", xaml, re.IGNORECASE)):
        raise ValueError("unsupported_xaml")
    try:
        root = ET.fromstring(xaml.decode("utf-8-sig"))
    except (UnicodeError, ET.ParseError):
        raise ValueError("invalid_xaml") from None
    result = []
    for node in root.iter():
        role = _ROLES.get(node.tag)
        label = node.get("AutomationProperties.Name", "").strip()
        name = node.get(_NAME, node.get("Name", ""))
        if node.get("Name", name) != name:
            raise ValueError("ambiguous_xaml_name")
        if (role and label and not label.startswith("{") and label.isprintable()
                and re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,127}", name)):
            result.append(Control(name, role, label))
    return tuple(result)


def _key(role, label):
    return _ALIASES.get(role, role), " ".join(label.casefold().split())


def observed_names(surface: tuple[Control, ...], scan: dict) -> tuple[str, ...]:
    """Return unique XAML names, never a permission or a click target.

    The caller scopes a complete UIA scan to the same surface. An omitted name
    means no unique match, not necessarily absence. Templates may repeat.
    """
    static = Counter(_key(c.role, c.label) for c in surface)
    names = Counter(c.name for c in surface)
    observed = Counter(_key(item.get("role"), item["label"]) for item in controls(scan))
    matches = []
    for control in surface:
        key = _key(control.role, control.label)
        if names[control.name] == 1 and static[key] == observed[key] == 1:
            matches.append(control.name)
    return tuple(matches)
