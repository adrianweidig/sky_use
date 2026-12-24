"""Transient feedback for applied mouse events. No screen reads or input APIs."""
from dataclasses import dataclass
from functools import lru_cache
import math
import os
from threading import Lock
from time import monotonic

from PIL import Image,ImageDraw

if __package__:
    from .brand import MAX_DPI,arrow
else:
    from brand import MAX_DPI,arrow

ACTIONS=frozenset(("move","click","double","right","wheel","down","up"))
HOLD=.62
FADE=.18
PULSE=.32
RADIUS=34


@dataclass(frozen=True)
class Mark:
    point: tuple[int,int]
    kind: str
    time: float


class Pointer:
    """Only keep the latest successful event. A move by the user clears it."""
    def __init__(self,enabled=True,wake=None):
        self.enabled=bool(enabled and os.environ.get("SKYUSE_CURSOR","1")!="0")
        self.wake=wake
        self.lock=Lock()
        self.last=None
        self.drag=False

    def show(self,kind,point,at=None):
        if not self.enabled or kind not in ACTIONS:return
        if not isinstance(point,(list,tuple)) or len(point)!=2 or not all(type(v) is int for v in point):return
        with self.lock:
            self.drag=kind=="down" or self.drag and kind=="move"
            self.last=Mark(tuple(point),"held" if self.drag and kind=="move" else kind,
                           monotonic() if at is None else at)
        if self.wake:self.wake.set()

    def clear(self,old=None):
        with self.lock:
            if old is not None and self.last is not old:return
            if self.last is None:return
            self.last=None
            self.drag=False
        if self.wake:self.wake.set()

    def frame(self,point,focused,dpi,at=None):
        current=self.last
        if not current:return None
        age=(monotonic() if at is None else at)-current.time
        if not focused or point!=current.point or not 0<=age<HOLD+FADE:
            self.clear(current)
            return None
        kind=current.kind
        phase=int(age*20/PULSE) if kind not in ("move","held") and age<PULSE else -1
        if phase<0 and kind not in ("held","down"):kind="move"
        fade=max(0,min(7,int(8*(age-HOLD)/FADE)))
        sprite=render(max(96,min(MAX_DPI,dpi)),kind,phase,fade)
        if self.last is not current:return None
        return point[0]-sprite.width//2,point[1]-sprite.height//2,sprite


@lru_cache(maxsize=112)
def render(dpi,kind,phase,fade):
    """The center of the sprite is the actual hotspot, also on fractional scales."""
    edge=2*round(RADIUS*dpi/96)
    symbol=arrow(edge,kind in ("held","down"))
    if phase>=0:
        k=max(5,math.ceil(edge/34))
        n=2*RADIUS*k
        im=Image.new("RGBA",(n,n))
        d=ImageDraw.Draw(im)
        def ring(r,w,color):
            a=round(n/2-r*k)
            d.ellipse((a,a,n-a-1,n-a-1),outline=color,width=max(1,round(w*k)))
        for delay in ((0,.30) if kind=="double" else (0,)):
            f=(phase/20-delay)/(1-delay)
            if f<0:continue
            radius=4.8+23.5*(1-(1-f)**2)
            a=round(250*(1-f)**.75)
            color=(82,206,255) if kind in ("right","wheel") else (255,76,164)
            ring(radius+1.6,5.1,(18,18,44,a//3))
            ring(radius+.7,3.55,(12,19,43,a//2))
            ring(radius,2.15,(*color,a))
            ring(radius-.05,.72,(255,239,249,a))
        symbol=Image.alpha_composite(im.resize((edge,edge),Image.Resampling.LANCZOS),symbol)
    if fade:
        faded=symbol.copy()
        faded.putalpha(symbol.getchannel("A").point(lambda a:round(a*(8-fade)/8)))
        return faded
    return symbol
