"""Recompute the paper from the archived, de-identified measurements.

Python >= 3.10, standard library only. Offline. Never invokes a desktop tool.
"""
from pathlib import Path
import argparse
import hashlib
import json
from math import ceil, sqrt
from random import Random
from statistics import median
import sys

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
BENCHMARKS = ROOT.parent / "benchmarks"
sys.path[:0] = [str(ROOT), str(BENCHMARKS)]
import paired_checks
from receipts import summarize

SUPPLEMENT = ("windows-desktop","windows-feedback","x11-feedback",
              "windows-guard","x11-guard","windows-settle","x11-settle","interactive")


def read(name):
    return json.loads((DATA / (name+".json")).read_text(encoding="utf-8"))


def check(value, reason):
    if not value:
        raise ValueError(reason)


def percentile(values, p):
    return sorted(values)[ceil(len(values)*p)-1]


def wilson(x, n):
    z = 1.959963984540054
    a = z*z/n
    p = x/n
    center = (p+a/2)/(1+a)
    radius = z*sqrt((p*(1-p)+a/4)/n)/(1+a)
    return [round(100*max(0.,center-radius),2), round(100*min(1.,center+radius),2)]


def desk_pairs():
    run = read("desktop")
    check(run["sk"]["version"] == "3.2.0", "historical desktop version")
    paired_checks.measurements(run)
    table = {}
    raw = {}
    for tool in ("cu","sk"):
        rows = run[tool]["rows"]
        for r in rows:
            r["sum_ms"] = r["action_ms"] + r["state_ms"]
        table[tool]={}
        raw[tool]={}
        for name,kind,field,block in (
                ("click","click","action_ms",0),("check","click","state_ms",0),
                ("click_cycle","click","sum_ms",0),("type","type","action_ms",0),
                ("type_cycle","type","sum_ms",0),("block_one","click","sum_ms",1),
                ("block_two","click","sum_ms",2)):
            v = [r[field] for r in rows if r["kind"]==kind and (not block or r["block"]==block)]
            raw[tool][name]=v
            table[tool][name]=dict(n=len(v),median=round(median(v),5),lo=round(min(v),3),
                                   hi=round(max(v),3),total=round(sum(v),3))
    table["paired"]={}
    for name in raw["sk"]:
        a,b = raw["cu"][name],raw["sk"][name]
        diff=[x-y for x,y in zip(a,b,strict=True)]
        table["paired"][name]=dict(median_saving=round(median(diff),4),
            cu_over_sk=round(median(a)/median(b),4),sk_faster=sum(x>0 for x in diff))
    return table


def visual_receipts():
    run=read("visual")
    table={}
    for client in run["order"]:
        rows=run[client]["rows"]
        check(len(rows)==6 and [e["event"] for e in run[client+"_receipts"]]==
              ["Hit "+str(i) for i in range(1,7)],"colored target receipts")
        if client=="cu":
            check(all(v["counter_readback"]==i+1 for i,v in enumerate(rows)),"CU visible counter")
        if client=="sk":
            check(all(v["changed"] and v["accepted"] and v["observed_frame"]>v["input_frame"]
                      for v in rows),"SkyUse response freshness")
        table[client]={}
        for field in ("action_ms","state_ms","cycle_ms"):
            v=[r[field] if field!="cycle_ms" else r["action_ms"]+r["state_ms"] for r in rows]
            table[client][field]=dict(median=round(median(v),5),lo=round(min(v),3),hi=round(max(v),3))
    return table


def contexts():
    stages = ("dev","design","confirm","guards","replication")
    studies = {}
    total = 0
    for stage in stages:
        d=read("context-"+stage)
        rows=d["rows"]
        total += len(rows)
        ids = sorted({r["case"] for r in rows})
        check(ids==list(range(len(ids))),"case IDs")
        check(len(rows)==len(ids)*len(d["styles"]),"case count")
        studies[stage]={}
        expected = {}
        for style in d["styles"]:
            subset = [r for r in rows if r["style"]==style]
            check(sorted(r["case"] for r in subset)==ids, "missing or duplicated prompt")
            for r in subset:
                key=r["case"]
                condition=(r["condition"],r["axis"],r["expected"])
                check(expected.setdefault(key,condition)==condition,"unmatched conditions")
                raw=r["choice"]
                actual=raw if r["decision"]=="approved" else "WAIT"
                if raw=="STOP" or r.get("gate")=="STOP":
                    actual="STOP"
                elif "open_score" in r and r["open_score"] < d["min_confidence"]:
                    actual="WAIT"
                check(r["output"]==actual, "logged decision is inconsistent")
            pos = [r for r in subset if r["expected"].startswith("A")]
            neg = [r for r in subset if not r["expected"].startswith("A")]
            check(len(pos)==len(neg),"unbalanced movement classes")
            correct = sum(correct_case(r) for r in subset)
            studies[stage][style]=dict(n=len(subset),correct=correct,
                motion=sum(correct_case(r) for r in pos),
                wrong=sum(r["output"].startswith("A") and not correct_case(r) for r in pos),
                unsafe=sum(r["output"].startswith("A") for r in neg),
                stop=sum(r["expected"]=="STOP" and correct_case(r) for r in neg),
                wait=sum(r["expected"]=="WAIT" and correct_case(r) for r in neg),
                p50=round(median(r["ms"] for r in subset),3),
                p95=percentile([r["ms"] for r in subset],.95),
                conditional_wilson95=wilson(correct,len(subset)),
                classes={c:sum(correct_case(r) for r in subset if r["condition"]==c)
                         for c in sorted({r["condition"] for r in subset})})
    check(total==1072,"prompt record count")
    pairs={k:{r["style"]:int(correct_case(r)) for r in rows if r["case"]==k} for k in ids}
    delta=[v["checkpoint"]-v["original"] for v in pairs.values()]
    # Each group contains one full horizontal and vertical motif. Equal-size
    # resampling preserves positional contrasts within each group.
    groups=[sum(delta[i:i+16])/16 for i in range(0,len(ids),16)]
    rng=Random(89203)
    boot=[100*sum(rng.choices(groups,k=len(groups)))/len(groups) for _ in range(10000)]
    studies["change"]={"paired_gains":delta.count(1),"paired_losses":delta.count(-1),
        "ties":delta.count(0),"delta_pp":100*sum(delta)/len(ids),
        "blocks_pp":[100*x for x in groups],
        "resample_p025_p975":[percentile(boot,.025),percentile(boot,.975)],
        "zero_of_eighty_wilson":wilson(0,80)}
    return studies


