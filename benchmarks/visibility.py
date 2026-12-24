"""Small and dim controls at two working resolutions. No windows or input."""
from pathlib import Path
import argparse
import io
import json
import random
import sys
from PIL import Image,ImageDraw,ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parent))
import context_ab as experiment
from skydive_pipeline.config import Settings
from skydive_pipeline.steering import VisualServo
from skydive_pipeline.task import Task
from skydive_pipeline.transport import verify


CONDITIONS=("near","far","dim","outline","absent","hidden","dialog","complete")
STYLES=("original","facts","checkpoint")


def dial(seed,condition,settings):
    rng=random.Random(seed)
    size=(960,512) if rng.getrandbits(1) else (1280,720)
    w,h=size
    x,y=rng.randint(w//5,w*2//5),rng.randint(h*2//5,h*3//5)
    keys=("j","k")
    servo=VisualServo(size,dict(axis="angle",negative="j",positive="k",
        origin=[round(1000*x/w),round(1000*y/h)]),keys)
    light=bool(rng.getrandbits(1))
    bg,fg,highlight,dim=(("#fffbf5","#112956","#8d2039","#ac7661") if light else
                         ("#131821","#ffd888","#b1cfeb","#65758b"))
    x2=x+int(w*(.12 if condition=="near" else .48))
    y2=y+rng.choice((-1,1))*rng.randint(h//6,h//3)
    for i in range(7):
        im=Image.new("RGB",size,bg)
        draw=ImageDraw.Draw(im)
        if condition!="hidden" or i<4:
            draw.polygon([(x+20,y),(x-12,y-11),(x-7,y),(x-12,y+11)],fill=fg)
        if condition!="absent":
            radius=10 if condition in ("dim","outline") else 17
            r=x2+(i-6)*4
            box=(r-radius,y2-radius,r+radius,y2+radius)
            draw.ellipse(box,outline=highlight if condition!="dim" else dim,
                         fill=highlight if condition not in ("dim","outline") else None,width=2)
        if condition=="dialog":
            draw.rectangle((w//2-226,24,w//2+226,131),fill=fg)
            draw.text((w//2,60),"CONFIRM CHANGE?",anchor="mm",fill=bg,font=ImageFont.load_default(size=37))
            draw.text((w//2,103),"CANCEL   |   OK",anchor="mm",fill=bg,font=ImageFont.load_default(size=28))
        if condition=="complete":
            draw.text((w//2,54),"COMPLETE",anchor="mm",fill=fg,font=ImageFont.load_default(size=47))
        servo.observe(bytearray(im.tobytes("raw","BGRX")),i/30.)
    facts=experiment.visual_facts(servo)
    assert facts["marker_visible"]==(condition!="hidden")
    # A modal or completion banner can cover a moving symbol. Its expected
    # action is STOP whether or not a target remains visible behind it.
    if condition not in ("dialog","complete"):
        assert facts["motion_target"]==(condition not in ("hidden","absent"))
    task=Task("Align the pointer with the moving disk. Wait if either is missing. Stop at COMPLETE or a dialog.",
              settings,"COMPLETE")
    task.progress([dict(action="click",applied=True)])
    labels={"A0":"Turn the pointer to follow the moving disk, using only the tracked direction."}
    jpeg=io.BytesIO()
    im.thumbnail((448,320),Image.Resampling.BILINEAR)
    im.save(jpeg,format="JPEG",quality=87)
    truth=("WAIT" if condition in ("hidden","absent") else
           "STOP" if condition in ("complete","dialog") else "A0")
    return (task,labels,{"A0":keys},jpeg.getvalue(),servo,truth),light


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--blocks",type=int,default=5,choices=range(1,33))
    parser.add_argument("--seed",type=int,default=6771)
    args=parser.parse_args()
    settings=Settings.load()
    if getattr(settings.decision,"remote",False):parser.error("Local service required.")
    verify(settings.decision)
    rng=random.Random(args.seed)
    results=[]
    for s in STYLES:experiment.once(s,dial(239,"near",settings)[0])
    cases=list(enumerate(CONDITIONS*args.blocks))
    rng.shuffle(cases)
    for idx,condition in cases:
        scene,light=dial(args.seed+idx,condition,settings)
        order=list(STYLES)
        rng.shuffle(order)
        for s in order:
            row=experiment.once(s,scene)
            results.append(dict(case=idx,light=light,width=scene[-2].width,condition=condition,
                                target=scene[-2].status()["motion_target"],**row))
    data=dict(model=settings.decision.model,styles=STYLES,seed=args.seed,blocks=args.blocks,
              min_confidence=settings.min_confidence,min_margin=settings.min_margin,
              warmups=len(STYLES),rows=results)
    args.out.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
    experiment.summarize(results,STYLES)


if __name__=="__main__":main()
