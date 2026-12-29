"""Exercise the actual Python-to-D3D11 renderer with the SkyUse arrow, no HWND."""
import ctypes as C
import json
from pathlib import Path
import statistics
import sys
import time

from PIL import Image,ImageChops,ImageStat
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.cursor_gpu import CursorGPU, plan
from skydive_pipeline.pointer import Pointer


def run(path):
    dll=C.WinDLL(str(path.resolve(strict=True)))
    gpu=CursorGPU(dll)
    rows=[]
    try:
        for dpi in (96,144,192,480):
            gpu.prepare(dpi)
            p=Pointer()
            assert p.enabled and not p.reduced
            errors=[]
            times=[]
            exact=0
            for index,kind in enumerate(("move","down","held","click","right","middle","double","wheel","hwheel","up")):
                p.clear()
                start=2.*index
                point=(-477,123)
                if kind in ("move","held"):
                    for i in reversed(range(6)):
                        pos=(point[0]-i*5,point[1]-i*3)
                        p.show("down" if kind=="held" and i==5 else "move",pos,at=start-i*.008)
                else:
                    p.show(kind,point,at=start)
                for dt in [.016*n for n in range(20)]+[.4,.62,.65,.71,.76,.79]:
                    t=time.perf_counter_ns()
                    x,y,sprite=p.frame(point,True,dpi,at=start+dt,renderer=plan)
                    raw=gpu.draw(sprite)
                    times.append((time.perf_counter_ns()-t)/1e6)
                    assert (x+sprite.width//2,y+sprite.height//2)==point
                    assert C.sizeof(raw)==gpu.edge*gpu.edge*4
                    rendered=bytes(raw)
                    ref=sprite.software().convert("RGBa").tobytes("raw","BGRa")
                    if rendered==ref:
                        exact+=1
                    if dt==.4:
                        assert rendered==ref
                    a=Image.frombytes("RGBA",(gpu.edge,gpu.edge),rendered)
                    b=Image.frombytes("RGBA",a.size,ref)
                    diff=ImageChops.difference(a,b)
                    errors.append(statistics.mean(ImageStat.Stat(diff).mean))
                assert p.frame(point,False,dpi,at=start+.8,renderer=plan) is None
            assert len(errors)==260 and max(errors)<1.0, (dpi,max(errors))
            rows.append(dict(dpi=dpi,edge=gpu.edge,frames=len(errors),exact=exact,
                             mean_absolute_error=round(statistics.mean(errors),4),
                             worst_frame_mean=round(max(errors),4),
                             median_ms=round(statistics.median(times),4),
                             p95_ms=round(sorted(times)[int(len(times)*.95)],4)))
    finally:
        gpu.close()
    return rows


if __name__=="__main__":
    print(json.dumps(run(Path(sys.argv[1])),indent=2))
