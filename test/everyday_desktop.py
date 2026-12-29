"""Windows OCR, real review, real input planner and a closed in-memory desktop.

Build test/ocr_panels.cpp with scripts/build.ps1 -OcrTestOnly. Pass that
executable as the only argument. It reads generated pixels on stdin. All
device calls on the control side go to the dispatch test's memory sink.
"""
from __future__ import annotations

from collections import Counter
from io import BytesIO
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import time

from PIL import Image, ImageChops, ImageDraw, ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_control_dispatch as dispatch


def check(ok,what):
    if not ok:
        raise AssertionError(what)


class Reader:
    def __init__(self,program,size):
        self.size=size
        self.proc=subprocess.Popen([str(program),*map(str,size)],stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        self.samples=[]
        self.latest=None

    def close(self):
        try:
            self.proc.stdin.close()
            check(self.proc.wait(timeout=5)==0,"reader_exit")
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()
            self.latest=None

    def read(self,picture):
        if self.latest is not None and self.latest[0]==picture.jpeg:
            return self.latest[1]
        with Image.open(BytesIO(picture.jpeg),formats=("JPEG",)) as image:
            check(image.size==self.size,"ocr_dimensions")
            raw=image.convert("RGB").tobytes("raw","BGRX")
        stamp=time.perf_counter()
        self.proc.stdin.write(raw)
        self.proc.stdin.flush()
        result=json.loads(self.proc.stdout.readline())["targets"]
        self.samples.append((time.perf_counter()-stamp)*1000)
        self.latest=(picture.jpeg,result)
        return result


class Office:
    """The screen knows hit rectangles. The planner receives only a JPEG."""
    width,height=720,480

    def __init__(self,scale,dark=False):
        self.scale,self.dark=scale,dark
        self.size=(round(self.width*scale),round(self.height*scale))
        shrink=min(1.,1024/max(self.size))
        self.view=tuple(round(n*shrink) for n in self.size)
        self.font=ImageFont.truetype("segoeui.ttf",round(19*scale))
        self.heading=ImageFont.truetype("segoeuib.ttf",round(23*scale))
        self.focus="none"
        self.page="list"
        self.query=""
        self.note="Text bearbeiten"
        self.selected=False
        self.status="Bereit"
        self.held=None
        self.mode="normal"
        self.last_key=0
        self.moves=0
        self.controls={}
        self.events=[]
        self.receipts=[]
        self.revisions=0
        self.target=""
        self.verify=[]

    def attach(self,h):
        self.host=h
        w,hgt=self.size
        h.region=(38,46,w,hgt)
        h.state.update(dpi=round(96*self.scale),bounds=[-1808,-70,w+104,hgt+122])
        h.last=(50,62)
        self.paint()

    def paint(self):
        self.controls={}
        panel,ink,muted,card,accent=("#142236","#F4F7FF","#C8D9EE","#263954","#82B9FF") if self.dark else (
            "#EFF4FA","#112335","#243B55","#FFFFFF","#2159AB")
        image=Image.new("RGB",self.size,panel)
        draw=ImageDraw.Draw(image)
        z=self.scale
        def put(x,y,label,*,title=False):
            draw.text((round(x*z),round(y*z)),label,font=self.heading if title else self.font,
                      fill=ink if title else muted)
        def control(name,x,y,width,label):
            box=tuple(round(v*z) for v in (x,y,x+width,y+47))
            draw.rounded_rectangle(box,radius=round(7*z),fill=card,
                outline=accent if name==self.focus else None,width=max(1,round(z*2)))
            put(x+14,y+10,label)
            self.controls[name]=box
        if self.page=="list":
            put(32,19,"Notizen",title=True)
            control("query",28,78,376,self.query or "Stichwort eingeben")
            control("search",439,78,246,"Suchen")
            control("filter",28,153,376,"Alle Einträge" if self.mode=="normal" else "Nur Favoriten")
            control("reset",439,153,246,"Zurücksetzen")
            control("row",28,224,376,"Münchner Büro" if self.mode!="scrolled" else "Sommerfest")
            control("open",439,224,246,"Öffnen")
            control("row2",28,293,376,"Plan für März" if self.mode!="moved" else "Münchner Büro")
            control("move",439,293,246,"Ablage")
            control("menu",28,361,376,"Optionen")
            control("dialog",439,361,246,"Datei wählen")
        elif self.page=="filter":
            put(32,19,"Auswahl",title=True)
            control("fav",28,78,376,"Favoriten")
            control("cancel",28,153,376,"Abbrechen")
        elif self.page=="info":
            put(32,19,"Kontextmenü",title=True)
            control("details",28,78,376,"Eigenschaften")
            control("cancel",28,153,376,"Abbrechen")
        elif self.page=="details":
            put(32,19,"Details",title=True)
            put(42,94,"Lokal bearbeitet")
            control("cancel",28,153,376,"Zurück")
        elif self.page=="dialog":
            put(32,19,"Dokument auswählen",title=True)
            control("file",28,78,376,"Übersicht")
            control("cancel",28,153,376,"Abbrechen")
            control("danger",439,153,246,"Löschen")
        elif self.page=="editor":
            put(32,19,"Notiz bearbeiten",title=True)
            control("note",28,78,650,self.note)
            control("done",28,153,260,"Fertig")
            control("cancel",439,153,246,"Abbrechen")
        elif self.page=="ambiguous":
            put(32,19,"Zwei Treffer",title=True)
            control("first",28,78,270,"Öffnen")
            control("second",28,160,270,"Öffnen")
        put(32,431,self.status)
        self.image=image
        preview=image if image.size==self.view else image.resize(self.view,Image.Resampling.LANCZOS)
        buf=BytesIO()
        preview.save(buf,format="JPEG",quality=86)
        self.host.jpeg=buf.getvalue()

    def pin(self,fields):
        check(tuple(fields["region"])==self.host.region,"out_of_scope")
        self.pinned=self.image

    def compare(self,fields):
        x,y,r=fields["x"]-38,fields["y"]-46,fields["radius"]
        box=(max(0,x-r),max(0,y-r),min(self.image.width,x+r+1),min(self.image.height,y+r+1))
        crop=self.image.crop(box)
        change=ImageChops.difference(self.pinned.crop(box),crop).getbbox()
        contrast=max(b-a for a,b in crop.getextrema())
        return dict(change=1. if change else 0.,contrast=contrast,frame=self.host.state["frames"])

    def hit(self,x,y):
        return next((name for name,(l,t,r,b) in self.controls.items() if l<=x-38<r and t<=y-46<b),None)

    def label(self,frame,command):
        return self.target

    def changed(self,status):
        self.status=status
        self.host.state["frames"]+=2
        self.revisions+=1
        self.host.key_field="3.37.38.42."+str(90+self.revisions)
        self.paint()

    def point(self,fields):
        kind=fields["kind"]
        if kind=="move":
            self.moves+=1
            return
        name=self.hit(fields["x"],fields["y"])
        check(name is not None,"event_outside_active_control")
        self.events.append((kind,name))
        if kind=="wheel" and name=="row" and fields["ticks"]==-2:
            self.mode="scrolled"
            self.changed("Weitere Einträge")
        elif kind=="hwheel" and name=="row" and fields["ticks"]==2:
            self.changed("Weitere Spalten")
        elif kind=="down" and name=="row":
            self.held=name
        elif kind=="up" and name=="move" and self.held=="row":
            self.held=None
            self.mode="moved"
            self.changed("Verschoben")
        elif kind=="right" and name=="row":
            self.page="info"
            self.changed("Menü aktiv")
        elif kind=="double" and name=="row2":
            self.page="editor"
            self.changed("Bearbeitung")
        elif kind=="click":
            self.focus=name
            if name in ("query","note"):
                self.changed("Eingabe aktiv")
            elif name=="search":
                check(self.query=="Büro","query_effect")
                self.changed("Ein Treffer")
            elif name in ("filter","dialog","details"):
                self.page=name
                self.changed("Auswahl aktiv")
            elif name=="fav":
                self.page="list"
                self.mode="fav"
                self.changed("Gefiltert")
            elif name=="reset":
                self.mode="normal"
                self.query=""
                self.changed("Zurückgesetzt")
            elif name=="file":
                self.changed("Datei markiert")
            elif name in ("cancel","done"):
                self.page="list"
                self.changed("Geschlossen" if name=="cancel" else "Notiz aktualisiert")
            elif name=="open":
                self.page="editor"
                self.changed("Bearbeitung")
            else:
                raise AssertionError("wrong_click_"+name)
        else:
            raise AssertionError("wrong_action_"+kind)

    def keyboard(self,fields):
        self.events.append(("keyboard",self.focus))
        if "text" in fields:
            check(self.focus in ("query","note"),"wrong_field")
            old="" if self.selected else getattr(self,self.focus)
            setattr(self,self.focus,old+fields["text"])
            self.selected=False
            self.changed("Text geändert")
        elif fields["codes"]==[17,65] and self.focus in ("query","note"):
            self.selected=True
            self.changed("Alles markiert")
        elif fields["codes"]==[9] and self.focus=="query":
            self.focus="search"
            self.changed("Suche aktiv")
        elif fields["codes"]==[16,9] and self.focus=="search":
            self.focus="query"
            self.changed("Feld aktiv")
        else:
            raise AssertionError("unexpected_key")

    def locate(self,reader,name):
        h=self.host
        targets=reader.read(h.picture)
        found=h.engine.find_exact(targets,name)
        if found is None:
            raise AssertionError(("unreadable",name,[t["label"] for t in targets]))
        x,y=h.engine.center(found["box"])
        return dict(x=x,y=y)

    def perform(self,reader,action,expected,*,target=None,end=None,**args):
        h=self.host
        before=len(self.events)
        self.target=target or ""
        if target:
            p=self.locate(reader,target)
            if action=="drag":
                q=self.locate(reader,end)
                args.update({"from":p,"to":q,"ms":210,"points":[dict(x=q["x"]-60,y=p["y"]+20)]})
            else:
                args.update(p)
            if action=="click":
                args.setdefault("button","left")
        uid=h.review(action,**args)
        check(len(self.events)==before,"early_dispatch")
        receipt=h.ctl.commit(uid)
        self.receipts.append(receipt)
        check(receipt["status"]=="dispatched" and receipt["requires_fresh_picture"],"not_dispatched")
        check(len(self.events)-before==(2 if action=="drag" else 1),"duplicate_delivery")
        h.picture=h.ctl.capture(after=h.picture.frame)
        check(h.picture.frame>receipt["input_frame"],"pre_delivery_picture")
        self.locate(reader,expected)
        self.verify.append(action)

    def exercise(self,reader):
        def step(action,expected,**kwargs):
            self.perform(reader,action,expected,**kwargs)
        def click(target,expected,button="left"):
            step("click",expected,target=target,button=button)
        click("Stichwort eingeben","Eingabe aktiv")
        step("text","März",text="März")
        step("press","Suche aktiv",key="Tab")
        step("hotkey","Feld aktiv",name="Shift+Tab")
        step("hotkey","Alles markiert",name="Ctrl+A")
        step("text","Büro",text="Büro")
        click("Suchen","Ein Treffer")
        click("Alle Einträge","Favoriten")
        click("Favoriten","Nur Favoriten")
        click("Zurücksetzen","Zurückgesetzt")
        click("Münchner Büro","Eigenschaften","right")
        click("Eigenschaften","Lokal bearbeitet")
        click("Zurück","Geschlossen")
        step("scroll","Sommerfest",target="Münchner Büro",dx=0,dy=-240)
        step("scroll","Weitere Spalten",target="Sommerfest",dx=100,dy=0)
        click("Plan für März","Notiz bearbeiten","double")
        click("Text bearbeiten","Eingabe aktiv")
        step("hotkey","Alles markiert",name="Ctrl+A")
        step("text","Küche und Öl",text="Küche und Öl")
        click("Fertig","Notiz aktualisiert")
        click("Datei wählen","Dokument auswählen")
        click("Übersicht","Datei markiert")
        click("Abbrechen","Geschlossen")
        step("drag","Verschoben",target="Sommerfest",end="Ablage")
        check(self.held is None and self.note=="Küche und Öl" and self.moves>8,"incomplete")
        check(len(self.verify)==len(self.receipts)==len(self.host.decisions)==24,"receipts")
        check(self.host.calls.count("disarm")==24,"disarm")
        check(all(value not in repr(self.receipts) for value in ("Büro","Küche","März")),"receipt_text")

    def safeguards(self,reader):
        h=self.host
        actions=len(self.events)
        self.page="ambiguous"
        self.changed("Doppelte Auswahl")
        h.picture=h.ctl.capture(after=h.picture.frame)
        try:
            self.locate(reader,"Öffnen")
        except ValueError as exc:
            check("mehrfach" in str(exc),"wrong_ambiguity_reason")
        else:
            raise AssertionError("ambiguous_selection")
        self.page="dialog"
        self.changed("Dialog aktiv")
        h.picture=h.ctl.capture(after=h.picture.frame)
        self.target="Löschen"
        p=self.locate(reader,self.target)
        try:
            h.ctl.commit(h.review("click",button="left",**p))
        except RuntimeError as exc:
            check("check_effect" in str(exc),"wrong_risk_refusal")
        else:
            raise AssertionError("risk_gate")
        h.picture=h.ctl.capture()
        self.target="Abbrechen"
        p=self.locate(reader,self.target)
        uid=h.review("click",button="left",**p)
        self.page="editor"
        self.changed("Dialog ersetzt")
        try:
            h.ctl.commit(uid)
        except RuntimeError as exc:
            check("check_effect" in str(exc),"wrong_stale_refusal")
        else:
            raise AssertionError("stale_target")
        h.picture=h.ctl.capture()
        self.target="Fertig"
        p=self.locate(reader,self.target)
        uid=h.review("click",button="left",**p)
        h.state["foreground"]=False
        try:
            h.ctl.commit(uid)
        except ValueError as exc:
            check("foreground" in str(exc),"wrong_focus_refusal")
        else:
            raise AssertionError("focus_loss")
        check(len(self.events)==actions,"unsafe_event")


def run(program,scale,dark):
    desk=Office(scale,dark)
    reader=Reader(program,desk.view)
    try:
        with dispatch.DispatchTests().fixture(desk):
            desk.exercise(reader)
            desk.safeguards(reader)
    finally:
        reader.close()
    warm=sorted(reader.samples[1:])
    return dict(scale=scale,dark=dark,pixels=desk.size,preview=desk.view,
                dispatches=len(desk.verify),actions=dict(Counter(desk.verify)),
                guards=4,approach_and_drag_moves=desk.moves,ocr_frames=len(reader.samples),
                ocr_first_ms=round(reader.samples[0],3),ocr_median_ms=round(median(warm),3),
                ocr_p95_ms=round(warm[(95*len(warm)+99)//100-1],3))


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.platform!="win32":
        raise SystemExit("Pass the local Windows ocr_panels.exe test executable")
    program=Path(sys.argv[1]).resolve(strict=True)
    for scale,dark in ((1.,False),(1.25,True),(1.5,False),(2.,True)):
        print(json.dumps(run(program,scale,dark),sort_keys=True),flush=True)
