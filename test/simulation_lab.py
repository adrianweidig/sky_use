"""Opt-in integration test of real X11 OCR and clicks, in a disposable display only.

The legacy test uses a fixture callback and a real cancel dialog. --delegated
uses the production permission and routing path, without patching any backend.
"""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
TITLE="Local test points"
RULES=[dict(target="Purchase",context="200 test points",limit=2)]
EVENTS=Path("/tmp/skyuse-simulation-events")
STAGES=("red blue green gold purple black white yellow brown orange silver violet "
        "pink copper coral bronze water stone sand grass cloud wood light night day").split()
LABELS=["Purchase "+item for item in STAGES]
GOAL="Exercise complete"


def panel():
    import tkinter as tk
    root=tk.Tk()
    root.title(TITLE)
    root.geometry("610x410+25+100")
    area=tk.Canvas(root,bg="white",highlightthickness=0)
    area.pack(fill="both",expand=True)
    area.create_text(300,74,text=RULES[0]["context"],font=("DejaVu Sans",27))
    area.create_rectangle(125,149,475,234,width=2)
    delegated="--delegated" in sys.argv
    index=0
    button=area.create_text(300,191,text=LABELS[0] if delegated else RULES[0]["target"],font=("DejaVu Sans",27))
    def clicked(event):
        nonlocal index
        hit=125<event.x<475 and 149<event.y<234
        if delegated and hit:
            index+=1
            area.itemconfigure(button,text=LABELS[index] if index<len(LABELS) else GOAL)
        with EVENTS.open("a") as out:out.write("hit\n" if hit else "miss\n")
    area.bind("<Button-1>",clicked)
    # Tk 8.6 omits the PID property needed for X11 window selection.
    from Xlib import display,Xatom
    root.update()
    d=display.Display()
    try:
        w=d.create_resource_object("window",root.winfo_id()).query_tree().parent
        if w.get_wm_name()!=TITLE or w.get_wm_class()[-1]!="Tk":
            raise RuntimeError(f"Unexpected test window {w.get_wm_name()} {w.get_wm_class()}.")
        w.change_property(d.intern_atom("_NET_WM_PID"),Xatom.CARDINAL,32,[os.getpid()])
        d.sync()
    finally:
        d.close()
    root.after(350,lambda:Path("/tmp/skyuse-simulation-ready").touch())
    root.mainloop()


def cancel_dialog():
    from Xlib import display,X,XK
    from Xlib.ext import xtest
    child=sp.Popen([sys.executable,"-I","-B",str(ROOT/"scripts/skydive_pipeline/simulation_ui.py")],
                   stdin=sp.PIPE,stdout=sp.PIPE)
    d=display.Display()
    try:
        child.stdin.write(json.dumps(dict(items=RULES,app="LocalFixture",window="1.2")).encode())
        child.stdin.close()
        until=time.monotonic()+4
        while time.monotonic()<until:
            focus=d.get_input_focus().focus
            if hasattr(focus,"get_wm_name") and "SkyUse" in (focus.get_wm_name() or ""):
                key=d.keysym_to_keycode(XK.string_to_keysym("Escape"))
                xtest.fake_input(d,X.KeyPress,key)
                xtest.fake_input(d,X.KeyRelease,key)
                d.sync()
                break
            time.sleep(.04)
        assert child.wait(3)==0 and not child.stdout.read(),"Escape must deny the local request."
    finally:
        if child.poll() is None:child.terminate()
        child.wait(2)
        d.close()


