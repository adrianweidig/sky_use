"""Resolution-independent SkyUse mark. All coordinates are in logical points."""
from functools import lru_cache
import math
from PIL import Image,ImageDraw,ImageFilter,ImageOps

MAX_DPI=480


def status_origin(screen,size,cursor=None):
    """Keep the compact badge centered and leave a clear lane for the live pointer."""
    left,top,w,h=screen
    width,height=size
    center=left+(w-width)//2
    if cursor:
        x,y,sprite=cursor
        if (x<center+width and x+sprite.width>center
                and y<top+height and y+sprite.height>top):
            # Fixed slots avoid chasing the cursor during a drag. Use the
            # second row only on a display too narrow for a clear side slot.
            side=width+sprite.width
            if center+side+width<=left+w:return center+side,top
            if center-side>=left:return center-side,top
            return center,top+min(max(0,h-height),height+sprite.height)
    return center,top


def gradient(size,top,bottom,across=False):
    ramp=Image.linear_gradient("L")
    if across:ramp=ramp.transpose(Image.Transpose.ROTATE_90)
    return ImageOps.colorize(ramp.resize(size),top,bottom).convert("RGBA")


def rounded(vertices,radii):
    """Sample rounded corners as quadratic arcs, keeping the hotspot exact."""
    for i,((x,y),radius) in enumerate(zip(vertices,radii,strict=True)):
        if not radius:
            yield x,y
            continue
        def inward(neighbor):
            dx,dy=neighbor[0]-x,neighbor[1]-y
            k=radius/math.hypot(dx,dy)
            return x+k*dx,y+k*dy
        a,b=inward(vertices[i-1])
        c,d=inward(vertices[(i+1)%len(vertices)])
        for p in range(9):
            t=p/8
            yield a*(1-t)**2+2*x*t*(1-t)+c*t*t,b*(1-t)**2+2*y*t*(1-t)+d*t*t


def sparkle(x,y,r):
    for i in range(48):
        angle=i*math.pi/24
        yield x+r*math.cos(angle)**3,y+r*math.sin(angle)**3


@lru_cache(maxsize=16)
def arrow(edge,pressed=False,small=False):
    # Keep at least three samples per pixel on a 500% desktop.
    k=max(9,math.ceil(edge*3/68))
    n=k*68
    z=.89 if pressed else 1.
    size=n,n
    def pos(x,y):return round((34+x*z)*k),round((34+y*z)*k)
    def path(seq):return [pos(x,y) for x,y in seq]
    def width(x):return max(1,round(k*x*z))
    def stroke(draw,points,color,w):
        draw.line(points+points[:1],fill=color,width=width(w),joint="curve")
        # Round each join, including very short segments on concave curves.
        r=(width(w)-1)/2
        for a,b in points:draw.ellipse((a-r,b-r,a+r,b+r),fill=color)
    contour=path(rounded([(0,0),(2.65,25.9),(9.05,18.75),(14.6,29.3),
                           (20.55,26.1),(14.9,15.95),(24.65,14.95)],
                          [0,2.4,1.05,1.8,1.8,1.1,2.45]))
    star=path(sparkle(17.2,2.35,4.35))
    mask=Image.new("L",size)
    ImageDraw.Draw(mask).polygon(contour,fill=255)
    body=Image.new("RGBA",size)
    if not small:
        sh=Image.new("L",size)
        for points in (contour,star):
            stroke(ImageDraw.Draw(sh),[(x,y+width(1.7)) for x,y in points],147,4.1)
        shadow=Image.new("RGBA",size,"#050919")
        shadow.putalpha(sh.filter(ImageFilter.GaussianBlur(width(1.35))))
        body.alpha_composite(shadow)
    d=ImageDraw.Draw(body)
    if not small:stroke(d,contour,"#141328",4.55)
    fill=Image.new("RGBA",size)
    fill.paste(gradient((n,31*k),"#ffacdd" if not pressed else "#ff8fc9","#e9338e"),(0,34*k))
    facet=Image.new("L",size)
    ImageDraw.Draw(facet).polygon(path([(0,0),(10.8,15.7),(19.2,32),(31,31),(30,0)]),fill=255)
    fill.paste("#ff3f98",(0,0,n,n),facet)
    ImageDraw.Draw(fill).line(path([(0,0),(10.8,15.7),(19.2,32)]),fill="#ffd2ea",width=width(.52))
    body.paste(fill,(0,0),mask)
    stroke(d,contour,"#fff5fb" if not small else "#ffd6eb",1.42 if not small else .95)
    if not small:stroke(d,star,"#191632",2.0)
    d.polygon(star,fill="#ff80ba" if small else "#ff62ac")
    if not small:stroke(d,star,"#ffecf6",.72)
    x,y=pos(23.4,-1.7)
    r=width(1.2)
    if not small:
        a=r+width(.8)
        d.ellipse((x-a,y-a,x+a,y+a),fill="#191632")
    d.ellipse((x-r,y-r,x+r,y+r),fill="#fff1fb")
    return body.resize((edge,edge),Image.Resampling.LANCZOS)
