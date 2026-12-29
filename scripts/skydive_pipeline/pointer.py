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
    from .cursor_motion import reduced_motion, spring
else:
    from brand import MAX_DPI,arrow
    from cursor_motion import reduced_motion, spring

ACTIONS=frozenset(("move","click","double","right","middle","wheel","hwheel","down","up"))
HOLD=.62
FADE=.18
PULSE=.32
RADIUS=34


@dataclass(frozen=True)
class Mark:
    point: tuple[int,int]
    kind: str
    time: float
    trail: tuple = ()


class Pointer:
    """Only keep the latest successful event. A move by the user clears it."""
    def __init__(self,enabled=True,wake=None):
        self.enabled=bool(enabled and os.environ.get("SKYUSE_CURSOR","1")!="0")
        self.wake=wake
        self.lock=Lock()
        self.last=None
        self.drag=False
        self.reduced=reduced_motion()

    def show(self,kind,point,at=None):
        if not self.enabled or kind not in ACTIONS:return
        if not isinstance(point,(list,tuple)) or len(point)!=2 or not all(type(v) is int for v in point):return
        with self.lock:
            now=monotonic() if at is None else at
            old=self.last
            trail=()
            if (not self.reduced and old and kind=="move" and old.kind in ("move","down","held")
                    and 0<now-old.time<.06 and old.point!=tuple(point)):
                # Retain short-lived offsets of acknowledged samples only.
                dx,dy=old.point[0]-point[0],old.point[1]-point[1]
                prior=((0,0,old.time),)+old.trail
                trail=tuple((x+dx,y+dy,t) for x,y,t in prior[:5] if now-t<.08)
            self.drag=kind=="down" or self.drag and kind=="move"
            self.last=Mark(tuple(point),"held" if self.drag and kind=="move" else kind,
                           now,trail)
        if self.wake:self.wake.set()

    def clear(self,old=None):
        with self.lock:
            if old is not None and self.last is not old:return
            if self.last is None:return
            self.last=None
            self.drag=False
        if self.wake:self.wake.set()

    def prepare(self,dpi):
        """Rasterize only at DPI changes, never on the first button event."""
        if not self.enabled:return
        edge=2*round(RADIUS*max(96,min(MAX_DPI,dpi))/96)
        arrow(edge,False)
        arrow(edge,True)
        if not self.reduced:radial(edge)

    def frame(self,point,focused,dpi,at=None,*,renderer=None):
        current=self.last
        if not current:return None
        age=(monotonic() if at is None else at)-current.time
        if not focused or point!=current.point or not 0<=age<HOLD+FADE:
            self.clear(current)
            return None
        kind=current.kind
        phase=int(age*20/PULSE) if kind not in ("move","held") and age<PULSE else -1
        if self.reduced:phase=-1
        if phase<0 and kind not in ("held","down"):kind="move"
        fade=max(0,min(7,int(8*(age-HOLD)/FADE)))
        dpi=max(96,min(MAX_DPI,dpi))
        sprite=(renderer or raster)(dpi,kind,phase,fade,current,age)
        if self.last is not current:return None
        return point[0]-sprite.width//2,point[1]-sprite.height//2,sprite


def raster(dpi,kind,phase,fade,current,age):
    sprite=render(dpi,kind,phase,fade)
    if current.trail and age<.08:
        sprite=trace(sprite,current,age)
    return sprite


def ribbon(center,current,age):
    """Share one trail geometry between the portable and D3D11 renderers."""
    remaining=center*.86
    previous=(0.,0.)
    prior=current.time
    released=spring(1,0,74,age)[0]
    for dx,dy,stamp in current.trail:
        elapsed=current.time-stamp+age
        if elapsed>=.08 or prior<=stamp:break
        norm=math.dist(previous,(dx,dy))
        if not norm:break
        speed=min(1.,norm/(prior-stamp)/(center*100))
        amount=min(remaining,norm)
        end=tuple(a+(b-a)*amount/norm for a,b in zip(previous,(dx,dy)))
        strength=spring(1,0,62,elapsed)[0]*(.4+.6*speed)
        yield previous,end,released,strength,remaining,amount
        remaining-=amount
        if remaining<.5:break
        previous,prior=end,stamp


