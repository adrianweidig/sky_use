"""Offline visualization of the production pointer, scheduler and annotation code.

Only generated data enters the renderer. The reference clock and event sink
are in memory, with no GUI, capture, input, speaker or microphone.
"""
from functools import lru_cache
import argparse
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from skydive_pipeline.annotations import Canvases
from skydive_pipeline.brand import arrow
from skydive_pipeline.cursor_motion import Flight, DragPath
from skydive_pipeline.pointer import Pointer
from benchmark_window_flow import Fixture

W,H,FPS=1600,900,60
DURATION=20
INK="#122039"
DIM="#50647B"
PAPER="#F0F5F9"
LINE="#DBE6EE"
PINK="#D52470"
BLUE="#1461BE"
TEAL="#007862"
FACES={"body":"segoeui.ttf","semi":"seguisb.ttf","bold":"segoeuib.ttf","digits":"consola.ttf"}


@lru_cache(maxsize=64)
def font(size,face):
    try:
        return ImageFont.truetype(FACES[face],size)
    except OSError:
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if face in ("semi","bold") else "DejaVuSans.ttf",size)


def text(draw,x,y,value,size=26,color=INK,face="body",anchor="lm"):
    draw.text((x,y),value,font=font(size,face),fill=color,anchor=anchor)


def card(draw,box):
    a,b,c,d=box
    draw.rounded_rectangle((a,b+4,c,d+4),26,"#E4ECF2")
    draw.rounded_rectangle(box,26,"#FFFFFF",outline=LINE,width=2)


def dot(draw,pt,size,color):
    x,y=pt
    draw.ellipse((x-size,y-size,x+size,y+size),fill=color)


def ring(draw,pt,r,color,width=2):
    x,y=pt
    draw.ellipse((x-r,y-r,x+r,y+r),outline=color,width=width)


@lru_cache(maxsize=4)
def paper(chapter):
    title,description=[
        ("Drei Geschwindigkeiten im Vergleich","600 logische Punkte bei 150 % Skalierung. Alle Zeiger starten gleichzeitig."),
        ("Ziehen mit zwei Zwischenzielen","Die Maustaste bleibt bis zum Ziel gedrückt. Die Gesamtdauer beträgt 1,8 Sekunden."),
        ("Hinweise auf einer eigenen Ebene","SkyUse zeichnet auf einer transparenten Fläche. Das Ausgangsbild bleibt unverändert."),
        ("Ein Ziel unter 36 Feldern","Die grüne Fläche ist das Ziel. Nach dem Klick erscheint oben links die orange Bestätigung."),
    ][chapter]
    base=Image.new("RGBA",(W,H),PAPER)
    d=ImageDraw.Draw(base)
    base.alpha_composite(arrow(92,small=True),(28,8))
    text(d,129,67,"SkyUse",31,INK,"bold")
    d.line((262,50,262,87),fill="#C2D2DE",width=2)
    text(d,290,68,"Zeigerlabor",27,DIM,"semi")
    text(d,1518,68,f"OFFLINE    /    0{(chapter+1)%4+1}     VON     04",21,DIM,"semi","rm")
    text(d,79,156,title,52,INK,"bold")
    text(d,81,224,description,27,DIM)
    text(d,80,838,"Synthetische Vorschau",23,DIM,"semi")
    text(d,1520,838,"Keine Aufnahme einer echten Mausbewegung",23,DIM,"body","rm")
    if chapter==0:
        for i,(name,speed,rate) in enumerate(ROWS):
            y=350+162*i
            card(d,(80,y-67,1520,y+67))
            text(d,120,y-20,name,31,INK,"semi")
            text(d,120,y+25,speed,24,DIM)
            d.line((438,y,1338,y),fill=LINE,width=6)
            for x in range(438,1339,150):
                dot(d,(x,y),6,"#BDCFE0")
            ring(d,(438,y),13,"#849EB6")
            ring(d,(1338,y),20,"#7F9EBA",3)
            dot(d,(1338,y),6,"#7F9EBA")
    elif chapter==1:
        card(d,(80,282,1520,749))
        for x in range(130,1490,36):
            for y in range(319,722,36):
                dot(d,(x,y),2,"#E3EBF2")
        for a,b in zip(ROUTE,ROUTE[1:]):
            length=math.dist(a,b)
            for j in range(0,int(length),20):
                def lerp(t):
                    return tuple(round(u+(v-u)*min(1,t/length)) for u,v in zip(a,b))
                d.line((lerp(j),lerp(j+10)),fill="#95AEC7",width=4)
        for i,p in enumerate(ROUTE):
            ring(d,p,27,"#8EA7BF",3)
            text(d,p[0],p[1]+(64 if i!=1 else -62),["Start","Punkt 1","Punkt 2","Ziel"][i],
                 24,DIM,"semi","mm")
    elif chapter==2:
        card(d,(80,282,1520,749))
        text(d,130,342,"Beispieldaten",31,INK,"semi")
        for index,x in enumerate(range(230,1440,198)):
            h=[131,159,128,203,185,239,173][index]
            d.rounded_rectangle((x-46,660-h,x+46,667),10,fill="#A0C0D9" if index!=5 else "#2179C4")
            text(d,x,697,["Mo","Di","Mi","Do","Fr","Sa","So"][index],23,DIM,"semi","mm")
        d.line((136,668,1465,668),fill="#90AFC7",width=3)
    else:
        card(d,(80,282,1520,749))
        d.line((886,325,886,708),fill=LINE,width=2)
        text(d,940,343,"BILDSUCHE IM TESTFENSTER",22,DIM,"semi")
        text(d,940,650,"Die Auswahl erfolgt nach Farbe.",25,DIM)
        text(d,940,692,"Alle Eingaben bleiben im Test.",25,DIM)
    return base


