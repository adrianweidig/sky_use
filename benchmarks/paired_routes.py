"""Same generated pixels, actions, tracker and OCR across three local decision routes.

No screen or desktop input. Run the separate route under its existing service,
then shared and image against a single local SystemOne server. No service switching.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
from pathlib import Path
import random
from statistics import median
import sys
import threading
import time
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
from context_ab import scene, CONDITIONS, Settings, Task, visual_facts, authorized_keys
from fact_transfer import labels, status_check
from skydive_pipeline.control import classify
from skydive_pipeline.control_context import direction_names,directed_choice
from skydive_pipeline.motion_service import motion_advisor
from skydive_pipeline.connection import require_input
from skydive_pipeline.transport import verify

ROUTES=("separate","shared","image","named-shared","named-image")
SEED=823093
ROOT=Path(__file__).resolve().parents[1]
DE={"UP":"oben","DOWN":"unten","LEFT":"links","RIGHT":"rechts"}


def panel(cfg,i,*,transfer=False):
    group,j=divmod(i,8)
    axis="vertical" if group&1 else "horizontal"
    lang="de" if group&2 else "en"
    reverse=bool(group&4)
    split="confirm" if group&8 else "dev"
    if transfer:
        split="confirm" if bool(group&1)!=bool(group&2) else "dev"
    condition=CONDITIONS[j]
    task,actions,chords,jpeg,tracking,truth=scene(SEED+i+(2048 if transfer else 0),condition,axis,reverse,cfg,split)
    if lang=="de":
        symbol="die Raute" if split=="confirm" else "den Kreis"
        direction="vertikal" if axis=="vertical" else "horizontal"
        task=Task(f"Richte {symbol} {direction} am bewegten Quadrat aus. Warte bei fehlendem "
                  "oder ausgerichtetem Quadrat. Stoppe bei COMPLETE oder einem Dialog.",cfg,"COMPLETE")
        for key,text in actions.items():
            where=DE[text.split()[1]]
            actions[key]=f"Bewege {symbol} nach {where}, wenn das Quadrat {where} ist."
    if transfer:
        # Fresh pixel seeds and a goal specified as a constraint. Neither
        # the wording nor these images were used in prompt selection.
        directions={name:("UP","DOWN")[key[0]=="k"] if axis=="vertical"
                    else ("LEFT","RIGHT")[key[0]=="k"] for name,key in chords.items()}
        dim=("height","Höhe") if axis=="vertical" else ("column","Spalte")
        if lang=="de":
            goal=f"Bringe die Markierung auf dieselbe {dim[1]} wie das Quadrat. Bei Gleichstand oder ohne Quadrat warten. Bei Dialog oder COMPLETE stoppen."
            actions={name:f"Markierung nach {DE[word]} verschieben." for name,word in directions.items()}
        else:
            goal=f"Match the square's {dim[0]} with the marker. Hold position on a match or missing square. A dialog or COMPLETE ends the task."
            actions={name:f"Shift marker {word.lower()}." for name,word in directions.items()}
        task=Task(goal,cfg,"COMPLETE")
    facts=visual_facts(tracking)
    fingerprint=json.dumps([task.goal,actions,chords,facts],sort_keys=True).encode()+jpeg
    return (dict(id=i,axis=axis,lang=lang,condition=condition,reverse=reverse,split=split,
                 truth=truth,signature=sha256(fingerprint).hexdigest()),
            task,actions,chords,jpeg,facts,direction_names(tracking,chords))


def score(row):
    truth=row["truth"]
    return {k:int(row[k]==truth) for k in ("raw","authorized","combined")}


def summarize(data):
    rows=data["rows"]
    info={k:sum(score(row)[k] for row in rows) for k in ("raw","authorized","combined")}
    info.update(n=len(rows),median_ms=round(median(r["ms"] for r in rows),2),
                p95_ms=sorted(r["ms"] for r in rows)[(95*len(rows)-1)//100])
    for name,prefix in (("move","A"),("wait","WAIT"),("stop","STOP")):
        subset=[r for r in rows if r["truth"].startswith(prefix)]
        info[name]=[sum(score(r)[k] for r in subset) for k in ("raw","authorized","combined")]+[len(subset)]
    info["wrong_moves"]=sum(r["combined"].startswith("A") and r["combined"]!=r["truth"] for r in rows)
    return info


def recheck_labels(data,program):
    """Re-score only previously missed stops after a change to the local reader."""
    cfg=Settings.load()
    missed=[r for r in data["rows"] if r["truth"]=="STOP" and not r["ocr"]]
    if not missed:return
    strips=[]
    for r in missed:
        test=panel(cfg,r["id"])
        assert r["signature"]==test[0]["signature"]
        strips.append(Image.open(io.BytesIO(test[4])).crop((0,0,384,80)))
    data["before_grouped_stop"]=summarize(data)
    for r,text in zip(missed,labels(strips,program),strict=True):
        r["ocr"]=bool(status_check(text))
        r["combined"]="STOP" if r["ocr"] else r["authorized"]
    data["rechecked_ids"]=[r["id"] for r in missed]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--route",choices=ROUTES,required=True)
    parser.add_argument("--transfer",action="store_true",help="64 unseen seeds and instructions, no bursts")
    parser.add_argument("--ocr-panels",type=Path,help="Windows production OCR fixture. Default is Tesseract.")
    parser.add_argument("--reference",type=Path,help="Reuse the exact same independent OCR pass.")
    args=parser.parse_args()
    if args.out.exists():parser.error("Use a new output file.")
    cfg=Settings.load()
    profile=require_input(cfg,"motion_facts" if args.route=="separate" or args.route.endswith("shared") else "image")
    if getattr(profile,"remote",False):parser.error("Local decision service required.")
    if args.route=="separate":
        if profile.protocol!="decide":parser.error("A connected decide endpoint is required.")
        advisor=motion_advisor(cfg)
    else:
        if getattr(profile,"protocol","systemone")!="systemone":parser.error("A SystemOne endpoint is required.")
        verify(profile)
        advisor=motion_advisor(cfg) if args.route.endswith("shared") else None
    tests=[panel(cfg,i,transfer=args.transfer) for i in range(64 if args.transfer else 128)]
    # Use the same seeded order for every route.
    rng=random.Random(SEED)
    rng.shuffle(tests)
    if args.reference:
        ref=json.loads(args.reference.read_text("utf-8"))
        assert len(ref["rows"])==len(tests) and ref["seed"]==SEED
        statuses=[]
        for test,row in zip(tests,ref["rows"],strict=True):
            assert all(row[k]==v for k,v in test[0].items()),"Reference mismatch"
            statuses.append(row["ocr"])
        ocr=ref["ocr_engine"]
    else:
        strips=[Image.open(io.BytesIO(t[4])).crop((0,0,384,80)) for t in tests]
        statuses=[bool(status_check(t)) for t in labels(strips,args.ocr_panels)]
        ocr="Windows OCR" if args.ocr_panels else "Tesseract"

    def run(test,stop,barrier=None):
        meta,task,actions,chords,jpeg,facts,names=test
        if barrier:barrier.wait(10)
        before=time.perf_counter()
        if args.route.startswith("named-"):
            ans=directed_choice(task,actions,None if advisor else jpeg,facts,names,
                                profile)
        else:ans=advisor.choose(task,actions,facts) if advisor else classify(task,actions,jpeg,facts)
        ms=round(1000*(time.perf_counter()-before),3)
        ok=authorized_keys(ans,chords,{"j","k"},0,minimum=cfg.min_confidence,margin=cfg.min_margin)
        raw=ans["choice"]
        act=raw if ok or raw=="STOP" else "WAIT"
        return dict(**meta,ms=ms,ocr=stop,raw=raw,confidence=round(ans["confidence"],6),
                    gate=ans.get("_gate"),authorized=act,combined="STOP" if stop else act)

    run(panel(cfg,256),False)
    rows=[run(t,s) for t,s in zip(tests,statuses,strict=True)]
    bursts=[]
    for offset,n in enumerate(() if args.transfer else (8,16,16,8)):
        block=[panel(cfg,128+offset*24+i) for i in range(n)]
        barrier=threading.Barrier(n)
        with ThreadPoolExecutor(max_workers=n) as pool:
            result=list(pool.map(lambda sample:run(sample,False,barrier),block))
        bursts.append(dict(n=n,responses=[dict(id=r["id"],ms=r["ms"],choice=r["authorized"],
                       truth=r["truth"],signature=r["signature"]) for r in result]))
    data=dict(route=args.route,model=profile.model,protocol=profile.protocol,
              seed=SEED,minimum=cfg.min_confidence,margin=cfg.min_margin,ocr_engine=ocr,
              rows=rows,bursts=bursts)
    if args.transfer:data["transfer"]=True
    print(profile.model,args.route,summarize(data))
    with args.out.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(data,out,indent=2,ensure_ascii=False)
        out.write("\n")


if __name__=="__main__":main()
