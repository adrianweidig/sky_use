"""Neutral window -> layout -> JPEG choice -> move -> click -> proof.

The selector recognizes two flat colors in generated JPEGs. A memory sink
receives every event. No display, live session, input or model is opened.
"""
import base64
from contextlib import ExitStack
from io import BytesIO
import json
from math import ceil, dist
from pathlib import Path
from statistics import median
import sys
import threading
from time import perf_counter as clock
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import clef_layout as layout, clef_pixels as pixels
from skydive_pipeline import clef_window as window, clef_vision as visual, graphics


def artifact(cols,rows,state,size):
    w,h=size
    im=Image.new("RGB",size,(22,32,49))
    pen=ImageDraw.Draw(im)
    for i in range(cols*rows):
        x,y=int((i%cols+.5)*w/cols),int((i//cols+.5)*h/rows)
        a,b=min(56,w//(3*cols)),min(30,h//(3*rows))
        color=(184,210,239)
        if i==cols*rows-1 and state in ("start","twins"):
            color=(21,209,127)
        if i==0 and state=="proof":
            color=(239,127,23)
        if i==0 and state=="twins":
            color=(21,209,127)
        pen.rounded_rectangle((x-a,y-b,x+a,y+b),radius=8,fill=color)
        pen.polygon([(x-8,y+7),(x-4,y-8),(x+8,y)],fill=(16,25,48))
    return im


def selection(endpoint,route,payload,guard):
    """Choose from real packed thumbnails, without access to the target coordinates."""
    guard()
    assert route=="/v1/systemone"
    q=payload["questions"]
    choices=[v["value"] for v in q["position"]["choices"][:-1]]
    cols=min(len(choices),3)
    rows=ceil(len(choices)/cols)
    result={"image":"NONE","position":"NONE"}
    for index,data in enumerate(payload["images"]):
        with Image.open(BytesIO(base64.b64decode(data.split(",")[1],validate=True))) as tile:
            r,g,_=tile.split()
            a,b=(r,g) if payload["state"]["target"]=="amber" else (g,r)
            bounds=ImageChops.subtract(a,b).point([0]*80+[255]*176).getbbox()
            if bounds:
                x,y=pixels.center(bounds)
                cell=y*rows//tile.height*cols+x*cols//tile.width
                result={"image":("FIRST","SECOND")[index],"position":choices[cell]}
    def answer(name):
        labels=[c["value"] for c in q[name]["choices"]]
        key=result[name]
        return dict(name=name,choice=key,probabilities={
            k:.98 if k==key else .02/(len(labels)-1) for k in labels})
    return dict(answers={k:answer(k) for k in q})


class Fixture:
    def __init__(self,cols,rows,*,state="start",size=(1280,900),speed="balanced"):
        self.size=size
        self.head=dict(window="123.4",foreground=True,generation=3,dpi=144,
                       bounds=[0,0,*[k*3//2 for k in size]])
        self.screens=[]
        for key in (state,"proof"):
            image=artifact(cols,rows,key,size)
            self.screens.append((bytearray(image.tobytes("raw","BGRX")),graphics.reference(image)))
        self.dest=(int((int((cols-.5)*size[0]/cols)+1)*1.5),
                   int((int((rows-.5)*size[1]/rows)+1)*1.5))
        self.task=SimpleNamespace(inference=threading.Lock(),settings=SimpleNamespace(
            min_visual_confidence=.85,min_margin=.15),cursor_speed=speed,
            call=lambda fn,*args:fn(*args),caller=SimpleNamespace(elapsed=0.))
        self.dll=SimpleNamespace(sky_watch=lambda _:0)
        self.U=SimpleNamespace(GetSystemMetrics=lambda _:4,GetDoubleClickTime=lambda:500)
        self.notice=lambda *_:None
        self.timing=lambda t:(clock()-t)*1000
        self.age_ms=1.
        self.layout_path="synthetic"
        self.plan=[dict(action="click",via="clef_window",target="green",expect="amber")]
        self.start=(8,8)
        self.reset()

    def reset(self):
        self.current=1
        self.frame=0
        self.task.last_visual_click=None
        self.steps=[]
        self.receipts=[]
        self.now=0.
        self.reads=0

    def next(self):
        if self.frame>=self.current:
            raise RuntimeError("no synthetic successor")
        self.reads+=1
        self.frame=self.current
        return self.screens[self.frame-1][0]

    def next_layout(self):
        return self.next(),self.screens[self.frame-1][1].copy()

    def sleep(self,delay):
        self.now+=delay

    def native(self,op,**kw):
        if op=="stats":
            return self.head.copy()
        assert op=="send"
        location=kw["x"],kw["y"]
        if kw["kind"]=="move":
            self.steps.append((self.now,location))
        else:
            assert kw["kind"]=="click" and not self.receipts and location==self.dest
            self.receipts.append(location)
            self.current+=1
        return dict(input_frame=self.current-1)

    def offline(self):
        ctx=ExitStack()
        bind=SimpleNamespace(identity=lambda:"synthetic")
        ctx.enter_context(patch.object(window,"RegionStream",lambda *a:self))
        ctx.enter_context(patch.object(visual,"binding",lambda _:bind))
        ctx.enter_context(patch.object(layout,"post",selection))
        ctx.enter_context(patch.object(pixels,"cursor",lambda *_:self.start))
        for module in (visual,pixels):
            ctx.enter_context(patch.object(module,"clock",lambda:self.now))
            ctx.enter_context(patch.object(module,"sleep",self.sleep))
        return ctx

    def run(self):
        self.reset()
        flow=window.WindowFlow(self,self.head,self.plan)
        result=flow.step(self.plan[0],True)
        assert result.get("effect")=="expected_visual",result
        assert self.receipts==[self.dest] and self.steps[-1][1]==self.dest
        return result


def benchmark(n=21):
    rows=[]
    for cols,height in ((2,2),(4,3),(6,6),(9,9)):
        f=Fixture(cols,height)
        with f.offline():
            f.run()
            costs=[]
            for _ in range(n):
                started=clock()
                result=f.run()
                costs.append((clock()-started)*1000)
        points=[f.start]+[p for _,p in f.steps]
        rows.append(dict(items=cols*height,runs=n,checks=f.reads,
            median_ms=round(median(costs),3),p95_ms=round(sorted(costs)[ceil(n*.95)-1],3),
            commands=len(f.steps),motion_ms=round(f.now*1000,3),
            max_jump_px=round(max(dist(p,q) for p,q in zip(points,points[1:])),2),
            exact_clicks=n,confirmations=n,model_calls=0))
    return dict(scope="Prebuilt BGRX+mask through confirmed effect, color stub, "
                "simulated wait and input. Wall time excludes simulated motion.",results=rows)


if __name__=="__main__":
    print(json.dumps(benchmark(),indent=2))
