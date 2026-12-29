"""Parse one explicit Live request. No screen input, lookups, grants or execution."""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from risk import category
from .local_commands import _QUOTED


@dataclass(frozen=True)
class DesktopCommand:
    kind: str
    target: str = field(default="", repr=False)
    recipient: str = field(default="", repr=False)
    subject: str = field(default="", repr=False)
    body: str = field(default="", repr=False)


_OPEN = r"(?:öffne|oeffne|open|starte?|launch|apri|avvia)"
_POLITE_OPEN = re.compile(r"((?:kannst|könntest) du (?:bitte )?)(.+) (öffnen|starten) *[?.!]?", re.I)
_SWITCH = r"(?:wechs(?:le|el|ele) (?:zu(?:m)?|ins)|switch to|focus|passa a(?:lla)?)"
_APP = r"(?:(?:die |the |l['’])?app|(?:das )?programm|(?:the )?application|(?:l['’])?applicazione) "
_FOLDER = r"(?:(?:das|den|meinen|my|the|la) +)?(?:unterordner|ordner|verzeichnis|subfolder|folder|directory|(?:sotto)?cartella) +"
_HOME = {
    "~": "~", "home": "~", "benutzerordner": "~", "home folder": "~", "heimverzeichnis": "~",
    "desktop": "~/Desktop", "schreibtisch": "~/Desktop", "downloads": "~/Downloads",
    "documents": "~/Documents", "dokumente": "~/Documents", "pictures": "~/Pictures",
    "bilder": "~/Pictures", "music": "~/Music", "musik": "~/Music", "videos": "~/Videos",
    "documenti": "~/Documents", "immagini": "~/Pictures", "musica": "~/Music", "scrivania": "~/Desktop",
}
_CHAIN = re.compile(r"[;|`]|&&|\$\(|\b(?:dann|then|danach|anschließend|afterwards|"
                    r"sende(?:n)?|(?:ab|ver)sende(?:n)?|(?:ver)?schick(?:e|en)?|"
                    r"drücke?|press|klicke?|click|lösche?|bestätige?|confirm|bcc|cc|"
                    r"forward|attach|weiterleiten|anhängen|versenden|abschicken|poi|quindi|invia|inoltra|"
                    r"allega|premi|clicca|elimina|conferma|ccn)\b", re.I)
_EXTRA = re.compile(r"(?:\b(?:und|and|please|bitte|e) |[,.:!] +)(?:öffne|oeffne|open|launch|"
                    r"starte?|wechsle|switch|tippe|type|schreibe?|write|run|führe|close|schließe|"
                    r"apri|avvia|chiudi|passa|digita|scrivi|esegui|fai clic)\b", re.I)
_SHELL = re.compile(r"\b(?:cmd|pwsh|shell|wsl|zsh|sh|wscript|cscript|mshta|rundll32|taskmgr|"
                    r"eingabeaufforderung)\b|\.(?:exe|cmd|bat|ps1|lnk|url|vbs|js|com|msi)$", re.I)
_NOT_NAME = re.compile(r"\. | -\S|\b(?:und|and|or|oder|then|dann|folder|ordner|unterordner|subfolder|"
                       r"wenn|if|bildschirm|screen|zwischenablage|clipboard|to|an|mit|with|"
                       r"cartella|sottocartella|appunti di sistema|schermo)\b", re.I)
# Local recognizers can insert a full stop at the dictation pause. Match the
# entire introduction, never a phrase embedded in another instruction.
_TYPE = re.compile(r"(?:gib (?:den )?folgenden text ein|(?:schreibe?|tippe) (?:den )?folgenden text|"
                   r"(?:type|enter) (?:the )?following text|(?:scrivi|digita) il (?:seguente testo|testo seguente))"
                   r"(?: *: *|[.,] +| +)(.+)", re.I)


