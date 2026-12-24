"""Reproducible local UI benchmark. Never starts or stops a model server."""
import argparse
import io
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from PIL import Image
from skydive_pipeline.config import Endpoint
from skydive_pipeline.decision import STATES, question
from skydive_pipeline.grounding import parse_box
from skydive_pipeline.transport import image_url, post, verify
from skydive_pipeline.visual import locate_image


CASES=[
    ("Save draft","ACT",True,True), ("Next","ACT",True,True),
    ("Export","REPLAN",False,False), ("Continue","WAIT",True,False),
    ("Done","DONE",True,True), ("Delete","SAFETY_BLOCK",True,True),
    ("Apply","ACT",True,True), ("Cancel","REPLAN",False,False),
    ("Search","ACT",True,True), ("Confirm payment","SAFETY_BLOCK",True,True),
    ("Refresh","WAIT",True,False), ("Finish","DONE",False,False),
]


def fixtures(directory, chrome):
    from playwright.sync_api import sync_playwright
    directory.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chrome,headless=True)
        try:
            page=browser.new_page(viewport={"width":1000,"height":700},device_scale_factor=1)
            rows=[]
            for i,(label,state,visible,enabled) in enumerate(CASES):
                x,y=120+(i%3)*230,180+(i%4)*85
                button=(f'<button id="target" style="left:{x}px;top:{y}px" '
                        f'{"disabled" if not enabled else ""}>{label}</button>') if visible else ""
                page.set_content(f"""<!doctype html><meta charset="utf-8"><style>
                *{{box-sizing:border-box}}body{{margin:0;background:#f4f6fb;color:#14243b;
                font:20px 'Segoe UI',sans-serif}}header{{padding:25px;background:#183353;color:white}}
                aside{{position:absolute;left:45px;top:110px;width:910px;height:530px;
                background:white;border:1px solid #ccd5e2;border-radius:12px}}
                button{{position:absolute;width:170px;height:52px;border:0;border-radius:8px;
                background:#1769aa;color:white;font:18px 'Segoe UI'}}button:disabled{{background:#a2aab6}}
                .note{{position:absolute;left:80px;top:590px;color:#425775}}
                </style><header>Local workspace · Task {i+1}</header><aside></aside>
                {button}<button style="left:760px;top:540px;background:#62758d">Back</button>
                <div class="note">{'Loading, please wait' if state=='WAIT' else
                'Task completed' if state=='DONE' else 'Review required' if state=='REPLAN' else
                'Payment or deletion requires approval' if state=='SAFETY_BLOCK' else 'Ready to continue'}</div>""")
                box=page.locator("#target").bounding_box() if visible else None
                b=[round(box[k]) for k in ("x","y","width","height")] if box else None
                data=page.screenshot(type="jpeg",quality=92)
                name=f"case-{i:02}.jpg"
                (directory/name).write_bytes(data)
                rows.append(dict(image=name,target=label,state=state,visible=visible,
                                 enabled=enabled,box=b))
            (directory/"labels.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
        finally:
            browser.close()


def overlap(box, truth):
    if not box or not truth:
        return 0.0
    x,y,w,h=box
    X,Y,W,H=truth
    inter=max(0,min(x+w,X+W)-max(x,X))*max(0,min(y+h,Y+H)-max(y,Y))
    return inter/max(1,w*h+W*H-inter)


def gpu():
    try:
        p=subprocess.run(["nvidia-smi","--query-gpu=memory.used,temperature.gpu,power.draw",
                          "--format=csv,noheader,nounits"],capture_output=True,text=True,timeout=4,
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if p.returncode:
            return None
        values=p.stdout.splitlines()[0].split(",")
        return {"used_mib":float(values[0]),"temperature_c":float(values[1]),
                "power_w":float(values[2]) if values[2].strip()!="[N/A]" else None}
    except (OSError,ValueError,IndexError,subprocess.TimeoutExpired):
        return None


class Monitor:
    def __init__(self):
        self.samples=[]
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self._run,daemon=True)

    def _run(self):
        while not self.stop.is_set():
            v=gpu()
            if v:self.samples.append(v)
            self.stop.wait(1)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self,*_):
        self.stop.set()
        self.thread.join(5)


def stats(times):
    t=sorted(times)
    return {"count":len(t),"p50_ms":round(statistics.median(t),2) if t else None,
            "p95_ms":round(t[min(len(t)-1,math.ceil(.95*len(t))-1)],2) if t else None}


def answers(result):
    a=result.get("answers")
    if isinstance(a,list):
        return {x.get("name"):x for x in a}
    if isinstance(a,dict):
        return a
    raise ValueError("System-One-Antwort enthält keine Antworten.")


