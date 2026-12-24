"""Reproduce the timing summaries or benchmark the window-crop index locally."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter as clock

HERE = Path(__file__).resolve().parent


def desktop(data):
    cues = ["Nord","Sued","West","Mitte","Lila","Ost","Eingabe","Text A",
            "Lila","West","Ost","Nord","Mitte","Sued","Eingabe","Text B"]
    rows = data["rows"]
    events = data["receipts"]
    if ([e["event"] for e in events]!=cues or [r["event"] for r in rows]!=cues
            or any(a["ms"]>=b["ms"] for a,b in zip(events,events[1:]))
            or data["version"] not in ("3.3.0","3.4.0") or data["platform"]!="Windows"):
        raise ValueError("Desktop application receipt order mismatch")
    for i,r in enumerate(rows):
        if (r["block"]!=1+i//8 or r["position"]!=1+i%8 or r["accepted"] is not True
                or r["kind"]!=("type" if i%8==7 else "click")
                or not (r["action_ms"]>0 and r["state_ms"]>0)):
            raise ValueError("Wrong stimulus, timing or missing receipt")
    values = {}
    for kind in ("click","type"):
        hits = [r for r in rows if r["kind"]==kind]
        cycles = [r["action_ms"]+r["state_ms"] for r in hits]
        values[kind] = dict(n=len(hits), action_ms=statistics.median(r["action_ms"] for r in hits),
                            inspect_ms=statistics.median(r["state_ms"] for r in hits),
                            cycle_ms=round(statistics.median(cycles),5),
                            blocks_ms=[round(statistics.median(cycles[a:a+len(hits)//2]),5)
                                       for a in (0,len(hits)//2)])
    return values


def summarize(filename, emit=print):
    data = json.loads(filename.read_bytes())
    if filename.name=="x11-dialog.json":
        pair = [data[k] for k in ("before","after")]
        for row in pair:
            if (row["events"] != ["clicked-1","caption-updated","down-Right","up-Right"]
                    or not row["verified"] or not row["preflight"] or row["absent"]!="label_timeout"
                    or not 0 < row["delay_ms"] <= row["wait_ms"] <= row["call_ms"]
                    or row["checks"]<1):
                raise ValueError("Invalid intermediate label receipt")
        sim = data["simulation"]
        if (sim["receipts"]!=["hit","hit"] or sim["blocked_replays"]!=2
                or sim["consent"]!="fixture callback" or sim["ocr"]!="real"
                or pair[1]["ocr_skipped"]<1 or sim["external_network"] is not False):
            raise ValueError("Invalid simulation trial")
        values = {k:[r[k] for r in pair] for k in ("checks","wait_ms","call_ms")}
        emit(filename.name,"verified intermediate and simulated events",values)
        return values
    if filename.name.endswith("-desktop.json"):
        values = desktop(data)
        emit(filename.name,"verified 16 application events, medians (ms)",values)
        return values
    if filename.name.endswith("-settle.json"):
        expected = ((32,105,237),(190,82,161),None)
        if len(data["rows"])!=len(expected):raise ValueError("Incomplete settling trial")
        for n,(row,color) in enumerate(zip(data["rows"],expected),1):
            if row["events"]!=2*n or row["guard"] is not (n==2) or not row["ms"]>0:
                raise ValueError("Invalid pair or timing")
            if color:
                if (row["state"]!="changed" or row["quiet_ms"]<100 or len(row["rgb"])!=3 or
                        max(abs(i-j) for i,j in zip(row["rgb"],color))>12):
                    raise ValueError("Wrong or transient swatch")
            elif row["state"]!="unstable" or row["rgb"] is not None or row["quiet_ms"] is not None:
                raise ValueError("No image expected while value is changing")
        emit(filename.name,"verified 6 events, 2 final swatches, 1 unstable state without image")
        return dict(states=[r["state"] for r in data["rows"]],pair_ms=[r["ms"] for r in data["rows"]])
    if filename.name.endswith("-guard.json"):
        expected = [("appears",1),("stable",2),("disappears",1),("stable",2)]
        if len(data["rows"]) != len(expected):
            raise ValueError("Incomplete dialog trial")
        count = 0
        for row,(condition,applied) in zip(data["rows"], expected):
            count += applied
            if (row["condition"] != condition or row["requested"] != 2 or row["applied"] != applied
                    or row["events"] != count or row["stopped"] is not (applied==1) or not 0 < row["ms"]):
                raise ValueError("Dialog event or stop count mismatch")
        emit(filename.name, "verified",count, "events, 2 stops, stable pairs ms",
              [r["ms"] for r in data["rows"] if not r["stopped"]])
        return dict(events=count,pair_ms=[r["ms"] for r in data["rows"]])
    if "trials" not in data:
        rows = data["rows"]
        if not rows or any(n<1 or a<0 or w<0 or a>t for n,a,w,t in rows):
            raise ValueError("Invalid interactive timings")
        timing=dict(zip(data["columns"][1:], map(statistics.median,list(zip(*rows))[1:])))
        emit(filename.name, "plans",len(rows), "steps",sum(r[0] for r in rows),"median ms",timing)
        return dict(plans=len(rows),steps=sum(r[0] for r in rows),medians=timing)
    if not data.get("complete") or [b["feedback_first"] for b in data["trials"]] != [False, True]:
        raise ValueError("No complete counterbalanced pair")
    totals={"joint":[], "separate":[]}
    for block in data["trials"]:
        if len(block["rows"]) != 6:
            raise ValueError("Incomplete block")
        for i,row in enumerate(block["rows"],start=1):
            mode="joint" if (i%2==1)==block["feedback_first"] else "separate"
            if (not row["accepted"] or not row["changed"] or row["observed_frame"]<=row["input_frame"]
                    or row["mode"]!=mode or row["position"]!=i or row["event"]!=f"Hit {i}"):
                raise ValueError("Unverified event or stale follow-up")
            if mode=="separate" and round(row["action_ms"]+row["state_ms"],3)!=row["cycle_ms"]:
                raise ValueError("Duration mismatch")
            totals[mode].append(row["cycle_ms"])
    med={k:round(statistics.median(t),4) for k,t in totals.items()}
    if med!=data["median_ms"]:
        raise ValueError("Unexpected median")
    emit(filename.name,data["desktop"], "verified", sum(map(len,totals.values())),
          "median ms",med,"joint minus separate",round(med["joint"]-med["separate"],4))
    return med


def index_benchmark():
    sys.path.insert(0,str(HERE.parent/"scripts"))
    from PIL import Image, ImageDraw
    from skydive_pipeline.preview_target import Preview, TILE, open_image
    for w,h in ((1024,577),(307,188),(931,1024)):
        im=Image.new("RGB",(w,h),"#242d36")
        draw=ImageDraw.Draw(im)
        for a in range(0,w,31):
            for b in range(0,h,41):
                draw.ellipse((a,b,a+22,b+22),fill=(a%256,b%256,(a+b)%256))
        buf=BytesIO()
        im.save(buf,"JPEG")
        pic=open_image(buf.getvalue())
        sample=Preview(dict(window="X",generation=1,bounds=(0,0,w,h)),(0,0,w,h),buf.getvalue())
        fns=[lambda:{(x,y):sample.digest(pic,x,y) for y in range(0,h,TILE) for x in range(0,w,TILE)},
             lambda:sample.index(pic)]
        timings=[[],[]]
        for n in range(9):
            for i in ((0,1) if n%2 else (1,0)):
                t=clock()
                output=fns[i]()
                timings[i].append(1000*(clock()-t))
                if output!=sample.cells:
                    raise ValueError("Different digests")
        print(w,h,"median ms per-tile vs packed RGB", [round(statistics.median(v),3) for v in timings])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--index",action="store_true",help="Measure both index implementations on synthetic pixels")
    parser.add_argument("files",type=Path,nargs="*")
    args=parser.parse_args()
    if args.index:
        index_benchmark()
    for path in args.files or ([] if args.index else sorted((HERE/"results").glob("*.json"))):
        summarize(path)
