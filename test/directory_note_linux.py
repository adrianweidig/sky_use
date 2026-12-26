"""SkyUse review fixture for Linux X11. Nothing is written to disk."""
import argparse
import json
import re
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk


STYLES = b"""
window, fixed { background-color: #090c16; }
label { color: #f7f8ff; font: bold 26px 'DejaVu Sans'; }
#heading { color: #ff93c4; font-size: 30px; }
#saved { color: #78ebcf; }
#hint { color: #bac4d9; font: 17px 'DejaVu Sans'; }
entry { color: #f7f8ff; background: #121725; border: 2px solid #52617d;
  font: 27px 'DejaVu Sans'; padding: 0 14px; border-radius: 12px; box-shadow: none; }
entry:focus { border-color: #ff93c4; caret-color: #ffffff; }
button { background: #ff93c4; border: 0; border-radius: 12px; box-shadow: none; }
button label { color: #200d1f; font: bold 27px 'DejaVu Sans'; text-shadow: none; }
button:hover { background: #ffb1d5; }
button:active { background: #ef77ad; }
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("position", nargs="?", default="", metavar="+X+Y")
    parser.add_argument("--events", action="store_true", help="Report counts and checks only on stderr.")
    args = parser.parse_args()
    if args.position and not re.fullmatch(r"\+[0-9]{1,5}\+[0-9]{1,5}", args.position):
        parser.error("Use a position such as +40+40.")
    css = Gtk.CssProvider()
    css.load_from_data(STYLES)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win = Gtk.Window(title="SkyUse Practice Note")
    win.connect("destroy", Gtk.main_quit)
    win.set_resizable(False)
    win.set_default_size(600, 480)
    if args.position:
        win.move(*map(int, args.position[1:].split("+")))
    pane = Gtk.Fixed()
    win.add(pane)

    def put(widget, x, y, width, height, name=None):
        if name:
            widget.set_name(name)
        widget.set_size_request(width, height)
        pane.put(widget, x, y)
        return widget

    put(Gtk.Label(label="Practice note", xalign=0), 44, 32, 340, 48, "heading")
    state = put(Gtk.Label(label="Draft", xalign=1), 400, 32, 156, 48)
    put(Gtk.Label(label="Message", xalign=0), 44, 140, 512, 40)
    field = put(Gtk.Entry(), 44, 194, 512, 74)
    field.get_accessible().set_name("Message")
    button = put(Gtk.Button(label="Save note"), 44, 300, 512, 70)
    put(Gtk.Label(label="Closing this window clears your text."), 44, 392, 512, 40, "hint")

    def change(saved):
        text = field.get_text()
        state.set_text("Saved" if saved else "Draft")
        state.set_name("saved" if saved else "draft")
        if args.events:
            print(json.dumps(dict(chars=len(text), match=text == "Launch day", saved=saved)),
                  file=sys.stderr, flush=True)

    field.connect("changed", lambda _: change(False))
    button.connect("clicked", lambda _: change(True) if field.get_text().strip() else None)
    change(False)
    win.show_all()
    win.set_focus(field)
    Gtk.main()


if __name__ == "__main__":
    main()
