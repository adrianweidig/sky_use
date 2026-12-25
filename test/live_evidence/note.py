"""Fictional, in-memory note editor for the isolated Studio Live test."""

import json
import os
import time
from pathlib import Path

if os.environ.get("SKYUSE_ISOLATED_XVFB") != "1" or not Path("/.dockerenv").is_file():
    raise SystemExit("Use the disposable offline recorder container.")
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

Gtk.Settings.get_default().set_property("gtk-cursor-blink", False)
css = Gtk.CssProvider()
css.load_from_data(b"""
* { font-family: Inter, sans-serif; font-size: 19px; color: #141839; text-shadow: none; }
window, #sheet { background: #f7f8ff; }
#brand { font-size: 27px; font-weight: 700; color: #191b3c; }
#stamp { background: #e7e8fb; border-radius: 12px; color: #564fb0; font-size: 15px; font-weight: 600; padding: 8px 14px; }
#icon { background: #6160d9; color: #ffffff; font-size: 25px; padding: 7px 10px; font-weight: 800; border-radius: 13px; }
#rule { background: #d7ddef; }
#caption {font-size: 16px; font-weight: 600; color: #676a91;}
#main {font-size: 40px; font-weight: 700; color: #141839;}
#muted {font-size: 18px; font-weight: 500; color: #676b8e;}
#key {font-size: 16px; font-weight: 600; color: #4b5175;}
#box {background: #ffffff; border: 1px solid #d5daeb; border-radius: 18px;}
#folder {font-size: 18px; font-weight: 600; color: #474f78;}
#draft {font-size: 23px; font-weight: 600; color: #44476d; padding: 6px 17px; background: #e9ebf6; border-radius: 12px;}
#saved {font-size: 23px; font-weight: 700; color: #05634c; padding: 6px 17px; background: #d0f9ee; border-radius: 12px;}
entry {background: #ffffff; border: 2px solid #d7dbec; border-radius: 12px; font-size: 25px; font-weight: 600; padding: 10px 19px; color: #151737; box-shadow: none; caret-color: #6a5bf4; }
entry:focus {border: 2px solid #7973ea; box-shadow: 0 0 0 3px #eceafd;}
button {background: #dedffe; border: 1px solid #b1b5f9; border-radius: 13px; box-shadow: none; outline-style: none;}
button label {font-size: 25px; color: #292663; font-weight: 700;}
button:hover {background: #d4d7fe;}
#footer {font-size: 14px; font-weight: 500; color: #6e739c;}
""")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
window = Gtk.Window()
window.set_wmclass("sky-notes", "Sky Notes")
window.set_title("Sky Notes")
window.set_decorated(False)
window.set_resizable(False)
window.set_default_size(620, 804)
window.move(1256, 112)
sheet = Gtk.Fixed()
sheet.set_name("sheet")
sheet.set_size_request(620, 804)
window.add(sheet)


def put(widget, name, x, y, w=-1, h=-1):
    widget.set_name(name)
    widget.set_size_request(w, h)
    sheet.put(widget, x, y)
    return widget


def label(name, text, x, y, w=-1, h=-1, align=0.0):
    widget = Gtk.Label(label=text)
    widget.set_xalign(align)
    return put(widget, name, x, y, w, h)


def area(name, x, y, w, h):
    return put(Gtk.EventBox(), name, x, y, w, h)


label("icon", "N", 37, 30, 50, 48, 0.5)
label("brand", "Sky Notes", 103, 32, 220, 43)
label("stamp", "LOCAL DEMO", 429, 34, 152, 36, 0.5)
area("rule", 37, 107, 544, 1)
label("caption", "WORKSPACE    /    DESIGN", 44, 153)
label("main", "New note", 42, 186)
label("muted", "Give this draft a title and save it locally.", 44, 249)
area("box", 36, 303, 548, 348)
label("key", "Note title", 64, 335)
title = put(Gtk.Entry(), "title", 64, 377, 492, 64)
title.set_placeholder_text("Untitled")
label("folder", "Status", 65, 478, -1, 50)
state = label("draft", "Draft", 420, 478, 136, 50, 0.5)
save = put(Gtk.Button(label="Save note"), "save", 64, 555, 492, 64)
foot = label("footer", "This workspace runs in memory.", 38, 748, 298, 31)


def event(kind, **extra):
    with open(os.environ["SKYUSE_NOTE_LOG"], "a", encoding="utf-8") as f:
        print(json.dumps(dict(event=kind, t=time.monotonic(), **extra)), file=f)


def changed(_):
    state.set_name("draft")
    state.set_text("Draft")
    event("typed", title=title.get_text())


def committed(_):
    if not title.get_text().strip():
        return
    window.record = title.get_text()
    state.set_name("saved")
    state.set_text("Saved")
    foot.set_text("One note saved in memory.")
    event("saved", title=window.record)


title.connect("changed", changed)
save.connect("clicked", committed)
window.connect("destroy", Gtk.main_quit)
window.show_all()
title.grab_focus()


def online():
    event("ready", rect=list(window.get_position()) + list(window.get_size()))
    return False


GLib.timeout_add(320, online)
Gtk.main()
