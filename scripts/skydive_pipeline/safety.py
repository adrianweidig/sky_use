"""Host-enforced policy. Model output can never grant approval."""
import re
import subprocess
import sys

from .types import Action
from risk import CRITICAL, SYSTEM_APPS, category

KEYS = {"enter","tab","shift+tab","escape","left","right","up","down","home","end",
        "pageup","pagedown","backspace","ctrl+a","ctrl+c","ctrl+v","ctrl+f","ctrl+l","ctrl+z"}
SHELL = re.compile(r"(javascript:|data:|file:|\$\(|\`|\r|\n|[\x00-\x1f])", re.I)


class SafetyBlock(RuntimeError):
    pass


class Safety:
    def __init__(self, approve=None):
        self.approve = approve
        self.approved = set()

    def category(self, action: Action, resolved_label=""):
        if action.action == "key" and action.key.casefold() not in KEYS:
            raise SafetyBlock("Tastenkombination ist gesperrt.")
        if action.action == "type" and (not action.target or not action.text or SHELL.search(action.text)):
            raise SafetyBlock("Texteingabe benötigt ein Ziel und darf keinen Befehl enthalten.")
        return category(action.target, action.text, resolved_label,
                        action.key if action.action == "key" else "", action.effect)

    def authorize(self, action: Action):
        effect=self.category(action)
        if effect and self.approve and self.approve(action,effect,action.target) is True:
            self.approved.add((action.model_dump_json(),effect))

    def precheck(self, action: Action, apply=True):
        effect = self.category(action)
        if effect and apply and (action.model_dump_json(), effect) not in self.approved:
            raise SafetyBlock(f"Bestätigung für {effect} erforderlich.")

    def check(self, action: Action, resolved_label="", apply=True):
        effect=self.category(action,resolved_label)
        if effect and apply:
            token=(action.model_dump_json(),effect)
            if token not in self.approved:
                raise SafetyBlock(f"Bestätigung für {effect} erforderlich.")
            self.approved.remove(token)
        return effect

    def context(self, app):
        if app in SYSTEM_APPS:
            raise SafetyBlock("System- und Terminalfenster sind für Pipeline-Eingaben gesperrt.")


# A modal prompt must not hold the input worker indefinitely. Keep the dialog in
# its own process so a timeout closes it, too. No target data on the command line.
_PROMPT_SECONDS = 30
_PROMPT = r"""
import ctypes, sys
message = sys.stdin.buffer.read().decode("utf-8")
# YESNO | ICONWARNING | DEFBUTTON2 (No) | SETFOREGROUND | TOPMOST
flags = 0x04 | 0x30 | 0x100 | 0x10000 | 0x40000
answer = ctypes.windll.user32.MessageBoxW(None, message, "SkyUse", flags)
if answer == 6:  # IDYES
    sys.stdout.buffer.write(b"yes")
"""


def windows_confirmation(action, effect, label):
    message = (f"SkyUse möchte einen kritischen Schritt ausführen.\n\n"
               f"Art: {effect}\nAktion: {action.action}\n"
               f"Ziel: {label or action.target or action.key}\n\n"
               f"Ohne Antwort wird nach {_PROMPT_SECONDS} Sekunden abgebrochen.\nAusführen?")
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-c", _PROMPT],
            input=message.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=_PROMPT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise SafetyBlock("Zeitlimit für die Bestätigung abgelaufen. Keine Freigabe.") from exc
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SafetyBlock("Bestätigungsdialog nicht verfügbar. Keine Freigabe.") from exc
    if result.returncode or result.stdout != b"yes":
        raise SafetyBlock("Schritt nicht bestätigt. Keine Freigabe.")
    return True
