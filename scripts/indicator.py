"""Non-activating Windows status pill. The only rendered text is from this module."""
import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache
import math
import os
from pathlib import Path
import threading
import time
from PIL import Image,ImageDraw,ImageFilter,ImageFont
from skydive_pipeline.pointer import Pointer
from skydive_pipeline.brand import MAX_DPI,arrow,gradient,status_origin

U=C.WinDLL('user32',use_last_error=True)
G=C.WinDLL('gdi32',use_last_error=True)
P=C.c_void_p
I=C.c_int
clock=time.monotonic
FONT=Path(os.environ['WINDIR'])/'Fonts'
CAPTION="SkyUse"
STATUS={
 "starting":"Startet", "warming":"Lädt", "live":"Beobachtet", "native_only":"Bereit",
 "background":"Im Hintergrund", "error":"Unterbrochen", "focus":"Fensterwechsel",
 "move":"Bewegt Maus", "follow":"Folgt dem Ziel", "click":"Klickt", "double":"Doppelklick",
 "right":"Rechtsklick", "wheel":"Scrollt", "drag":"Zieht", "type":"Schreibt",
 "key":"Tasteneingabe", "hold":"Hält Tasten", "control":"Steuert Ziel",
 "model_query":"Fragt Modell", "model_live":"Prüft Livebild", "model_idle":"Bildstrom aktiv",
 "inspect":"Sucht Ziel", "ocr":"Liest Text", "observe":"Beobachtet",
 "vision":"Sucht Bildziel", "done":"Fertig", "wait_change":"Wartet", "preview":"Vorschau",
 "decision":"Prüft Ziel", "plan":"Plant", "verify":"Prüft Ergebnis", "wait":"Wartet",
}

def api(lib,name,restype,*args):
    f=getattr(lib,name)
    f.argtypes=list(args)
    f.restype=restype
    return f

class Monitor(C.Structure):
    _fields_=[('size',W.DWORD),('box',W.RECT),('work',W.RECT),('flags',W.DWORD)]

class Blend(C.Structure):
    _fields_=[('op',C.c_ubyte),('flags',C.c_ubyte),('alpha',C.c_ubyte),('format',C.c_ubyte)]

create=api(U,'CreateWindowExW',P,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,I,I,I,I,P,P,P,P)
destroy=api(U,'DestroyWindow',I,P)
fore=api(U,'GetForegroundWindow',P)
monitorOf=api(U,'MonitorFromWindow',P,P,W.DWORD)
infoOf=api(U,'GetMonitorInfoW',I,P,P)
dpiOf=api(U,'GetDpiForWindow',W.UINT,P)
update=api(U,'UpdateLayeredWindow',I,P,P,P,P,P,P,W.DWORD,P,W.DWORD)
position=api(U,'SetWindowPos',I,P,P,I,I,I,I,W.UINT)
physical=api(U,'GetPhysicalCursorPos',I,P)
show=api(U,'ShowWindow',I,P,I)
createDC=api(G,'CreateCompatibleDC',P,P)
deleteDC=api(G,'DeleteDC',I,P)
makeDib=api(G,'CreateDIBSection',P,P,P,W.UINT,P,P,W.DWORD)
select=api(G,'SelectObject',P,P,P)
release=api(G,'DeleteObject',I,P)
peek=api(U,'PeekMessageW',I,P,P,W.UINT,W.UINT,W.UINT)
dispatch=api(U,'DispatchMessageW',C.c_ssize_t,P)

def checked(value):
    if not value:raise C.WinError(C.get_last_error())
    return value

def geometry(target,sensor=None):
    monitor=checked(monitorOf(target,2))
    info=Monitor(C.sizeof(Monitor))
    checked(infoOf(monitor,C.byref(info)))
    r=info.box
    # A legacy target may report 96 DPI on a 250% desktop. Query our own
    # hidden per-monitor-aware window after it moves to the target display.
    if sensor and monitorOf(sensor,2)!=monitor:
        checked(position(sensor,None,r.left+1,r.top+1,1,1,0x214))
    dpi=min(MAX_DPI,max(96,dpiOf(sensor or target)))
    return (r.left,r.top,r.right-r.left,r.bottom-r.top,dpi)


