"""Window-relative vector annotations and ephemeral ink canvases.

This is SkyUse's own local coordinate profile. It does not import art, call
platform input functions, read the system clipboard or store captured pixels.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache
import math
import re
import time

from PIL import Image, ImageDraw, ImageFont

from .target_export import plain_text


SHAPES = frozenset(("box", "fill", "rect", "line", "platter", "circle", "arc", "polyline", "label"))
ANNOTATIONS = SHAPES | {"canvas", "ink", "angle", "canvasList", "clearAnnotations"}
_PENS = dict(zip(("pen","pen2","pen3","pen4","pen5","pen6","pen7"),
                 ("#3BDAFB","#FB6571","#FFB42B","#81D96E","#A693FF","#F079BD","#F6FAFF")))
_TEXT = {"largeTitle":34, "title1":28, "title2":24, "title3":21, "headline":18,
         "body":16, "callout":15, "subheadline":14, "footnote":13, "caption1":12, "caption2":11}
_COLORS = re.compile(r"#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?")
_MAX_MARKS, _MAX_POINTS = 256, 16384


def require(ok, reason="invalid_annotation"):
    if not ok:
        raise ValueError(reason)


def identifier(value):
    require(type(value) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", value), "invalid_identifier")
    return value


def scalar(value, low, high):
    require(type(value) in (float,int) and low <= value <= high)
    return value


def point(value, size):
    require(type(value) is dict and value.keys() == {"x","y"})
    pair = value["x"],value["y"]
    require(all(type(v) is int and 0 <= v < n for v,n in zip(pair,size)), "outside_canvas")
    return pair


def size_of(value):
    require(type(value) is dict and value.keys() == {"width","height"})
    size = value["width"], value["height"]
    require(all(type(n) is int and 1 <= n <= 2048 for n in size) and math.prod(size) <= 2_000_000)
    return size


def text(value, limit=180):
    require(type(value) is str and 0 < len(value) <= limit and value == plain_text(value), "invalid_label")
    return value


def color(value):
    require(type(value) is str and _COLORS.fullmatch(value), "invalid_color")
    return value


def fields(command, required, optional=()):
    require(type(command) is dict and set(required) <= command.keys()
            and command.keys() <= set(required) | set(optional) | {"type","canvasID"})


def points(values, size, minimum=1):
    require(type(values) is list and minimum <= len(values) <= 2048, "invalid_point_count")
    return tuple(point(p,size) for p in values)


def rectangle(command, size):
    x,y = point(command["origin"],size)
    w,h = size_of(command["size"])
    require(w+x <= size[0] and h+y <= size[1], "outside_canvas")
    return ((x,y),(x+w-1,y+h-1))


@dataclass(frozen=True)
class Style:
    stroke: str = "#3BDAFB"
    fill: str | None = None
    color: str = "#F6FAFF"
    width: float = 3
    text_style: str = "body"

    @classmethod
    def parse(cls, raw):
        require(type(raw) is dict and raw.keys() <= {"fill","stroke","color","width","textStyle"})
        name = raw.get("textStyle","body")
        require(type(name) is str and name in _TEXT)
        stroke = color(raw.get("stroke",raw.get("color",cls.stroke)))
        return cls(stroke, color(raw["fill"]) if "fill" in raw else None,
                   color(raw.get("color",cls.color)),scalar(raw.get("width",3),.5,64),name)


@dataclass(frozen=True)
class Mark:
    kind: str
    points: tuple
    style: Style
    key: str | None = None
    text: str = field(default="",repr=False)
    angles: tuple = ()
    start: float = 0.
    speed: float = 0.
    bitmap: Image.Image | None = field(default=None,repr=False,compare=False)


def shape(command, size):
    kind = command["type"]
    common = ("style", "drawingID")
    style = Style.parse(command.get("style",{}))
    key = identifier(command["drawingID"]) if "drawingID" in command else None
    caption,angles = "",()
    if kind in ("box","fill","rect","platter"):
        extra = ("text",) if kind=="platter" else ()
        fields(command, ("origin","size"), common+extra)
        locations = rectangle(command,size)
        if "text" in command:
            caption = text(command["text"])
    elif kind in ("circle","arc"):
        fields(command, ("center","radius")+(("start","end") if kind=="arc" else ()),common)
        x,y = point(command["center"],size)
        radius = command["radius"]
        require(type(radius) is int and 0 < radius <= min(x,y,size[0]-x-1,size[1]-y-1),"outside_canvas")
        locations = ((x-radius,y-radius),(x+radius,y+radius))
        if kind=="arc":
            angles = tuple(scalar(command[k],-3600,3600) for k in ("start","end"))
            require(0 < abs(angles[1]-angles[0]) <= 360)
    elif kind=="line":
        fields(command, ("from","to"),common)
        locations = point(command["from"],size),point(command["to"],size)
    elif kind=="polyline":
        fields(command, ("points",),common)
        locations = points(command["points"],size,2)
    elif kind=="label":
        fields(command, ("text","at"),common)
        caption = text(command["text"])
        locations = (point(command["at"],size),)
    elif kind=="angle":
        fields(command, ("degrees","at"),common)
        locations = (point(command["at"],size),)
        angles = (scalar(command["degrees"],-3600,3600),)
    else:
        raise ValueError("unsupported_shape")
    return Mark(kind,locations,style,key,caption,angles)


def _path(mark, at):
    """Reveal a stroke by arc length. Elapsed time, not redraw count, controls ink."""
    if not mark.speed or at is None:
        return mark.points
    remaining = max(0., at-mark.start)*mark.speed
    path = [mark.points[0]]
    for a,b in zip(mark.points,mark.points[1:]):
        distance = math.dist(a,b)
        if distance > remaining:
            path.append(tuple(x+(y-x)*remaining/distance for x,y in zip(a,b)))
            break
        remaining -= distance
        path.append(b)
    return path


@lru_cache(maxsize=32)
def _font(px):
    for name in ("segoeui.ttf","DejaVuSans.ttf","Arial.ttf"):
        try:
            return ImageFont.truetype(name,px)
        except OSError:
            pass
    return ImageFont.load_default(size=px)


def paint(image, mark, scale, at):
    """Paint onto a transparent, isolated local layer. The base image is never read."""
    d = ImageDraw.Draw(image,"RGBA")
    style,kind = mark.style,mark.kind
    pts = [(round(x*scale),round(y*scale)) for x,y in _path(mark,at)]
    width = max(1, round(style.width*scale))
    fill = style.fill
    if kind=="bitmap":
        layer = mark.bitmap
        if scale != 1:
            layer=layer.resize(tuple(n*scale for n in layer.size),Image.Resampling.NEAREST)
        image.alpha_composite(layer,pts[0])
    elif kind=="clear":
        d.rectangle(pts,fill=(0,0,0,0))
    elif kind in ("line","polyline","ink","eraser"):
        ink = (0,0,0,0) if kind=="eraser" else style.stroke
        if len(pts)>1:
            d.line(pts,fill=ink,width=width,joint="curve")
        radius=width/2
        for x,y in (pts[0],pts[-1]):
            d.ellipse((x-radius,y-radius,x+radius,y+radius),fill=ink)
    elif kind=="angle":
        x,y=pts[0]
        angle=math.radians(mark.angles[0])
        def offset(distance,turn):
            return (x+distance*scale*math.cos(angle+turn), y+distance*scale*math.sin(angle+turn))
        d.polygon([(x,y),offset(21,2.77),offset(14,math.pi),offset(21,-2.77)],
                  fill=style.stroke,outline=style.color,width=scale)
    elif kind=="circle":
        d.ellipse(pts,fill=fill,outline=style.stroke,width=width)
    elif kind=="arc":
        d.arc(pts,*mark.angles,fill=style.stroke,width=width)
    elif kind=="fill":
        d.rectangle(pts,fill=fill or style.stroke)
    elif kind in ("box","rect","platter"):
        if kind=="rect":
            d.rectangle(pts,outline=style.stroke,fill=fill,width=width)
        else:
            d.rounded_rectangle(pts,radius=scale*(10 if kind=="platter" else 6),
                                outline=style.stroke,fill=fill or ("#10233BF0" if kind=="platter" else None),
                                width=width)
    if mark.text:
        x,y=pts[0]
        x2,y2 = pts[-1] if kind=="platter" else (image.width-1,image.height-1)
        pad=4*scale
        font=_font(scale*_TEXT[style.text_style])
        label=mark.text
        available=x2-x-2*pad
        if available<=0 or y2-y<font.size+pad:
            return
        if d.textlength(label,font=font)>available:
            lo,hi=0,len(label)
            while lo<hi:
                mid=(lo+hi+1)//2
                if d.textlength(label[:mid]+"…",font=font)<=available:
                    lo=mid
                else:
                    hi=mid-1
            if not lo:
                return
            label=label[:lo]+"…"
        if kind=="label":
            w=round(d.textlength(label,font=font))+pad*2
            d.rounded_rectangle((x,y,x+w,y+font.size+pad*2),radius=pad,fill=fill or "#10233BF0")
        d.text((x+pad,y+pad),label,font=font,fill=style.color,anchor="lt")

@dataclass(frozen=True, eq=False)
class Layer:
    """A rendered, input-transparent view. Offsets and output size are host supplied."""
    origin: tuple
    image: Image.Image = field(repr=False)

    def raster(self, ratio=1):
        output=self.image
        if ratio!=1:
            output=output.resize(tuple(n*ratio for n in self.image.size),Image.Resampling.LANCZOS)
        return *self.origin,output


class Canvas:
    def __init__(self, size, title=""):
        self.size = size_of(dict(zip(("width","height"),size,strict=True)))
        self.title = title
        self.background = self.selection = self.clip = self.pending = None
        self.marks = []
        self.version = 0

    def clear(self):
        self.marks.clear()
        self.background = self.selection = self.clip = self.pending = None
        self.version += 1

    def _commit(self, mark):
        marks = [m for m in self.marks if mark.key is None or m.key!=mark.key]
        marks.append(mark)
        require(len(marks)<=_MAX_MARKS and sum(len(m.points) for m in marks)<=_MAX_POINTS,
                "drawing_budget")
        require(sum(math.prod(m.bitmap.size) for m in marks if m.bitmap is not None)<=4_000_000,
                "ink_clip_budget")
        self.marks=marks

    def apply(self, command, now):
        kind = command["type"]
        if kind=="clearAnnotations":
            fields(command,(),("drawingID",))
            if "drawingID" not in command:
                self.clear()
                return
            key = identifier(command["drawingID"])
            self.marks = [m for m in self.marks if m.key!=key]
            if self.pending and self.pending[1].key==key:
                self.pending=None
        elif kind=="ink":
            self._ink(command,now)
        else:
            self._commit(shape(command,self.size))
        self.version += 1

    def _ink(self, command, now):
        tool,gesture = command.get("tool"),command.get("gesture")
        require(type(tool) is str and type(gesture) is str)
        if tool=="bg":
            require(gesture in ("on","off"))
            fields(command,("tool","gesture")+(("color",) if gesture=="on" else ()))
            self.background = color(command["color"]) if gesture=="on" else None
            return
        if tool=="selection":
            self._edit(command,gesture)
            return
        if tool=="text1":
            fields(command,("tool","gesture","text","at"),("style","drawingID"))
            require(gesture=="stroke")
            caption={k:v for k,v in command.items() if k not in ("tool","gesture")}
            self._commit(shape(dict(caption,type="label"),self.size))
            return
        require(tool in _PENS or tool=="eraser", "unknown_tool")
        if gesture in ("stroke","down"):
            fields(command,("tool","gesture","points"),("color","size","speed","drawingID"))
            require(self.pending is None,"stroke_already_active")
            style=Style(stroke=color(command.get("color",_PENS.get(tool,"#FFFFFF"))),
                        width=scalar(command.get("size",14 if tool=="eraser" else 4),.5,64))
            speed=scalar(command.get("speed",0),0,100000)
            mark=Mark("ink" if tool!="eraser" else tool,points(command["points"],self.size),style,
                      identifier(command["drawingID"]) if "drawingID" in command else None,
                      start=now,speed=speed)
            if gesture=="down":
                self.pending=tool,mark
            else:
                self._commit(mark)
            return
        fields(command,("tool","gesture"),("points",))
        require(gesture in ("hold","move","lift") and self.pending and self.pending[0]==tool,
                "no_matching_stroke")
        mark=self.pending[1]
        if "points" in command:
            added=points(command["points"],self.size)
            require(len(added)+len(mark.points)<=2048,"invalid_point_count")
            mark=replace(mark,points=mark.points+added)
        else:
            require(gesture!="move")
        if gesture=="lift":
            self._commit(mark)
            self.pending=None
        else:
            self.pending=tool,mark

    def _edit(self, command, gesture):
        require(self.pending is None,"stroke_already_active")
        required=("tool","gesture")
        if gesture=="stroke":
            fields(command,required+("origin","size"))
            (x,y),(u,v)=rectangle(command,self.size)
            self.selection=(x,y,u+1,v+1)
        elif gesture in ("copy","cut"):
            fields(command,required)
            require(self.selection is not None,"missing_selection")
            # This private clipboard only sees generated ink, never the desktop.
            layer=self.render(selection=False,background=False,scale=1)
            clip=layer.crop(self.selection)
            if gesture=="cut":
                x,y,u,v=self.selection
                self._commit(Mark("clear",((x,y),(u-1,v-1)),Style()))
            self.clip=clip
        elif gesture=="paste":
            fields(command,required+("at",))
            require(self.clip is not None,"missing_ink_clip")
            x,y=point(command["at"],self.size)
            require(x+self.clip.width<=self.size[0] and y+self.clip.height<=self.size[1],"outside_canvas")
            self._commit(Mark("bitmap",((x,y),),Style(),bitmap=self.clip))
        elif gesture=="off":
            fields(command,required)
            self.selection=None
        else:
            raise ValueError("invalid_selection")

    def render(self, at=None, *, scale=2, selection=True, background=True):
        require(type(scale) is int and 1<=scale<=3)
        if at is not None:
            scalar(at,0,1e13)
        size=tuple(n*scale for n in self.size)
        image=Image.new("RGBA",size)
        for mark in self.marks:
            paint(image,mark,scale,at)
        if self.pending:
            paint(image,self.pending[1],scale,at)
        if selection and self.selection:
            x,y,r,b=self.selection
            ImageDraw.Draw(image).rectangle((x*scale,y*scale,r*scale-1,b*scale-1),
                                            outline="#4FADFD",width=scale)
        if background and self.background:
            image=Image.alpha_composite(Image.new("RGBA",size,self.background),image)
        if scale!=1:
            image=image.resize(self.size,Image.Resampling.LANCZOS)
        return image

    def layer(self, region, *, at=None):
        require(type(region) in (tuple,list) and len(region)==4 and
                all(type(v) is int and 0<=v<=32768 for v in region))
        x,y,w,h=region
        require(w and h and w*h<=4_000_000)
        ink=self.render(at)
        if ink.size!=(w,h):
            ink=ink.resize((w,h),Image.Resampling.LANCZOS)
        return Layer((x,y),ink)


class Canvases:
    """Per-owner transient canvases. No filenames or external clipboard channels."""
    def __init__(self, size, *, clock=time.perf_counter):
        self.items={"overlay":Canvas(size)}
        self.clock=clock
        self.selected="overlay"

    def clear(self):
        for canvas in self.items.values():
            canvas.clear()
        self.items.clear()
        self.selected=None

    def get(self, name=None):
        key=self.selected if name is None else identifier(name)
        require(key in self.items,"missing_canvas")
        return self.items[key]

    def archive(self, name):
        """Return a finished named drawing. Never export the preview overlay."""
        from .canvas_archive import pack
        return pack(name,self.get(name))

    def restore(self, data, *, as_name=None):
        """Owner only. Install a fully validated drawing in a new slot."""
        from .canvas_archive import unpack
        require(self.selected is not None and len(self.items)<9,"canvas_limit")
        original,canvas=unpack(data)
        name=original if as_name is None else identifier(as_name)
        require(name!="overlay" and name not in self.items,"canvas_limit_or_duplicate")
        require(sum(math.prod(c.size) for c in self.items.values())+math.prod(canvas.size)
                <=6_000_000,"canvas_limit")
        self.items[name]=canvas
        self.selected=name
        return dict(canvasID=name,version=canvas.version)

    def apply(self, command):
        require(type(command) is dict and type(command.get("type")) is str and
                command["type"] in ANNOTATIONS)
        kind=command["type"]
        if "canvasID" in command:
            identifier(command["canvasID"])
        require(self.selected is not None,"closed")
        if kind=="canvasList":
            require(command.keys()=={"type"})
            return tuple(dict(canvasID=name,size=c.size,version=c.version,active=name==self.selected)
                         for name,c in self.items.items())
        name=command.get("canvasID",self.selected)
        if kind=="canvas":
            action=command.get("action")
            fields(command,("canvasID","action"),("size","title") if action=="open" else ())
            if action=="open":
                require(name!="overlay" and name not in self.items and "size" in command
                        and len(self.items)<9,"canvas_limit_or_duplicate")
                size=size_of(command["size"])
                require(sum(math.prod(c.size) for c in self.items.values())+math.prod(size)
                        <=6_000_000,"canvas_limit")
                self.items[name]=Canvas(size,text(command["title"],96) if "title" in command else "")
                self.selected=name
            elif action=="select":
                self.get(name)
                self.selected=name
            elif action=="close":
                require(name!="overlay")
                self.get(name).clear()
                del self.items[name]
                if name==self.selected:
                    self.selected="overlay"
                return dict(canvasID=name,closed=True)
            else:
                raise ValueError("invalid_canvas_operation")
        else:
            self.get(name).apply(command,self.clock())
        return dict(canvasID=name,version=self.get(name).version)
