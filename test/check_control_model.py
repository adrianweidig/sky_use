"""Opt-in local model smoke test. Two synthetic panels and a null keyboard."""
import argparse
import json
from pathlib import Path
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
        self.images=[]
        for x in (45,275):
            im=Image.new("RGB",size,"white")
            ImageDraw.Draw(im).ellipse([x-33,57,x+33,123],fill="black")
            self.images.append(bytearray(im.tobytes("raw","BGRX")))
        self.age_ms=self.frame=self.skipped=0
        self.start=time.perf_counter()

    def next(self):
        time.sleep(1/60)
        self.frame+=1
        self.pixels=self.images[int(time.perf_counter()-self.start>2.8)]
        return self.pixels


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--parallel",type=int,default=1)
    parser.add_argument("--stagger-ms",type=int,default=0)
    parser.add_argument("--latency-target-ms",type=int)
    args=parser.parse_args()
    settings=Settings.load()
    if getattr(settings.decision,"remote",False):
        raise SystemExit("Local decision endpoint required.")
    task=Task("Align the cursor with the large dark circle. Move left for a circle on the left side, "
              "right for a circle on the right side.",settings)
    options=[
        {"keys":["left"],"description":"Move left to the circle on the left half."},
        {"keys":["right"],"description":"Move right to the circle on the right half."}]
    req=dict(region=[0,0,320,180],allowed=["left","right"],options=options,duration_ms=6000,apply=False,
             parallel=args.parallel,stagger_ms=args.stagger_ms)
    if args.latency_target_ms is not None:req["latency_target_ms"]=args.latency_target_ms
    state=dict(window="1.1",generation=1,foreground=True,bounds=req["region"])
    chosen=[]
    def record(keys,ttl):
        if keys and chosen[-1:]!=[keys]:chosen.append(keys)
    def native(cmd,**params):
        if cmd=="stats":return state
        raise AssertionError("Native access is forbidden.")
    with patch.object(engine,"native",native),patch.object(engine,"task",task),patch.object(engine,"live",True),\
            patch.object(control,"RegionStream",Panel),patch.object(control,"guarded_input") as dummy:
        dummy.return_value.__enter__.return_value=(lambda:True,record)
        r=control.run_control(engine,req)
    print(json.dumps({key:r[key] for key in ("model","frames","votes","model_ms","applied","stop","requests")}|{"chosen":chosen}))
    assert chosen==[("left",),("right",)] and not r["applied"] and r["frames"]>60


if __name__=="__main__":main()