def timing_label(rate):
    duration=Flight.plan((0,0),(900,0),dpi=144,speed=rate).seconds
    return f"{1000*duration:.2f} ms".replace(".",",") if duration else "Ohne Zwischenschritte"


ROWS=tuple((name,timing_label(rate),rate) for name,rate in
           (("Bewusst","deliberate"),("Ausgewogen","balanced"),("Direkt","fast")))
ROUTE=((235,536),(605,401),(938,603),(1350,447))
colours=(BLUE,TEAL,PINK)


class Motion:
    """Replay the actual Flight.play callbacks, not a resampled ideal path."""
    def __init__(self,plan,start,*,drag=False):
        self.cursor=Pointer()
        self.cursor.enabled=True
        self.cursor.reduced=False
        self.cursor.prepare(144)
        self.start=start
        self.rows=[]
        self.index=0
        self.time=0.
        self.pos=plan.segments[0].origin if drag else plan.origin
        self.origin=self.pos
        self.rows.append((-.22,"move",self.pos))
        if drag:
            self.rows.append((0.,"down",self.pos))
        plan.play(self.send,lambda:None,clock=lambda:self.time,sleep=self.sleep)
        self.rows.append((self.time+.024,"up" if drag else "click",plan.target))
        self.end=self.time
        if not self.time and not drag:
            assert len(self.rows)==3
        assert self.rows[-2][2]==plan.target

    def send(self,x,y):
        self.rows.append((self.time,"move",(x,y)))

    def sleep(self,dt):
        self.time+=dt

    def draw(self,t,im):
        elapsed=t-self.start
        while self.index<len(self.rows) and self.rows[self.index][0]<=elapsed+1e-8:
            stamp,kind,self.pos=self.rows[self.index]
            self.cursor.show(kind,self.pos,at=stamp)
            self.index+=1
        if self.cursor.last:
            frame=self.cursor.frame(self.pos,True,144,at=max(elapsed,self.cursor.last.time))
            if frame:
                im.alpha_composite(frame[2],(frame[0],frame[1]))
        return self.pos


def pill(d,center,label,tint=BLUE):
    x,y=center
    w=round(d.textlength(label,font=font(23,"semi"))/2)+26
    d.rounded_rectangle((x-w,y-24,x+w,y+26),25,fill="#E1EDFA" if tint==BLUE else "#D7F2EB")
    text(d,x,y-1,label,23,tint,"semi","mm")


def header_progress(d,stamp):
    x=round(80+1440*stamp/DURATION)
    d.rounded_rectangle((80,788,1520,794),3,fill="#D2E0EC")
    d.rounded_rectangle((80,788,max(86,x),794),3,fill="#CF2973")


class Recognition:
    """Draw the selected screen, its actual guarded callbacks and the proof."""
    def __init__(self):
        trial=Fixture(6,6,size=(720,420))
        with trial.offline():
            result=trial.run()
        self.shots=[Image.frombytes("RGB",trial.size,raw,"raw","BGRX")
                    for raw,_ in trial.screens]
        self.end=trial.now
        self.count=result["moves"]
        self.cursor=Pointer()
        self.cursor.enabled=True
        self.cursor.prepare(96)
        self.events=[(-.3,"move",trial.start)]
        self.events.extend((stamp,"move",p) for stamp,p in trial.steps)
        self.events.append((self.end+.024,"click",trial.dest))
        self.pos=None

    def draw(self,t,im,d):
        local=(t-1.10)/10
        fired=local>=self.end+.024
        im.paste(self.shots[int(fired)],(106,306))
        while self.events and self.events[0][0]<=local:
            at,kind,position=self.events.pop(0)
            self.pos=tuple(round(k/1.5) for k in position)
            self.cursor.show(kind,self.pos,at=at)
        if self.pos:
            frame=self.cursor.frame(self.pos,True,96,at=local)
            if frame:
                im.alpha_composite(frame[2],(106+frame[0],306+frame[1]))
        if fired:
            ring(d,(166,341),32,"#FFC069",4)
        pill(d,(1322,163),"10× langsamer")
        text(d,940,414,"Bestätigung erkannt" if fired else
             "Zeiger unterwegs" if local>=0 else "Ziel erkannt",42,TEAL if fired else INK,"bold")
        text(d,940,505,str(self.count),46,BLUE,"bold")
        text(d,1177,505,f"{self.end*1000:.0f} ms",46,BLUE,"bold")
        text(d,940,558,"Positionen",24,DIM)
        text(d,1177,558,"Bewegungsdauer",24,DIM)