def trace(sprite,current,age):
    """Taper a speed-sensitive ribbon along confirmed segments, within the sprite."""
    center=sprite.width//2
    scale=2 if center<85 else 1
    trail=Image.new("RGBA",(sprite.width*scale,sprite.height*scale))
    draw=ImageDraw.Draw(trail)
    segments=[]
    for previous,end,released,strength,remaining,amount in ribbon(center,current,age):
        steps=max(1,math.ceil(amount/(center*.072)))
        def coord(a,b,t):
            return round(scale*(center+(a+(b-a)*t)*released))
        for i in range(steps):
            tail=tuple(coord(a,b,i/steps) for a,b in zip(previous,end))
            tip=tuple(coord(a,b,(i+1)/steps) for a,b in zip(previous,end))
            alpha=strength*(remaining-amount*i/steps)/(center*.86)
            width=max(1,round(scale*center*.18*math.sqrt(alpha)))
            segments.append((tail,tip,alpha,width))
    if not segments:return sprite
    for start,end,alpha,width in reversed(segments):
        draw.line((start,end),fill=(83,204,255,round(176*alpha)),width=width)
    if scale>1:trail=trail.resize(sprite.size,Image.Resampling.BOX)
    return Image.alpha_composite(trail,sprite)


@lru_cache(maxsize=4)
def radial(edge):
    """Reusable radial indices in logical points. Mirror around the hotspot."""
    half=edge//2
    rows=[]
    for y in range(half):
        left=bytes(min(255,round(math.hypot(x+.5-half,y+.5-half)*255/half)) for x in range(half))
        rows.append(left+left[::-1])
    return Image.frombytes("P",(edge,edge),b"".join(rows+rows[::-1]))


def ripple(edge,kind,phase):
    # Analytic sub-pixel coverage. Work per ring scales with the number of
    # palette entries, without a new oversampled backing store per frame.
    palette=bytearray(1024)
    edge_width=2*RADIUS/edge
    for delay in ((0,.30) if kind=="double" else (0,)):
        f=(phase/20-delay)/(1-delay)
        if f<0:continue
        radius=4.8+23.5*(1-(1-f)**2)
        opacity=250*(1-f)**.75
        color=(82,206,255) if kind in ("right","middle","wheel","hwheel") else (255,76,164)
        for index in range(max(0,int((radius-5)*255/RADIUS)),min(255,1+math.ceil((radius+3)*255/RADIUS))):
            distance=index*RADIUS/255-radius
            alpha=0.
            rgb=(0,0,0)
            for outer,width,tone,level in ((1.6,5.1,(18,18,44),.33),(.7,3.55,(12,19,43),.5),
                                            (0,2.15,color,1),(-.05,.72,(255,239,249),1)):
                coverage=min(1.,.5+min(outer-distance,distance-outer+width)/edge_width)
                if coverage<=0:continue
                rgb=tuple(round(a+(b-a)*coverage) for a,b in zip(rgb if alpha else tone,tone))
                alpha+=coverage*(level-alpha)
            if alpha:
                base=4*index
                level=round(opacity*alpha)
                if delay and palette[base+3]:
                    # Preserve the first pulse under the second one. Both
                    # renderers use source-over, including partial edges.
                    old=palette[base+3]*(1-level/255)
                    combined=level+old
                    rgb=tuple(round((v*level+palette[base+i]*old)/combined)
                              for i,v in enumerate(rgb))
                    level=round(combined)
                palette[base:base+4]=bytes((*rgb,level))
    layer=radial(edge).copy()
    layer.putpalette(palette,rawmode="RGBA")
    return layer.convert("RGBA")


def is_pressed(kind,phase):
    return kind in ("held","down") or (kind in ("click","right","middle","double")
                                       and (0<=phase<3 or kind=="double" and 6<=phase<9))


@lru_cache(maxsize=112)
def render(dpi,kind,phase,fade):
    """The center of the sprite is the actual hotspot, also on fractional scales."""
    edge=2*round(RADIUS*dpi/96)
    symbol=arrow(edge,is_pressed(kind,phase))
    if phase>=0:
        symbol=Image.alpha_composite(ripple(edge,kind,phase),symbol)
    if fade:
        faded=symbol.copy()
        faded.putalpha(symbol.getchannel("A").point(lambda a:round(a*(8-fade)/8)))
        return faded
    return symbol
