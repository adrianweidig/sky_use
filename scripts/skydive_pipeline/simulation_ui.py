"""Local, opt-in and default-deny approval for narrowly scoped test clicks."""
import json
import sys


def main():
    import tkinter as tk
    from tkinter import ttk
    data = json.loads(sys.stdin.buffer.read(8192))
    root = tk.Tk()
    root.title("SkyUse   ·   Lokale Testfreigabe")
    root.resizable(False,False)
    box = ttk.Frame(root,padding=24)
    box.grid()
    def line(text, **kw):
        ttk.Label(box,text=text,justify="left",wraplength=640,**kw).pack(anchor="w",pady=4)
    line("Nur für eine isolierte Simulation",font=("TkDefaultFont",15,"bold"))
    line(f"Anwendung  ·  {data['app']}       Fenster  ·  {data['window']}")
    line("Jeder Klick verlangt beide Texte im selben Fensterausschnitt. Gültig für diese Sitzung. Esc beendet die Sitzung.")
    ttk.Separator(box).pack(fill="x",pady=10)
    for rule in data["items"]:
        count = f"{rule['limit']} ×" if "limit" in rule else "Ohne Mengenlimit"
        line(f"{count}    „{rule['target']}“    mit    „{rule['context']}“")
    ttk.Separator(box).pack(fill="x",pady=10)
    line("Texte stammen aus der Anfrage. SkyUse kann echte Kosten oder externe Folgen nicht zuverlässig erkennen. Bei Unsicherheit ablehnen.")
    agreed = tk.BooleanVar(value=False)
    accept = False
    def allow():
        nonlocal accept
        if agreed.get():
            accept=True
            root.destroy()
    def changed():
        yes.configure(state="normal" if agreed.get() else "disabled")
    ttk.Checkbutton(box,text="Ich bestätige einen isolierten Test ohne reale Käufe, Nachrichten oder Datenverluste.",
                    variable=agreed,command=changed).pack(anchor="w",pady=12)
    buttons = ttk.Frame(box)
    buttons.pack(fill="x")
    no = ttk.Button(buttons,text="Ablehnen",command=root.destroy)
    no.pack(side="left")
    yes = ttk.Button(buttons,text="Diese Testklicks freigeben",state="disabled",command=allow)
    yes.pack(side="right")
    no.focus_set()
    root.bind("<Escape>",lambda event:root.destroy())
    root.protocol("WM_DELETE_WINDOW",root.destroy)
    root.after(90_000,root.destroy)
    root.mainloop()
    if accept:
        sys.stdout.buffer.write(b"approved")


if __name__=="__main__":
    main()
