"""One painted surface with a navigation menu and two panels. No automation targets."""
import json
import os
from pathlib import Path
import sys
import time

from PIL import Image, ImageDraw, ImageFont

SIZE = (1000,600)
GOALS = ("Menü","Ansicht","Dunkel")
NAV = [(30,28,"Start"),(282,28,"Galerie"),(534,28,"Ordner"),(786,28,"Menü")]
PAGES = [
    [(92,192,"Bilder"),(408,192,"Videos"),(724,192,"Musik"),
     (242,394,"Projekte"),(574,394,"Favoriten")],
    [(76,148,"Fenster"),(76,282,"Ansicht"),(76,416,"Hilfe")],
    [(325,365,"Hell"),(562,365,"System"),(799,365,"Dunkel")],
    [(408,250,"Aktiv")],
]


def paint(n):
    bg,fg = ("#EDF2F7","#234465") if n<3 else ("#13293D","#007459")
    im = Image.new("RGB",SIZE,bg)
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf",26)
    for x,y,label in NAV+PAGES[n]:
        draw.rounded_rectangle((x,y,x+184,y+70),12,fill=fg if y>28 else "#153B58")
        draw.text((x+92,y+34),label,font=font,fill="white",anchor="mm")
    return im


def run(folder):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from clef_pixel_panel import U,G,W,C,Paint,Monitor,WNDPROC
    w,h = SIZE
    folder.mkdir(exist_ok=False)
    images = [paint(i).tobytes("raw","BGRX") for i in range(len(PAGES))]
    info = (C.c_int*10)(40,w,-h,0x200001,0,w*h*4,0,0,0,0)
    G.StretchDIBits.argtypes = [W.HDC]+[C.c_int]*8+[C.c_void_p,C.c_void_p,C.c_uint,C.c_uint]
    pt,mon = W.POINT(),Monitor(C.sizeof(Monitor))
    if not U.GetPhysicalCursorPos(C.byref(pt)) or not U.GetMonitorInfoW(
            U.MonitorFromPoint(pt,2),C.byref(mon)):
        raise C.WinError()
    wa = mon.work
    if wa.right-wa.left<w or wa.bottom-wa.top<h:
        raise RuntimeError("Display too small")
    x = min(max(pt.x-w//2,wa.left),wa.right-w)
    y = min(max(pt.y-h//2,wa.top),wa.bottom-h)
    pid = os.getpid()
    title = f"SkyUse Window Lab {pid}"
    win = U.CreateWindowExW(0,"STATIC",title,0x80000100,x,y,w,h,None,None,None,None)
    if not win:
        raise C.WinError()
    state = dict(window=f"{win}.{pid}",name=title,events=[],wrong=0,double=0,page=0)
    def save():
        f=folder/"state.part"
        f.write_text(json.dumps(state),encoding="utf-8")
        f.replace(folder/"state.json")
    @WNDPROC
    def handler(hwnd,msg,wp,lp):
        if msg==15:
            ps=Paint()
            dc=U.BeginPaint(hwnd,C.byref(ps))
            G.StretchDIBits(dc,0,0,w,h,0,0,w,h,images[state["page"]],info,0,0xCC0020)
            U.EndPaint(hwnd,C.byref(ps))
            return 0
        if msg==0x14:
            return 1
        if msg==0x203:
            state["double"]+=1
            save()
            return 0
        if msg==0x202:
            n=state["page"]
            x,y=lp&65535,(lp>>16)&65535
            hit=next((v for a,b,v in NAV+PAGES[n] if a<x<a+184 and b<y<b+70),None)
            ok=n<len(GOALS) and hit==GOALS[n] and not state["wrong"]
            state["wrong"]+=int(not ok)
            state["events"].append(dict(hit=hit,matched=ok))
            if ok:
                state["page"]+=1
            U.InvalidateRect(win,None,False)
            U.UpdateWindow(win)
            save()
            return 0
        return U.CallWindowProcW(original,hwnd,msg,wp,lp)
    try:
        original=U.SetWindowLongPtrW(win,-4,handler)
        if not original:
            raise C.WinError()
        U.ShowWindow(win,5)
        U.UpdateWindow(win)
        save()
        end=time.monotonic()+35
        msg=W.MSG()
        while U.IsWindow(win) and time.monotonic()<end and not (folder/"stop").exists():
            while U.PeekMessageW(C.byref(msg),None,0,0,1):
                U.TranslateMessage(C.byref(msg))
                U.DispatchMessageW(C.byref(msg))
            U.MsgWaitForMultipleObjectsEx(0,None,10,0x04FF,0x0004)
    finally:
        U.DestroyWindow(win)


if __name__=="__main__" and sys.argv[2:]==["--interactive"]:
    run(Path(sys.argv[1]))
