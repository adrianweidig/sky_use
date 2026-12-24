"""Visible, offline practice surface for real window, pointer and typing tests.

It never controls the desktop. Launch in an interactive session and use the
window ID shown by 'skyuse windows "SkyUse practice"'. The console reports
counts and a boolean without printing keystrokes or writing files.
"""
import ctypes
import json
import os
import sys
import time
import tkinter as tk


def main():
    if sys.platform == "win32":
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    root = tk.Tk()
    root.title(f"SkyUse practice {os.getpid()}")
    root.geometry("780x490+405+275")
    root.resizable(False, False)
    face = "Segoe UI" if sys.platform == "win32" else "Helvetica"
    surface = tk.Canvas(root, bg="#f8fafc", width=780, height=490, highlightthickness=0)
    surface.pack()
    ink, gray = "#182341", "#566686"
    stats = dict(clicks=0, field_open=False, finished=False)
    started = time.monotonic()

    def title(label):
        surface.create_text(390, 85, text=label, font=(face, -44, "bold"), fill=ink)

    def done():
        stats["finished"] = True
        surface.delete("all")
        title("CONFIRMED")
        surface.create_text(390, 228, text="Practice complete", fill=gray, font=(face, -32))
        emit()
        root.after(35000, root.destroy)

    def result(*_):
        if code.get() == "ALOE" and not stats["finished"]:
            root.after_idle(done)

    def emit():
        print(json.dumps({**stats, "elapsed_ms": round((time.monotonic()-started)*1000,1)}), flush=True)

    def click(event):
        stats["clicks"] += 1
        if not stats["field_open"] and 220 <= event.x < 560 and 170 <= event.y < 296:
            stats["field_open"] = True
            surface.delete("all")
            title("Reference")
            entry = tk.Entry(root, font=(face, -42), fg=ink, textvariable=code, insertontime=0,
                             bg="white", bd=1, highlightthickness=3, highlightcolor="#078a7c", justify="center")
            surface.create_window(390, 226, window=entry, width=480, height=95)
            entry.focus_set()
        emit()

    title("Workspace")
    surface.create_rectangle(220, 170, 559, 295, fill="#097e73", outline="")
    surface.create_text(390, 232, text="Begin", fill="white", font=(face, -40, "bold"))
    code = tk.StringVar()
    code.trace_add("write", result)
    root.bind("<ButtonPress-1>", click)
    root.bind("<Escape>", lambda *_: root.destroy())
    root.after(180_000,root.destroy)
    root.after(350, lambda: print("ready", os.getpid(), flush=True))
    root.mainloop()
    emit()


if __name__ == "__main__":
    main()
