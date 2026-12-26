"""Paste local SkyUse settings into the user's chosen MCP client."""
import json
import tkinter as tk
from tkinter import ttk

from skyuse_companion import PY, ROOT
from .mcp_profiles import CLIENTS, launcher, profile
from .studio_i18n import tr
from .studio_picker import center, modal
from .studio_theme import BASE, BLUE, CARD, GREEN, MUTED, WARN, Button


# Display hints only. Studio never resolves or opens client configuration files.
DESTINATIONS = {
    "vscode": ("VS Code", "mcp.json"),
    "cline": ("Cline · VS Code", "cline_mcp_settings.json"),
    "cline-cli": ("Cline CLI 3", "cline_mcp_settings.json"),
    "cursor": ("Cursor", "~/.cursor/mcp.json"),
    "claude": ("Claude Code", ".mcp.json"),
    "gemini": ("Gemini CLI", "~/.gemini/settings.json"),
    "zed": ("Zed", "settings.json"),
    "antigravity": ("Antigravity CLI", "~/.gemini/config/mcp_config.json"),
    "copilot": ("GitHub Copilot CLI", "~/.copilot/mcp-config.json"),
    "opencode": ("OpenCode v2", "~/.config/opencode/opencode.json"),
}


def configuration(client):
    """Derive the destination section from the same object that will be copied."""
    python, script = ROOT / "pipeline-venv" / PY, ROOT / "scripts" / "skytools.py"
    data = profile(client, launcher(python, script))
    section, entry = [], data
    while "skyuse" not in entry:
        key, = entry
        section.append(key)
        entry = entry[key]
    ready = all(p.is_absolute() and p.is_file() for p in (python, script))
    return " › ".join(section), json.dumps(data, indent=2) if ready else None


class AgentDialog:
    def __init__(self, studio):
        self.studio = studio
        t, d = studio.t, studio.d
        title = tr("Agent verbinden", "Connect an agent")
        self.top = top = modal(studio.root, title)
        top.resizable(False, False)
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<Escape>", self.close)
        body = tk.Frame(top, bg=BASE, padx=d(24), pady=d(20))
        body.pack(fill="both", expand=True)
        t.label(body, title, 20, bold=True).pack(anchor="w")
        t.label(body, tr("Wo möchtest du SkyUse nutzen?", "Where do you want to use SkyUse?"),
                13, MUTED).pack(anchor="w", pady=(d(6), d(8)))

        row = tk.Frame(body, bg=BASE, width=d(488), height=d(36))
        row.pack(fill="x")
        style = "SkyUseAgent.TCombobox"
        t.choice_style(row, style)
        self.choice = ttk.Combobox(row, values=[DESTINATIONS[c][0] for c in CLIENTS], style=style,
                                   font=t.f(14), height=len(CLIENTS), state="readonly",
                                   takefocus=True, exportselection=False)
        self.choice.place(relwidth=1, relheight=1)
        self.choice.bind("<<ComboboxSelected>>", self.select)
        self.choice.bind("<MouseWheel>", lambda _: "break")
        self.choice.current(0)

        panel = tk.Frame(body, bg=CARD, padx=d(14), pady=d(12))
        panel.pack(fill="x", pady=d(14))
        self.file = t.label(panel, size=13, color=BLUE, bold=True)
        self.section = t.label(panel, size=13, bold=True)
        for i, (heading, label) in enumerate(((tr("MCP-Datei", "MCP file"), self.file),
                                              (tr("Abschnitt", "Section"), self.section))):
            pad = (d(8) if i else 0, 0)
            t.label(panel, heading, 13, MUTED).grid(row=i, column=0, sticky="w", padx=(0, d(20)), pady=pad)
            label.grid(row=i, column=1, sticky="w", pady=pad)
        t.label(body, tr("Ist die Datei leer, füge die gesamte Konfiguration ein. Sonst ergänze nur „skyuse“ im gezeigten Abschnitt. Behalte andere Einträge bei.",
                         "For an empty file, paste the full configuration. Otherwise add only “skyuse” to the section shown. Keep other entries."),
                13, wraplength=d(488)).pack(anchor="w")
        t.label(body, tr("Speichere die Datei und lade die MCP-Einstellungen neu.",
                         "Save the file and reload the MCP settings."),
                13, wraplength=d(488)).pack(anchor="w", pady=(d(6), d(10)))
        self.note = t.label(body, size=12, color=MUTED, height=2, wraplength=d(488))
        self.note.pack(fill="x")
        buttons = tk.Frame(body, bg=BASE)
        buttons.pack(fill="x", pady=(d(10), 0))
        self.copy = Button(buttons, t, tr("JSON kopieren", "Copy JSON"), self.copy_json, kind="primary")
        self.copy.pack(side="right")
        Button(buttons, t, tr("Schließen"), self.close, kind="link").pack(side="right", padx=d(8))
        self.select()
        center(top, studio.root)
        self.choice.focus_set()

    def select(self, *_):
        index = self.choice.current()
        self.copy.set_enabled(False)
        self.file.configure(text="")
        self.section.configure(text="")
        self.note.configure(text=tr("Richte zuerst SkyUse auf diesem Computer ein.",
                                    "Install SkyUse on this computer first."), fg=WARN)
        if not 0 <= index < len(CLIENTS):
            return None
        client = CLIENTS[index]
        self.file.configure(text=DESTINATIONS[client][1])
        try:
            section, text = configuration(client)
        except (OSError, ValueError):
            return None
        self.section.configure(text=section)
        if text is not None:
            self.note.configure(text=tr("Die JSON enthält lokale Pfade. Teile sie nicht öffentlich.",
                                        "The JSON contains local paths. Keep it private."), fg=MUTED)
            self.copy.set_enabled(True)
        return text

    def copy_json(self):
        text = self.select()  # Recheck the selection and installation before touching the clipboard.
        if not text:
            return
        try:
            self.studio.root.clipboard_clear()
            self.studio.root.clipboard_append(text)
        except tk.TclError:
            self.note.configure(text=tr("Kopieren fehlgeschlagen. Versuche es erneut.",
                                        "Could not copy. Try again."), fg=WARN)
            return
        self.note.configure(text=tr("JSON für {} kopiert.", "Copied JSON for {}.").format(self.choice.get()),
                            fg=GREEN)

    def close(self, *_):
        # Move focus while Studio still owns it. Destroying a focused modal
        # first can leave Tk without a current keyboard target.
        self.top.grab_release()
        if self.studio.agent_button and self.studio.agent_button.winfo_exists():
            self.studio.agent_button.focus_set()
        self.top.destroy()
        return "break"