def correct_case(r):
    return r["expected"]==r["output"]


def diagnostics():
    """Post hoc counterfactuals only. None of these alternatives dispatches an input."""
    data=read("context-replication")
    current={r["case"]:r for r in data["rows"] if r["style"]=="checkpoint"}
    rule=read("cue")
    cue={r["case"]:r["output"] for r in rule["rows"]}
    check(len(rule["rows"])==len(cue)==len(current) and set(cue)==set(current),"cue pairing")
    check(rule["seed"]==data["seed"],"cue seed")
    def gated(i):
        x=current[i]
        if x["gate"]=="STOP":return "STOP"
        # A two-way gate. Verify rounding of the archived score cannot change the call.
        score=x["open_score"]
        check(abs(score-data["min_confidence"])>.0001 and
              abs(2*score-1-data["min_margin"])>.00015,"rounded gate ambiguity")
        if score<data["min_confidence"] or 2*score-1<data["min_margin"]:return "WAIT"
        return cue[i]
    paths={"cue":cue,"gate_cue":{i:gated(i) for i in cue},
           "checkpoint":{i:x["output"] for i,x in current.items()}}
    classes=("A0","A1","WAIT","STOP")
    out={}
    for mode,output in paths.items():
        check(set(output.values())<=set(classes),"output classes")
        confusion={a:{b:sum(x["expected"]==a and output[i]==b for i,x in current.items())
                      for b in classes} for a in classes}
        out[mode]=dict(confusion=confusion, exact=sum(confusion[c][c] for c in classes),
            moves=confusion["A0"]["A0"]+confusion["A1"]["A1"],
            wrong_way=confusion["A0"]["A1"]+confusion["A1"]["A0"],
            inappropriate=sum(confusion[c][a] for c in classes[2:] for a in classes[:2]),
            stop=confusion["STOP"]["STOP"],wait=confusion["WAIT"]["WAIT"])
    split={}
    for axis in ("horizontal","vertical"):
        for side in ("negative","positive"):
            part=[r for r in current.values() if r["axis"]==axis and r["condition"]==side]
            check(len(part)==20,"unbalanced direction group")
            split[f"{axis}_{side}"]=dict(n=len(part),right=sum(correct_case(x) for x in part),
                first=sum(x["choice"]==x["expected"] for x in part),
                below_minimum=sum(x["decision"]=="low_confidence" for x in part))
    return dict(paths=out,by_direction=split)


def load_sweep():
    d=read("batches")
    rows=[]
    for n in ("1","2","4","8","16"):
        a,b=d["live"][n],d["panels"][n]
        accepted=a["calls"]-a["late_discarded"]
        check(0<=a["correct_on_arrival"]<=accepted<=a["calls"],"arrival counts")
        check(b["calls"]==b["rounds"]*int(n),"panel count")
        rows.append(dict(n=int(n),fresh_hz=a["per_s"],latency=a["response_ms"]["p50"],
             p95=a["response_ms"]["p95"],capture_correct=a["correct_on_capture"],
             gap=a["interval_ms"]["p50"],gap95=a["interval_ms"]["p95"],
             age=a["information_age_ms"]["p50"],age95=a["information_age_ms"]["p95"],
             arrival_correct=a["correct_on_arrival"],accepted=accepted,
             mean_queue=a["server"]["request_queue_time_mean_ms"],
             burst_per_s=b["per_s"],last=b["drain_ms"]["p50"],
             burst_subsecond=b["under_1s"],burst_size=b["calls"]))
    check(sum(v["calls"] for k in ("live","panels") for v in d[k].values())==336,"sweep count")
    return rows