def _literal(value: str) -> str:
    """Keep punctuation and spacing inside a literal. Never parse its text as another request."""
    quoted = re.fullmatch(_QUOTED + r"[.!]?", value)
    if quoted:
        content = next(s for s in quoted.groups() if s is not None)
        return content if content.strip() else ""
    if (any(c in value for c in '"„“”«»「」') or category(text=value)
            or _CHAIN.search(value) or _EXTRA.search(value)):
        return ""
    return value


def _directory(name: str) -> str:
    # Keep home symbolic. The executor must verify the local directory before opening it.
    if (name.startswith(("//", "\\\\")) or re.search(r'[?*<>|"$%`&;]|:(?![\\/])', name)
            or ":" in name[2:] or _SHELL.search(name) or _CHAIN.search(name) or _EXTRA.search(name)
            or re.search(r"\b(?:und|and|then|dann)\b", name, re.I)):
        return ""
    parts = re.split(r"[\\/]", name)
    if any(p in {".", ".."} or p.endswith((" ", ".")) for p in parts) or "" in parts[1:-1]:
        return ""
    if re.match(r"[a-zA-Z]:[\\/]|/", name):
        return name
    root = _HOME.get(parts[0].casefold())
    return "/".join([root, *parts[1:]]) if root else ""


def _open(value: str) -> DesktopCommand | None:
    item = re.fullmatch(rf"({_OPEN}|{_SWITCH}) +(?:(?:bitte|please),? +)?(.+)", value, re.I)
    if not item:
        return None
    switch = bool(re.fullmatch(_SWITCH, item[1], re.I))
    name = item[2].removesuffix(".").removesuffix("!").strip()
    # A missing comma or a recognition error can turn a question such as
    # "Öffne ich den Rechner" into a plausible verb followed by an app name.
    # Leave an explicitly quoted title alone.
    if re.match(r"(?:ich|du|wir|ihr|nichts|niemand(?:en)?)\b",name,re.I):
        return None
    if switch:
        name = re.sub(r"^(?:(?:dem |das )?fenster|(?:the )?window|finestra) +", "", name, flags=re.I)
        name = re.sub(r"^(?:the )?(.+) window$", r"\1", name, flags=re.I)
    else:
        folder = re.match(_FOLDER, name, re.I)
        if folder:
            name = name[folder.end():].strip()
        else:
            name = re.sub(r"^(?:meine|my|die) +(?=(?:dokumente|documents|bilder|pictures|downloads)\b)",
                          "", name, flags=re.I)
        path = _directory(_literal(name))
        if folder and not path:
            # A spoken subfolder needs an explicit base, never the process working directory.
            child = re.fullmatch(r"([^/\\:]+) in (?:(?:my|meinen) +)?(.+)", name, re.I)
            if child:
                root = _directory(_literal(child[2]))
                leaf = _literal(child[1])
                if root and leaf:
                    path = _directory(root.rstrip("/\\") + "/" + leaf)
        if path:
            return DesktopCommand("open_folder", path)
        if folder:
            return None
        name = re.sub("^" + _APP, "", name, flags=re.I)
    name = _literal(re.sub(r",? +(?:bitte|please)$", "", name, flags=re.I))
    if (not re.fullmatch(r"\w[\w +#().’'–-]{0,159}", name) or _NOT_NAME.search(name)
            or category(name) or _CHAIN.search(name) or _SHELL.search(name)
            or re.search(r"\b(?:nicht|nie|kein\w*|niemals|statt|never|not|instead|don['’]t|non|mai)\b", name, re.I)):
        return None
    return DesktopCommand("switch_window" if switch else "open_app", name)


def app_intent(text, command):
    """Redact the target and any other data before a local choice-only check."""
    if command.kind not in ("open_app", "switch_window") or parse(text) != command:
        return None
    verb = re.match(rf"(?:(?:bitte|please) +)?(?:{_OPEN}|{_SWITCH}) +", text.strip(), re.I)
    if verb:
        return verb[0].strip() + " [APP]"
    polite = _POLITE_OPEN.fullmatch(text.strip())
    if polite:
        return polite[1] + "[APP] " + polite[3] + "?"
    return None


