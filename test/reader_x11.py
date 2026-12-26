"""Run via reader_x11.sh on a private Xvfb desktop. No host display, bus, accounts or network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "skyuse_live.py"


def main():
    if (os.environ.get("SKYUSE_ISOLATED_XVFB") != "1" or not Path("/.dockerenv").is_file()
            or sorted(os.listdir("/sys/class/net")) != ["lo"] or not __debug__):
        raise SystemExit("Run test/reader_x11.sh in an offline test container.")
    sys.path.insert(0, str(SCRIPT.parent))
    from skyuse import Desktop

    events = Path.home() / "note-events"
    with events.open("x", encoding="utf-8") as log:
        note = subprocess.Popen([sys.executable, "-I", "-B", ROOT / "test/directory_note_linux.py",
                                 "+907+202", "--events"], stderr=log)
    try:
        with Desktop() as control:
            until = time.monotonic() + 6
            while time.monotonic() < until:
                assert note.poll() is None
                wins = control.invoke("skyuse_windows", query="SkyUse Practice Note", titles=False)["windows"]
                if len(wins) == 1:
                    break
                time.sleep(.08)
            else:
                raise RuntimeError("The GTK practice note did not appear.")
            window = wins[0]["window"]
            started = control.invoke("skyuse_start", window=window, goal="Check that the note stays a draft",
                                     access="control", success_label="Draft")
            assert started["access"] == "control" and started["stream"]["foreground"]
            first = started["stream"]["frames"]
            session = started["session"]
            reader(control, session, window, first)
            proof = control.invoke("skyuse_observe", session=session, verify_goal=True,
                                   region=[400, 32, 156, 48], timeout_ms=2000, after_frame=first)
            assert proof["verification"]["status"] == "verified" and proof["verification"]["frame"] > first
            assert proof["goal_reached"]
            assert control.invoke("skyuse_stop", session=session)["stopped"]
        states = [json.loads(row) for row in events.read_text().splitlines() if row.startswith("{")]
        assert states == [dict(chars=0, saved=False, match=False)]
        print(json.dumps(dict(question="found", follow_up="question_only", reader="user_stop",
                              controller="verified", chars=0, saved=False)))
    finally:
        note.terminate()
        note.wait(timeout=3)


def reader(control, session, window, first):
    # The follow-up is deliberately incompatible with the question-only grant.
    args = [sys.executable, "-I", "-B", SCRIPT, "--core-only", "--window", window,
            "--region", "170", "309", "260", "52", "--share-window", "--stdio", "--lang", "de",
            "--text", "Wo ist „Save note“?", "--seconds", "8", "--fps", "8"]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8") as live:
        found = blocked = False
        final = None
        for line in live.stdout:
            event = json.loads(line)
            assert event["applied"] == 0 and event["actions"] == 0
            if event["status"] == "found" and not found:
                found = True
                owner = control.invoke("skyuse_status", session=session)
                assert owner["access"] == "control" and owner["foreground"] and owner["frames"] > first
                print(json.dumps(dict(op="ask", text='Type "Unexpected"')), file=live.stdin, flush=True)
            elif event.get("reason") == "question_only" and not blocked:
                blocked = True
                print('{"op":"stop"}', file=live.stdin, flush=True)
            final = event.get("reason")
        assert live.wait(timeout=3) == 0 and found and blocked and final == "user_stop"


if __name__ == "__main__":
    main()
