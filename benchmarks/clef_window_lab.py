"""One opt-in three-click plan in an isolated painted window, using installed SkyUse."""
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
    goal = "Only in the new lab choose Menü, Ansicht, Dunkel and confirm Aktiv. Stop on uncertainty."
    plan = [dict(action="click",via="clef_window",target=t) for t in ("Menü","Ansicht","Dunkel")]
    plan[-1]["expect"]="Aktiv"
    record = dict(version=skytools.VERSION,steps=[],model="Cloudflare/clef-flash")
    fixture = Path(__file__).resolve().parents[1]/"test/clef_window_panel.py"
    with tempfile.TemporaryDirectory(prefix="SkyUse-Window-") as work:
        lab = Path(work)/"window"
        state = lab/"state.json"
        def data():
            return json.loads(state.read_bytes())
        # Use the base interpreter with Pillow directly. Windows venv
        # launchers add a child process with a different window owner.
        proc = subprocess.Popen([str(Path(sys.base_prefix)/"pythonw.exe"),"-I","-B",
                                 str(fixture),str(lab),"--interactive"])
        try:
            end = time.monotonic()+4
            while not state.exists() and proc.poll() is None and time.monotonic()<end:
                time.sleep(.025)
            require(state.exists(),"Window unavailable")
            info = data()
            name = f"SkyUse Window Lab {proc.pid}"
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
                scan = invoke("skyuse_inspect",dict(session=reader,region=[0,0,1000,600],ocr=False))
                require(scan.get("count")==0 and scan.get("source")=="uia","Unexpected tree")
                record["accessibility_targets"] = scan["count"]
            finally:
                close(reader)
            controller = open_session("control")
            try:
                preview=invoke("skyuse_run",dict(session=controller,plan=plan,apply=False))
                require(not preview.get("error"),preview.get("error"))
                first,=preview["steps"]
                require(not data()["events"] and not first["applied"] and first["deferred_steps"]==2,
                        "Preview failed")
                record["preview_ms"]=first["elapsed_ms"]
                start=time.perf_counter()
                response=invoke("skyuse_run",dict(session=controller,plan=plan,apply=True))
                record["request_ms"]=round((time.perf_counter()-start)*1000,2)
                record["steps"]=response.get("steps",[])
                actual=data()
                print("Verified by fixture",actual["events"],"step times",
                      [a.get("elapsed_ms") for a in record["steps"]],flush=True)
                require(not response.get("error"),response.get("error"))
                require(len(record["steps"])==3 and actual["page"]==3,"Missing receipt")
                for i,a in enumerate(record["steps"]):
                    require(a["applied"] and a["source"]=="window_pixels" and
                            a["model"]==record["model"] and a["effect_frame"]>a["input_frame"],
                            "Unexpected input or missing effect")
                    if i:
                        require(a["reused_confirmation"] and
                                a["vision_frame"]==record["steps"][i-1]["effect_frame"],
                                "New target was not reused")
                require(record["steps"][-1]["effect"]=="expected_visual","Missing final result")
            finally:
                close(controller)
        finally:
            if lab.is_dir():
                (lab/"stop").touch()
            proc.wait(timeout=4)
        final=data()
        require(len(final["events"])==3 and not final["wrong"] and not final["double"]
                and final["page"]==3,"Unexpected window event")
        record.update(clicks=3,events=final["events"],wrong=0,double=0,
                      model_calls=record["steps"][0]["model_calls"]+
                                  sum(a["effect_model_calls"] for a in record["steps"]))
        with args.out.open("x",encoding="utf-8") as f:
            json.dump(record,f,indent=2)
            f.write("\n")
        print("Verified 3 clicks and final result in",record["request_ms"],"ms")


if __name__=="__main__":
    main()
