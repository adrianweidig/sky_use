"""Common UI Automation hit semantics for inspection and guarded execution."""


class IncompleteScan(RuntimeError):
    """The provider did not return a complete set. Never act on a partial hit."""


def controls(result,region=None):
    if result.get("incomplete"):
        raise IncompleteScan("Windows-Suche unvollständig. Ausschnitt verkleinern oder OCR verwenden.")
    return visible(result["targets"],region)


def visible(items,region=None):
    """Deduplicate near-identical wrappers without merging different controls.

    Coordinates are physical pixels relative to the selected window. The click
    centre must be inside the half-open search box. Different roles, names,
    or edges beyond the rounding tolerance always remain separate.
    """
    if region is not None:
        x,y,w,h=region
    seen={}
    result=[]
    for item in items:
        box=item.get("box")
        if not (isinstance(box,(tuple,list)) and len(box)==4 and
                all(type(n) is int for n in box) and min(box[2:])>=4):continue
        left,top,width,height=box
        cx,cy=left+width//2,top+height//2
        if region is not None and not (x<=cx<x+w and y<=cy<y+h):continue
        label=" ".join(item["label"].casefold().split())
        if not label:continue
        edges=(left,top,left+width,top+height)
        bucket=seen.setdefault((label,item.get("role","")),[])
        if any(max(abs(a-b) for a,b in zip(old,edges))<=2 for old in bucket):continue
        bucket.append(edges)
        result.append(item)
    return result


def _marker(image,role,line,bounds,side):
    """Check for a small distinct square or round mark at one end of the row."""
    from statistics import median
    x,y,bw,bh=line
    left,top,right,bottom=bounds
    extent=bottom-top
    if not 16<=extent<=160 or bw<=bh:
        return False
    width=min(right-left,extent)
    if side=="left":
        if abs(x-left)>extent//3:
            return False
        tile=image.crop((left,top,left+width,bottom))
    else:
        if abs(x+bw-right)>extent//3:
            return False
        from PIL import Image
        tile=image.crop((right-width,top,right,bottom)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    pixels=tile.convert("L").tobytes()
    bg=median(pixels)
    dark=[abs(v-bg)>=36 for v in pixels]
    def column(i):
        return sum(dark[i::width])>=2
    # A separate shape, with an empty column before the actual caption.
    begin=next((i for i in range(width) if column(i)),width)
    end=next((i for i in range(begin,width) if not column(i)),width)
    span=end-begin
    if not (begin<=extent//3 and end<width and 6<=span<=.72*extent and bw>span*1.5):
        return False
    ys=[j for j in range(extent) if any(dark[j*width+begin:j*width+end])]
    if not ys:
        return False
    lo,hi=ys[0],ys[-1]+1
    height=hi-lo
    if not (.73*span<=height<=1.35*span and abs(lo+hi-extent)<=.38*extent):
        return False
    # Both caps and both vertical sides must exist, even for an empty mark.
    pad=max(2,span//5)
    def row(j):
        return sum(dark[j*width+begin:j*width+end])
    need=.64 if role=="check" else .23
    return (min(max(row(j) for j in range(lo,lo+pad)),max(row(j) for j in range(hi-pad,hi)))>=need*span
            and min(max(sum(dark[i::width]) for i in range(begin,begin+pad)),
                    max(sum(dark[i::width]) for i in range(end-pad,end)))>=need*height)


def corroborated_point(goal, accessible, ocr, region, image):
    """Match complete names in window coordinates against lines in the delivered preview.

    The host supplies both observations from the same authorized view. A
    check glyph may be attached to a word by OCR. Never ignore that prefix
    unless a separate, unique checkbox or radio control bears the exact name.
    """
    def require(ok):
        if not ok:
            raise ValueError("unconfirmed_control")

    def label(value):
        require(type(value) is str and 0<len(value)<120 and value.isprintable())
        return " ".join(value.casefold().split())

    def items(result,limit):
        require(type(result) is dict and not result.get("incomplete") and not result.get("error")
                and type(result.get("targets")) in (list,tuple) and 0<len(result["targets"])<limit)
        for part in result["targets"]:
            require(type(part) is dict and type(part.get("box")) in (list,tuple)
                    and len(part["box"])==4 and all(type(n) is int for n in part["box"])
                    and min(part["box"][2:])>=2 and type(part.get("role")) is str)
            yield label(part.get("label")),part["role"],tuple(part["box"])

    name=label(goal)
    require(name)
    x0,y0,rw,rh=region
    w,h=image.size
    def physical(x,y):
        return x0+((2*x+1)*rw)//(2*w),y0+((2*y+1)*rh)//(2*h)
    def inside(box,xy):
        x,y,bw,bh=box
        return x<=xy[0]<x+bw and y<=xy[1]<y+bh

    peers=list(items(accessible,2049))
    matching=[row for row in peers if row[0]==name]
    require(len(matching)==1)
    target=matching[0]
    _,role,box=target
    require(role in ("button","check","radio","tab","item","menu","link","tree","input"))
    left,top,width,height=box
    require(x0<=left and y0<=top and left+width<=x0+rw and top+height<=y0+rh)
    projected=(round((left-x0)*w/rw),round((top-y0)*h/rh),
               round((left+width-x0)*w/rw),round((top+height-y0)*h/rh))
    markers={"check":("□","☐","☑","✓","[ ]","[]","c]","d","ü"),
             "radio":("o","@","○","◯","◉","●","◎")}
    hits=[]
    for value,source,(x,y,bw,bh) in items(ocr,400):
        require(source=="text" and x>=0 and y>=0 and x+bw<=w and y+bh<=h)
        if not inside(box,physical(x,y)) or not inside(box,physical(x+bw-1,y+bh-1)):
            continue
        if value!=name:
            side=next(("left" if value==g+" "+name else "right" for g in markers.get(role,())
                       if value in (g+" "+name,name+" "+g)),None)
            if not side or not _marker(image,role,(x,y,bw,bh),projected,side):
                continue
        center=(x+bw//2,y+bh//2)
        require(not any(row is not target and inside(row[2],physical(*center)) for row in peers))
        hits.append(center)
    require(len(hits)==1)
    return dict(x=hits[0][0],y=hits[0][1])
