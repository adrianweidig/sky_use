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
from skydive_pipeline.cursor_gpu import CursorGPU, Sprite, plan as cursor_plan
from skydive_pipeline.brand import MAX_DPI,arrow,gradient
from skydive_pipeline.indicator_activity import LIST_SECONDS, Slot, activity, animate, placement

U=C.WinDLL('user32',use_last_error=True)
G=C.WinDLL('gdi32',use_last_error=True)
K=C.WinDLL('kernel32',use_last_error=True)
P=C.c_void_p
I=C.c_int
clock=time.monotonic
FONT=Path(os.environ['WINDIR'])/'Fonts'
CAPTION="SkyUse"
STATUS={
 "windows":"Fensterliste", "paused":"Pausiert",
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
monitorAt=api(U,'MonitorFromPoint',P,W.POINT,W.DWORD)
infoOf=api(U,'GetMonitorInfoW',I,P,P)
dpiOf=api(U,'GetDpiForWindow',W.UINT,P)
update=api(U,'UpdateLayeredWindow',I,P,P,P,P,P,P,W.DWORD,P,W.DWORD)
position=api(U,'SetWindowPos',I,P,P,I,I,I,I,W.UINT)
physical=api(U,'GetPhysicalCursorPos',I,P)
show=api(U,'ShowWindow',I,P,I)
visible=api(U,'IsWindowVisible',I,P)
minimized=api(U,'IsIconic',I,P)
createSlot=api(K,'CreateMutexW',P,P,W.BOOL,W.LPCWSTR)
openSlot=api(K,'OpenMutexW',P,W.DWORD,W.BOOL,W.LPCWSTR)
closeSlot=api(K,'CloseHandle',I,P)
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

_NAMES="Local\\SkyUse.Status.v1."
_ACTIVE=_NAMES+"active"


def _unique(name):
    # Merely keep a unique local name alive while this slot is visible.
    # No owner, wait, signalling, access token or shared session data.
    C.set_last_error(0)
    handle = createSlot(None,False,name)
    code = C.get_last_error()
    if handle and code == 183:  # ERROR_ALREADY_EXISTS
        closeSlot(handle)
        return None
    if not handle and code == 5:  # a badge at another integrity level
        return None
    return checked(handle)


def reserve_slot(screen,index):
    return _unique(_NAMES+".".join(map(str,(*screen,index))))


def _present(name):
    handle=openSlot(0x00100000,False,name)  # SYNCHRONIZE, no mutation
    if not handle:
        if C.get_last_error()==2:return False
        if C.get_last_error()==5:return True  # another integrity level
        raise C.WinError(C.get_last_error())
    closeSlot(handle)
    return True


def _activity_present():
    return _present(_ACTIVE)


def standby_owner():
    """Whether an idle renderer owns the shared slot, also when hidden."""
    return _present(_NAMES+"ready")


def standby_helper():
    """A requested standalone helper may be waiting for an MCP renderer."""
    return _present(_NAMES+"helper")


def reserve_standby_helper():
    return _unique(_NAMES+"helper")


def geometry(target,sensor=None,point=None):
    monitor=checked(monitorAt(W.POINT(*point),2) if point is not None else monitorOf(target,2 if target else 1))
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


@lru_cache(maxsize=24)
def font(name,size):
    for face in (name,"segoeui","arial"):
        try:
            return ImageFont.truetype(str(FONT/(face+'.ttf')),size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


@lru_cache(maxsize=6)
def plate(z,active,access="control"):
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
    img.alpha_composite(icon,(n(20)-icon.width//2,n(16.4)-icon.height//2))
    d=ImageDraw.Draw(img)
    if access=="listing":
        d.text(box(39.5,23),CAPTION,font=font("seguisb",n(12.5)),anchor="lm",fill="#f9fbff")
    else:
        d.text(box(39.5,17.4),CAPTION,font=font("seguisb",n(11.9)),anchor="lm",fill="#f9fbff")
        observer=access=="observe"
        d.text(box(39.5,29.8),"Nur lesen" if observer else "Steuern",
               font=font("seguisb",n(9.4)),anchor="lm",fill="#91e0ff" if observer else "#ffaacf")
    d.rounded_rectangle(box(88,17,88.8,30),n(.4),fill="#4b5a74")
    if access=="listing":
        # Listing windows does not acquire a session or install an Esc hook.
        d.rounded_rectangle(box(208,17,223,27),n(2),outline="#d7e4ff",width=n(1.1))
        d.rounded_rectangle(box(212,21,227,31),n(2),fill="#152033",outline="#ff9ace",width=n(1.1))
        return img
    d.rounded_rectangle(box(200,14,232,33.2),n(5.6),fill="#1b243a",outline="#51627e",width=n(.75))
    d.rounded_rectangle(box(200.9,14.9,231.1,31.25),n(4.8),fill="#304059")
    d.text(box(216,22.55),"Esc",font=font("seguisb",n(10.7)),anchor="mm",fill="#f0f5ff")
    return img


@lru_cache(maxsize=24)
def render(key,dpi,access="control"):
    # Draw all typography from the outline at the requested display scale.
    z=max(5,math.ceil(dpi/96*2.5))
    active=key not in ("background","paused")
    img=plate(z,active,"listing" if key=="windows" else access).copy()
    d=ImageDraw.Draw(img)
    label=STATUS.get(key,STATUS["live"])
    size=round(11.9*z)
    face=font("seguisb",size)
    while d.textlength(label,font=face)>96*z and size>10*z:
        size-=1
        face=font("seguisb",size)
    d.text((round(97*z),22*z),label,font=face,anchor="lm",fill="#f3f6ff" if active else "#d2def2")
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
    def paint(self,x,y,img,*,premultiplied=None):
        w,h=img.width,img.height
        dc=checked(createDC(None))
        bitmap=old=None
        try:
            head=(C.c_int*11)(40,w,-h,0x200001,0,0,0,0,0,0,0)
            bits=P()
            bitmap=checked(makeDib(dc,head,0,C.byref(bits),None,0))
            old=checked(select(dc,bitmap))
            if premultiplied is not None:
                if C.sizeof(premultiplied)!=w*h*4:raise ValueError("invalid_cursor_buffer")
                C.memmove(bits,premultiplied,w*h*4)
            else:
                C.memmove(bits,img.convert("RGBa").tobytes("raw","BGRa"),w*h*4)
            src,dest,size=W.POINT(0,0),W.POINT(x,y),W.SIZE(w,h)
            blend=Blend(0,0,255,1)
            checked(update(self.hwnd,None,C.byref(dest),C.byref(size),dc,C.byref(src),0,C.byref(blend),2))
            self.reveal()
        finally:
            if old:select(dc,old)
            if bitmap:release(bitmap)
            deleteDC(dc)

    def reveal(self):
        # Topmost and click-through without activating or moving an owner.
        checked(position(self.hwnd,P(-1),0,0,0,0,0x253))
        checked(visible(self.hwnd))

    def close(self):
        if self.hwnd:destroy(self.hwnd)
        self.hwnd=None


class CursorLayer:
    """Same click-through style as the perimeter. The window never takes focus."""
    def __init__(self,library=None):
        self.layer=Layer()
        self.image=None
        self.point=None
        self.gpu=None
        self._empty=None
        mode=os.environ.get("SKYUSE_CURSOR_RENDERER","d3d11")
        if library is not None and mode in ("d3d11","directcomposition"):
            try:
                target=self.layer.hwnd if mode=="directcomposition" else None
                self.gpu=CursorGPU(library,target=target)
            except (OSError,AttributeError):
                pass

    @property
    def mode(self):
        return self.gpu.mode if self.gpu and self.gpu.edge else "pillow"

    def prepare(self,dpi):
        if self.gpu:
            if self.image is not None:
                show(self.layer.hwnd,0)
            try:
                self.gpu.prepare(dpi)
            except (RuntimeError,ValueError,OSError):
                self.gpu.close()
                self.gpu=None
            self.image=None
            self._empty=None

    def _render(self,x,y,image):
        if self.gpu and isinstance(image,Sprite):
            if isinstance(self.image,Sprite) and image.values==self.image.values:
                if self.point!=(x,y):checked(position(self.layer.hwnd,P(-1),x,y,0,0,0x251))
                return image
            try:
                pixels=self.gpu.draw(image)
            except (RuntimeError,ValueError,OSError):
                self.gpu.close()
                self.gpu=None
                self._empty=None
                image=image.software()
            else:
                if pixels is None:
                    # Preserve the click-through layered window. Move the
                    # existing window only. Its extra visual is owned by DComp.
                    if self._empty is None:
                        self._empty=Image.new("RGBA",(image.width,image.height))
                        self.layer.paint(x,y,self._empty)
                    elif self.image is None or self.point!=(x,y):
                        checked(position(self.layer.hwnd,P(-1),x,y,0,0,0x251))
                else:
                    self.layer.paint(x,y,image,premultiplied=pixels)
                return image
        if self.image is not image:
            self.layer.paint(x,y,image)
        elif self.point!=(x,y):
            checked(position(self.layer.hwnd,P(-1),x,y,0,0,0x251))
        return image

    def draw(self,frame):
        if frame is None:
            if self.image is not None:show(self.layer.hwnd,0)
            self.image=self.point=None
            return
        x,y,image=frame
        self.point,self.image=(x,y),self._render(x,y,image)

    def close(self):
        if self.gpu:self.gpu.close()
        self.layer.close()


_listing_lock=threading.Lock()
_listing=None


def window_notice(show_list=True):
    """One brief notice for MCP list requests. No capture, Esc hook or focus change."""
    global _listing
    with _listing_lock:
        if not show_list:
            if _listing is not None:
                _listing.closed.set()
                _listing=None
            return
        if _listing is not None and not _listing.closed.is_set():
            _listing.until=clock()+LIST_SECONDS
            return
        notice=_WindowNotice()
        notice.start()
        _listing=notice


class _WindowNotice(threading.Thread):
    def __init__(self):
        super().__init__(name="SkyUse windows",daemon=True)
        self.closed=threading.Event()
        self.until=clock()+LIST_SECONDS

    def run(self):
        layers=[]
        slot=Slot(reserve_slot,closeSlot)
        present=None
        try:
            present=createSlot(None,False,_ACTIVE)
            checked(U.SetThreadDpiAwarenessContext(P(-4)))
            target=fore()
            layers.append(Layer())
            layers.append(Layer())
            msg=W.MSG()
            painted=None
            while not self.closed.is_set():
                with _listing_lock:
                    now=clock()
                    if now>=self.until:
                        self.closed.set()
                        break
                while peek(C.byref(msg),None,0,0,1):dispatch(C.byref(msg))
                left,top,w,h,dpi=geometry(target,layers[1].hwnd)
                screen=left,top,w,h
                index=slot.choose(screen,now)
                _,phase=activity("windows",now,True,"pink")
                if painted!=(screen,dpi,index,phase):
                    img=render("windows",dpi)
                    location=placement(screen,img.size,index)
                    if self.closed.is_set():
                        break
                    layers[0].paint(*location,animate(img,phase,True))
                    painted=screen,dpi,index,phase
                self.closed.wait(.1)
        except (OSError,ValueError,RuntimeError):
            # Listing is read-only and has no worker to interrupt. A real
            # session always requires its own confirmed, visible indicator.
            pass
        finally:
            self.closed.set()
            for layer in reversed(layers):layer.close()
            slot.close()
            if present:closeSlot(present)


@lru_cache(maxsize=3)
def ready_badge(dpi):
    """A smaller, static badge without an Esc key, stream animation or border."""
    z=max(4,math.ceil(dpi/96*2))
    img=Image.new("RGBA",(142*z,36*z))
    draw=ImageDraw.Draw(img)
    draw.rounded_rectangle((2*z,3*z,140*z,32*z),14*z,fill="#142035ec",
                           outline="#8295adba",width=max(1,round(z*.78)))
    img.alpha_composite(arrow(28*z,small=True),(0,round(-1*z)))
    draw.text((30*z,17*z),CAPTION,font=font("seguisb",round(12*z)),anchor="lm",fill="#f7f9ff")
    draw.ellipse((76*z,16*z,79*z,19*z),fill="#ff97ca")
    draw.text((87*z,17*z),"Bereit",font=font("seguisb",round(11.5*z)),anchor="lm",fill="#d2dfef")
    return img.resize((round(142*dpi/96),round(36*dpi/96)),Image.Resampling.LANCZOS)


_standby=None


def standby(enabled):
    """Explicit process-local opt-in. Only one idle badge per Windows session."""
    global _standby
    with _listing_lock:
        if enabled is not True:
            if _standby is not None:
                _standby.closed.set()
                _standby=None
            return
        if _standby is not None and not _standby.closed.is_set():
            return
        worker=_Standby()
        worker.start()
        _standby=worker


class _Standby(threading.Thread):
    def __init__(self,*,takeover=True,retry=2):
        super().__init__(name="SkyUse standby",daemon=True)
        self.closed=threading.Event()
        self.takeover=takeover
        self.retry=retry

    def run(self):
        handle=None
        layers=[]
        try:
            # The owner closes its display name on exit. Other opted-in
            # hosts can take over, without polling processes or open apps.
            while not self.closed.is_set():
                handle=_unique(_NAMES+"ready")
                if handle:break
                if not self.takeover:return
                self.closed.wait(self.retry)
            if self.closed.is_set():return
            checked(U.SetThreadDpiAwarenessContext(P(-4)))
            layers.append(Layer())
            layers.append(Layer())
            badge,sensor=layers
            msg=W.MSG()
            last=None
            while not self.closed.is_set():
                while peek(C.byref(msg),None,0,0,1):dispatch(C.byref(msg))
                if _activity_present():
                    if last is not None:show(badge.hwnd,0)
                    last=None
                else:
                    # Primary monitor only. No user windows, pointer, hotkeys,
                    # screen capture, model, input session or task are queried.
                    screen=geometry(None,sensor.hwnd)
                    if screen!=last or not visible(badge.hwnd):
                        img=ready_badge(screen[4])
                        badge.paint(*placement(screen[:4],img.size,0),img)
                        last=screen
                self.closed.wait(.35)
        except (OSError,ValueError,RuntimeError):
            pass
        finally:
            self.closed.set()
            for layer in reversed(layers):layer.close()
            if handle:closeSlot(handle)


class Indicator:
    def __init__(self,target,phase,appearance=None,*,access="control",cursor_dll=None):
        if access not in ("observe","control"):
            raise ValueError("Unbekannter SkyUse-Zugriff.")
        self.access=access
        if appearance is None:
            from skydive_pipeline.config import Settings
            appearance=Settings.load().appearance
        self.appearance=appearance
        self.current_glow="blue" if self.access=="observe" else appearance.glow
        self.edge_count=0
        self.painted=None
        self.target=target
        self.phase=phase
        self.hwnd=None
        self.failed=None
        self.ready=threading.Event()
        self.closed=threading.Event()
        self.change=threading.Event()
        self.pointer=Pointer(access=="control" and getattr(appearance,"cursor",True),self.change)
        self.cursor_dll=cursor_dll
        self.cursor_renderer="pillow" if self.pointer.enabled else "off"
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
        if minimized(self.target) or not visible(self.target):return "paused"
        if key=="focus" and clock()<until:return key
        if fore()!=self.target:return "background"
        return key if clock()<until else self.phase()

    def worker(self):
        layers=[]
        cursor=None
        slot=Slot(reserve_slot,closeSlot)
        present=None
        try:
            present=createSlot(None,False,_ACTIVE)
            checked(U.SetThreadDpiAwarenessContext(P(-4)))
            # WS_EX_LAYERED | NOACTIVATE | TRANSPARENT | TOOLWINDOW | TOPMOST.
            for _ in range(4):layers.append(Layer())
            # The caption is painted, never exposed as a controllable app
            # in subsequent skyuse_windows queries.
            layers.append(Layer())
            sensor=Layer()
            layers.append(sensor)
            if self.pointer.enabled:
                cursor=CursorLayer(self.cursor_dll)
                self.cursor_hwnd=cursor.layer.hwnd
            last_frame=painted=None
            next_check=0.
            warm=None
            msg=W.MSG()
            a=self.appearance
            while not self.closed.is_set():
                self.change.clear()
                while peek(C.byref(msg),None,0,0,1):dispatch(C.byref(msg))
                now=clock()
                key=self.state()
                foreground=key!="paused" and fore()==self.target
                observed=self.pointer.last
                hotspot=None
                if cursor is not None and foreground and observed:
                    point=W.POINT()
                    if physical(C.byref(point)) and observed.point==(point.x,point.y):
                        hotspot=observed.point
                left,top,w,h,dpi=geometry(self.target,sensor.hwnd,hotspot)
                screen=left,top,w,h
                index=slot.choose(screen,now)
                theme,phase=activity(key,now,foreground,a.glow,hotspot is not None)
                if self.access=="observe":theme="blue"
                frame=(left,top,w,h,dpi,foreground,theme)
                if frame!=last_frame:
                    strips=edges(w,h,dpi,theme,a.intensity,a.width_dip,foreground)
                    for layer,(dx,dy,img) in zip(layers,strips):
                        layer.paint(left+dx,top+dy,img)
                    self.edge_count=len(strips)
                    self.current_glow=theme
                    last_frame=frame
                    next_check=now+1
                elif now>=next_check:
                    # A program can hide a layered window without destroying its HWND.
                    # Reassert the strips without allocating new full-width bitmaps.
                    for layer in layers[:4]:
                        layer.reveal()
                    next_check=now+1
                if cursor is not None and warm!=dpi:
                    self.pointer.prepare(dpi)
                    cursor.prepare(dpi)
                    self.cursor_renderer=cursor.mode
                    warm=dpi
                sprite=None
                if cursor is not None and (self.pointer.last or self.cursor_visible):
                    if self.pointer.last is not observed:continue
                    if hotspot is not None:
                        # A DPI transition or the first glow paint may take
                        # longer than a mouse move. Never show a stale hit.
                        current=W.POINT()
                        if (fore()!=self.target or not physical(C.byref(current))
                                or hotspot!=(current.x,current.y)):
                            hotspot=None
                    sprite=self.pointer.frame(hotspot,hotspot is not None,dpi,
                                              renderer=cursor_plan if cursor.gpu else None)
                    cursor.draw(sprite)
                    self.cursor_renderer=cursor.mode
                    self.cursor_visible=sprite is not None
                img=render(key,dpi,self.access)
                location=placement(screen,img.size,index,sprite)
                if painted!=(frame,key,location,phase):
                    layers[4].paint(*location,animate(img,phase,foreground,self.access=="observe"))
                    self.hwnd=layers[4].hwnd
                    painted=frame,key,location,phase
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
            slot.close()
            if present:closeSlot(present)
