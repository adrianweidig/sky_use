"""Synthetic visual choices only. No desktop API. Requires a published local Clef model."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from PIL import Image,ImageDraw,ImageFont
from skydive_pipeline import clef_layout as l
from skydive_pipeline.task import Task
from skydive_pipeline.config import Settings
from time import perf_counter as clock
import json

def fixture(labels,cols=3):
    im=Image.new("RGB",(cols*158,((len(labels)+cols-1)//cols)*78),"#DEE4EC")
    d=ImageDraw.Draw(im)
    f=ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf",23)
    for i,label in enumerate(labels):
        x=158*(i%cols)+79
        y=78*(i//cols)+39
        d.rounded_rectangle((x-70,y-27,x+70,y+27),8,fill="#1D3E5F")
        d.text((x,y),label,font=f,anchor="mm",fill="white")
    return im


def run(out):
    task=Task('Synthetic dense selection only',Settings.load())
    names=["Photos","View","Format","Insert","Options","Tools","Design","Layout","Help","Setting","Save","New","Table","Comment","Project","Review"]
    large=fixture(names,4)
    boxes=l.detect(large)
    assert len(boxes)==16
    samples=[]
    for i in [0,4,9,14,15]:
        start=clock()
        def guard():
            if clock()-start>.450: raise RuntimeError("expired")
        try:
            b,m=l.locate(task,names[i],large,boxes,guard)
            hit=boxes.index(b)
            assert i==hit
            reason=None
        except (ValueError,RuntimeError) as err:
            hit=None
            reason=str(err)
            m={}
        row=dict(index=i,target=names[i],hit=hit,stopped=reason,ms=round(1000*(clock()-start),2),**m)
        samples.append(row)
        print(row)
    with out.open('x',encoding='utf-8') as f:
        json.dump(samples,f,indent=2)
        f.write('\n')

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() or not args.out.parent.is_dir():
        parser.error("Choose a new file in an existing folder")
    run(args.out)
