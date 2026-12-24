"""Paired CPU benchmark on generated panels. No desktop or model access."""
import argparse
import ctypes as C
import json
import math
import platform
import random
import statistics
import sys
import sysconfig
import time
from pathlib import Path
from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
ROW=C.c_float*14
N=1024


def load(path):
    dll=(C.WinDLL if sys.platform=="win32" else C.CDLL)(str(path.resolve()))
    run=dll.features
    run.argtypes=[C.c_void_p,C.c_uint,C.c_int,C.c_int,C.c_void_p,C.c_int,C.c_int]
    run.restype=C.c_int
    return dll,run,(ROW*N)()


def panel(i):
    seed=368+i
    rng=random.Random(seed)
    size=(480,300) if i%2 else (1536,792)
    light=(i//2)%2==1
    im=Image.new("RGBA",size,"#f1f8fe" if light else "#212a30")
    d=ImageDraw.Draw(im)
    fg=("#171843","#5b8c2f","#a02d4a") if light else ("#f0f8fe","#bcda32","#fb537b")
    for _ in range((38 if i%2 else 162) + (i*19)%180):
        x,y=rng.randint(0,size[0]-1),rng.randint(0,size[1]-1)
        w,h=rng.randint(6,42),rng.randint(5,31)
        f=rng.choice(fg)
        r=(x,y,x+w,y+h)
        if x%3==0:d.rounded_rectangle(r,radius=3,fill=f)
        elif x%3==1:d.ellipse(r,outline=f,width=rng.randint(1,3))
        else:d.polygon([(x,y),(x+w,y+h//2),(x,y+h),(x+3,y+h//2)],fill=f)
    return im.tobytes("raw","BGRA"),*size


def measure(dll,pix,w,h):
    _,run,rows=dll
    at=time.perf_counter_ns()
    count=run(pix,len(pix),w,h,rows,N,48)
    dt=(time.perf_counter_ns()-at)/1e6
    if not 0<=count<=N:raise RuntimeError("Bad record count.")
    return count,dt


def compare(a,b,n):
    worst=0.
    for i in range(n):
        for j,(x,y) in enumerate(zip(a[2][i],b[2][i])):
            if not (math.isfinite(x) and math.isfinite(y)):raise ValueError("Non-finite measurement.")
            if j==8:
                # The two directions of an exactly symmetric line coincide.
                if min(a[2][i][10],b[2][i][10])<1e-5:continue
                delta=abs(math.remainder(x-y,math.tau))
            else:delta=abs(x-y)
            worst=max(delta,worst)
            if delta>1e-4:raise ValueError(f"Different row {i}, field {j}: {x:g} vs {y:g}")
    return worst


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--rust",required=True,type=Path)
    parser.add_argument("--baseline",type=Path)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    libs={"rust":load(args.rust)}
    if libs["rust"][0].skyuse_vision_abi()!=1:raise RuntimeError("Unknown Rust ABI")
    if args.baseline:libs["cpp"]=load(args.baseline)
    for lib in libs.values():measure(lib,*panel(109))
    data=dict(abi=sysconfig.get_platform(),python=platform.python_version(),rows=[])
    for i in range(48):
        p=panel(i)
        item=dict(i=i,width=p[1],height=p[2])
        for name in (list(libs) if (i//2)%2==0 else list(reversed(libs))):
            n,dt=measure(libs[name],*p)
            if n!=item.setdefault("components",n):raise ValueError(f"Count mismatch for panel {i}")
            item[name]=round(dt,6)
        if args.baseline:item["max_delta"]=compare(libs["rust"],libs["cpp"],n)
        data["rows"].append(item)
    for w in (480,1536):
        group=[r for r in data["rows"] if r["width"]==w]
        print(data["abi"],w,len(group),"components",sum(r["components"] for r in group),
              "maximum error",max(r.get("max_delta",0.) for r in group) if args.baseline else "unpaired",
              "median ms",{k:round(statistics.median(r[k] for r in group),4) for k in libs})
    if args.out:args.out.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":main()
