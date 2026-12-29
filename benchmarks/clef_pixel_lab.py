"""Opt-in live test on a new painted Windows fixture, using installed SkyUse."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply",action="store_true",help="Allow real mouse clicks only in the new lab window")
    parser.add_argument("--out",type=Path,required=True,help="New JSON file. Never overwrites an existing run.")
    args = parser.parse_args()
    require(os.name=="nt" and args.apply,"Requires Windows and explicit --apply. Leave the mouse free.")
    require(args.out.parent.is_dir() and not args.out.exists(),"Choose a new output file.")
    app = Path(os.environ["LOCALAPPDATA"])/"SkyUse"
    sys.path.insert(0,str(app/"scripts"))
    import skytools
    import sky
    from skydive_pipeline.config import Settings
    from skydive_pipeline.clef_vision import binding
    binding(Settings.load())
    require(not any(sky.desktop_access().values()),"Desktop session busy")
    invoke = skytools.invoke
    goal = "Click the blue circle only in the painted lab. Stop on uncertainty."
    step = dict(action="click",via="clef_pixels",region=[48,50,504,110],
                target="Blue circle",effect_region=[70,182,460,34])
    record = dict(version=skytools.VERSION,steps=[],model="Cloudflare/clef-flash")
    fixture = Path(__file__).resolve().parents[1]/"test/clef_pixel_panel.py"
    with tempfile.TemporaryDirectory(prefix="SkyUse-Pixels-") as work:
        lab = Path(work)/"window"
        state = lab/"state.json"
        def data():
            return json.loads(state.read_bytes())
        # The stdlib-only fixture uses the interpreter directly. Windows venv
        # launchers add a child process with a different window owner.
        proc = subprocess.Popen([str(Path(sys.base_prefix)/"pythonw.exe"),"-I","-B",
                                 str(fixture),str(lab),"--interactive"])
        try:
            end = time.monotonic()+4
            while not state.exists() and proc.poll() is None and time.monotonic()<end:
                time.sleep(.025)
            require(state.exists(),"Window unavailable")
            info = data()
            name = f"SkyUse Pixel Lab {proc.pid}"
            require(info["name"]==name and info["window"].endswith("."+str(proc.pid)),"Wrong fixture")
            def open_session(access):
                rows = invoke("skyuse_windows",dict(query=name))["windows"]
                require(len(rows)==1 and rows[0]["app"]=="pythonw.exe" and rows[0]["active"]
                        and rows[0]["window"]==info["window"] and proc.poll() is None,"Wrong foreground")
                out = invoke("skyuse_start",dict(window=info["window"],goal=goal,
                             access=access,activate=access=="control",idle_seconds=30))
                require("session" in out,out.get("error","Session failed"))
                return out["session"]
            def close(session):
                reply = invoke("skyuse_stop",dict(session=session))
                require(reply.get("stopped"),"Check session status")
            reader = open_session("observe")
            try:
                scan = invoke("skyuse_inspect",dict(session=reader,region=step["region"],ocr=False))
                require(scan.get("count")==0 and scan.get("source")=="uia","Unexpected tree")
                record["accessibility_targets"] = scan["count"]
            finally:
                close(reader)
            controller = open_session("control")
            try:
                def run(apply):
                    start = time.perf_counter()
                    response = invoke("skyuse_run",dict(session=controller,plan=[step],apply=apply))
                    duration = round((time.perf_counter()-start)*1000,2)
                    require(not response.get("error"),response.get("error"))
                    action, = response["steps"]
                    require(action["model"]==record["model"] and action["source"]=="pixels"
                            and action["model_input"]=="image" and action["applied"] is apply,"Wrong route")
                    return {**action,"request_ms":duration,"fps":response["stream"]["fps"]}
                preview = run(False)
                require(not data()["events"] and preview["candidates"]==3,"Preview failed")
                record["preview_ms"] = preview["request_ms"]
                for i in range(10):
                    action = run(True)
                    receipt = data()
                    require(len(receipt["events"])==i+1 and not receipt["wrong"]
                            and not receipt["double"] and action["effect_frame"]>action["input_frame"],
                            "Unconfirmed effect. Do not retry.")
                    record["steps"].append({**action,**receipt["events"][-1]})
            finally:
                close(controller)
        finally:
            if lab.is_dir():
                (lab/"stop").touch()
            proc.wait(timeout=4)
        final = data()
        record.update(clicks=len(final["events"]),wrong=final["wrong"],double=final["double"])
        require(record["clicks"]==10 and not record["double"] and not record["wrong"],"Extra event")
        with args.out.open("x",encoding="utf-8") as f:
            json.dump(record,f,indent=2)
            f.write("\n")
        print("Verified",record["clicks"],"single clicks, no wrong button or double click")


if __name__=="__main__":
    main()
