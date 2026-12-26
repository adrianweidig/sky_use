"""SkyUse Practice Note for macOS. The note lives only in this window."""
import argparse
import json
import re
import sys

import AppKit as ns
import objc
from Foundation import NSObject


def color(rgb):
    red, green, blue = bytes.fromhex(rgb)
    return ns.NSColor.colorWithSRGBRed_green_blue_alpha_(red / 255, green / 255, blue / 255, 1)


class SkyUsePracticeNote(NSObject, protocols=[objc.protocolNamed("NSTextFieldDelegate"),
                                             objc.protocolNamed("NSWindowDelegate")]):
    @objc.python_method
    def show(self, saved):
        # While typing, the window's field editor holds the uncommitted text.
        editor = self.entry.currentEditor()
        text = str(editor.string() if editor is not None else self.entry.stringValue())
        if saved and not text.strip():
            return
        state = "Saved" if saved else "Draft"
        self.status.setStringValue_(state)
        self.status.setAccessibilityLabel_(state)
        self.status.setTextColor_(color("78ebcf" if saved else "f7f8ff"))
        if self.events:
            print(json.dumps(dict(chars=len(text), saved=saved, match=text == "Launch day")),
                  file=sys.stderr, flush=True)

    def controlTextDidChange_(self, notification):
        self.show(False)

    @objc.IBAction
    def saveNote_(self, sender):
        self.show(True)

    def windowWillClose_(self, notification):
        ns.NSApplication.sharedApplication().terminate_(self)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("position", nargs="?", default="", metavar="+X+Y")
    parser.add_argument("--events", action="store_true", help="Report counts and checks only on stderr.")
    args = parser.parse_args()
    if args.position and not re.fullmatch(r"\+[0-9]{1,5}\+[0-9]{1,5}", args.position):
        parser.error("Use a position such as +40+40.")

    app = ns.NSApplication.sharedApplication()
    app.setActivationPolicy_(ns.NSApplicationActivationPolicyRegular)
    note = SkyUsePracticeNote.alloc().init()
    note.events = args.events
    style = ns.NSWindowStyleMaskTitled | ns.NSWindowStyleMaskClosable | ns.NSWindowStyleMaskMiniaturizable
    window = ns.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        ns.NSMakeRect(0, 0, 600, 480), style, ns.NSBackingStoreBuffered, False)
    window.setTitle_("SkyUse Practice Note")
    window.setRestorable_(False)
    window.setReleasedWhenClosed_(False)
    window.setDelegate_(note)
    window.setAppearance_(ns.NSAppearance.appearanceNamed_(ns.NSAppearanceNameDarkAqua))
    window.setBackgroundColor_(color("090c16"))
    if args.position:
        x, y = map(int, args.position[1:].split("+"))
        window.setFrameTopLeftPoint_(ns.NSMakePoint(x, ns.NSScreen.screens()[0].frame().size.height - y))
    else:
        window.center()

    def put(view, x, y, width, height):
        view.setFrame_(ns.NSMakeRect(x, 480 - y - height, width, height))
        window.contentView().addSubview_(view)
        return view

    def label(text, size, rgb, *frame):
        view = put(ns.NSTextField.labelWithString_(text), *frame)
        view.setAccessibilityLabel_(text)
        view.setFont_(ns.NSFont.boldSystemFontOfSize_(size))
        view.setTextColor_(color(rgb))
        return view

    label("SkyUse", 34, "ff93c4", 44, 32, 300, 48)
    note.status = label("Draft", 26, "f7f8ff", 400, 38, 156, 40)
    note.status.setAlignment_(ns.NSTextAlignmentRight)
    label("Message", 26, "f7f8ff", 44, 140, 512, 40)
    entry = note.entry = put(ns.NSTextField.textFieldWithString_(""), 44, 194, 512, 54)
    entry.setEditable_(True)
    entry.setSelectable_(True)
    entry.cell().setUsesSingleLineMode_(True)
    entry.cell().setScrollable_(True)
    entry.setFont_(ns.NSFont.systemFontOfSize_(27))
    entry.setAccessibilityLabel_("Message")
    entry.setDelegate_(note)
    button = ns.NSButton.buttonWithTitle_target_action_("Save note", note, b"saveNote:")
    button.setBezelStyle_(ns.NSBezelStyleRegularSquare)
    button.setFont_(ns.NSFont.boldSystemFontOfSize_(26))
    put(button, 44, 300, 512, 70)
    hint = label("Closing this window clears your text.", 17, "bac4d9", 44, 392, 512, 40)
    hint.setAlignment_(ns.NSTextAlignmentCenter)
    hint.setFont_(ns.NSFont.systemFontOfSize_(17))
    note.show(False)
    window.setInitialFirstResponder_(entry)
    window.makeKeyAndOrderFront_(None)
    window.makeFirstResponder_(entry)
    app.run()


if __name__ == "__main__":
    with objc.autorelease_pool():
        main()
