"""Scale the neutral Windows mouse demonstrator from the same shapes as its 4K capture."""
import json
import math
import os
from pathlib import Path
import sys
import time

from PIL import Image,ImageDraw,ImageFilter,ImageFont
from .brand import arrow

GREEN="#35e3b2"
GOLD="#ffbd52"


def size_for(width,height):
    units=min(width//16,height//9)
    if units<40:raise ValueError("Zu wenig Platz für die Vorführung.")
    return units*16,units*9


def geometry(width):
    def px(value):return round(value*width/3840)
    return dict(first=[px(v) for v in (850,1018,2380,260)],
                second=[px(v) for v in (2140,1360,805,265)],
                green=(px(1280),px(1152)),gold=(px(2530),px(1492)),
                status=(px(620),px(1785)),disc=max(24,px(160)),font=max(11,px(48)))


def panel(size,fonts):
    """Use physical output dimensions for glyphs and lanes, with a soft background."""
    w,h=size
    def n(i):return round(i*w/3840)
    def box(*args):return tuple(n(i) for i in args)
    def thick(i):return max(1,n(i))
    back=Image.new("RGB",(480,270),"#090e1e")
    d=ImageDraw.Draw(back)
    d.ellipse((-60,-95,250,51),fill="#173873")
    d.ellipse((392,96,659,320),fill="#371e4f")
    d.ellipse((12,225,314,324),fill="#082a38")
    back=back.filter(ImageFilter.GaussianBlur(57)).resize((w,h),Image.Resampling.BICUBIC)
    d=ImageDraw.Draw(back)
    def text(x,y,t,pt,color="#f7f9ff",bold=True,anchor="ls"):
        face=ImageFont.truetype(str(fonts/("seguisb.ttf" if bold else "segoeui.ttf")),max(8,n(pt)))
        d.text(box(x,y),t,font=face,fill=color,anchor=anchor)
    icon=arrow(n(130),small=True)
    back.paste(icon,box(555,314),icon)
    text(698,432,"SkyUse",68)
    text(3220,428,"MAUSSTEUERUNG",33,"#9ebee9",True,"rs")
    d.line(box(620,502,3220,502),fill="#344965",width=thick(2))
    text(614,715,"Bewegen und klicken",112)
    text(620,817,"Der Zeiger folgt dem grünen Kreis und wechselt danach zum zweiten Ziel.",47,"#bac8dd",False)
    for y,caption in ((1152,"01"),(1492,"02")):
        d.rounded_rectangle(box(620,y-118,3220,y+118),n(56),fill="#14233b",outline="#2c4465",width=thick(3))
        text(720,y,caption,56,"#c0d0e7",True,"mm")
        d.line(box(828,y-46,828,y+46),fill="#334869",width=thick(3))
        for i in range(945,3108,29):
            d.ellipse(box(i-3,y-3,i+3,y+3),fill="#405571")
    text(3220,1801,"Esc beendet die Steuerung",39,"#9db0ca",False,"rs")
    return back


def disc(size,color):
    im=Image.new("RGBA",(size*4,size*4))
    pad=round(1.5*size/4)
    d=ImageDraw.Draw(im)
    d.ellipse((0,0,size*4-1,size*4-1),fill="#112138",outline="#7896aa",width=max(2,round(size/20)))
    d.ellipse((pad,pad,size*4-1-pad,size*4-1-pad),fill=color)
    return im.resize((size,size),Image.Resampling.LANCZOS)


def show(user32):
    import tkinter as tk
    from PIL import ImageTk
    from queue import SimpleQueue
    from threading import Thread
    root=tk.Tk()
    root.withdraw()
    root.title("SkyUse · Testfeld")
    root.overrideredirect(True)
    sw,sh=user32.GetSystemMetrics(0),user32.GetSystemMetrics(1)
    w,h=size_for(sw,sh)
    root.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")
    board=tk.Canvas(root,width=w,height=h,bg="#111820",highlightthickness=0)
    board.pack()
    parts=geometry(w)
    bg=ImageTk.PhotoImage(panel((w,h),Path(os.environ["WINDIR"])/"Fonts"))
    board.create_image(0,0,image=bg,anchor="nw")
    green,gold=[ImageTk.PhotoImage(disc(parts["disc"],c)) for c in (GREEN,GOLD)]
    first=board.create_image(*parts["green"],image=green)
    board.create_image(*parts["gold"],image=gold)
    status=board.create_text(*parts["status"],text="Bereit",
        font=("Segoe UI Semibold",-parts["font"]),fill="#c9dbf8",anchor="w")
    hits=dict(click=0,star=0,other=0,moves=0)
    def near(point,x,y):return math.hypot(point.x-x,point.y-y)<parts["disc"]*.408
    def click(evt):
        if not hits["click"] and near(evt,*board.coords(first)):hits["click"]+=1
        elif hits["click"] and near(evt,*parts["gold"]):hits["star"]+=1
        else:hits["other"]+=1
        board.itemconfig(status,text=f'{hits["click"]+hits["star"]} von 2 Treffern',
                         fill="#ffb5ce" if hits["other"] else "#8dffcf")
    def moved(evt):
        if near(evt,*board.coords(first)):hits["moves"]+=1
    board.bind("<Button-1>",click)
    board.bind("<Motion>",moved)
    root.bind("<Escape>",lambda event:root.destroy())
    commands=SimpleQueue()
    def listen():
        for line in sys.stdin:commands.put(line.strip())
        commands.put("close")
    Thread(target=listen,daemon=True).start()
    root.deiconify()
    root.update()
    hwnd=user32.GetAncestor(root.winfo_id(),2)
    user32.SetForegroundWindow(hwnd)
    root.update()
    print(f"{hwnd}.{os.getpid()}",flush=True)
    birth=time.monotonic()
    start=None
    def draw():
        nonlocal start
        t=time.monotonic()
        if t-birth>50:root.destroy();return
        while not commands.empty():
            cmd=commands.get()
            if cmd=="close":root.destroy();return
            if cmd=="go":
                start=t
                board.itemconfig(status,text="0 von 2 Treffern")
            if cmd=="score":print(json.dumps(hits),flush=True)
        if start is not None and not hits["click"]:
            x=w*(2000-720*math.cos((t-start)*1.71))/3840
            board.coords(first,round(x),parts["green"][1])
        root.after(12,draw)
    draw()
    root.mainloop()
