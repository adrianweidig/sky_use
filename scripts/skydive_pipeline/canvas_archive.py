"""Versioned, owner-supplied drawing bytes. No file or clipboard operations.

This is a SkyUse document. The header covers inert drawing geometry only.
Raw RGBA cutouts come after the bounded JSON. No codecs, embedded paths,
dispatch functions, live capture layers or serialized Python objects.
"""
from __future__ import annotations

import json
import struct
from PIL import Image

from .annotations import (Canvas,Mark,SHAPES,Style,_MAX_MARKS,_MAX_POINTS,
                          color,identifier,point,rectangle,require,shape,size_of,text)

_MAGIC=b"SKYINK\x01"
_LIMIT=1_048_576
_RASTER_LIMIT=4_000_000*4


def _point(pair):
    return dict(x=pair[0],y=pair[1])


def _size(extent):
    return dict(width=extent[0],height=extent[1])


def _command(mark,rasters):
    p=mark.points
    style=mark.style
    kind=mark.kind
    if kind=="bitmap":
        rasters.append(mark.bitmap.tobytes("raw","RGBA"))
        return dict(type=kind,at=_point(p[0]),size=_size(mark.bitmap.size))
    item=dict(type=kind)
    if kind in ("box","rect","platter","fill","clear"):
        item.update(origin=_point(p[0]),size=_size((p[1][0]-p[0][0]+1,p[1][1]-p[0][1]+1)))
        if kind=="clear":
            return item
    elif kind in ("circle","arc"):
        r=(p[1][0]-p[0][0])//2
        item.update(center=_point((p[0][0]+r,p[0][1]+r)),radius=r)
        if kind=="arc":
            item.update(start=mark.angles[0],end=mark.angles[1])
    elif kind=="line":
        item.update({"from":_point(p[0]),"to":_point(p[1])})
    elif kind in ("polyline","ink","eraser"):
        item.update(points=list(map(_point,p)))
    elif kind in ("angle","label"):
        item.update(at=_point(p[0]))
        if kind=="angle":
            item.update(degrees=mark.angles[0])
    else:
        raise ValueError("invalid_drawing")
    if mark.key is not None:
        item["drawingID"]=mark.key
    if kind in ("ink","eraser"):
        item.update(type="ink",tool="pen" if kind=="ink" else "eraser",gesture="stroke",
                    color=style.stroke,size=style.width)
    else:
        item["style"]=dict(stroke=style.stroke,color=style.color,width=style.width,textStyle=style.text_style)
        if style.fill is not None:
            item["style"]["fill"]=style.fill
        if mark.text:
            item["text"]=mark.text
    return item


def pack(name,canvas):
    require(identifier(name)!="overlay" and canvas.pending is None,"unfinished_or_live_canvas")
    rasters=[]
    document=dict(canvasID=name,title=canvas.title,size=_size(canvas.size),background=canvas.background,
                  marks=[_command(mark,rasters) for mark in canvas.marks])
    header=json.dumps(document,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
    require(len(header)<=_LIMIT and sum(map(len,rasters))<=_RASTER_LIMIT,"drawing_budget")
    return b"".join((_MAGIC,struct.pack("<I",len(header)),header,*rasters))


def _unique(items):
    result=dict(items)
    require(len(result)==len(items),"duplicate_field")
    return result


def _bad_number(_):
    raise ValueError("invalid_number")


def _contents(data):
    start=len(_MAGIC)+4
    require(type(data) is bytes and start<len(data)<=start+_LIMIT+_RASTER_LIMIT
            and data.startswith(_MAGIC),"invalid_canvas_format")
    n=struct.unpack_from("<I",data,len(_MAGIC))[0]
    require(0<n<=_LIMIT and 0<=len(data)-start-n<=_RASTER_LIMIT,"invalid_canvas_size")
    try:
        doc=json.loads(data[start:start+n].decode("utf-8"),object_pairs_hook=_unique,
                       parse_constant=_bad_number)
    except (RecursionError,ValueError,OverflowError):
        raise ValueError("invalid_canvas_header") from None
    require(type(doc) is dict and doc.keys()=={"canvasID","title","size","background","marks"})
    require(identifier(doc["canvasID"])!="overlay","invalid_canvas_name")
    require(type(doc["marks"]) is list and len(doc["marks"])<=_MAX_MARKS,"drawing_budget")
    return doc,memoryview(data)[start+n:]


def _restore(data):
    doc,pixels=_contents(data)
    extent=size_of(doc["size"])
    canvas=Canvas(extent,text(doc["title"],96) if doc["title"]!="" else "")
    if doc["background"] is not None:
        canvas.background=color(doc["background"])
    used=0
    count=0
    keys=set()
    for item in doc["marks"]:
        require(type(item) is dict and type(item.get("type")) is str and "canvasID" not in item)
        kind=item["type"]
        if "drawingID" in item:
            key=identifier(item["drawingID"])
            require(key not in keys,"duplicate_drawing")
            keys.add(key)
        if kind=="bitmap":
            require(item.keys()=={"type","at","size"})
            x,y=point(item["at"],extent)
            w,h=size_of(item["size"])
            end=used+4*w*h
            require(x+w<=extent[0] and y+h<=extent[1] and end<=len(pixels),"invalid_cutout")
            image=Image.frombytes("RGBA",(w,h),bytes(pixels[used:end]))
            canvas._commit(Mark("bitmap",((x,y),),Style(),bitmap=image))
            used=end
        elif kind=="clear":
            require(item.keys()=={"type","origin","size"})
            canvas._commit(Mark("clear",rectangle(item,extent),Style()))
        elif kind=="ink":
            require(item.get("tool") in ("pen","eraser") and item.get("gesture")=="stroke"
                    and "speed" not in item,"invalid_ink")
            canvas.apply(item,0.)
        else:
            require(kind in SHAPES or kind=="angle","non_drawing_record")
            canvas._commit(shape(item,extent))
        count+=len(canvas.marks[-1].points)
        require(count<=_MAX_POINTS,"drawing_budget")
    require(used==len(pixels),"unexpected_raster_data")
    canvas.version=1
    return doc["canvasID"],canvas


def unpack(data):
    try:
        return _restore(data)
    except (KeyError,TypeError,OverflowError,IndexError):
        raise ValueError("invalid_canvas_record") from None
