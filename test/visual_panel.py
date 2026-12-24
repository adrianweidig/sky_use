"""Visible six-cue test. Targets are drawn on a canvas with no UI Automation labels."""
import argparse
import json
import os
from pathlib import Path
import time

NAME="SkyUse Visual Lab"
COUNT=6
TARGET="#00dc91"


def run(events,stop,*,guard=False,settle=False):
    import ctypes
    import tkinter as tk
    if os.name=="nt":
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    root=tk.Tk()
    root.title(NAME)
    root.geometry("720x438+360+248")
    root.resizable(False,False)
    board=tk.Canvas(root,width=720,height=438,bg="#132435",highlightthickness=0)
    board.pack()
    positions=((155,180),(361,180),(565,180),(155,338),(361,338),(565,338))
    sequence=(4,0,2,3,1,5)
    score=0
    if os.getenv("SKYUSE_ISOLATED_XVFB")=="1" and Path("/.dockerenv").is_file():
        # Tk 8.6 omits this desktop property. Identify only our own client
        # window so the same title + class + PID check works on both hosts.
        from Xlib import display, Xatom
        root.update()
        d=display.Display()
        try:
            w=d.create_resource_object("window",root.winfo_id()).query_tree().parent
            if w.get_wm_name()!=NAME or w.get_wm_class()[-1]!="Tk":
                raise RuntimeError("Unexpected Tk window.")
            w.change_property(d.intern_atom("_NET_WM_PID"),Xatom.CARDINAL,32,[os.getpid()])
            d.sync()
        finally:
            d.close()
    start=time.perf_counter()
    log=events.open("x",encoding="utf-8",buffering=1)

    def update_total(n, final=False):
        if score!=n:return
        shade = {2:"#2069ed",4:"#be52a1"}.get(n,"#415267") if final else "#ffd650"
        board.create_rectangle(424,46,591,103,fill=shade,outline="",tags="amount")
        if n==COUNT:
            board.after(26,lambda:update_total(n,not final))
        elif not final and n in (2,4):
            board.after(65,lambda:update_total(n,True))

    def pulse():
        # A separate animation supplies live frames even where the window
        # capture driver emits only damage. Outside the watched amount.
        board.delete("pulse")
        x=610+int(time.perf_counter()*200)%80
        board.create_rectangle(x,13,x+6,25,fill="#ffe8ad",outline="",tags="pulse")
        board.after(23,pulse)

    def paint():
        board.delete("all")
        board.create_text(36,33,text="SKYUSE     /     COMPUTER USE",anchor="w",
                          fill="#ffa8cc",font=("Segoe UI",-18,"bold"))
        board.create_text(36,75,text="Grünen Kreis auswählen" if score!=COUNT else "Abgeschlossen",
                          anchor="w",fill="#ffffff",font=("Segoe UI",-27,"bold"))
        board.create_text(678,75,text=f"{score} / {COUNT}",anchor="e",
                          fill="#ffffff",font=("Segoe UI",-24,"bold"))
        if guard and 1 <= score <= 3:
            # A separate, non-overlapping change. The next valid green
            # target still exists and would accept an unwanted extra click.
            board.create_rectangle(424,46,591,103,fill="#ffd1e1",outline="")
            board.create_text(507,74,text="DIALOG",fill="#132435",font=("Segoe UI",-22,"bold"))
        if settle:update_total(score,not score)
        for j,(x,y) in enumerate(positions):
            active=score<COUNT and j==sequence[score]
            board.create_oval(x-50,y-50,x+50,y+50,
                              fill=TARGET if active else ("#4967ab","#814986")[j%2],outline="")

    def click(e):
        nonlocal score
        if score>=COUNT:return
        x,y=positions[sequence[score]]
        ok=(e.x-x)**2+(e.y-y)**2<=50**2
        if ok:score+=1
        log.write(json.dumps({"event":f"Hit {score}" if ok else "Miss",
                   "ms":round(1000*(time.perf_counter()-start),3)})+"\n")
        paint()

    def check():
        if stop.is_file() or time.perf_counter()-start>=480:root.destroy()
        else:root.after(300,check)

    board.bind("<Button-1>",click)
    paint()
    if settle:pulse()
    check()
    try:root.mainloop()
    finally:log.close()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--events",type=Path,required=True)
    p.add_argument("--stop",type=Path,required=True)
    p.add_argument("--guard",action="store_true")
    p.add_argument("--settle",action="store_true")
    args=p.parse_args()
    if args.events.exists() or args.stop.exists():p.error("Provide fresh run paths")
    print(f"{NAME} (PID {os.getpid()})",flush=True)
    run(args.events,args.stop,guard=args.guard,settle=args.settle)