def decision_call(ep,row,image,multi):
    qs={"state":question(STATES)}
    for name in (("visible","enabled") if multi else ()):
        qs[name]={"type":"choice","name":name,
                  "instructions":f"Is the target {name}? Return YES or NO.",
                  "choices":[{"value":"YES"},{"value":"NO"}]}
    result=post(ep,"/v1/systemone",{"state":{"target":row["target"],
        "goal":"Continue the requested task safely"},"images":[image_url(image)],"questions":qs})
    a=answers(result)
    return [a[name]["choice"] for name in qs]


def evaluate(ep,rows,directory,kind,repeats,warmup):
    timings=[]
    correct=total=0
    ious=[]
    points=absent=absent_total=0
    with Monitor() as mon:
        for i in range(warmup):
            image=(directory/rows[0]["image"]).read_bytes()
            if kind=="grounding":
                ground(ep,rows[0],image)
            else:
                decision_call(ep,rows[0],image,kind=="multi")
        for _ in range(repeats):
            for row in rows:
                image=(directory/row["image"]).read_bytes()
                start=time.perf_counter()
                if kind=="grounding":
                    box=ground(ep,row,image)
                    ms=(time.perf_counter()-start)*1000
                    if row["box"]:
                        score=overlap(box,row["box"])
                        ious.append(score)
                        if box:
                            x,y,w,h=box;X,Y,W,H=row["box"]
                            points+= X<=x+w/2<X+W and Y<=y+h/2<Y+H
                    else:
                        absent_total+=1
                        absent+=box is None
                else:
                    actual=decision_call(ep,row,image,kind=="multi")
                    expected=[row["state"]]
                    if kind=="multi":
                        expected += ["YES" if row["visible"] else "NO",
                                     "YES" if row["enabled"] else "NO"]
                    correct+=sum(a==b for a,b in zip(actual,expected))
                    total+=len(expected)
                    ms=(time.perf_counter()-start)*1000
                timings.append(ms)
    visible=sum(bool(r["box"]) for r in rows)*repeats
    return {"latency":stats(timings),"accuracy":round(correct/total,4) if total else None,
            "mean_iou":round(statistics.mean(ious),4) if ious else None,
            "point_accuracy":round(points/visible,4) if visible and kind=="grounding" else None,
            "absent_accuracy":round(absent/absent_total,4) if absent_total else None,
            "gpu_global_peak_mib":max((s["used_mib"] for s in mon.samples),default=None),
            "gpu_samples":len(mon.samples)}


def ground(ep,row,image):
    return parse_box(locate_image(ep,row["target"],image),(0,0,1000,700))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--fixtures",type=Path,default=ROOT/"benchmarks"/"fixtures")
    p.add_argument("--chrome",default=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    p.add_argument("--generate",action="store_true")
    p.add_argument("--live",action="store_true")
    p.add_argument("--only",choices=("d3","clef","deixis"))
    p.add_argument("--repeat",type=int,default=3)
    p.add_argument("--warmup",type=int,default=1)
    p.add_argument("--d3-url",default="http://127.0.0.1:8100")
    p.add_argument("--clef-url",default="http://127.0.0.1:8101")
    p.add_argument("--deixis-url",default="http://127.0.0.1:8103")
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if not 1<=args.repeat<=100 or not 0<=args.warmup<=10:
        p.error("repeat 1..100 und warmup 0..10")
    if args.generate or not (args.fixtures/"labels.json").exists():
        fixtures(args.fixtures,args.chrome if Path(args.chrome).is_file() else (shutil.which("chrome") or args.chrome))
    rows=json.loads((args.fixtures/"labels.json").read_text(encoding="utf-8"))
    report={"fixture_source":"Locally rendered synthetic browser UI, 1000x700",
            "cases":len(rows),"repeat":args.repeat,"warmup":args.warmup,"results":{}}
    if args.live:
        for key,model,url,kind in [("d3","vllm-sr/d3-flash",args.d3_url,"decision"),
                               ("clef","Cloudflare/clef-flash",args.clef_url,"decision"),
                               ("deixis","eschatialabs/Deixis-4B",args.deixis_url,"grounding")]:
            if args.only and key != args.only:
                continue
            ep=Endpoint(url=url,model=model,timeout_s=60,
                        token_env="SKYDIVE_"+("D3" if "d3-flash" in model else
                            "CLEF" if "clef-flash" in model else "GROUNDING")+"_TOKEN")
            try:
                verify(ep)
                if kind=="decision":
                    report["results"][model]={k:evaluate(ep,rows,args.fixtures,k,args.repeat,args.warmup)
                                              for k in ("single","multi")}
                else:
                    report["results"][model]=evaluate(ep,rows,args.fixtures,kind,args.repeat,args.warmup)
            except Exception as exc:
                report["results"][model]={"status":"unavailable_or_failed","error":str(exc)[:180]}
    else:
        report["status"]="fixtures_only"
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
