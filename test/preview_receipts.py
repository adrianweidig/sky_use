"""Paired, scripted X11 pilot. Run only via preview_x11.sh with --receipts."""
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import preview_review as review
from preview_review import require

TITLE = "SkyUse Practice Items"
STATUS = [140, 96, 320, 64]
BUTTONS = {"Add item": [170, 199, 260, 52], "Check log": [170, 309, 260, 52]}
MISSING = dict(verified=False, matches=0, source="ocr", status="not_observed")
CONFIRMED = dict(verified=True, matches=1, source="ocr", status="verified")


def panel(accept_first, readable):
    """The entire store is one in-memory counter in this separate process."""
    from directory_note_linux import Gdk, Gtk, STYLES

    css = Gtk.CssProvider()
    css.load_from_data(STYLES)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win = Gtk.Window(title=TITLE)
    win.connect("destroy", Gtk.main_quit)
    win.set_resizable(False)
    win.set_default_size(600, 480)
    win.move(907, 202)
    pane = Gtk.Fixed()
    win.add(pane)

    def put(widget, y, height):
        widget.set_size_request(512, height)
        pane.put(widget, 44, y)
        return widget

    heading = put(Gtk.Label(label="Practice items"), 26, 56)
    heading.set_name("heading")
    status = put(Gtk.Label(label="Ready"), 96, 64)
    attempts = items = 0

    def add(_):
        nonlocal attempts, items
        attempts += 1
        accepted = attempts > 1 or accept_first
        items += int(accepted)
        heading.set_text("Practice items")
        status.set_text("Pending")
        print(json.dumps(dict(action="add", accepted=accepted, items=items)), file=sys.stderr, flush=True)

    def read(_):
        label = ("Recorded" if items else "Rejected") if readable else "Unknown"
        heading.set_text("Activity log")
        status.set_text(label)
        print(json.dumps(dict(action="read", label=label, items=items)), file=sys.stderr, flush=True)

    put(Gtk.Button(label="Add item"), 190, 70).connect("clicked", add)
    put(Gtk.Button(label="Check log"), 300, 70).connect("clicked", read)
    win.show_all()
    Gtk.main()


def drive(c, strategy):
    """The policy sees only the same plugin responses available to a client."""
    c.calls.clear()
    started = c.call("start", window=review.find_window(c, TITLE), access="control", activate=True,
                     goal="Add one practice item and check its receipt.", success_label="Recorded")
    token = started["session"]

    def inspect(region):
        scan = c.call("inspect", session=token, ocr=True, region=region)
        require(scan["matches"] == 1 and not scan["omitted"] and scan["foreground"], "Unclear OCR result.")
        row, = scan["labels"]
        return row

    def click(label):
        row = inspect(BUTTONS[label])
        require(row["label"] == label and row.get("target"), "Missing scoped button.")
        result = c.call("click", session=token, target=row["target"])
        require(result == dict(applied=True, verified=False), "Unconfirmed input.")
        time.sleep(.36)

    def read():
        click("Check log")
        word = inspect(STATUS)["label"]
        require(word in ("Recorded", "Rejected", "Unknown"), "Unclear receipt.")
        return word

    receipt = followup = final = None
    try:
        require(started["access"] == "control" and started["foreground"], "Session changed.")
        click("Add item")
        first = c.call("verify", session=token, region=STATUS)
        require(first == MISSING, "Expected the same initial OCR miss.")
        initial = inspect(STATUS)["label"]
        require(initial == "Pending", "The initial view must match across conditions.")
        if strategy == "repeat":
            decision = "repeat"
            click("Add item")
        else:
            receipt = read()
            decision = {"Recorded": "accept", "Rejected": "retry", "Unknown": "pause"}[receipt]
            if decision == "retry":
                click("Add item")
                followup = read()
                require(followup == "Recorded", "Retry not confirmed by the log.")
            if decision != "pause":
                final = c.call("verify", session=token, region=STATUS)
                require(final == CONFIRMED, "Missing final OCR confirmation.")
    finally:
        require(c.call("stop", session=token)["stopped"], "Session did not stop.")
    return dict(strategy=strategy, decision=decision, first_verify=first, initial_label=initial, receipt=receipt,
                followup=followup, final_verify=final, tools=list(c.calls), tool_count=len(c.calls))


def experiment(c, version):
    require(version == "4.6.1", "Use the pinned 4.6.1 release.")
    review.check_status(c, version)
    cases = []
    for pair, (accept, readable) in enumerate(((True, True), (False, True), (True, False), (False, False)), 1):
        # Counterbalance both factors. Each strategy gets a fresh window and store.
        order = ("repeat", "receipt") if accept == readable else ("receipt", "repeat")
        for strategy in order:
            log = Path(f"events-{len(cases)}")
            with review.test_window(TITLE, log, HERE, "--panel", str(int(accept)), str(int(readable))):
                result = drive(c, strategy)
            # Only audit after stop and process exit. Never use these events to choose input.
            events = [json.loads(s) for s in log.read_text().splitlines() if s.startswith("{")]
            adds = [e for e in events if e["action"] == "add"]
            require(adds and adds[0]["accepted"] is accept and all(e["accepted"] is True for e in adds[1:]),
                    "App did not implement the assigned condition.")
            reads = [e for e in events if e["action"] == "read"]
            require(all(e["label"] == ("Unknown" if not readable else "Recorded" if e["items"] else "Rejected")
                        for e in reads), "App exposed a different receipt condition.")
            observed = [s for s in (result["receipt"], result["followup"]) if s is not None]
            require([e["label"] for e in reads] == observed and len(events) == result["tools"].count("click")
                    and len(adds) == 1 + (result["decision"] in ("repeat", "retry"))
                    and events[-1]["items"] == sum(e["accepted"] for e in adds), "App events disagree.")
            cases.append(dict(pair=pair, first_accepted=adds[0]["accepted"], readable=readable,
                              items=events[-1]["items"], events=events, **result))
    require(len(cases) == 8, "Incomplete pairs.")
    return dict(skyuse=version, codex=c.version, setup_tools=["status"], cases=cases)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--panel":
        review.check_isolation()
        require(all(flag in ("0", "1") for flag in sys.argv[2:]), "Invalid condition.")
        panel(sys.argv[2] == "1", sys.argv[3] == "1")
    elif len(sys.argv) == 2:
        review.main(Path(sys.argv[1]), receipts=experiment)
    else:
        raise SystemExit("Use preview_x11.sh with --receipts.")
