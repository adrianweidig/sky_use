"""Bind one visual selection to the last explicit crop. No stored screenshots."""
from hashlib import blake2s
from io import BytesIO
import re
from secrets import token_bytes,token_hex
from time import perf_counter as clock

TILE=16
STALE="Vorschau ersetzt, abgelaufen oder Fenster geändert. Bildausschnitt erneut prüfen."


class ChangedTarget(ValueError):
    """Suggest a smaller view for inspection. Never authorize a retry."""
    def __init__(self,region,points):
        super().__init__("Ziel im Bildausschnitt verändert. Erneut visuell prüfen.")
        x,y,w,h=region
        left=max(x,min(p[0] for p in points)-48)
        top=max(y,min(p[1] for p in points)-48)
        right=min(x+w,max(p[0] for p in points)+49)
        bottom=min(y+h,max(p[1] for p in points)+49)
        smaller=[left,top,right-left,bottom-top]
        self.details=dict(code="preview_changed",stopped=True,
            next="Schritt vor der Eingabe gestoppt. Bisherige Wirkung prüfen. Nur bei Freigabe den markierten Bereich neu ansehen. Kein automatischer Versuch.")
        if tuple(smaller)!=tuple(region) and min(smaller[2:])>=8:
            self.details["suggested_region"]=smaller


def validate_point(step):
    if step.get("via")!="preview":
        if "point" in step:raise ValueError("point erfordert via=preview.")
        return
    p=step.get("point")
    if (type(p) is not list or len(p)!=2 or not all(type(v) is int and 0<=v<1024 for v in p)
            or not isinstance(step.get("anchor"),str) or not re.fullmatch("[0-9a-f]{16}",step["anchor"])
            or {"region","choices","history","colors","tolerance","follow_ms"} & step.keys()):
        raise ValueError("via=preview benötigt anchor und point aus dem letzten Bildausschnitt.")


def open_image(data):
    from PIL import Image
    with Image.open(BytesIO(data),formats=("JPEG",)) as image:
        if max(image.size)>1024 or min(image.size)<1:raise ValueError("Ungültige Bildgröße.")
        return image.convert("RGB")


class Preview:
    def __init__(self,state,region,jpeg):
        image=open_image(jpeg)
        self.token=token_hex(8)
        self.expires=clock()+45
        self.identity=(state["window"],state["generation"],tuple(state["bounds"]))
        self.region=tuple(region)
        self.size=image.size
        self.key=token_bytes(16)
        self.cells=self.index(image)

    def index(self,image):
        # Split packed RGB into short strips. Avoid constructing a PIL image
        # and a new encoder per tile. The grid and digests are byte-identical.
        pixels=image.tobytes()
        width,height=image.size
        stride=3*width
        cells={}
        for y in range(0,height,TILE):
            rows=[pixels[k:k+stride] for k in range(y*stride,min(len(pixels),(y+TILE)*stride),stride)]
            for x in range(0,width,TILE):
                p=x*3
                data=b"".join([line[p:p+3*TILE] for line in rows])
                cells[x,y]=blake2s(data,key=self.key,digest_size=12).digest()
        return cells

    def digest(self,image,x,y):
        cell=image.crop((x,y,min(x+TILE,image.width),min(y+TILE,image.height)))
        return blake2s(cell.tobytes(),key=self.key,digest_size=12).digest()

    def check(self,state,step):
        validate_point(step)
        if (step.get("via")!="preview" or self.token!=step["anchor"] or clock()>=self.expires
                or not state.get("foreground") or
                (state["window"],state["generation"],tuple(state["bounds"]))!=self.identity):
            raise ValueError(STALE)

    def verify(self,jpeg,step):
        image=open_image(jpeg)
        if image.size!=self.size:raise ValueError(STALE)
        def physical(p):
            if (not isinstance(p,list) or len(p)!=2 or
                    not all(type(v) is int and 0<=v<cap for v,cap in zip(p,self.size))):
                raise ValueError("Ziel liegt außerhalb des Bildausschnitts.")
            # Center of the displayed pixel in the unscaled, window-relative region.
            return tuple(origin+((2*v+1)*extent)//(2*cap)
                         for origin,extent,v,cap in zip(self.region[:2],self.region[2:],p,self.size))
        markers=[step["point"]]
        if step.get("action")=="drag":markers.append(step["to"])
        points=[physical(p) for p in markers]
        for p in markers:
            x,y=p
            a,b=x//TILE*TILE,y//TILE*TILE
            for i in range(a-TILE,a+TILE+1,TILE):
                for j in range(b-TILE,b+TILE+1,TILE):
                    if (i,j) in self.cells and self.digest(image,i,j)!=self.cells[i,j]:
                        raise ChangedTarget(self.region,points)
            tile=image.crop((max(0,x-30),max(0,y-30),min(image.width,x+31),min(image.height,y+31)))
            if max(hi-lo for lo,hi in tile.getextrema())<12:
                raise ValueError("Kein eindeutig sichtbares Bildziel.")
        return points[0],points[1] if len(points)>1 else None
