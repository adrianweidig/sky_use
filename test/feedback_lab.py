"""One counterbalanced live test of the two SkyUse visual paths. No model or game required."""
import argparse
import json
import os
import platform
from pathlib import Path
import statistics
import subprocess as sp
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from desktop_sk import measure

WINDOWS = sys.platform == "win32"
FLAGS = getattr(sp, "CREATE_NO_WINDOW", 0)
ISOLATED = (sys.platform == "linux" and os.getenv("SKYUSE_ISOLATED_XVFB") == "1"
            and Path("/.dockerenv").is_file())


def trial(root, first, *, guard=False, settle=False, desktop=False):
    events, stop, out = (root / f"{stem}-{first}" for stem in ("events","stop","out"))
    child = [sys.executable,"-I","-B","-X","utf8"]
    # The Windows venv launcher creates a child with a different PID. The Tk
    # fixture only needs the standard library, so bind it to the real process.
    python = sys._base_executable if WINDOWS else sys.executable
    extra = ["--guard"] if guard else ["--settle"] if settle else []
    fixture=HERE/("desktop_panel.py" if desktop else "visual_panel.py")
    with sp.Popen([python,*child[1:],str(fixture),"--events",str(events),"--stop",str(stop),*extra],
                   creationflags=FLAGS) as panel:
        try:
            until = time.perf_counter()+6
            while not events.exists():
                if panel.poll() is not None or time.perf_counter()>=until:
                    raise RuntimeError("Neutral panel did not open.")
                time.sleep(.02)
            with sp.Popen([*child,str(HERE.parent/"scripts/skytools.py")],stdin=sp.PIPE,stdout=sp.PIPE,
                          creationflags=FLAGS) as proc:
                try:
                    measure(proc,panel.pid,[1,2] if desktop else [1],events,out,
                            visual=not desktop,feedback_first=first,guard=guard,settle=settle)
                finally:
                    proc.stdin.close()
        finally:
            stop.touch()
        data=json.loads(out.read_bytes())
        if desktop:
            data["receipts"]=[json.loads(line) for line in events.read_text(encoding="utf-8").splitlines()]
            if len(data["receipts"])!=16 or [x["event"] for x in data["receipts"]]!=[x["event"] for x in data["rows"]]:
                raise RuntimeError("Unexpected final application log.")
        return data


def run(out, *, guard=False, settle=False, desktop=False):
    with tempfile.TemporaryDirectory() as folder:
        if guard or settle or desktop:
            data=trial(Path(folder),None,guard=guard,settle=settle,desktop=desktop)
            data.update(platform=platform.system(),machine=platform.machine(),
                        date_utc=time.strftime("%Y-%m-%d",time.gmtime()),
                        clock=("Separate MCP run and inspect calls in ms, excluding panel log check" if desktop
                               else "Local MCP run call in ms, excluding panel log check"))
            with out.open("x", encoding="utf-8") as file:
                json.dump(data,file,indent=2)
                file.write("\n")
            if not desktop: print(data["rows"])
            return
        runs=[]
        for first in (False,True):
            try:
                runs.append(trial(Path(folder),first))
            except Exception:
                if runs:
                    # Preserve completed measurements without pretending a
                    # partial trial is a valid paired comparison.
                    with out.open("x", encoding="utf-8") as file:
                        json.dump(dict(complete=False,trials=runs),file,indent=2)
                raise
    rows=[row for run in runs for row in run["rows"]]
    if len(rows)!=12 or not all(row["accepted"] and row["changed"] for row in rows):
        raise RuntimeError("Incomplete trial.")
    medians={mode:round(statistics.median(row["cycle_ms"] for row in rows if row["mode"]==mode),4)
             for mode in ("separate","joint")}
    print(medians)
    payload=dict(date_utc=time.strftime("%Y-%m-%d",time.gmtime()),
                 platform=platform.system(),machine=platform.machine(),
                 desktop="Windows" if WINDOWS else "X11 on isolated Xvfb",
                 clock="Sum of MCP calls in ms, excluding model, client image processing and setup",
                 complete=True,trials=runs,median_ms=medians)
    with out.open("x", encoding="utf-8") as file:
        json.dump(payload,file,indent=2)
        file.write("\n")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--apply",action="store_true")
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--guard",action="store_true")
    mode.add_argument("--settle",action="store_true")
    mode.add_argument("--desktop",action="store_true",help="Windows only. Use the same labels and two fixed input strings as the desktop comparison.")
    p.add_argument("--out",type=Path,required=True)
    opt=p.parse_args()
    if not opt.apply or opt.out.exists() or not (WINDOWS or ISOLATED):
        p.error("Use --apply on a free Windows desktop or isolated Xvfb, with a fresh output path.")
    if opt.desktop and not WINDOWS:p.error("The native desktop panel requires Windows.")
    run(opt.out,guard=opt.guard,settle=opt.settle,desktop=opt.desktop)