def frames():
    events=None
    recognition=Recognition()
    group=-1
    book=Canvases((1340,362),clock=lambda:0.)
    stroke=[dict(x=round(1090+86*math.cos(v/100*math.tau-.96)),
                 y=round(162+137*math.sin(v/100*math.tau-.96))) for v in range(106)]
    book.apply(dict(type="ink",tool="pen6",gesture="stroke",points=stroke,speed=610,size=7))
    for frame in range(FPS*DURATION):
        stamp=frame/FPS
        t=stamp-5
        chapter=3 if t<0 else 0 if t<6.5 else 1 if t<10.5 else 2
        im=paper(chapter).copy()
        d=ImageDraw.Draw(im)
        if chapter==3:
            recognition.draw(stamp,im,d)
        elif chapter==0:
            run=0 if t<1.6 else 1 if t<3.2 else 2
            start=(.48,2.04,3.54)[run]
            factor=(1,1,8)[run]
            if run!=group:
                events=[Motion(Flight.plan((438,y),(1338,y),dpi=144,speed=row[2]),0.)
                        for row,y in zip(ROWS,(350,512,674))]
                group=run
            local=(t-start)/factor
            for i,flight in enumerate(events):
                overlay=Image.new("RGBA",im.size)
                x,y=flight.draw(local,overlay)
                if local>=0:
                    d.line((438,y,x,y),fill=colours[i],width=6)
                    dot(d,(438,y),7,colours[i])
                    if local>=flight.end:
                        dot(d,(1338,y),21,"#D8F4EB")
                        d.line(((1328,y),(1336,y+8),(1349,y-9)),fill=TEAL,width=4,joint="curve")
                        text(d,1468,y,"Ziel",24,TEAL,"semi","rm")
                im.alpha_composite(overlay)
            pill(d,(1322,163),"Originaltempo" if factor==1 else "8× langsamer")
        elif chapter==1:
            if group!=3:
                flight=Motion(DragPath.plan(ROUTE[0],ROUTE[-1],bounds=(W,H),
                              waypoints=ROUTE[1:-1],duration_ms=1800),7.3,drag=True)
                group=3
            overlay=Image.new("RGBA",im.size)
            x,y=flight.draw(t,overlay)
            finished=t>7.3+flight.end+.024
            pill(d,(1340,163),"Abgelegt" if finished else "Gedrückt" if t>=7.3 else "Bereit",
                 TEAL if finished else BLUE)
            for p in ROUTE:
                if any(loc==p and ts<=t-7.3 for ts,_,loc in flight.rows):
                    dot(d,p,14,TEAL)
            d.rounded_rectangle((x-50,y-35,x+50,y+35),14,fill="#127C69" if finished else "#1759AF")
            for j in (-7,0,7):
                d.line((x-27,y+j,x-7,y+j),fill="white",width=3)
            im.alpha_composite(overlay)
        else:
            local=t-10.95
            if local>=0 and t<14.34:
                if local>=1.35 and group!=4:
                    book.apply({"type":"line","from":{"x":798,"y":56},"to":{"x":1008,"y":99},
                                "style":{"stroke":"#AC235E","width":4}})
                    book.apply(dict(type="label",at={"x":570,"y":30},text="Höchster Wert",
                                    style=dict(fill="#8C1D51",color="#FFFFFF",textStyle="title1")))
                    group=4
                im.alpha_composite(book.get().render(at=local),(130,320))
            pill(d,(1325,163),"Ebene sichtbar" if local>=0 and t<14.34 else "Ausgangsbild")
        header_progress(d,stamp)
        yield im


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    target=parser.parse_args().output.resolve()
    exe=shutil.which("ffmpeg")
    if target.exists() or target.suffix.lower()!=".mp4" or not exe:
        parser.error("Choose a new .mp4 filename and use a local FFmpeg installation.")
    cfg=[exe,"-nostdin","-loglevel","error","-n","-f","rawvideo","-pix_fmt","rgba","-s",f"{W}x{H}",
         "-r",str(FPS),"-i","pipe:0","-an","-c:v","libx264","-preset","veryfast","-threads","4",
         "-crf","15","-pix_fmt","yuv420p","-movflags","+faststart","-map_metadata","-1",str(target)]
    env={k:v for k,v in os.environ.items() if k.upper()!="FFREPORT"}
    with subprocess.Popen(cfg,stdin=subprocess.PIPE,env=env,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as job:
        with job.stdin:
            for im in frames():
                job.stdin.write(im.tobytes())
        if job.wait(timeout=45):
            raise RuntimeError("video export failed")


if __name__=="__main__":
    main()
