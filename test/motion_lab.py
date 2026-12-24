"""Opt-in real MCP test with an isolated neutral control, no application bindings.

On Windows the local /v1/decide model is used with --local-model. Linux
requires an isolated Xvfb desktop. The default loopback classifier is a stub.
"""
import argparse
from contextlib import contextmanager, nullcontext
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
SCRIPTS=HERE.parent/"scripts"
sys.path.insert(0,str(HERE))
W,H=620,330


def panel(folder,title):
    from PIL import Image,ImageDraw,ImageFont
    is_win=sys.platform=="win32"
    if is_win:
        import ctypes
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        import tkinter as tk
        from PIL import ImageTk
        root=tk.Tk()
        root.title(title)
        root.resizable(False,False)
        surface=tk.Label(root,borderwidth=0,highlightthickness=0,padx=0,pady=0)
        surface.pack()
        root.bind("<KeyPress>",lambda event:key(event.keysym,True))
        root.bind("<KeyRelease>",lambda event:key(event.keysym,False))
        face=Path(os.environ["windir"])/"Fonts"/"segoeuib.ttf"
    else:
        import gi
        gi.require_version("Gtk","3.0")
        from gi.repository import Gtk, Gdk, GLib, GdkPixbuf
        root=Gtk.Window(title=title)
        root.set_resizable(False)
        surface=Gtk.Image()
        surface.set_can_focus(True)
        surface.get_accessible().set_name("Motion sample")
        root.add(surface)
        root.connect("key-press-event",lambda _,event:key(Gdk.keyval_name(event.keyval),True))
        root.connect("key-release-event",lambda _,event:key(Gdk.keyval_name(event.keyval),False))
        face=Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    font=ImageFont.truetype(str(face),38)
    start=time.monotonic()
    success=False
    def key(name,down):
        nonlocal success
        with (folder/"events").open("a",encoding="ascii") as f:
            f.write(("down-" if down else "up-")+name+"\n")
        if down and name=="Right":
            success=True

    def draw():
        t=time.monotonic()-start
        if t>=30 or (folder/"stop").exists():
            if is_win:root.destroy()
            else:Gtk.main_quit()
            return False
        im=Image.new("RGB",(W,H),"#101f37")
        d=ImageDraw.Draw(im)
        d.text((W//2,60),"COMPLETE" if success else "READY",fill="white",font=font,anchor="mm")
        x=W//2+(65 if success else 0)
        y=H-105
        d.rectangle((x-19,y-18,x+19,y+18),fill="#4ddbf1")
        q=W//2+172+round(64*math.sin(3*t))
        d.ellipse((q-24,y-24,q+24,y+24),fill="#ff819f")
        if is_win:
            photo=ImageTk.PhotoImage(im)
            surface.configure(image=photo)
            surface.image=photo
            root.after(30,draw)
        else:
            pix=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(im.tobytes()),GdkPixbuf.Colorspace.RGB,False,8,W,H,W*3)
            surface.set_from_pixbuf(pix)
        return True
    draw()
    if is_win:
        root.update()
        surface.focus_set()
    else:
        root.show_all()
        surface.grab_focus()
        GLib.timeout_add(30,draw)
    (folder/"pid").write_text(str(os.getpid()))
    if is_win:root.mainloop()
    else:Gtk.main()


def exercise(folder, model, scripts, paired=False):
    env=os.environ.copy()
    if model:
        (folder/"model.json").write_text(json.dumps(dict(protocol="decide",model="local",checkpoint="v1",url=model[0])))
        env["SKYUSE_MODEL_CONFIG"]=str(folder/"model.json")
    title="SkyUse Motion "+secrets.token_hex(4)
    ui=subprocess.Popen([sys.executable,"-I","-B",__file__,"--panel",str(folder),title],
                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    server=subprocess.Popen([sys.executable,"-I","-B","-X","utf8",str(scripts/"skytools.py")],env=env,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8",
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    num=0
    session=None
    def call(name,**args):
        nonlocal num
        num+=1
        if session:args["session"]=session
        req=dict(jsonrpc="2.0",id=num,method="tools/call",params=dict(name="skydive_"+name,arguments=args))
        server.stdin.write(json.dumps(req)+"\n")
        server.stdin.flush()
        result=json.loads(server.stdout.readline())["result"]
        data=json.loads(result["content"][0]["text"])
        assert not result.get("isError"),(name,data.get("error"))
        return data
    try:
        until=time.monotonic()+9
        while not (folder/"pid").exists() and time.monotonic()<until:
            if ui.poll() is not None:raise RuntimeError("Panel exited")
            time.sleep(.04)
        owner=(folder/"pid").read_text()
        windows=call("windows",query=title,titles=True)["windows"]
        selected=[w["window"] for w in windows if w["window"].endswith("."+owner) and w["title"]==title]
        assert len(selected)==1,"Window selection failed."
        start=call("start",window=selected[0],goal="Align the visible marker with the moving target, then wait.",
                   success_label="COMPLETE",activate=True)
        session=start["session"]
        _,_,width,height=start["stream"]["bounds"]
        assert W<=width<=W+40 and H<=height<=H+110,(width,height)
        top=[width//2-180,height-H+10,360,104]
        area=[width//2-280,height-195,560,180]
        assert call("inspect",region=top,ocr=True,match="READY")["count"]==1
        conditions=dict(region=area,apply=True,duration_ms=4000,allowed=["left","right"],
               model_input="motion_facts",options=[dict(keys=["left","right"],
                   description="Align the marker with the moving target when both are visible.")],
               tracking=dict(axis="horizontal",origin=[500,500],negative="left",positive="right"),
               goal_region=top,stop_labels=["CANCEL"],stop_region=top,max_age_ms=1000,
               active_region=top)
        if paired:
            conditions["options"]=[dict(keys=["right"],description="Den Marker nach rechts zum Ziel bewegen."),
                                   dict(keys=["left"],description="Den Marker nach links zum Ziel bewegen.")]
        deny=call("control",active_label="ENABLED",**conditions)
        assert deny["stop"]=="active_label_missing" and deny["applied"]==0
        assert not (folder/"events").exists()
        r=call("control",active_label="READY",**conditions)
        print("control",r["model_input"],r["model"],r["stop"],r["votes"],r["applied"],
              r["requests"]["sent"],r["tracking"]["tracked"],r["tracking"]["target_frames"],flush=True)
        assert r["stop"]=="goal" and r["applied"] and r["model_input"]=="motion_facts"
        assert r["ocr"]["active_required"]
        assert call("observe",verify_goal=True,region=top)["verification"]["matched"]
        assert call("stop")["stopped"]
        session=None
        events=(folder/"events").read_text().splitlines()
        assert "down-Right" in events and events[-1]=="up-Right" and "down-Left" not in events,events
        if model:
            assert model[1] and all(set(data)=={"type","context","question","options"} for _,_,data in model[1])
        print("PASS",num,"MCP calls, verified right key down and release, visible completion.")
    finally:
        try:
            if session:call("stop")
        finally:
            (folder/"stop").touch()
            server.stdin.close()
            server.wait(timeout=7)
            ui.wait(timeout=6)


if __name__=="__main__":
    if sys.platform!="win32" and (sys.platform!="linux" or os.getenv("SKYUSE_ISOLATED_XVFB")!="1" or not Path("/.dockerenv").exists()):
        raise SystemExit("Use only on Windows or inside the disposable Xvfb container.")
    if sys.argv[1:2]==["--panel"]:
        panel(Path(sys.argv[2]),sys.argv[3])
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--apply",required=True,action="store_true")
        parser.add_argument("--local-model",action="store_true",help="Use the configured real local motion service.")
        parser.add_argument("--paired",action="store_true",help="Use two separate actions in reverse order.")
        parser.add_argument("--scripts",type=Path,default=SCRIPTS)
        args=parser.parse_args()
        if not args.local_model:from test_motion_service import local_service
        with tempfile.TemporaryDirectory(prefix="skyuse-motion-") as root, \
             (nullcontext(None) if args.local_model else local_service()) as service:
            exercise(Path(root),service,args.scripts.resolve(),args.paired)
