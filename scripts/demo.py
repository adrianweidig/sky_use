"""Self-contained local moving target, icon and label test. Only this process's child window is used."""
import ctypes as C
from ctypes import wintypes as W
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

U=C.WinDLL("user32")
U.GetForegroundWindow.restype=W.HWND
U.GetAncestor.restype=W.HWND
U.GetAncestor.argtypes=[W.HWND,W.UINT]
U.SetForegroundWindow.argtypes=[W.HWND]
U.SetThreadDpiAwarenessContext(C.c_void_p(-4))


def surface(quick=False):
    import tkinter as tk
    from queue import SimpleQueue
    from threading import Thread
    root=tk.Tk()
    root.title("SkyUse  ·  Testfeld")
    root.configure(background="#0d192a")
    root.geometry("860x480+180+160")
    root.resizable(False,False)
    board=tk.Canvas(root,width=860,height=480,bg="#0d192a",highlightthickness=0)
    board.pack(fill="both",expand=True)
    def label(x,y,s,size=14,ink="#f0f8ff"):
        return board.create_text(x,y,text=s,font=("Segoe UI",-size,"bold"),fill=ink,anchor="w")
    label(32,34,"SKYUSE",18,"#89bfff")
    label(32,80,"1   Grün verfolgen und klicken" if quick else "Livebewegung",24)
    label(594,35,"Esc beendet die Steuerung",15,"#bed1e4")
    for pos in (123,195):
        board.create_rectangle(30,pos,830,pos+60,fill="#162d47",outline="")
    ball=board.create_oval(0,0,44,44,fill="#00dc91",outline="")
    other=board.create_oval(0,0,44,44,fill="#fd487a",outline="")
    board.create_rectangle(30,280,408,412,fill="#1b3453",outline="")
    board.create_rectangle(430,280,830,412,fill="#1b3453",outline="")
    coords=[]
    for i in range(10):
        theta=math.pi*(i/5-.5)
        r=50 if i%2==0 else 21
        coords += [218+math.cos(theta)*r,346+math.sin(theta)*r]
    if quick:
        board.create_oval(178,306,258,386,fill="#ffcc47",outline="")
        label(466,332,"2   Gelben Kreis anklicken",21)
        label(466,371,"Die Spur zeigt die echte Mausbewegung.",15,"#bed1e4")
    else:
        board.create_polygon(coords,fill="#ffcc47",outline="")
        board.create_polygon([596,301,681,345,596,390],fill="#74bbff",outline="")
    msg=label(32,447,"Bereit",18,"#a4c2dd")
    hits={"click":0,"star":0,"other":0,"moves":0,"times":[]}
    begin=time.perf_counter()
    trail=[]
    def marker(x,y,number,ok):
        ink="#9dffda" if ok else "#ff6d82"
        ring=board.create_oval(x-26,y-26,x+26,y+26,outline=ink,width=4)
        label(x+45,y-12,"Klick "+str(number),16,ink)
        def grow(i):
            radius=26+2*i
            board.coords(ring,x-radius,y-radius,x+radius,y+radius)
            if i<12:root.after(22,grow,i+1)
        grow(1)
    def click(evt):
        if abs(evt.x-218)<52 and abs(evt.y-346)<50:
            hits["star"]+=1
        elif abs(evt.y-153)<23 and board.coords(ball)[0]<=evt.x<=board.coords(ball)[2]:
            hits["click"]+=1
        else:hits["other"]+=1
        hits["times"].append(time.perf_counter()*1000)
        marker(evt.x,evt.y,len(hits["times"]),hits["other"]==0)
        board.itemconfigure(msg,text=f'Treffer   {hits["click"]+hits["star"]}     ·     Daneben   {hits["other"]}')
    board.bind("<Button-1>",click)
    def moved(evt):
        if trail:
            ax,ay=trail[-1][:2]
            mark=board.create_line(ax,ay,evt.x,evt.y,fill="#f0fcff",width=2,dash=(4,4))
            board.tag_lower(mark,ball)
            root.after(760,board.delete,mark)
        trace=board.create_oval(evt.x-3,evt.y-3,evt.x+3,evt.y+3,fill="#b9f1ff",outline="")
        board.tag_lower(trace,ball)
        root.after(640,board.delete,trace)
        trail[:]=[(evt.x,evt.y)]
        if abs(evt.y-153)<24 and board.coords(ball)[0]-10<=evt.x<=board.coords(ball)[2]+10:
            hits["moves"]+=1
    board.bind("<Motion>",moved)
    root.update()
    hwnd=U.GetAncestor(root.winfo_id(),2)
    U.CreateWindowExW.restype=W.HWND
    for i,text in enumerate([] if quick else ["Auswahl","Weiter"]):
        U.CreateWindowExW(0,"BUTTON",text,0x50010000,525+156*i,60,144,42,board.winfo_id(),100+i,0,0)
    U.SetForegroundWindow(hwnd)
    root.update()
    print(f"{hwnd}.{os.getpid()}",flush=True)
    commands=SimpleQueue()
    def listener():
        for line in sys.stdin:
            commands.put(line.strip())
        commands.put("close")
    Thread(target=listener,daemon=True).start()
    def draw():
        elapsed=time.perf_counter()-begin
        x=430+330*math.sin(elapsed*(1.34 if quick else 1.6))
        board.coords(ball,x-22,131,x+22,175)
        board.coords(other,860-x-22,203,860-x+22,247)
        while not commands.empty():
            cmd=commands.get()
            if cmd=="close":
                root.destroy()
                return
            if cmd=="score":print(json.dumps(hits),flush=True)
        if elapsed>90:root.destroy()
        else:root.after(10,draw)
    timer=C.WinDLL("winmm")
    timer.timeBeginPeriod(1)
    draw()
    try:root.mainloop()
    finally:timer.timeEndPeriod(1)


