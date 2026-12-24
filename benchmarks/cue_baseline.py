"""Replay the archived synthetic scenarios locally without inference or a desktop.

Ablation only. The output is a label for analysis, never an instruction.
Requires Pillow, the native pixel feature library and project dependencies.
"""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import context_ab

ROOT=Path(__file__).resolve().parents[1]


def label(servo,chords):
    pair=servo.relation()
    if not pair or pair[2]==0:
        return "WAIT"
    sign="negative" if pair[2]<0 else "positive"
    return next(name for name,keys in chords.items() if keys==(servo.controls[sign],))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists():
        parser.error("Choose a fresh output file.")
    source=ROOT/"paper"/"data"/"context-replication.json"
    d=json.loads(source.read_text(encoding="utf-8"))
    rows=[]
    for r in sorted((x for x in d["rows"] if x["style"]=="checkpoint"),key=lambda x:x["case"]):
        k=r["case"]
        condition=context_ab.CONDITIONS[k%8]
        axis=("horizontal","vertical")[(k//8)%2]
        _,_,chords,_,servo,truth=context_ab.scene(d["seed"]+k,condition,axis,
                                              bool((k//2+k//16)%2),None,"confirm")
        prediction=label(servo,chords)
        if (truth,condition,axis)!=(r["expected"],r["condition"],r["axis"]):
            raise RuntimeError("Archived conditions do not match the scene generator.")
        rows.append(dict(case=k,output=prediction))
    out={"seed":d["seed"],"description":"Offline directional rule using tracked marker and target only.",
         "rows":rows}
    args.out.write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
    print("Replayed",len(rows),"synthetic scenes. No model or desktop access.")


if __name__=="__main__":main()
