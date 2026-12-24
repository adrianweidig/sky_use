"""Local-only comparison of fresh-frame requests and synchronized independent views."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import json
import sys
import threading
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parent))
from measure_latency import Settings,verify,evaluate,ms,side,run,clock


def metrics(endpoint):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # The local test host is explicitly configured, not selected from a URL in a task.
        if endpoint.url.rstrip("/")!="http://127.0.0.1:8101":return {}
        with opener.open(endpoint.url.rstrip("/")+"/metrics",timeout=3) as r:
            lines=r.read().decode().splitlines()
        values={}
        for line in lines:
            if not line.startswith("vllm:"):continue
            name=line.split("{")[0]
            if any(name.startswith("vllm:"+k) for k in ("request_queue_time_seconds_",
                             "request_inference_time_seconds_","e2e_request_latency_seconds_")):
                if name.endswith(("_sum","_count")):
                    values[name]=values.get(name,0)+float(line.split()[-1])
        return values
    except (OSError,ValueError):return {}


def delta(start,end):
    result={}
    for name in ("request_queue_time_seconds","request_inference_time_seconds","e2e_request_latency_seconds"):
        key="vllm:"+name
        count=end.get(key+"_count",0)-start.get(key+"_count",0)
        if count>0:
            result[name.replace("_seconds","_mean_ms")]=round(1000*(end[key+"_sum"]-start[key+"_sum"])/count,2)
            result["samples"]=int(count)
    return result


def group(config,n,rounds):
    # All panels are sampled at the same instant, then released to the server together.
    def one(j,gate):
        position=(j%16)*.173
        gate.wait(10)
        launched=clock()
        done,index,t,answer=evaluate(config,j,position,False)
        return launched,done,answer["control"]==side(t)
    lat=[];first=[];drain=[];spread=[];correct=0
    with ThreadPoolExecutor(max_workers=n) as pool:
        for i in range(rounds):
            gate=threading.Barrier(n+1)
            fs=[pool.submit(one,i*n+j,gate) for j in range(n)]
            gate.wait(10)
            results=[f.result() for f in as_completed(fs)]
            start=min(v[0] for v in results)
            spread.append(max(v[0] for v in results)-start)
            first.append(min(v[1] for v in results)-start)
            drain.append(max(v[1] for v in results)-start)
            lat.extend(v[1]-v[0] for v in results)
            correct+=sum(v[2] for v in results)
    return {"concurrent":n,"rounds":rounds,"calls":n*rounds,"latency_ms":ms(lat),
            "first_ms":ms(first),"drain_ms":ms(drain),"launch_spread_ms":ms(spread),
            "per_s":round(n*rounds/sum(drain),3),"correct":correct,
            "under_1s":sum(v<1 for v in lat)}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--sizes",nargs="+",type=int,default=[1,2,4,8,16])
    parser.add_argument("--samples",type=int,default=32)
    args=parser.parse_args()
    if any(n<1 or n>16 for n in args.sizes) or not 8<=args.samples<=128:
        parser.error("Use 1..16 simultaneous requests and 8..128 samples.")
    c=Settings.load()
    ep=c.decision
    if getattr(ep,"remote",False) or c.decision_mode!="model":parser.error("Local decision service required.")
    verify(ep)
    for i in range(3):evaluate(c,i,i*.31,False)
    summary={"model":ep.model,"input":"Synthetic 320x180. 3 warm-ups. No desktop or input.",
             "panels":{},"live":{}}
    for size in args.sizes:
        for kind in ("panels","live"):
            before=metrics(ep)
            if kind=="panels":r=group(c,size,max(3,args.samples//size))
            else:r=run(c,max(2*size,args.samples),size,1/60 if size>1 else 0,False)
            r["server"]=delta(before,metrics(ep))
            summary[kind][size]=r
            args.out.write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
            print(kind,size,r["per_s"],r.get("latency_ms",r.get("response_ms")),r["server"],flush=True)


if __name__=="__main__":main()
