"""Visible, opt-in regression for hotkeys in an unintended edit field on Windows."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"scripts")]
from desktop_panel import TITLE, TRIALS


def exercise(directory):
    from skyuse import Desktop
    events, stop = directory/"events.jsonl", directory/"stop"
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", str(HERE/"desktop_panel.py"),
         "--events", str(events), "--stop", str(stop)], stdout=subprocess.PIPE,
         creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        until = time.monotonic()+12
        while not events.exists() and child.poll() is None and time.monotonic()<until:
            time.sleep(.04)
        if not events.exists() or child.poll() is not None:
            raise RuntimeError("The test panel did not open.")
        # A Windows venv launcher may own the Popen PID. Only the fixture's
        # own PID, obtained on our private stdout pipe, can own the window.
        match=re.fullmatch(re.escape(TITLE)+r" \(PID ([0-9]+)\)",child.stdout.readline().decode("ascii").strip())
        if not match:
            raise RuntimeError("No panel identity receipt.")
        owner=match.group(1)
        def receipts():
            return [json.loads(row)["event"] for row in events.read_text(encoding="utf-8").splitlines()]
        with Desktop() as app:
            windows=app.invoke("skydive_windows", query=TITLE, titles=True)["windows"]
            targets=[x["window"] for x in windows if x["window"].endswith("."+owner)
                     and x["title"]==TITLE and x["app"].lower() in ("python.exe","pythonw.exe")]
            if len(targets)!=1:
                raise RuntimeError("The test panel could not be uniquely identified.")
            token=app.invoke("skydive_start",window=targets[0],activate=True,
                goal="Im Testfeld Steuerbefehle abweisen und nur den Testtext schreiben.")["session"]
            def run(step):
                return app.invoke("skydive_run",session=token,plan=[step],apply=True)
            result=run(dict(action="click",via="uia",target="Eingabe"))
            time.sleep(.14)
            if result.get("error") or receipts()!=["Eingabe"]:
                raise RuntimeError("No focus receipt. Stopping.")
            for step in (dict(action="key",key="p"),dict(action="hold",keys=["q"],duration_ms=80)):
                result=run(step)
                if result.get("code")!="text_field_focused" or result.get("steps") or receipts()!=["Eingabe"]:
                    raise RuntimeError("Unexpected guard outcome: "+str(result.get("error","accepted")))
            result=run(dict(action="type",text=TRIALS[0][-1]))
            time.sleep(.15)
            if result.get("error") or receipts()!=["Eingabe","Text A"]:
                raise RuntimeError("Text did not match exactly. Check focus handling.")
            print("PASS: blocked key and hold, exact typed text confirmed.")
    finally:
        stop.touch()
        child.stdout.close()
        child.wait(timeout=6)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply",action="store_true",required=True,
                   help="Open the lab, focus its edit control and test real input.")
    p.parse_args()
    with tempfile.TemporaryDirectory(prefix="skyuse-focus-") as root:
        exercise(Path(root))