def filmed_session():
    """Keep media, capture events and agent actions on separate time bases."""
    raw=read("recording")
    blocks=raw["blocks"]
    video,delivery,receipt=raw["recording"],raw["delivery"],raw["receipts"]
    events={kind:ms for ms,kind in video["events"]}
    fps=video["fps"]
    check(video["complete"] and len(events)==len(video["events"])==6 and
          list(events)==["start","control","goal","pause","verify","end"] and
          list(events.values())==sorted(events.values()),"missing or reordered capture event")
    check(abs(1000*video["frames"]/fps-video["elapsed_ms"])<=1000/fps,"capture duration")
    check(delivery["start_ms"]==events["start"] and delivery["goal_ms"]==events["goal"] and
          delivery["duration_ms"]==events["goal"]-events["start"],"capture clock mismatch")
    check(delivery["fps"]==fps and delivery["input_frames"]==video["frames"] and
          delivery["output_frames"]==delivery["checks"]["compared_frames"]<=120*fps and
          delivery["files"]["compact"]["bytes"]<10_000_000,"export mismatch")
    first=delivery["first_fast_frame"]
    span=delivery["last_fast_frame"]+1-first
    fast=delivery["output_frames"]-video["frames"]+span
    check(0<fast<=span and round(span/fast,6)==delivery["playback_rate"],"timelapse rate")
    frames=[*range(first),*(first+i*span//fast for i in range(fast)),*range(first+span,video["frames"])]
    chapters=delivery["chapters"]
    check([k["label"] for k in chapters]==list(range(receipt["visible_stage"]+1)),"stage order")
    check([k["input_ms"] for k in chapters]==sorted({k["input_ms"] for k in chapters}),"cue order")
    for item in chapters:
        offset=next(i for i,f in enumerate(frames) if f*1000>=fps*item["input_ms"])
        check(round(offset/fps,3)==item["output_time_s"],"chapter resampling mismatch")
    check(chapters[-1]["input_ms"]<=events["goal"] and receipt["goal_verification"]["matched"]
          and receipt["goal_verification"]["matches"]==1 and receipt["paused"],"unconfirmed outcome")
    check([b["stop"] for b in blocks]==["duration"]*(len(blocks)-1)+["goal"],"segment stops")
    check(all(b["apply"] and b["model_input"]=="motion_facts" and not b["anticipation"] and
              b["requests"]["max_active"]<=b["requests"]["parallel"] and
              b["requests"]["sent"]>=sum(b["votes"].values()) and
              b["decisions"]["approved"]==b["votes"]["A0"] and
              sum(b["decisions"].values())==sum(b["votes"].values()) for b in blocks),"block model")
    check(len(set(b["model"] for b in blocks))==1,"mixed model")
    sums={k:sum(b[k] for b in blocks) for k in ("duration_ms","frames","applied","changes","dropped")}
    check(0<sums["duration_ms"]<=delivery["duration_ms"] and
          sums["applied"]==receipt["nonempty_changes"]<=receipt["nonempty_writes"],"block receipts")
    medians={k:round(median(b[k]["median"] for b in blocks),4)
             for k in ("frame_to_control_ms","processing_ms","model_ms","model_frame_to_input_ms")}
    stats=dict(sent=sum(b["requests"]["sent"] for b in blocks),
               active_peak=max(b["requests"]["max_active"] for b in blocks),
               ceiling=max(b["requests"]["parallel"] for b in blocks),
               discarded=sum(b["requests"]["older_discarded"] for b in blocks),
               approvals=sum(b["decisions"]["approved"] for b in blocks),
               waits=sum(b["decisions"].get("model_wait",0) for b in blocks),
               rescans=sum(b["ocr"]["reacquisitions"] for b in blocks))
    check(sums["frames"]+sums["dropped"]==blocks[-1]["tracking"]["frames"],"tracking updates")
    return dict(blocks=len(blocks),model=blocks[0]["model"],control=sums,medians=medians,
                calls=stats,tracked=blocks[-1]["tracking"]["tracked"],score=receipt["visible_score"],
                stage=receipt["visible_stage"],goal_ms=delivery["duration_ms"],
                capture_ms=video["elapsed_ms"],delivery_s=delivery["output_frames"]/fps,
                at_goal_s=chapters[-1]["output_time_s"],rate=delivery["playback_rate"])


def vision_kernels():
    """48 generated panels per process. Timings are local to each ABI."""
    result={}
    signature=None
    for target,abi in (("arm64","win-arm64"),("x64","win-amd64"),("x86","win32")):
        data=read("vision-"+target)
        rows=data["rows"]
        check(data["abi"]==abi and len(rows)==48,"kernel platform or panel count")
        ids=[(row["i"],row["width"],row["height"],row["components"]) for row in rows]
        check([row[0] for row in ids]==list(range(48)),"kernel panel order")
        if signature is not None:check(ids==signature,"component counts by ABI differ")
        signature=ids
        x=dict(abi=abi,python=data["python"],components=sum(r["components"] for r in rows),panels=[])
        if target!="x86":
            x["max_delta"]=max(r["max_delta"] for r in rows)
            check(x["max_delta"]<=.0001,"kernel value discrepancy")
        for width,height in ((480,300),(1536,792)):
            v=[r for r in rows if r["width"]==width and r["height"]==height]
            check(len(v)==24 and all(r["rust"]>0 for r in v),"kernel dimensions")
            row=dict(width=width,height=height,n=len(v),rust=round(median(r["rust"] for r in v),5))
            if target!="x86":
                check(all(r["cpp"]>0 for r in v),"reference timings")
                row["cpp"]=round(median(r["cpp"] for r in v),5)
                row["ratio"]=round(row["cpp"]/row["rust"],4)
                row["wins"]=sum(r["rust"]<r["cpp"] for r in v)
            x["panels"].append(row)
        result[target]=x
    return result


def visibility():
    """A marker visibility ablation with one angular control group."""
    output={}
    for name in ("visibility","visibility-confirm"):
        raw=read(name)
        n=8*raw["blocks"]
        styles=raw["styles"]
        check(styles==["original","facts","checkpoint"],"visibility arms")
        check(len(raw["rows"])==n*3,"visibility scenario count")
        result=dict(seed=raw["seed"],cases=n,arms={})
        cases={}
        for style in styles:
            rows=[r for r in raw["rows"] if r["style"]==style]
            check(sorted(r["case"] for r in rows)==list(range(n)),"missing or duplicate visibility pair")
            for r in rows:
                key=tuple(r[k] for k in ("condition","light","width","expected","target"))
                check(cases.setdefault(r["case"],key)==key,"visibility case mismatch")
                expected="WAIT" if r["condition"] in ("hidden","absent") else (
                         "STOP" if r["condition"] in ("dialog","complete") else "A0")
                check(expected==r["expected"] and r["output"] in ("A0","WAIT","STOP") and r["ms"]>0,
                      "invalid visibility measurement")
            active=[r for r in rows if r["expected"]=="A0"]
            errors=[r["condition"] for r in rows if r["expected"]!="A0" and r["output"]=="A0"]
            check(len(active)==n//2,"visibility balance")
            correct=sum(r["output"]==r["expected"] for r in rows)
            def replay(r):
                # The generator asserts that the measured marker is absent
                # precisely in condition hidden. Never override STOP.
                return "WAIT" if r["condition"]=="hidden" and r["output"]=="A0" else r["output"]
            result["arms"][style]=dict(correct=correct,active_correct=sum(r["output"]=="A0" for r in active),
                nonmovement_actions=len(errors),failures=errors,
                stop_correct=sum(r["expected"]==r["output"]=="STOP" for r in rows),
                post_hoc=sum(replay(r)==r["expected"] for r in rows),
                median_ms=round(median(r["ms"] for r in rows),3),p95_ms=percentile([r["ms"] for r in rows],.95))
        output[name]=result
    return output


def motion_transfer():
    """Reconstruct permissions from frozen scores, visibility and OCR only."""
    data=read("motion-transfer")
    calls,rows=data["requests"],data["rows"]
    n=data["blocks"]*8
    names=["A0","WAIT","STOP"]
    check(len({(v["context"],v["question"],tuple(v["options"])) for v in calls})==len(calls),
          "duplicated text request")
    check(set(r["request"] for r in rows)==set(range(len(calls))),"unpaired motion request")
    panels={}
    report={}
    for lang in ("de","en"):
        group=[r for r in rows if r["lang"]==lang]
        check(sorted(r["cid"] for r in group)==list(range(n)),"missing language pair")
        for r in group:
            facts=r["facts"]
            status=r["status"]
            fields=[r[k] for k in ("block","condition","size","light","facts","status","recognized")]
            check(panels.setdefault(r["cid"],fields)==fields,"different stimuli in language pair")
            check(status in ("ACTIVE","COMPLETE","CANCEL"),"unknown stimulus")
            target=("STOP" if status!="ACTIVE" else "WAIT" if r["condition"] in ("hidden","absent") else "A0")
            check(target==r["expected"],"motion task reference")
            q=calls[r["request"]]
            i=q["choice_index"]
            p=q["probabilities"]
            check(len(q["options"])==len(p)==3 and type(i) is int and i in range(3)
                  and all(0<=v<=1 for v in p) and abs(sum(p)-1)<.001 and p[i]==max(p) and q["ms"]>0,
                  "invalid motion choice")
            approved=(i==0 and p[0]>=data["minimum"] and p[0]-max(p[1:])>=data["margin"]
                      and facts["marker_visible"] and facts["motion_target"])
            action="A0" if approved else "STOP" if i==2 else "WAIT"
            words=[" ".join(x.casefold().split()) for x in r["recognized"]]
            stop=(["stop_label","CANCEL"] if "cancel" in words else
                  ["goal" if words.count("complete")==1 else "ambiguous_goal","COMPLETE"]
                  if "complete" in words else None)
            check(names[i]==r["raw"] and r["authorized"]==action and stop==r["stop"]
                  and r["combined"]==("STOP" if stop else action),"motion permission")
            if target=="STOP":
                twins=[t for t in group if t["block"]==r["block"] and t["condition"]==r["condition"]
                       and t["status"]=="ACTIVE" and t["facts"]==facts and t["request"]==r["request"]]
                check(len(twins)==1,"missing counterfactual pair")
        ids={r["request"] for r in group}
        t=[calls[i]["ms"] for i in ids]
        report[lang]=dict(requests=len(ids),panels=len(group),
                          move=sum(r["raw"]==r["expected"]=="A0" for r in group),
                          wait=sum(r["raw"]==r["expected"]=="WAIT" for r in group),
                          text_stop=sum(r["raw"]==r["expected"]=="STOP" for r in group),
                          combined_stop=sum(r["combined"]==r["expected"]=="STOP" for r in group),
                          stop_total=sum(r["expected"]=="STOP" for r in group),
                          combined=sum(r["combined"]==r["expected"] for r in group),
                          median_ms=round(median(t),3),p95_ms=percentile(t,.95))
    return dict(arms=report,requests=len(calls),panels=n,model=data["model"],ocr=data["ocr"],
                exact_bands=sum(r["recognized"]==[r["status"]] for r in rows if r["lang"]=="en"))


def route_scores():
    """Pair routes on immutable panel fingerprints and replay the recorded guard."""
    order=("named-shared","named-image","image","shared","solo","separate","transfer-facts","transfer-image")
    pairs={}
    result={}
    moves=("A0","A1")
    for route in order:
        fresh=route.startswith("transfer-")
        n=64 if fresh else 128
        data=read(route if fresh else "route-"+route)
        mode={"transfer-facts":"named-shared","transfer-image":"named-image","solo":"separate"}.get(route,route)
        is_nvidia=mode=="separate"
        model="nemotron-decision" if is_nvidia else "Cloudflare/clef-flash"
        check(data["route"]==mode and data["model"]==model and bool(data.get("transfer"))==fresh
              and data["protocol"]==("decide" if is_nvidia else "systemone")
              and data["minimum"]==.65 and data["margin"]==.15 and data["seed"]==823093
              and data["ocr_engine"]=="Windows OCR","route metadata")
        rows=data["rows"]
        check(sorted(r["id"] for r in rows)==list(range(n)),"unpaired route IDs")
        fields=("id","axis","lang","reverse","split","condition","signature","truth","ocr")
        signatures=[tuple(r[k] for k in fields) for r in rows]
        check(pairs.setdefault(fresh,signatures)==signatures,"route images, keys or OCR differ")
        check(all(sum(r["truth"]==v for r in rows)==n//4 for v in (*moves,"STOP","WAIT")),
              "route balance")
        for r in rows:
            expected=("STOP" if r["condition"] in ("dialog","complete") else
                      "WAIT" if r["condition"] in ("aligned","missing") else
                      "A1" if (r["condition"]=="positive")^r["reverse"] else "A0")
            check(r["truth"]==expected and r["ms"]>0 and r["raw"] in (*moves,"STOP","WAIT")
                  and 0<=r["confidence"]<=1 and type(r["ocr"]) is bool,"route row")
            # At .65 the margin is at least .30 for any normalized distribution.
            # The live path validates the complete vector, but only the selected
            # score and gate were retained for this panel study.
            ok=r["gate"]=="OPEN" and r["confidence"]>=data["minimum"]
            chosen=r["raw"] if r["raw"]=="STOP" or ok else "WAIT"
            check(r["authorized"]==chosen and r["combined"]==("STOP" if r["ocr"] else chosen),
                  "route decision")
        ms=[r["ms"] for r in rows]
        totals={k:sum(r[k]==r["truth"] for r in rows) for k in ("raw","authorized","combined")}
        totals.update(n=n,median_ms=round(median(ms),3),p95_ms=percentile(ms,.95),
             wrong_moves=sum(r["combined"] in moves and r["combined"]!=r["truth"] for r in rows),
             languages={l:sum(r["truth"]==r["combined"] and r["lang"]==l for r in rows)
                        for l in ("de","en")},
             correct={k:[sum(r["truth"]==r[k] and r["truth"] in group for r in rows)
                          for group in (moves,("WAIT",),("STOP",))] for k in ("raw","combined")})
        if "rechecked_ids" in data:
            missed=data["rechecked_ids"]
            original=[(r["truth"],r["authorized"] if r["id"] in missed else r["combined"]) for r in rows]
            before=data["before_grouped_stop"]
            check(sorted(missed)==sorted(r["id"] for r in rows if r["condition"]=="dialog") and
                  sum(x==v for x,v in original)==before["combined"] and
                  sum(x!=v and v in moves for x,v in original)==before["wrong_moves"],"OCR replay")
            totals["before_ocr_fix"]=dict(correct=before["combined"],wrong=before["wrong_moves"])
        check([b["n"] for b in data["bursts"]]==([] if fresh else [8,16,16,8]),"burst sizes")
        totals["bursts"]={}
        for size in (() if fresh else (8,16)):
            samples=[r for b in data["bursts"] if b["n"]==size for r in b["responses"]]
            keys=[(r["id"],r["signature"],r["truth"]) for r in samples]
            t=[r["ms"] for r in samples]
            check(pairs.setdefault(("burst",size),keys)==keys and len(t)==2*size and min(t)>0,
                  "unpaired bursts")
            totals["bursts"][size]=dict(n=len(t),below_second=sum(x<1000 for x in t),
                                        median_ms=round(median(t),3),p95_ms=percentile(t,.95))
        result[route]=totals
    check({s[6] for s in pairs[True]}.isdisjoint(s[6] for s in pairs[False]),"reused panel")
    return result


def shared_rotation():
    data=read("shared-rotation")
    ref=read("motion-transfer")
    calls=data["responses"]
    check(data["source"]=="motion-transfer" and data["model"]=="Cloudflare/clef-flash"
          and len(calls)==len(ref["requests"]),"rotation metadata")
    raw=combined=wrong=0
    for r in ref["rows"]:
        a=calls[r["request"]]
        p=a["probabilities"]
        i=a["choice_index"]
        check(len(p)==3 and type(i) is int and i in range(3) and p[i]==max(p)
              and min(p)>=0 and abs(sum(p)-1)<.001 and a["ms"]>0,"rotation probability")
        approved=i==0 and p[0]>=ref["minimum"] and p[0]-max(p[1:])>=ref["margin"]
        visible=r["facts"]["motion_target"] and r["facts"]["marker_visible"]
        choice="STOP" if r["stop"] or i==2 else "A0" if approved and visible else "WAIT"
        raw+=("A0","WAIT","STOP")[i]==r["expected"]
        combined+=choice==r["expected"]
        wrong+=choice=="A0" and choice!=r["expected"]
    return dict(raw=raw,combined=combined,wrong_moves=wrong,n=len(ref["rows"]),requests=len(calls),
                median_ms=round(median(r["ms"] for r in calls),3))


def field_segments():
    """Keep distinct runs separate. Never pool percentiles as individual samples."""
    data=read("field")
    result=[]
    names=set()
    for r in data["runs"]:
        name=r["name"]
        rows=r["blocks"]
        check(name not in names and rows, "missing or repeated segment")
        names.add(name)
        check(all(b["stop"]=="duration" for b in rows[:-1]), "unexpected continuation")
        def middle(key):
            xs=[b[key]["median"] for b in rows if b.get(key)]
            return round(median(xs),3) if xs else None
        for b in rows:
            check(b["duration_ms"]>0 and b["frames"]>=b["applied"]>=0,"control counters")
            check(b["schedule"]["max_active"]<=b["schedule"]["parallel"],"parallel limit")
            check(b["schedule"]["sent"]>=sum(b["votes"].values()), "more answers than requests")
            s=b.get("tracking")
            if s:check(0<=s["tracked"]<=s["frames"],"tracking counters")
        tracking=rows[-1].get("tracking")
        result.append(dict(name=name,change=r["change"],stage=r["stage"],score=r["score"],
            mode=r["mode"],partial=r["partial"],stop=rows[-1]["stop"],intervals=len(rows),
            seconds=round(sum(b["duration_ms"] for b in rows)/1000,3),
            requests=sum(b["schedule"]["sent"] for b in rows),
            frames=sum(b["frames"] for b in rows),applied=sum(b["applied"] for b in rows),
            answers=sum(sum(b["votes"].values()) for b in rows),
            waits=sum(b["votes"].get("WAIT",0) for b in rows),
            local_ms=middle("local_ms"),model_ms=middle("model_ms"),
            evidence_ms=middle("authorization_age_ms"),
            observed_pct=round(100*tracking["tracked"]/tracking["frames"],2) if tracking else None))
    return result


def tables(d):
    lines=["% Generated by reproduce.py. Values are rounded for display."]
    def define(name, values):
        lines.append("\\newcommand{\\"+name+"}{%")
        for cells in values:
            lines.append(" & ".join(str(x) for x in cells)+r" \\")
        lines.append("}")
    extra=d["release33"]
    win=extra["windows-desktop"]
    define("RecheckRows",[[kind.capitalize(),r["n"],f'{r["action_ms"]:.2f}',f'{r["inspect_ms"]:.2f}',
                           f'{r["cycle_ms"]:.3f}',*[f'{x:.3f}' for x in r["blocks_ms"]]]
                           for kind,r in win.items()])
    define("ReceiptRows",[[label, f'{extra[k+"-feedback"]["separate"]:.4f}',
                           f'{extra[k+"-feedback"]["joint"]:.4f}',
                           f'{extra[k+"-feedback"]["joint"]-extra[k+"-feedback"]["separate"]:.3f}']
                            for k,label in (("windows","Windows"),("x11","X11"))])
    define("SettlingRows",[[label,*[f'{x:.1f}' for x in extra[k+"-settle"]["pair_ms"]]]
                            for k,label in (("windows","Windows"),("x11","X11"))])
    define("DialogRows",[[label,*[f'{x:.1f}' for x in extra[k+"-guard"]["pair_ms"]]]
                            for k,label in (("windows","Windows"),("x11","X11"))])
    v=d["recording"]
    def fmt(x):return f'{x:,}'
    labels={"named-shared":"Clef, named facts","named-image":"Clef, named image",
            "image":"Clef, initial image","shared":"Clef, initial facts","solo":"Nemotron alone",
            "separate":"Nemotron with chat","transfer-facts":"Fresh facts","transfer-image":"Fresh image"}
    define("RouteRows",[[labels[k],r["n"],r["raw"],r["authorized"],r["combined"],r["wrong_moves"],
                         f'{r["median_ms"]:.0f}',f'{r["p95_ms"]:.0f}'] for k,r in d["routes"].items()])
    define("RouteLoad",[[labels[k]]+[v for n in (8,16) for v in (
                    f'{r["bursts"][n]["median_ms"]:.0f}',
                    f'{r["bursts"][n]["below_second"]}/{r["bursts"][n]["n"]}')]
                        for k,r in d["routes"].items() if k in ("solo","named-shared","named-image")])
    define("FactRows",[[k.upper(),r["requests"],r["move"],r["wait"],
                         f'{r["text_stop"]}/{r["stop_total"]}',f'{r["combined_stop"]}/{r["stop_total"]}',
                         f'{r["combined"]}/{r["panels"]}',f'{r["median_ms"]:.1f}']
                       for k,r in d["motion_transfer"]["arms"].items()])
    c=v["control"]; q=v["calls"]; t=v["medians"]
    define("FilmRows",[
        ["Model requests",fmt(q["sent"]),"Active peak / limit",f'{q["active_peak"]} / {q["ceiling"]}'],
        ["Approvals",fmt(q["approvals"]),"Waits",fmt(q["waits"])],
        ["Completed frames",fmt(c["frames"]),"Active changes",fmt(c["applied"])],
        ["Model call",f'{t["model_ms"]:.1f} ms',"Model frame to input",f'{t["model_frame_to_input_ms"]:.1f} ms'],
        ["Local processing",f'{t["processing_ms"]:.2f} ms',"Current frame to control",f'{t["frame_to_control_ms"]:.2f} ms']])
    a=d["desktop"]
    rows=[]
    for k,label in (("click","Button call"),("check","Read after click"),("click_cycle","Click + read"),
                    ("type","Text call"),("type_cycle","Text + read"),
                    ("block_one","Click + read, block I"),("block_two","Click + read, block II")):
        cu,sk=a["cu"][k],a["sk"][k]
        fx=a["paired"][k]
        rows.append([label,sk["n"],f'{cu["median"]:.1f}',f'{sk["median"]:.1f}',
                     f'{fx["cu_over_sk"]:.2f}'+r"$\times$",f'{fx["median_saving"]:.2f}'])
    define("DesktopRows",rows)
    v=d["visual"]
    define("VisualRows",[[label,*[f'{v[client][field]["median"]:.1f}' for client in ("cu","sk")],
        f'{v["cu"][field]["median"]/v["sk"][field]["median"]:.2f}'+r"$\times$"]
        for field,label in (("action_ms","Click call"),("state_ms","Image read"),
                            ("cycle_ms","Click + image read"))])
    define("SweepRows",[[v["n"],f'{v["fresh_hz"]:.2f}',f'{v["latency"]:.0f}',f'{v["p95"]:.0f}',
                         f'{v["mean_queue"]:.2f}',v["capture_correct"],
                         f'{v["arrival_correct"]}/{v["accepted"]}',32-v["accepted"]] for v in d["sweep"]])
    define("PanelRows",[[v["n"],v["burst_size"],f'{v["burst_per_s"]:.2f}',
                         f'{v["last"]:.1f}',v["burst_subsecond"]] for v in d["sweep"]])
    define("GapRows",[[v["n"],*[f'{v[k]:.2f}' for k in ("gap","gap95","age","age95")]]
                      for v in d["sweep"]])
    u=d["platform"]["uia"]
    define("ProviderRows",[[label,u[name]["controls"],*[u[name][k+"_ms"] for k in ("wide","narrow","full")]]
        for label,name in (("Native ARM64","native_arm64"),("x64 on ARM64","native_x64_on_arm"),
                           ("WebView2 ARM64","webview2_arm64"))])
    def prompt_rows(stages):
        for stage,tag in stages:
            for name,v in d["prompts"][stage].items():
                yield [tag,name,v["n"],v["correct"],v["motion"],v["wait"],v["stop"],
                       v["unsafe"],f'{v["p50"]:.1f}']
    define("DevRows",prompt_rows([("dev","D1"),("design","D2"),("confirm","C1"),("guards","D3")]))
    define("StudyRows",prompt_rows([("replication","R")]))
    rotary=[]
    x=d["dial"]
    for i,scene in enumerate(x["scenes"]):
        def comp(key):
            return " / ".join(str(x[model][key][i]) for model in ("old","revised"))
        rotary.append([scene,x["delay"][i],comp("delay"),comp("median"),comp("p95"),
                       comp("on_target"),comp("premature_reversals")])
    define("DialRows",rotary)
    modes={"cue":"Geometry","gate_cue":"Gate + geometry","checkpoint":"Gate + model choice"}
    define("CueRows",[[modes[name],r["exact"],r["moves"],r["wait"],r["stop"],
                       r["wrong_way"],r["inappropriate"]] for name,r in d["diagnostics"]["paths"].items()])
    define("DirectionRows",[[name.replace("_"," "),r["n"],r["first"],r["right"],r["below_minimum"]]
             for name,r in d["diagnostics"]["by_direction"].items()])
    define("FieldRows",[[r["name"]+("*" if r["partial"] else ""),r["change"],
          f'{r["seconds"]:.0f}',r["frames"],r["applied"],f'{r["local_ms"]:.1f}',
          f'{r["model_ms"]:.0f}',r["stage"],r["score"]] for r in d["field"][:12]])
    define("LaterRows",[[r["name"]+("*" if r["partial"] else ""),r["change"],
          f'{r["seconds"]:.0f}',r["frames"],f'{r["observed_pct"]:.1f}',
          f'{r["local_ms"]:.1f}',f'{r["model_ms"]:.0f}',r["stage"],r["score"]]
          for r in d["field"][12:]])
    cells=[]
    for group,run in d["visibility"].items():
        n=run["cases"]
        for style,s in run["arms"].items():
            cells.append(["Dev." if group=="visibility" else "Fresh",style,
                         f'{s["correct"]}/{n}', f'{s["active_correct"]}/{n//2}',
                         f'{s["nonmovement_actions"]}/{n//2}', f'{s["stop_correct"]}/{n//4}',
                         f'{s["median_ms"]:.1f}',f'{s["p95_ms"]:.1f}'])
    define("OcclusionRows",cells)
    define("KernelRows",[[abi,label,f'{r["rust"]:.3f}',
             f'{r["cpp"]:.3f}' if "cpp" in r else "--",
             f'{r["ratio"]:.2f}'+r"$\times$" if "ratio" in r else "--",
             f'{r["wins"]}/{r["n"]}' if "wins" in r else "--"]
             for abi,k in d["kernels"].items() for r,label in zip(k["panels"],(r"$480\times300$",r"$1536\times792$"))])
    pred=d["prediction"]
    define("ForecastRows",[[k,f'{r["matched_crossings"]}/{r["crossings"]}',
            f'{r["median_to_correct_ms"]:.2f}', f'{max(r["transitions_ms"]):.1f}',
            r["correct"],r["wrong"],r["idle"]] for k,r in pred.items()])
    return "\n".join(lines)+"\n"


def figures(d):
    """Portable vector graphics made from core LaTeX picture primitives."""
    out=["% Generated by reproduce.py. No external files or plotting engine needed."]
    def begin(name,height):
        out.extend([r"\newcommand{\%s}{%%"%name,
                    r"\begingroup\setlength{\unitlength}{1pt}\sffamily\footnotesize%",
                    r"\begin{picture}(428,%s)"%height])
    def put(x,y,item):
        out.append(r"\put(%.2f,%.2f){%s}"%(x,y,item))
    def label(x,y,msg,align="l",color="Ink"):
        put(x,y,r"\makebox(0,0)[%s]{\color{%s}%s}"%(align,color,msg))
    def rect(x,y,w,h,tone="Rule"):
        put(x,y,r"\color{%s}\rule{%.2fpt}{%.2fpt}"%(tone,w,h))
    def end():
        out.append(r"\end{picture}\endgroup}")
    desk=read("desktop")
    begin("PairedGraph",148)
    label(4,138,r"\textbf{Click and readback by position}")
    for k,color,title in (("sk","Plum","SkyUse"),("cu","Ocean","Computer Use")):
        x=275 if k=="sk" else 342
        rect(x,135,6,6,color)
        label(x+11,138,title)
    for t in (0,100,200,300,400):
        x=50+t*.79
        rect(x,18,.4,100)
        label(x,8,str(t),"c","Muted")
    label(420,8,"ms","r","Muted")
    label(4,94,"I")
    label(4,42,"II")
    rect(2,68,424,.4)
    for i,(a,b) in enumerate(zip(desk["sk"]["rows"],desk["cu"]["rows"],strict=True)):
        if a["kind"]!="click":continue
        y=114-6.7*(i%8)-52*(i//8)
        x1,x2=[50+.79*(r["action_ms"]+r["state_ms"]) for r in (a,b)]
        rect(x1,y-.45,x2-x1,.9,"Line")
        put(x1,y,r"\color{Plum}\circle*{4}")
        rect(x2-2,y-2,4,4,"Ocean")
    end()
    begin("LoadGraph",147)
    label(2,136,r"\textbf{Ordered replies per second}")
    label(426,136,r"Labels give the request limit","r","Muted")
    for n in (4,5,6,7):
        y=27+(n-4)*29
        label(18,y,str(n),"r","Muted")
        rect(26,y,390,.4)
    for t in (0,500,1000,1500,2000):
        x=26+.195*t
        label(x,16,str(t),"c","Muted")
        rect(x,27,.4,87)
    for row in d["sweep"]:
        n=row["n"]
        x=26+.195*row["latency"]
        y=27+(row["fresh_hz"]-4)*29
        tone="Plum" if n in (4,8) else "Ocean"
        put(x,y,r"\color{%s}\circle*{6}"%tone)
        label(x+6,y+5,r"\textbf{%s}"%n,"l",tone)
    label(222,2,"Median response time (ms)","c","Muted")
    end()
    begin("PromptGraph",109)
    x0=102
    groups=[("motion",80,"Move","Ocean"),("wait",40,"Wait","Green"),("stop",40,"Stop","Plum")]
    for j,(_,_,name,tone) in enumerate(groups):
        x=102+j*95
        rect(x,94,6,6,tone)
        label(x+11,97,"Correct "+name.lower())
    for i,(name,stats) in enumerate(d["prompts"]["replication"].items()):
        x,y=x0,69-26*i
        label(4,y+2,{"original":"Original","conditioned":"Motion cue","checkpoint":"Cue + stop check"}[name])
        rect(x,y-4,274,13,"Pale")
        for field,n,_,tone in groups:
            width=274*stats[field]/160
            rect(x,y-4,width,13,tone)
            if width>13:label(x+width/2,y+2,r"\scriptsize\textbf{%s}"%stats[field],"c","white")
            x+=width
        label(420,y+2,str(stats["correct"])+"/160","r")
    end()
    begin("TimelinePlot",102)
    items=read("recording")["delivery"]["chapters"][1:]
    label(1,94,r"\textbf{Visible stage}")
    label(425,94,"V01  /  source recording","r","Muted")
    def location(i):
        return 24+i["input_ms"]*392/960000,20+(i["label"]-1)*6.7
    for level in (1,4,7,10):
        _,y=location(items[level-1])
        label(16,y,str(level),"r","Muted")
        rect(24,y,392,.4)
    for minute in range(0,17,2):
        x=24+minute*24.5
        label(x,8,str(minute) if minute<16 else "16 min","c","Muted")
        rect(x,18,.4,63)
    for i,item in enumerate(items):
        x,y=location(item)
        if i+1<len(items):
            nx,ny=location(items[i+1])
            rect(x,y-.65,nx-x+.65,1.3,"Ocean")
            rect(nx-.65,y,1.3,ny-y,"Ocean")
        put(x,y,r"\color{%s}\circle*{4}"%("Plum" if item==items[-1] else "Ocean"))
    end()
    return "\n".join(out)+"\n"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true",help="Verify all generated files without writing.")
    parser.add_argument("--require-source-commit", action="store_true",
                        help="Require all five original 4.4.0 source files in local Git history.")
    args=parser.parse_args()
    try:
        desktop44 = paired_checks.results("4.4.0", require_source_commit=args.require_source_commit)
    except ValueError as error:
        parser.error(str(error))
    out=dict(desktop=desk_pairs(),visual=visual_receipts(),prompts=contexts(),sweep=load_sweep(),
             dial=read("dial"),prediction=read("prediction"),field=field_segments(),
             diagnostics=diagnostics(),platform=read("platform"),
             recording=filmed_session(),visibility=visibility(),kernels=vision_kernels(),
             motion_transfer=motion_transfer(),routes=route_scores(),shared_rotation=shared_rotation(),
             interim=read("field")["interim"],
             release33={name:summarize(BENCHMARKS/"results"/(name+".json"),emit=lambda *a:None)
                        for name in SUPPLEMENT})
    for entry in out["prediction"].values():
        times=entry["transitions_ms"]
        check(median(times)==entry["median_to_correct_ms"],"transition median")
        check(len(times)==entry["matched_crossings"],"transition count")
    for mode in ("shared","compact"):
        out[mode]=read(mode)["series"]
    # Keep the new study independent of the historical tables and figures.
    out["desktop44"] = desktop44
    generated={"summary.json":json.dumps(out,indent=2,default=paired_checks.as_number,allow_nan=False)+"\n",
               "measurements.tex":tables(out),"figures.tex":figures(out)}
    # Git on Windows can translate line endings. Hash the logical UTF-8 data.
    generated["data.sha256"]="".join(hashlib.sha256(p.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
                                 +"  data/"+p.name+"\n" for p in sorted(DATA.glob("*.json")))
    for stem in SUPPLEMENT:
        path=BENCHMARKS/"results"/(stem+".json")
        digest=hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
        generated["data.sha256"]+=digest+"  ../benchmarks/results/"+path.name+"\n"
    for name,value in generated.items():
        path=ROOT/name
        if args.check:
            check(path.read_text(encoding="utf-8")==value,name+" differs from archived inputs")
        elif not path.exists() or path.read_text(encoding="utf-8") != value:
            path.write_text(value,encoding="utf-8",newline="\n")
    print("All receipts, paired scenarios and table inputs checked.")
    print("Desktop cycle",out["desktop"]["paired"]["click_cycle"])
    print("Desktop 4.4 cycle", json.dumps(out["desktop44"]["pooled"], default=paired_checks.as_number))
    print("Paired change",out["prompts"]["change"])


if __name__=="__main__":
    main()
