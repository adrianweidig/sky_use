"""One model, neutral images only. No desktop calls or user data."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter as clock
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
from clef_window_dense import fixture
from skydive_pipeline import clef_layout as layout, clef_vision
from skydive_pipeline.task import Task
from skydive_pipeline.config import Settings
from skydive_pipeline.transport import systemone_format


def measure():
    task=Task("Synthetic dense selection only",Settings.load())
    ep=clef_vision.binding(task.settings)
    start=clock()
    systemone_format(ep.url,ep.token_env)
    Image.preinit()
    result=dict(prepare_ms=round((clock()-start)*1000,2),model=ep.model,checks=[])
    original=["Photos","View","Format","Insert","Options","Tools","Design","Layout",
              "Help","Setting","Save","New","Table","Comment","Project","Review"]
    similar=["File 31","File 13","File 81","File 18","Page 12","Page 21","Page 22","Page 11",
             "Tab 2","Tab 3","Tab 6","Tab 8","Test A","Test B","Test C","Test D"]
    sets=[("original",original,[0,4,9,14,15]),("similar",similar,[1,5,9,13,"Page 32"]),
          ("duplicate",similar[:-1]+["File 13"],["File 13"])]
    for name,labels,goals in sets:
        image=fixture(labels,4)
        boxes=layout.detect(image)
        if len(boxes)!=len(labels):
            raise RuntimeError("Fixture count differs")
        for goal in goals:
            target=labels[goal] if isinstance(goal,int) else goal
            expected=labels.index(target) if labels.count(target)==1 else None
            start=clock()
            def guard():
                if clock()-start>.450:
                    raise RuntimeError("expired")
            try:
                box,meta=layout.locate(task,target,image,boxes,guard)
                hit=boxes.index(box)
                reason=None
            except (ValueError,RuntimeError) as err:
                hit,meta,reason=None,{},str(err)
            row=dict(scene=name,target=target,expected=expected,hit=hit,reason=reason,
                     ms=round(1000*(clock()-start),2),**meta)
            result["checks"].append(row)
            print(name,target,expected,hit,reason,row["ms"])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() or not args.out.parent.is_dir():
        parser.error("Choose a new file")
    data=measure()
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(data,out,indent=2)
        out.write("\n")
    if any(r["hit"] is not None and r["hit"]!=r["expected"] for r in data["checks"]):
        raise SystemExit("Incorrect selection")