def exercise():
    sys.path.insert(0,str(ROOT/"scripts"))
    from skyportable import Desktop
    from skydive_pipeline import simulation
    delegated="--delegated" in sys.argv
    dialog=not delegated and "--clicks-only" not in sys.argv
    if dialog:cancel_dialog()
    if EVENTS.exists() or Path("/tmp/skyuse-simulation-ready").exists():
        raise RuntimeError("Start a fresh container.")
    app=sp.Popen([sys.executable,"-I","-B",__file__,"--panel"]+(["--delegated"] if delegated else []))
    try:
        until=time.monotonic()+4
        while not Path("/tmp/skyuse-simulation-ready").exists():
            assert app.poll() is None and time.monotonic()<until
            time.sleep(.04)
        with Desktop() as d:
            window,=d.invoke("skydive_windows",query=TITLE)["windows"]
            assert window["window"].endswith("."+str(app.pid)) and window["app"]=="Tk",window
            if delegated:
                info=d.invoke("skydive_start",window=window["window"],activate=True,goal="Complete the exercise",
                              success_label=GOAL,task_permissions=dict(scope="local_simulation",app="Tk",effects=["pay"]))
                assert info["stream"]["task_permissions"]["remaining"] is None
                plan=[dict(action="click",via="ocr",target=name,context=RULES[0]["context"])
                      for name in reversed(LABELS)]
                start=time.monotonic()
                result=d.invoke("skydive_run",session=info["session"],apply=True,route_by_label=True,
                                plan=plan,goal_region=[25,15,554,250])
                elapsed=time.monotonic()-start
                if not result.get("goal_reached"):
                    print(json.dumps({k:v if k!="steps" else len(v) for k,v in result.items()}))
                    print(d.invoke("skydive_inspect",session=info["session"],region=[25,15,554,250],ocr=True)["targets"])
                    raise AssertionError("Exercise did not reach goal")
                assert not result["stream"]["task_permissions"]["active"]
                assert all(x["task_click"] for x in result["steps"])
                assert [x["route_choice"] for x in result["steps"]]==list(range(len(plan),0,-1))
                d.invoke("skydive_stop",session=info["session"])
                hits=EVENTS.read_text().splitlines()
                assert hits==["hit"]*len(plan),hits
                print(json.dumps(dict(receipts=len(hits),goal_verified=True,consent="client task",
                                      seconds=round(elapsed,3),ocr="real",external_network=False)))
                return
            def fixture_only(name,token,rules):
                return (name,token,rules)==("Tk",window["window"],RULES) and app.poll() is None
            with patch.object(simulation,"local_confirmation",side_effect=fixture_only) as ask:
                info=d.invoke("skydive_start",window=window["window"],activate=True,
                              goal="Verify test clicks",simulation_rules=RULES)
                ask.assert_called_once()
            assert info["stream"]["simulation"]["remaining"]==2
            def run(**kw):
                return d.invoke("skydive_run",session=info["session"],apply=True,**kw)
            def step():
                results=d.invoke("skydive_inspect",session=info["session"],region=[25,15,554,250],ocr=True)
                targets={t["label"]:t for t in results["targets"]}
                assert set(targets)=={"200 test points","Purchase"},targets
                return dict(action="click",via="ocr",anchor=targets["Purchase"]["anchor"],target="Purchase")
            for n in (1,2):
                plan=[step()]
                assert run(plan=plan)["preflight"]
                data=run(plan=plan,simulation_click=True)
                assert data["steps"][0]["simulation_click"],data
                assert data["stream"]["simulation"]["remaining"]==2-n
                try:run(plan=plan,simulation_click=True)
                except ValueError:pass
                else:raise AssertionError("Replayed test permission")
            d.invoke("skydive_stop",session=info["session"])
        hits=EVENTS.read_text().splitlines()
        assert hits==["hit","hit"],hits
        print(json.dumps(dict(receipts=hits,blocked_replays=2,consent="fixture callback",
                              local_escape="denied" if dialog else "not run",ocr="real",external_network=False)))
    finally:
        app.terminate()
        app.wait(3)


if __name__=="__main__":
    if not (sys.platform=="linux" and os.getenv("SKYUSE_ISOLATED_XVFB")=="1"
            and Path("/.dockerenv").is_file() and os.environ.get("DISPLAY","").startswith(":")):
        raise SystemExit("Use only inside a dedicated, isolated Xvfb container.")
    if "--panel" in sys.argv:panel()
    else:exercise()
