"""Recompute the bounded follow-up from redacted local observations. No input or network."""
from pathlib import Path
import json
from statistics import median

ROOT=Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT/name).read_bytes())


def check(ok):
    if not ok:
        raise ValueError("Inconsistent window evidence")


def main():
    dense=read("dense-choices.json")
    choices=dense["checks"]
    previous=read("window-dense.json")
    check([r["target"] for r in previous]==[r["target"] for r in choices[:5]])
    check([r["index"] for r in previous]==[r["expected"] for r in choices[:5]])
    check(len(choices)==11 and all(r["expected"]==r["hit"] for r in choices))
    check(sum(r["expected"] is not None for r in choices)==9)
    check(all(r["ms"]<=450 and r["model_calls"]==1 for r in choices if r["hit"] is not None))
    check(all(r["reason"] for r in choices if r["expected"] is None))
    print("Old and new median ms",median(r["ms"] for r in previous),median(r["ms"] for r in choices[:5]))
    runs=read("size-sequences.json")
    check(dense["model"]==runs["model"]=="Cloudflare/clef-flash")
    check([r["app"] for r in runs["trials"]]==["Discord","Outlook Classic"])
    for r in runs["trials"]:
        check(r["size_restored"] and r["initial_minimized"]==r["final_minimized"])
        for pair in (r["worker"],r["local"]):
            check(pair["session_ended"] and pair["request_ms"]>=pair["sequence_ms"]>pair["rebind_ms"]>0)
            check([s["window_state"] for s in pair["steps"]]==["restored","maximized"])
            for s in pair["steps"]:
                check(s["scope"]=="caption" and s["via"]=="clef_window" and s["applied"])
                check(0<s["vision_select_ms"]<=s["vision_to_input_ms"]<=450
                      and s["vision_to_input_ms"]<s["vision_to_confirmation_ms"])
        a,b=r["worker"]["request_ms"],r["local"]["request_ms"]
        print(r["app"],a,b,round(100*(1-b/a),1))


if __name__=="__main__":
    main()
