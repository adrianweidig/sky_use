"""Shared deterministic risk labels for both input paths."""
import re

CRITICAL = {
    "delete": r"\b(delete|remove|erase|destroy|löschen|lösche|entfernen|entferne|papierkorb)\b",
    "pay": r"\b(pay|purchase|buy|checkout|bezahlen|bezahle|kaufen|kaufe|zahlung|bestellen)\b",
    "send": r"\b(send|submit|publish|post|absenden|senden|schicken|veröffentlichen|veröffentliche)\b",
    "system": r"\b(powershell|cmd\.exe|terminal|sudo|bash|regedit|format|shutdown|systemsteuerung)\b",
}
SYSTEM_APPS = {"cmd.exe","powershell.exe","pwsh.exe","windowsterminal.exe",
               "wt.exe","bash.exe","wsl.exe","regedit.exe","taskmgr.exe"}


def category(target="", text="", label="", key="", effect=""):
    result = effect if effect in CRITICAL else None
    for kind, pattern in CRITICAL.items():
        if re.search(pattern, " ".join((target, text, label)), re.I):
            return kind
    # Match the same key the input backend will send, including modifiers and
    # whitespace. In particular "Ctrl + Enter" can submit a form.
    parts = [part.strip().casefold() for part in key.split("+")]
    if parts[-1] in ("enter", "return"):
        return result or "send"
    if parts[-1] in ("delete", "backspace") or (parts[-1] == "z" and "ctrl" in parts[:-1]):
        return result or "delete"
    return result


def plan_warning(plan, *, windows, apply=False):
    """Scan every requested input before dispatch. Do not echo content, even on failure."""
    flagged = []
    for pos, step in enumerate(plan, 1):
        if not isinstance(step,dict):
            return None
        if step.get("action") in ("wait_change", "wait_label"):
            continue
        fields = (step.get("target",""),step.get("text",""),step.get("key",""))
        if not all(isinstance(field,str) for field in fields):
            return None
        effect = category(fields[0],fields[1],key=fields[2])
        if effect:
            flagged.append(dict(step=pos,effect=effect))
    if not flagged:
        return None
    route = ("Einzeln über skydive_pipeline mit interactive_approval bestätigen lassen."
             if windows else "Diesen Schritt der Person überlassen.")
    return dict(error="Plan vor der ersten Eingabe angehalten.", preview_only=not apply,
                preflight=True, steps=[], stopped=True,
                code="confirmation_required" if windows else "manual_action_required",
                source="request",effect=flagged[0]["effect"],critical_steps=flagged,
                requires_user_confirmation=windows, check_effect_before_retry=False,
                next="Keine Eingabe ausgeführt. Schrittzählung beginnt bei 1. "+route)
