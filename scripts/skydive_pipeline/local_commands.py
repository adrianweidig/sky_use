"""Fully specified, local-only commands for a single authorized window crop."""
import re

# No unconstrained prose, URL execution, substitution or splitting of quoted values.
# An incomplete sequence is refused as a whole before starting a desktop session.
_COMMAND = re.compile(
    r'(?P<verb>click|klicke?(?: auf)?|wait for|warte auf|tippe|schreibe|type|press|drücke)'
    r'[ \t]+(?:"([^"\r\n]+)"|„([^“\r\n]+)“|“([^”\r\n]+)”)'
    r'[ \t]*(?:\.(?:[ \t\r\n]+|$)|\r?\n[ \t\r\n]*|$)', re.I,
)
_KEY = {"strg": "ctrl", "steuerung": "ctrl", "umschalt": "shift", "eingabe": "enter",
        "leertaste": "space", "tabulator": "tab", "rücktaste": "backspace",
        "oben": "up", "unten": "down", "links": "left", "rechts": "right"}


def parse(text, region):
    """Match only explicit commands. An unmatched first line belongs to Freefall."""
    value, steps, pos = text.strip(), [], 0
    while pos < len(value):
        item = _COMMAND.match(value, pos)
        if item is None:
            if (steps or "\n" in value or "\r" in value
                    or re.match(r'^(?:type|press)\s+["„“]', value, re.I)):
                raise ValueError("invalid_local_sequence")
            return None
        pos = item.end()
        verb = item["verb"].lower()
        body = next(part for part in item.groups()[1:] if part is not None)
        if not body.strip() or not body.isprintable():
            raise ValueError("invalid_local_sequence")
        if verb in ("type", "tippe", "schreibe"):
            step = dict(action="type", text=body)
        elif verb in ("press", "drücke"):
            keys = [k.strip().lower() for k in body.split("+")]
            if not all(re.fullmatch("[a-z0-9äöüß]{1,16}", k) for k in keys):
                raise ValueError("invalid_local_sequence")
            step = dict(action="key", key="+".join(_KEY.get(k,k) for k in keys))
        else:
            if len(body) > 200:
                raise ValueError("invalid_local_sequence")
            wait = verb in ("wait for", "warte auf")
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
