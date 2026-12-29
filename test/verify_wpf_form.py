"""In-memory WPF visual tree plus Windows OCR and verified local delivery.

Pass the compiled WPF and OCR fixtures. The control sink owns no OS window.
Each post-action picture is checked again by seeking in a retained JPEG clip.
"""
from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
import time
from unittest.mock import patch

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
from everyday_desktop import Office,Reader,check,dispatch
from skydive_pipeline.encoded_video import VideoPacket
from skydive_pipeline.local_recording import LocalClip


class Panel(Office):
    width,height=800,540

    def __init__(self,program,scale,language,mirror):
        super().__init__(scale)
        self.lang=language
        self.proc=subprocess.Popen([str(program),str(scale),language,"mirror" if mirror else "normal"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        self.query=None
        self.since=time.perf_counter_ns()
        self.timeline=[]
        self.boundaries=[]
        self.marker_misses=0
        self.resolved=0

    def close(self):
        try:
            if self.proc.poll() is None:
                self.proc.stdin.write(b"end\n")
                self.proc.stdin.flush()
                self.proc.stdin.close()
                check(self.proc.wait(timeout=5)==0,"wpf_exit")
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()
            self.proc.stdin.close()

    def paint(self):
        if self.query is not None:
            self.proc.stdin.write(self.query.encode("ascii")+b"\n")
            self.proc.stdin.flush()
            self.query=None
        header=self.proc.stdout.read(12)
        check(len(header)==12,"wpf_response")
        count,peers,meta=struct.unpack("<III",header)
        check(count==self.size[0]*self.size[1]*4 and peers==12,"wpf_tree")
        check(0<meta<4000,"peer_limits")
        roles=dict(CheckBox="check",RadioButton="radio",Button="button",Edit="input")
        self.controls=[]
        for line in self.proc.stdout.read(meta).decode("utf8").splitlines():
            role,x,y,w,h,label=line.split("\t")
            self.controls.append(dict(label=label,role=roles[role],
                box=[int(x)+self.host.region[0],int(y)+self.host.region[1],int(w),int(h)]))
        buf=self.proc.stdout.read(count)
        check(len(buf)==count,"wpf_pixels")
        self.image=Image.frombytes("RGB",self.size,buf,"raw","BGRX")
        preview=self.image if self.size==self.view else self.image.resize(self.view,Image.Resampling.LANCZOS)
        encoded=BytesIO()
        preview.save(encoded,format="JPEG",quality=90)
        self.host.jpeg=encoded.getvalue()

    def change(self,cmd):
        self.events.append(cmd.split()[0])
        self.query=cmd
        self.changed("updated")

    def point(self,fields):
        kind=fields["kind"]
        if kind=="move":
            self.moves+=1
            return
        check(kind=="click" or kind=="wheel" and fields["ticks"]==-2,"action")
        x,y=fields["x"]-self.host.region[0],fields["y"]-self.host.region[1]
        check(0<=x<self.size[0] and 0<=y<self.size[1],"off_panel")
        self.change(("click" if kind=="click" else "scroll")+f" {x} {y}")

    def keyboard(self,fields):
        if "text" in fields:
            value=base64.b64encode(fields["text"].encode("utf-8")).decode("ascii")
            self.change("replace "+value)
        elif fields["codes"]==[17,65]:
            self.change("all")
        else:
            raise AssertionError("unexpected_action")

    def locate(self,reader,name):
        # OCR alone is never allowed to strip a symbol or choose a partial
        # label. Only real peer names are eligible if an exact line is missing.
        if self.target!=name:
            # The fixture has one output label below the form. A mirrored
            # layout may split its content into two adjacent OCR lines.
            rows=sorted((r for r in reader.read(self.host.picture)
                         if r["box"][1]>.84*self.view[1]),key=lambda r:r["box"][0])
            if len(rows)>1 and self.host.engine.norm(" ".join(r["label"] for r in rows))==self.host.engine.norm(name):
                check(len(rows)<=3 and max(r["box"][1] for r in rows)-min(r["box"][1] for r in rows)<6,
                      "different_output_rows")
                return None  # Read-only evidence. Never manufacture an input point.
            return super().locate(reader,name)
        h=self.host
        ocr=reader.read(h.picture)
        exact=h.engine.find_exact(ocr,name)
        def native(command,**fields):
            if command=="controls":
                check(tuple(fields["region"])==h.region,"controls_scope")
                return dict(targets=self.controls)
            if command=="stats":
                return dict(h.state)
            if command=="pin":
                return dict(frame=h.picture.frame)
            raise AssertionError("unexpected_"+command)
        with patch.object(h.engine,"native",side_effect=native):
            (x,y),meta=h.engine.locate(dict(action="click",via="auto",region=list(h.region),target=name))
        check(meta["source"]=="uia" and meta["frame"]==h.picture.frame,"wrong_locator")
        self.resolved+=1
        self.marker_misses+=int(exact is None)
        frame=h.picture.frame
        return h.ctl.control_point(name,picture=h.picture,accessible=dict(frame=frame,targets=self.controls),
                                   ocr=dict(frame=frame,targets=ocr))

    def remember(self):
        h=self.host
        stamp=(time.perf_counter_ns()-self.since)//100
        self.timeline.append(VideoPacket(h.state["generation"],h.picture.frame,self.view,stamp,0.,
                                         "jpeg","software",True,None,None,h.picture.jpeg))

    def exercise(self,reader):
        def t(de,en):
            return en if self.lang=="en" else de
        def step(action,expected,**kwargs):
            self.perform(reader,action,expected,**kwargs)
            receipt=self.host.ctl.last_delivery
            check(receipt.observed_frame==self.host.picture.frame and
                  receipt.input_frame<receipt.observed_frame,"unobserved_effect")
            self.remember()
            self.boundaries.append(receipt)
        def click(target,expected):
            step("click",expected,target=target)
        self.remember()
        click(t("Suchbegriff","Search term"),t("Suchfeld aktiv","Search active"))
        step("hotkey",t("Alles markiert","All selected"),name="Ctrl+A")
        step("text",t("Eingabe geprüft","Value checked"),text=t("Büro","Office"))
        click(t("Auf Lager","In stock"),t("Bestand geprüft","Stock checked"))
        click(t("Lieferung","Delivery"),t("Versand gewählt","Shipping selected"))
        step("scroll",t("Weitere Artikel","More items"),target=t("Klebestifte","Glue sticks"),dx=0,dy=-240)
        click(t("Tintenpatronen","Ink cartridges"),t("Gewählt Tintenpatronen","Selected Ink cartridges"))
        click(t("Vorschau","Preview"),t("Vorschau bereit","Preview ready"))
        click(t("Zurücksetzen","Reset form"),t("Formular geleert","Form cleared"))
        check(len(self.host.decisions)==len(self.receipts)==self.host.calls.count("disarm")==9,"receipt_count")
        view=LocalClip(20,tuple(self.timeline),()).review()
        for receipt,packet in zip(self.boundaries,self.timeline[1:]):
            snap=view.after(receipt.generation,receipt.input_frame)
            with Image.open(BytesIO(packet.data)) as frame:
                check(snap.frame==receipt.observed_frame and snap.image.tobytes()==frame.convert("RGB").tobytes(),
                      "wrong_retained_picture")


def run(program,ocr,scale,language,mirror,*,keep=None):
    form=Panel(program,scale,language,mirror)
    try:
        reader=Reader(ocr,form.view)
        try:
            with dispatch.DispatchTests().fixture(form):
                form.exercise(reader)
        finally:
            reader.close()
    finally:
        form.close()
    if keep is not None:
        keep.extend(form.timeline)
    return dict(scale=scale,language=language,mirrored=mirror,controls=12,pixels=form.size,preview=form.view,
                delivered=len(form.verify),ocr_frames=len(reader.samples),replayed=len(form.boundaries),
                moves=form.moves,visible_window=False,os_input=False,
                exact_peers=form.resolved,ocr_missed=form.marker_misses,
                execution_ms=[r.execution_ms for r in form.boundaries],
                observation_ms=[r.observation_ms for r in form.boundaries])


if __name__=="__main__":
    if len(sys.argv)!=3 or sys.platform!="win32":
        raise SystemExit("Pass compiled wpf_form.exe and ocr_panels.exe test programs")
    for args in ((1.,"de",False),(1.25,"en",False),(1.5,"de",True),(2.,"en",True)):
        print(json.dumps(run(*sys.argv[1:],*args),sort_keys=True),flush=True)
