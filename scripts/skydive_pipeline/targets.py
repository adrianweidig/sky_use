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
