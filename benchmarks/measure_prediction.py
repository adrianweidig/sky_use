"""Moving test panel with a real local VLM. No window and no input device."""
import argparse
import json
import math
from pathlib import Path
from statistics import median
import sys
import time
from unittest.mock import patch
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import engine
from skydive_pipeline import control
from skydive_pipeline.config import Settings
from skydive_pipeline.task import Task


class Panel:
    def __init__(self,dll,generation,region,size):
        self.size=size
        self.age_ms=self.frame=self.skipped=0
        self.start=None

    def next(self):
        time.sleep(1/65)
        if self.start is None:self.start=time.perf_counter()
        self.captured=time.perf_counter()
        elapsed=self.captured-self.start
        self.frame+=1
        self.x=round(160+112*math.cos(2.6*elapsed))
        y=round(68+18*math.sin(4.5*elapsed))
        im=Image.new("RGB",self.size,"white")
        draw=ImageDraw.Draw(im)
        draw.ellipse([self.x-19,y-19,self.x+19,y+19],fill="black")
        draw.rectangle((148,138,171,161),fill="#2867dd")
        self.pixels=bytearray(im.tobytes("raw","BGRX"))
        self.age_ms=(time.perf_counter()-self.captured)*1000
        return self.pixels


def run(settings,mode,seconds):
    task=Task("Track the large black circle on the left or right half of this panel. Move left for a circle on the left, right for a circle on the right.",settings)
    options=[
        {"keys":["left"],"description":"Move LEFT to the marker on the left half."},
        {"keys":["right"],"description":"Move RIGHT to the marker on the right half."}]
    req=dict(region=[0,0,320,180],allowed=["left","right"],options=options,duration_ms=seconds*1000,apply=False)
    if mode!="direct":
        req.update(tracking={"origin":[500,833],"axis":"horizontal","negative":"left","positive":"right"},
                   anticipate=mode=="anticipate")
    state=dict(window="1.1",generation=1,foreground=True,bounds=req["region"])
    diag={"side":None,"changed":None,"crossings":0,"correct":0,"wrong":0,"idle":0,"latency":[]}
    def record(frame,s,desired,vote):
        if abs(frame.x-160)<8:return
        side="left" if frame.x<160 else "right"
        if diag["side"]!=side:
            if diag["side"] is not None:
                diag["crossings"]+=1
                diag["changed"]=frame.captured
            diag["side"]=side
        if not desired:diag["idle"]+=1
        elif side not in desired:diag["wrong"]+=1
        else:
            diag["correct"]+=1
            if diag["changed"] is not None:
                diag["latency"].append(round(1000*(time.perf_counter()-diag["changed"]),1))
                diag["changed"]=None
    def native(cmd,**params):
        if cmd=="stats":return state
        raise AssertionError("Native access is forbidden.")
    with patch.object(engine,"native",native),patch.object(engine,"task",task),patch.object(engine,"live",True),\
            patch.object(control,"RegionStream",Panel),patch.object(control,"guarded_input") as dummy:
        dummy.return_value.__enter__.return_value=(lambda:True,lambda chord,ttl:None)
        r=control.run_control(engine,req,sample=record)
    latency=diag.pop("latency")
    diag.update(matched_crossings=len(latency),median_to_correct_ms=median(latency) if latency else None,
                transitions_ms=latency)
    return {key:r[key] for key in ("model","frames","votes","model_ms","applied","stop","anticipation")}|diag


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--seconds",type=int,default=12)
    parser.add_argument("--modes",nargs="+",choices=["direct","anticipate","assist"],default=["direct","anticipate","assist"])
    args=parser.parse_args()
    settings=Settings.load()
    if getattr(settings.decision,"remote",False) or settings.decision_mode!="model":parser.error("Local decision endpoint required.")
    results={}
    for mode in args.modes:
        r=run(settings,mode,args.seconds)
        results[mode]=r
        print(mode,r,flush=True)
        args.out.write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":main()