_OUTLOOK = re.compile(rf"{_OPEN} +(?:(?:bitte|please) +)?(?:microsoft +)?outlook"
                      r"(?:[,.] *(?:(?:und|and|dann|then|e) +)?| +(?:und|and|dann|then|e) +)", re.I)
_MAIL = re.compile(
    r"(?:(schreibe?|erstelle?|verfasse?|compose|write|create|draft|öffne|oeffne|open|crea|scrivi|apri) +)?"
    r"(?:(?:mir|bitte|please) +)?(in (?:microsoft )?outlook +)?(?:(?:eine|a|an|una) +|un['’])?(neue? +|new +|nuova +)?"
    r"(?:e[-‑ ]?)?mail\b( in (?:microsoft )?outlook\b)?", re.I)
_TO = re.compile(r" +(?:an|to|a) +([^ ,]+)", re.I)
_ADDRESS = re.compile(r"[a-z0-9_+%-]+(?:\.[a-z0-9_+%-]+)*@"
                      r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.ASCII | re.I)
_FIELD = r"(?:, *| +)(?:(?:und|and|mit|with|con|e) +)?(?:(?:dem|the|il) +)?"
_SUBJECT = re.compile(_FIELD + r"(?:betreff|subject|oggetto)(?: *: *| +)", re.I)
_BODY = re.compile(_FIELD + r"(?:text|inhalt|body|message|testo|messaggio)(?: *: *| +)", re.I)


def _draft(value: str) -> DesktopCommand | None:
    outlook = _OUTLOOK.match(value)
    header = _MAIL.match(value, outlook.end() if outlook else 0)
    if not header or (not header[3] and (header[1] or "").casefold() in {"", "öffne", "oeffne", "open", "apri"}):
        return None
    target = "Outlook" if outlook or header[2] or header[4] else ""
    tail = value[header.end():]
    recipient = subject = body = ""
    address = _TO.match(tail)
    if address:
        recipient = address[1].removesuffix(".")
        if (len(recipient) > 254 or len(recipient.partition("@")[0]) > 64
                or not _ADDRESS.fullmatch(recipient)):
            return None
        tail = tail[address.end():]
    if tail not in {"", ".", "!"}:
        title = _SUBJECT.match(tail)
        message = _BODY.match(tail)
        if title:
            rest = tail[title.end():]
            quoted = re.match(_QUOTED, rest)
            message = _BODY.match(rest, quoted.end()) if quoted else _BODY.search(rest)
            subject = _literal(rest[:message.start() if message else None])
            if not subject or len(subject) > 255 or (not quoted and _SUBJECT.search(subject)):
                return None
        elif not message:
            return None
        if message:
            raw = message.string[message.end():]
            body = _literal(raw)
            if not body or (not re.match(_QUOTED, raw) and (_SUBJECT.search(body) or _BODY.search(body))):
                return None
    return DesktopCommand("draft_mail", target, recipient, subject, body)


def parse(text: str) -> DesktopCommand | None:
    """Only for a directly submitted task or final, wake-gated speech. None defers to the planner."""
    if not isinstance(text, str) or not text.isprintable() or not 1 <= len(text) <= 1024:
        return None
    value = re.sub(r"^(?:bitte|please) +", "", text.strip(), flags=re.I)
    typing = _TYPE.fullmatch(value)
    if typing:
        body = _literal(typing[1])
        return DesktopCommand("type_text", body=body) if body else None
    polite = _POLITE_OPEN.fullmatch(text.strip())
    if polite:
        target = polite[2]
        if re.search(r"\b(?:nicht|nie|kein\w*|wie|warum|ob|ohne|statt|vorher|nachher)\b", target, re.I):
            return None
        command = _open("Open " + target)
        return command if command and command.kind == "open_app" else None
    return _draft(value) or _open(value)