def place(target):
    left,top,w,_,dpi=geometry(target)
    return left+w//2,top,dpi


SIZE=250,50


def font(name,size):return ImageFont.truetype(str(FONT/(name+'.ttf')),size)


@lru_cache(maxsize=6)
def plate(z,active):
    n=lambda v:round(v*z)
    def box(*a):return tuple(n(v) for v in a)
    img=Image.new("RGBA",box(*SIZE))
    shadow=Image.new("L",img.size)
    ImageDraw.Draw(shadow).rounded_rectangle(box(9,11,241,42),n(16),fill=117)
    haze=Image.new("RGBA",img.size,"#020b22")
    haze.putalpha(shadow.filter(ImageFilter.GaussianBlur(n(3.2))))
    img.alpha_composite(haze)
    panel=gradient(img.size,"#26344c" if active else "#29384c","#0b1120")
    mask=Image.new("L",img.size)
    ImageDraw.Draw(mask).rounded_rectangle(box(8,7,242,40),n(16.5),fill=248)
    panel.putalpha(mask)
    img.alpha_composite(panel)
    trim=gradient(img.size,"#adbad6" if active else "#8491ac","#29344e")
    edge=Image.new("L",img.size)
    ImageDraw.Draw(edge).rounded_rectangle(box(8,7,242,40),n(16.5),outline=202,width=n(.78))
    trim.putalpha(edge)
    img.alpha_composite(trim)
    if active:
        aura=Image.new("L",img.size)
        ImageDraw.Draw(aura).ellipse(box(17,15,34,32),fill=44)
        glow=Image.new("RGBA",img.size,"#ff4aaf")
        glow.putalpha(aura.filter(ImageFilter.GaussianBlur(n(5.2))))
        img.alpha_composite(glow)
    icon=arrow(n(35),small=True)
    if not active:
        dim=icon.convert("LA").convert("RGBA")
        icon=Image.blend(icon,dim,.84)
    img.alpha_composite(icon,(n(20)-icon.width//2,n(16.4)-icon.height//2))
    d=ImageDraw.Draw(img)
    d.text(box(39.5,23),CAPTION,font=font("seguisb",n(12.5)),anchor="lm",fill="#f9fbff")
    d.rounded_rectangle(box(88,17,88.8,30),n(.4),fill="#4b5a74")
    d.rounded_rectangle(box(200,14,232,33.2),n(5.6),fill="#1b243a",outline="#51627e",width=n(.75))
    d.rounded_rectangle(box(200.9,14.9,231.1,31.25),n(4.8),fill="#304059")
    d.text(box(216,22.55),"Esc",font=font("seguisb",n(10.7)),anchor="mm",fill="#f0f5ff")
    return img


@lru_cache(maxsize=72)
def render(key,dpi):
    # Draw all typography from the outline at the requested display scale.
    z=max(5,math.ceil(dpi/96*2.5))
    active=key!="background"
    img=plate(z,active).copy()
    d=ImageDraw.Draw(img)
    label=STATUS.get(key,STATUS["live"])
    size=round(11.9*z)
    face=font("seguisb",size)
    while d.textlength(label,font=face)>96*z and size>10*z:
        size-=1
        face=font("seguisb",size)
    d.text((round(97*z),23*z),label,font=face,anchor="lm",fill="#deebff" if active else "#aec1d8")
    return img.resize(tuple(round(v*dpi/96) for v in SIZE),Image.Resampling.LANCZOS)


@lru_cache(maxsize=4)
def edges(w,h,dpi,theme,intensity,width_dip,active):
    """Continuous optical falloff at physical pixel resolution. Four thin surfaces."""
    k=max(1,min(round(width_dip*dpi/96),w//3,h//3))
    strength=intensity*(1 if active else .42)
    if theme=="blue":
        base,mid,tip=(60,66,249),(33,141,255),(159,228,255)
    else:
        base,mid,tip=(171,40,211),(255,67,156),(255,205,234)
    line=Image.new("RGBA",(1,k))
    for j in range(k):
        x=j*18/k
        core=math.exp(-x/1.35)
        pool=math.exp(-x/6.4)
        opacity=(119*math.exp(-x/4.7)+136*math.exp(-(x/1.12)**2))*(1-(j/k)**2)**2
        color=tuple(round((a+(b-a)*pool)*(1-core)+c*core) for a,b,c in zip(base,mid,tip))
        line.putpixel((0,j),(*color,round(opacity*strength)))
    top=line.resize((w,k),Image.Resampling.NEAREST)
    # Intersect adjoining light fields smoothly in linear alpha.
    samples=[line.getpixel((0,j)) for j in range(k)]
    for x,(r,g,b,a) in enumerate(samples):
        for y,(u,v,t,c) in enumerate(samples):
            total=max(1,a*a+c*c)
            px=tuple((i*a*a+j*c*c+total//2)//total for i,j in ((r,u),(g,v),(b,t)))+(a+c-round(a*c/255),)
            top.putpixel((x,y),px)
            top.putpixel((w-1-x,y),px)
    side=line.transpose(Image.Transpose.TRANSPOSE).resize((k,h-2*k),Image.Resampling.NEAREST)
    return [(0,0,top),(0,h-k,top.transpose(Image.Transpose.FLIP_TOP_BOTTOM)),
            (0,k,side),(w-k,k,side.transpose(Image.Transpose.FLIP_LEFT_RIGHT))]


class Layer:
    def __init__(self,title=""):
        self.hwnd=checked(create(0x080800A8,"STATIC",title,0x80000000,
                                0,0,1,1,None,None,None,None))
    def paint(self,x,y,img):
        w,h=img.size
        dc=checked(createDC(None))
        bitmap=old=None
        try:
            head=(C.c_int*11)(40,w,-h,0x200001,0,0,0,0,0,0,0)
            bits=P()
            bitmap=checked(makeDib(dc,head,0,C.byref(bits),None,0))
            old=checked(select(dc,bitmap))
            C.memmove(bits,img.convert("RGBa").tobytes("raw","BGRa"),w*h*4)
            src,dest,size=W.POINT(0,0),W.POINT(x,y),W.SIZE(w,h)
            blend=Blend(0,0,255,1)
            checked(update(self.hwnd,None,C.byref(dest),C.byref(size),dc,C.byref(src),0,C.byref(blend),2))
            checked(position(self.hwnd,P(-1),0,0,0,0,0x53))
        finally:
            if old:select(dc,old)
            if bitmap:release(bitmap)
            deleteDC(dc)

    def close(self):
        if self.hwnd:destroy(self.hwnd)
        self.hwnd=None


class CursorLayer:
    """Same click-through style as the perimeter. The window never takes focus."""
    def __init__(self):
        self.layer=Layer()
        self.image=None
        self.point=None

    def draw(self,frame):
        if frame is None:
            if self.image is not None:show(self.layer.hwnd,0)
            self.image=self.point=None
            return
        x,y,image=frame
        if self.image is not image:
            self.layer.paint(x,y,image)
        elif self.point!=(x,y):
            checked(position(self.layer.hwnd,P(-1),x,y,0,0,0x251))
        self.point,self.image=(x,y),image

    def close(self):
        self.layer.close()


class Indicator:
    def __init__(self,target,phase,appearance=None):
        if appearance is None:
            from skydive_pipeline.config import Settings
            appearance=Settings.load().appearance
        self.appearance=appearance
        self.edge_count=0
        self.painted=None
        self.target=target
        self.phase=phase
        self.hwnd=None
        self.failed=None
        self.ready=threading.Event()
        self.closed=threading.Event()
        self.change=threading.Event()
        self.pointer=Pointer(getattr(appearance,"cursor",True),self.change)
        self.cursor_visible=False
        self.cursor_hwnd=None
        self.activity=("starting",clock()+.35)
        self.thread=threading.Thread(target=self.worker,name="SkyUse indicator",daemon=True)
        self.thread.start()
        self.ready.wait(2)
        if not self.hwnd or self.failed or not self.ready.is_set():
            self.stop()
            raise RuntimeError("Die SkyUse-Anzeige konnte nicht gestartet werden. "+str(self.failed or "Zeitlimit"))

    def activity_for(self,key,seconds=1.15):
        if key in ("key","type","hold","control","focus","preview","error"):
            self.pointer.clear()
        if key in STATUS:
            self.activity=(key,clock()+seconds)
            self.change.set()

    def move(self,target):
        self.pointer.clear()
        self.target=target
        self.change.set()

    def stop(self):
        self.closed.set()
        self.pointer.clear()
        self.change.set()
        if self.thread is not threading.current_thread():self.thread.join(.7)

    def state(self):
        key,until=self.activity
        if key=="focus" and clock()<until:return key
        if fore()!=self.target:return "background"
        return key if clock()<until else self.phase()

    def worker(self):
        layers=[]
        cursor=None
        try:
            U.SetThreadDpiAwarenessContext(P(-4))
            # WS_EX_LAYERED | NOACTIVATE | TRANSPARENT | TOOLWINDOW | TOPMOST.
            for _ in range(4):layers.append(Layer())
            layers.append(Layer(CAPTION))
            sensor=Layer()
            layers.append(sensor)
            if self.pointer.enabled:
                cursor=CursorLayer()
                self.cursor_hwnd=cursor.layer.hwnd
            last_frame=visible=None
            warm=None
            msg=W.MSG()
            a=self.appearance
            while not self.closed.is_set():
                self.change.clear()
                while peek(C.byref(msg),None,0,0,1):dispatch(C.byref(msg))
                left,top,w,h,dpi=geometry(self.target,sensor.hwnd)
                key=self.state()
                frame=(left,top,w,h,dpi,key!="background")
                if frame!=last_frame:
                    strips=edges(w,h,dpi,a.glow,a.intensity,a.width_dip,frame[-1])
                    for layer,(dx,dy,img) in zip(layers,strips):
                        layer.paint(left+dx,top+dy,img)
                    self.edge_count=len(strips)
                    last_frame=frame
                if cursor is not None and warm!=dpi:
                    arrow(2*round(34*dpi/96))
                    warm=dpi
                sprite=None
                if cursor is not None and (self.pointer.last or self.cursor_visible):
                    observed=self.pointer.last
                    point=W.POINT()
                    active=(key!="background" and fore()==self.target and physical(C.byref(point)))
                    if self.pointer.last is not observed:continue
                    sprite=self.pointer.frame((point.x,point.y),active,dpi)
                    cursor.draw(sprite)
                    self.cursor_visible=sprite is not None
                img=render(key,dpi)
                location=status_origin(frame[:4],img.size,sprite)
                if visible!=(frame,key,location):
                    layers[4].paint(*location,img)
                    self.hwnd=layers[4].hwnd
                    visible=frame,key,location
                    self.painted=key
                    self.ready.set()
                self.change.wait(.012 if self.cursor_visible else .1)
        except Exception as exc:
            self.failed=str(exc)[:160]
        finally:
            self.hwnd=None
            self.edge_count=0
            self.painted=None
            self.cursor_visible=False
            self.cursor_hwnd=None
            self.pointer.clear()
            self.ready.set()
            if cursor:cursor.close()
            for layer in reversed(layers):layer.close()