def demo(apply,quick=False):
    from engine import status, run, native, ensure, observe, describe, notice
    from sky import Session
    ensure(native("desktop")["desktop"]=="interactive","Demo benötigt einen entsperrten Windows-Desktop.")
    profile=None if quick else status()
    pt=W.POINT()
    U.GetCursorPos(C.byref(pt))
    previous=U.GetForegroundWindow()
    child=None
    s=Session()
    safe_restore=False
    try:
        # Reserve before creating the window, so a busy session never loses focus.
        s.reserve()
        python=Path(__file__).resolve().parents[1]/"pipeline-venv"/"Scripts"/"python.exe"
        exe=(str(python) if python.exists() else sys.executable) if quick else sys._base_executable
        child=subprocess.Popen([exe,"-I","-B",str(Path(__file__).resolve())]+(["--showcase"] if quick else []),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
        window=child.stdout.readline().strip()
        ensure(window.endswith("."+str(child.pid)), "Eigenes Testfenster nicht verfügbar.")
        time.sleep(.28)
        streaming=not quick
        start=s.open(window,apply,continuous=streaming,goal="Im eigenen Testfeld das grüne und gelbe Ziel treffen")
        def action(step):
            r=run([step],apply)
            if r.get("error"):return {"error":r["error"]}
            return r["steps"][0]
        if quick:
            # Both targets are contained in this process's child. No external selection or model startup.
            from skydive_pipeline.showcase import GREEN,GOLD,geometry
            parts=geometry(start["bounds"][2])
            first=dict(via="color",colors={"grün":GREEN},target="grün",region=parts["first"],tolerance=9)
            second=dict(via="color",colors={"gelb":GOLD},target="gelb",region=parts["second"],tolerance=9)
            plan=[dict(action="click",follow_ms=2520,**first),
                  dict(action="move",wait_ms=520,**second),
                  dict(action="click",wait_ms=520,**second)]
            child.stdin.write("go\n")
            child.stdin.flush()
            result=run(plan,apply)
            ensure("error" not in result,result.get("error","Demo angehalten."))
            time.sleep(.14)
            child.stdin.write("score\n")
            child.stdin.flush()
            score=json.loads(child.stdout.readline())
            actual=score["click"]+score["star"]
            out=dict(mode="native",scope="test_window",applied=apply,
                     clicks=actual,misses=score["other"],moves=score["moves"],
                     frames=result["stream"]["frames"],samples=result["steps"][0]["samples"],
                     capture_border=start["capture_border"],indicator=start["indicator"])
            if apply and (score["click"]!=1 or score["star"]!=1 or score["other"] or not score["moves"]):
                out["error"]="Treffer unvollständig. Keine automatische Wiederholung."
            if not out.get("error"):notice("done")
            s.stopped.wait(1.6)
            if apply:
                cursor=W.POINT()
                x,y=result["steps"][-1]["point"]
                left,top=start["bounds"][:2]
                safe_restore=(not s.stopped.is_set() and U.GetForegroundWindow()==int(window.split(".")[0])
                              and U.GetCursorPos(C.byref(cursor)) and (cursor.x,cursor.y)==(left+x,top+y))
            return out
        out={"profile":profile,"start":start}
        if streaming:
            ready=observe(45000)
            ensure(not ready["timed_out"],"Lokale Live-Vision nach 45 Sekunden nicht bereit.")
            out["live_start"]=ready["stream"]["vision_stream"]
        labels=native("controls")["targets"]
        out["uia"]=[e["label"] for e in labels if e["label"] in ("Auswahl","Weiter")]
        try:
            out["ocr"]=any("livebewegung" in e["label"].casefold()
                           for e in native("ocr")["targets"])
        except RuntimeError as err:
            out["ocr"]=str(err)
        base={"via":"color","target":"grün","colors":{"grün":"#00dc91"}}
        if profile["decision"]:
            target=base|{"colors":{"rosa":"#fd487a","grün":"#00dc91"}}
        else:target=base
        out["follow"]=action(target|{"action":"move","follow_ms":850})
        t_click=time.perf_counter()*1000
        if out["follow"].get("label")==base["target"]:
            out["click"]=action(base|{"action":"click"})
        else:
            out["click"]={"error":"Vorherige Zielwahl fehlgeschlagen."}
        t_star=time.perf_counter()*1000
        if "error" not in out["click"]:
            out["star"]=action({"via":"color","target":"gelb","colors":{"gelb":"#ffcc47"},"action":"click"})
        time.sleep(.09)
        child.stdin.write("score\n")
        child.stdin.flush()
        out["observed"]=json.loads(child.stdout.readline())
        times=out["observed"].pop("times")
        if len(times)>0 and out["observed"]["click"]==1:
            out["click"]["to_app_ms"]=round(times[0]-t_click,2)
        if len(times)==2 and out["observed"]["star"]==1 and "star" in out:
            out["star"]["to_app_ms"]=round(times[1]-t_star,2)
        try:
            out["end"]=describe()
        except RuntimeError as err:
            out["error"]=str(err)
            return out
        safe_restore=out["end"]["foreground"] and not s.stopped.is_set()
        hits=out["observed"]
        ok=out["follow"].get("samples",0)>1 and out["click"].get("point") and out.get("star",{}).get("point")
        if apply:
            ok=ok and hits["moves"]>0 and hits["click"]==1 and not hits["other"] and (
                hits["star"]==1)
        if not ok:out["error"]="Test unvollständig. Einzelwerte beachten."
        return out
    finally:
        s.close()
        if safe_restore:
            if apply:U.SetCursorPos(pt.x,pt.y)
            if previous:U.SetForegroundWindow(previous)
        if child:
            try:child.stdin.close()
            except OSError:pass
            child.wait(timeout=4)


if __name__=="__main__":
    if sys.argv[1:]==["--showcase"]:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from skydive_pipeline.showcase import show
        show(U)
    else:surface("--quick" in sys.argv)
