"""Bind one visual selection to the last explicit crop. No stored screenshots."""
from hashlib import blake2s
from io import BytesIO
import re
from secrets import token_bytes,token_hex
from time import perf_counter as clock

TILE=16
STALE="Vorschau ersetzt, abgelaufen oder Fenster geändert. Bildausschnitt erneut prüfen."


class MissingTarget(ValueError):
    """Raised only before the reviewed input has been issued."""

    def __init__(self):
        super().__init__("Kein eindeutig sichtbares Bildziel.")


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
        self.compare_radius=self.end_compare_radius=46
        def physical(p):
            if (not isinstance(p,list) or len(p)!=2 or
                    not all(type(v) is int and 0<=v<cap for v,cap in zip(p,self.size))):
                raise ValueError("Ziel liegt außerhalb des Bildausschnitts.")
            # Center of the displayed pixel in the unscaled, window-relative region.
            return tuple(origin+((2*v+1)*extent)//(2*cap)
                         for origin,extent,v,cap in zip(self.region[:2],self.region[2:],p,self.size))
        markers=[step["point"]]
        if step.get("action")=="drag":
            markers.append(step["to"])
            markers.extend(step.get("waypoints",()))
        points=[physical(p) for p in markers]
        self.route_points=tuple(points[2:])
        for n,p in enumerate(markers):
            x,y=p
            a,b=x//TILE*TILE,y//TILE*TILE
            for i in range(a-TILE,a+TILE+1,TILE):
                for j in range(b-TILE,b+TILE+1,TILE):
                    if (i,j) in self.cells and self.digest(image,i,j)!=self.cells[i,j]:
                        raise ChangedTarget(self.region,points)
            # An intermediate point may intentionally be on a blank surface.
            # Its neighborhood must match, only the two targets need edges.
            if n>1:continue
            tile=image.crop((max(0,x-30),max(0,y-30),min(image.width,x+31),min(image.height,y+31)))
            if max(hi-lo for lo,hi in tile.getextrema())<12:
                radius=bounded_fill(image,x,y)
                if not radius:
                    raise MissingTarget()
                # The reference must match the complete outline as well as
                # the center. A moving or expanding solid control is stale.
                for i in range(max(0,(x-radius)//TILE*TILE), min(image.width,x+radius+1), TILE):
                    for j in range(max(0,(y-radius)//TILE*TILE), min(image.height,y+radius+1), TILE):
                        if self.digest(image,i,j)!=self.cells[i,j]:
                            raise ChangedTarget(self.region,points)
                scale=max(self.region[2]/image.width,self.region[3]/image.height)
                physical_radius=max(46,int(radius*scale)+2)
                if n==0:self.compare_radius=physical_radius
                else:self.end_compare_radius=physical_radius
        return points[0],points[1] if len(points)>1 else None


def outlined_field(image,x,y,color):
    """A pale empty entry can be identifiable by its complete colored outline.

    Check all four sides, including the long edges far away from the point.
    No retargeting. The caller also checks the entire area against the stored
    preview and expands the native last-moment comparison to that area.
    """
    pixels=image.load()
    def light(c):
        return (c[0]+2*c[1]+c[2])//4
    base=light(color)
    def border(a,b):
        c=pixels[a,b]
        return max(c)-min(c)>=36 and abs(light(c)-base)>=46
    edges=[]
    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
        for distance in range(24,482 if dx else 172):
            u,v=x+dx*distance,y+dy*distance
            if not (6<=u<image.width-6 and 6<=v<image.height-6):
                return None
            if border(u,v) and border(u+dx,v+dy):
                edges.append((u,v,distance))
                break
        else:
            return None
    (right,_,_), (left,_,_), (_,bottom,_), (_,top,_)=edges
    width,height=right-left,bottom-top
    if not (1.7*height <= width <= 16*height and width*height <= image.width*image.height*0.4):
        return None
    # Leave space for a caret next to either end of the entry.
    inside=image.crop((left+8,top+5,right-7,bottom-4))
    if any(lo<c-22 or hi>c+22 for c,(lo,hi) in zip(color,inside.getextrema())):
        return None
    # JPEG antialiasing can move the inside edge by one pixel at a corner.
    for row,outer in ((top,top-1),(bottom,bottom+1)):
        if not all(border(col,row) or border(col,outer) for col in range(left+1,right)):
            return None
    for col,outer in ((left,left-1),(right,right+1)):
        if not all(border(col,row) or border(outer,row) for row in range(top+1,bottom)):
            return None
    return max(edge[2] for edge in edges)+6


def bounded_fill(image,x,y):
    """Find a uniform control with four strong boundaries.

    All twelve scan lines must cross a persistent edge in this crop. An
    unbounded surface, video noise or one nearby label is insufficient.
    Off-center selections also require an unobstructed, closed rectangle.
    """
    color=image.getpixel((x,y))
    luma=lambda c:(c[0]+2*c[1]+c[2])//4
    center=luma(color)
    if max(color)-min(color)<32:
        return outlined_field(image,x,y,color)
    distances=[]
    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
        lines=[]
        for offset in (-12,0,12):
            run=0
            for d in range(24,321):
                a,b=x+dx*d+dy*offset,y+dy*d+dx*offset
                if not (0<=a<image.width and 0<=b<image.height):
                    return None
                value=image.getpixel((a,b))
                run=run+1 if abs(luma(value)-center)>=32 else 0
                if run>=4:
                    lines.append(d)
                    break
            else:
                return None
        if max(lines)-min(lines)>6:
            return None
        distances.append(max(lines))
    if any(max(a,b)>1.65*min(a,b) for a,b in (distances[:2],distances[2:])):
        # Distances include three pixels beyond the first exterior pixel.
        # Check the complete fill and two continuous lines along each side.
        # Never move the proposed coordinate to the inferred center.
        right,left,bottom,top=distances
        x0,x1,y0,y1=x-left+3,x+right-3,y-top+3,y+bottom-3
        inside=image.crop((x0+5,y0+5,x1-4,y1-4))
        if any(lo<c-22 or hi>c+22 for c,(lo,hi) in zip(color,inside.getextrema())):
            return None
        pixels=image.load()
        for pad in (1,2):
            for u in range(x0+1,x1):
                if min(abs(luma(pixels[u,v])-center) for v in (y0-pad,y1+pad))<24:
                    return None
            for v in range(y0+1,y1):
                if min(abs(luma(pixels[u,v])-center) for u in (x0-pad,x1+pad))<24:
                    return None
    return max(distances)+2
