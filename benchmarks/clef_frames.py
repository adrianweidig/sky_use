"""Neutral in-memory panels. Never starts a server, opens a window or sends input."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from math import ceil
from pathlib import Path
from statistics import median
import sys
from time import perf_counter as clock
import tracemalloc

from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.clef_vision import binding, changed_tiles
from skydive_pipeline.decision import answer_map, trusted_choice
from skydive_pipeline.transport import image_url, post

def panel(i):
    image = Image.new("RGB",(640,360),"#f5f6fa")
    draw=ImageDraw.Draw(image)
    draw.rectangle((0,0,639,50),fill="#172039")
    for x in (100,360):
        draw.rounded_rectangle((x,130,x+180,202),10,fill="#ccd3dd")
    x=(100,360)[i%2]
    draw.ellipse((x+69,145,x+111,187),fill="#1251ff")
    return image

def encode(image):
    buf=BytesIO()
    image.save(buf,"JPEG",quality=87)
    return image_url(buf.getvalue())

def stats(samples):
    return dict(median_ms=round(median(samples),3),p95_ms=round(sorted(samples)[ceil(len(samples)*.95)-1],3))

def ask(cfg,images):
    ep=binding(cfg)
    q=dict(name="position",type="choice",
           instructions="In the LAST image, which of the two buttons has a blue circle? Use NONE if ambiguous.",
           choices=[dict(value=x,description=x) for x in ("LEFT","RIGHT","NONE")])
    result=post(ep,"/v1/systemone",dict(state={"order":"oldest to newest"},images=images,questions={"position":q}))
    choice=trusted_choice(answer_map(result)["position"],{"LEFT","RIGHT"},
                          cfg.min_visual_confidence,cfg.min_margin)[0]
    return clock(),choice

def measure(mode,count,cfg):
    times,bytes_sent,elapsed=[],[],[]
    ring=deque(maxlen=10)
    prev=None
    good=bad=uncertain=late=0
    tracemalloc.start()
    try:
        # Prime the synthetic history outside the timed interval. Each pair
        # and ten-image request now contains exactly the advertised count.
        history={"pair":1,"ten":9,"rolling":9}.get(mode,0)
        ring.extend(encode(panel(i)) for i in range(-history,0))
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=[]
            for i in range(count):
                frame=panel(i)
                t=clock()
                if mode=="changed":
                    box=changed_tiles(prev,frame)
                    prev=frame
                    if not box:continue
                    frame=frame.crop(box)
                data=encode(frame)
                if mode in ("pair","ten","rolling"):
                    ring.append(data)
                images=list(ring)[-2:] if mode=="pair" else list(ring) if mode=="ten" else [data]
                times.append(1000*(clock()-t))
                bytes_sent.append(sum(map(len,images)))
                if cfg:
                    jobs.append((i,t,pool.submit(ask,cfg,images)))
                    if mode=="overlap" and len(jobs)==1 and i<count-1:continue
                    for j,start,future in jobs:
                        finish,choice=future.result()
                        ms=(finish-start)*1000
                        elapsed.append(ms)
                        if ms>450:late+=1
                        elif not choice:uncertain+=1
                        elif choice==("LEFT","RIGHT")[j%2]:good+=1
                        else:bad+=1
                    jobs.clear()
        out=dict(mode=mode,frames=count,preparation=stats(times),median_image_chars=median(bytes_sent),
                 retained_jpeg_data_url_bytes=sum(map(len,ring)),
                 python_peak_KiB=round(tracemalloc.get_traced_memory()[1]/1024))
        if elapsed:out.update(decision=stats(elapsed),correct=good,wrong=bad,abstained_or_expired=uncertain+late,expired=late,abstained=uncertain)
        return out
    finally:
        tracemalloc.stop()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",help="Explicitly query an already published local Clef model")
    p.add_argument("--count",type=int,choices=range(10,101),default=20)
    a=p.parse_args()
    cfg=None
    if a.live:
        from skydive_pipeline.config import Settings
        cfg=Settings.load()
        binding(cfg)
    encode(panel(0))
    for mode in ["fresh","rolling","changed","pair","ten"]+(["overlap"] if cfg else []):
        try:print(json.dumps(measure(mode,a.count,cfg)),flush=True)
        except (ValueError,RuntimeError,OSError) as exc:
            if not cfg:raise
            binding(cfg)
            print(json.dumps(dict(mode=mode,unconfirmed=type(exc).__name__)),flush=True)
