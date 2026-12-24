"""Equivalent numbers of advisory checks on a single, synthetic panel."""
from pathlib import Path
from statistics import median
import argparse
import io
import json
import sys
import time
from PIL import Image,ImageDraw,ImageFont
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.task import Task
from skydive_pipeline.config import Settings
from skydive_pipeline.transport import verify


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--sizes",nargs="+",default=[1,2,4,8,16],type=int)
    args=parser.parse_args()
    settings=Settings.load()
    if getattr(settings.decision,"remote",False):parser.error("Local decision service required.")
    verify(settings.decision)
    task=Task("Open the button named SAVE in the current settings panel.",settings)
    names="SAVE HELP MENU HOME IMPORT PREVIEW VIEW PROFILE FOLDER ABOUT FONT LIGHT THEME DARK COLOR RESET".split()
    data={"model":settings.decision.model,"input":"Synthetic 480x240 panel. One image per HTTP call.",
          "series":{}}
    def render(k):
        im=Image.new("RGB",(480,240),"#ececf4")
        d=ImageDraw.Draw(im)
        f=ImageFont.load_default(size=17)
        for j,name in enumerate(names):
            index=(j+k)%len(names)
            x,y=120*(index%4),60*(index//4)
            d.rounded_rectangle((x+3,y+3,x+116,y+56),radius=6,fill="#23436c")
            d.text((x+60,y+30),name,fill="white",font=f,anchor="mm")
        buf=io.BytesIO()
        im.save(buf,format="JPEG",quality=88)
        return buf.getvalue()
    task.assess_many(render(0),["Click SAVE."])
    for n in args.sizes:
        if not 1<=n<=16:parser.error("Invalid number of proposals.")
        lat=[];expected=other=0
        for k in range(4):
            items=names[:n]
            if k%2:items.reverse()
            img=render(k+1)
            t=time.perf_counter()
            r=task.assess_many(img,[f"Click {name}." for name in items])
            lat.append((time.perf_counter()-t)*1000)
            for item in r["items"]:
                if items[item["index"]]=="SAVE":expected+=item["state"]=="ACT"
                else:other+=item["state"]=="ACT"
        data["series"][n]={"questions":n,"requests":len(lat),"median_ms":round(median(lat),1),
            "ms_per_question":round(median(lat)/n,1),"target_marked":expected,"other_marked":other}
        print(n,data["series"][n],flush=True)
        args.out.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":main()
