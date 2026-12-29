"""Read-only composition from a single already-authorized image and layout."""
from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image, ImageDraw


def _check(ok):
    if not ok:
        raise ValueError("invalid_overview")


@dataclass(frozen=True)
class Tile:
    index: int
    rect: tuple[int,int,int,int]
    size: tuple[int,int]
    rotation: int

    def local(self, x, y):
        """Map a viewer point to an unrotated display-local pixel, never OS input."""
        _check(type(x) is int and type(y) is int)
        left,top,w,h=self.rect
        if not (left<=x<left+w and top<=y<top+h):
            return None
        width,height=self.size
        cols,rows=(height,width) if self.rotation in (90,270) else self.size
        a=((x-left)*2+1)*cols//(2*w)
        b=((y-top)*2+1)*rows//(2*h)
        if self.rotation==90:
            return b,height-1-a
        if self.rotation==180:
            return width-1-a,height-1-b
        if self.rotation==270:
            return width-1-b,a
        return a,b


@dataclass(frozen=True)
class Overview:
    generation: int
    frame: int
    active: Tile
    strip: tuple[Tile,...]
    image: Image.Image = field(repr=False,compare=False)

    def choose(self, x, y):
        """Selection is for the next local composition. It cannot change focus."""
        for tile in self.strip:
            if tile.local(x,y) is not None:
                return tile.index
        return None


def compose(raw, source_size, bounds, displays, *, frame, generation, size=(1024,640),
            active=0, rotations=None):
    """Combine the primary view and ordered thumbnails, preserving aspect ratios.

    Display rectangles refer to one virtual desktop. A gap between monitors
    cannot be targeted. The caller has already selected the entire source.
    """
    _check(type(raw) in (bytes,bytearray) and len(source_size)==2 and len(size)==2 and len(bounds)==4)
    _check(all(type(v) is int for v in (*source_size,*bounds,*size,frame,generation,active)))
    sw,sh=source_size
    left,top,width,height=bounds
    dw,dh=size
    _check(1<=sw<=min(4096,width) and 1<=sh<=min(4096,height) and len(raw)==sw*sh*4
           and 256<=dw<=2048 and 180<=dh<=2048 and frame>0 and generation>0)
    _check(type(displays) in (list,tuple) and 1<=len(displays)<=min(16,dw//40)
           and 0<=active<len(displays))
    if rotations is None:
        rotations=(0,)*len(displays)
    _check(type(rotations) in (tuple,list) and len(rotations)==len(displays)
           and all(type(deg) is int and deg in (0,90,180,270) for deg in rotations))
    rects=[]
    for rect in displays:
        _check(type(rect) in (tuple,list) and len(rect)==4 and all(type(v) is int for v in rect))
        x,y,w,h=rect
        _check(w>0 and h>0 and x>=left and y>=top and x+w<=left+width and y+h<=top+height
               and not any(l<x+w and x<r and t<y+h and y<b for l,t,r,b in rects))
        rects.append((x,y,x+w,y+h))
    src=Image.frombytes("RGB",source_size,bytes(raw),"raw","BGRX")
    out=Image.new("RGB",size,"#101724")

    def fit(index,box):
        x,y,r,b=rects[index]
        # Round inward at source boundaries to exclude a neighbor's edge pixel.
        a,c=((x-left)*sw+width-1)//width,(r-left)*sw//width
        p,q=((y-top)*sh+height-1)//height,(b-top)*sh//height
        _check(a<c and p<q)
        image=src.crop((a,p,c,q))
        angle=rotations[index]
        if angle:
            turn={90:Image.Transpose.ROTATE_270,180:Image.Transpose.ROTATE_180,
                  270:Image.Transpose.ROTATE_90}
            image=image.transpose(turn[angle])
        ow,oh=(b-y,r-x) if angle in (90,270) else (r-x,b-y)
        u,v,w,h=box
        scale=min(w/ow,h/oh,1.)
        w2,h2=max(1,round(ow*scale)),max(1,round(oh*scale))
        px,py=u+(w-w2)//2,v+(h-h2)//2
        out.paste(image.resize((w2,h2),Image.Resampling.LANCZOS),(px,py))
        return Tile(index,(px,py,w2,h2),(r-x,b-y),angle)

    bar=min(136,dh//4) if len(rects)>1 else 0
    main=fit(active,(0,0,dw,dh-bar))
    strip=[]
    if bar:
        draw=ImageDraw.Draw(out)
        draw.rectangle((0,dh-bar,dw,dh),fill="#1D2B3F")
        for i in range(len(rects)):
            x,end=dw*i//len(rects),dw*(i+1)//len(rects)
            tile=fit(i,(x+6,dh-bar+6,end-x-12,bar-12))
            strip.append(tile)
            if i==active:
                u,v,w,h=tile.rect
                draw.rectangle((u-3,v-3,u+w+2,v+h+2),outline="#4FD5FA",width=2)
    return Overview(generation,frame,main,tuple(strip),out)
