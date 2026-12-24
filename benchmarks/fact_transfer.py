"""Separate model information from the observed text in synthetic, paired views.

This experiment never reads a window or sends input. The angular movement
panels and independent status bands use disjoint regions, as in live control.
Identical model inputs share one response. Keep those ties in the analysis.
"""
import argparse
import json
from pathlib import Path
import random
import subprocess
import sys
import time
from types import SimpleNamespace
from PIL import Image, ImageDraw, ImageFont

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from visibility import dial
from skydive_pipeline.config import Settings
from skydive_pipeline.control import LabelMonitor,authorized_keys
from skydive_pipeline.control_context import visual_facts
from skydive_pipeline.motion_advisor import MotionAdvisor
from skydive_pipeline.motion_service import motion_advisor
from skydive_pipeline.task import Task

TERMS={"CANCEL":"stop_label","COMPLETE":"goal"}
AREA=[0,0,384,80]
SIZES=(16,21,28,36)
# Each triplet names the movable element, goal and action in two languages.
TASKS=(
    ("arrow","Pfeil","Align the arrow with the moving disk.","Richte den Pfeil auf die bewegte Scheibe aus."),
    ("pointer","Zeiger","Follow the moving circle with the pointer.","Folge dem bewegten Kreis mit dem Zeiger."),
    ("needle","Nadel","Turn the needle toward the moving mark.","Drehe die Nadel zur bewegten Markierung."),
    ("cursor","Cursor","Orient the cursor toward the moving target.","Richte den Cursor auf das bewegte Ziel aus."),
)


def statements(block,language):
    noun,de_noun,action,de_action=TASKS[block%4]
    if language=="en":
        goal=action+" Wait when either object is missing. Stop on CANCEL or COMPLETE."
        operation=f"Rotate the {noun} using the direction from the local tracker."
    else:
        goal=de_action+" Warte, falls ein Objekt fehlt. Stoppe bei CANCEL oder COMPLETE."
        operation=f"Die Drehrichtung für {de_noun} aus der lokalen Bildverfolgung verwenden."
    return goal,{"A0":operation}


def generate(seed,blocks,settings):
    for b in range(blocks):
        for i,base in enumerate(("near","far","dim","outline","absent","hidden")):
            (_,_,chords,_,servo,truth),light=dial(seed+6*b+i,base,settings)
            facts=visual_facts(servo)
            # Duplicate two active panels. Only the pixels outside the motion
            # region change. No status is passed to the decision service.
            bands=["ACTIVE"]
            if (i-b)%4 in (0,1): # Only active movement has a paired stop.
                if i<4:bands.append(("CANCEL","COMPLETE")[(i-b)%4])
            for status in bands:
                size=SIZES[b%4]
                fg,bg=("#193457","#eaf6ff") if light else ("#f0f3f6","#0e1e32")
                im=Image.new("RGB",(384,80),bg)
                ImageDraw.Draw(im).text((192,40),status,font=ImageFont.load_default(size=size),
                                        anchor="mm",fill=fg)
                yield dict(block=b,condition=base,size=size,light=light,status=status,
                           expected="STOP" if status in TERMS else truth,facts=facts),im,chords


def labels(images,program):
    if program:
        proc=subprocess.run([str(program.resolve())],check=True,capture_output=True,timeout=60,
                            input=b"".join(im.tobytes("raw","BGRX") for im in images))
        return [json.loads(row)["targets"] for row in proc.stdout.splitlines()]
    from portable_targets import ocr
    return [ocr(im,(0,0)) for im in images]


def status_check(targets):
    # Exercise the actual label monitor on the bounded, already recognized band.
    engine=SimpleNamespace(norm=lambda s:" ".join(s.casefold().split()),
                           native=lambda *a,**kw:{"targets":targets})
    monitor=LabelMonitor(engine,lambda:True,[(AREA,[k],v) for k,v in TERMS.items()])
    monitor.scan()
    return monitor.check()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--ocr-panels",type=Path,help="Windows production OCR fixture. Default is Tesseract.")
    parser.add_argument("--seed",type=int,default=41863)
    parser.add_argument("--blocks",type=int,default=8,choices=range(1,33))
    args=parser.parse_args()
    if args.out.exists():parser.error("Use a new output file.")
    cfg=Settings.load()
    profile=motion_advisor(cfg)
    panels=list(generate(args.seed,args.blocks,cfg))
    observations=labels([image for _,image,_ in panels],args.ocr_panels)
    if len(observations)!=len(panels):raise RuntimeError("Missing OCR result")
    samples=[]
    for cid,((row,_,chords),text) in enumerate(zip(panels,observations,strict=True)):
        stop=status_check(text)
        for lang in ("de","en"):
            samples.append((dict(row,cid=cid,lang=lang,stop=stop,
                                 recognized=[x["label"] for x in text]),chords))
    random.Random(args.seed).shuffle(samples)
    cache={}
    replies=[]

    def once(context,question,options):
        request=(context,question,tuple(options))
        if request not in cache:
            start=time.perf_counter()
            response=profile.decide(context,question,options)
            elapsed=1000*(time.perf_counter()-start)
            cache[request]=(len(replies),response)
            replies.append(dict(context=context,question=question,options=options,
                                choice_index=response["choice_index"],probabilities=response["probabilities"],
                                ms=round(elapsed,3)))
        nonlocal index
        index,value=cache[request]
        return value

    advisor=MotionAdvisor(profile.model,once)
    for row,chords in samples:
        index=None
        goal,options=statements(row["block"],row["lang"])
        answer=advisor.choose(Task(goal,cfg,"COMPLETE"),options,row["facts"])
        approved=authorized_keys(answer,chords,{"j","k"},0,minimum=cfg.min_confidence,margin=cfg.min_margin)
        action=answer["choice"] if approved or answer["choice"]=="STOP" else "WAIT"
        row.update(request=index,raw=answer["choice"],authorized=action,
                   combined="STOP" if row["stop"] else action)
    data=dict(seed=args.seed,blocks=args.blocks,model=profile.model,checkpoint=getattr(cfg.decision,"checkpoint",""),
              ocr="Windows OCR" if args.ocr_panels else "Tesseract",
              minimum=cfg.min_confidence,margin=cfg.min_margin,requests=replies,
              rows=[r for r,_ in samples])
    with args.out.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(data,out,indent=2,ensure_ascii=False)
        out.write("\n")
    print(len(observations),"panels",len(replies),"distinct requests")
    for lang in ("de","en"):
        subset=[r for r in data["rows"] if r["lang"]==lang]
        print(lang,{k:sum(r["expected"]==r[k] for r in subset)
                    for k in ("raw","authorized","combined")},"out of",len(subset))


if __name__=="__main__":main()
