"""Clock and callback timing only. Never opens an input or capture device."""
import json
import math
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.cursor_motion import Flight


def quantile(values, q):
    return round(sorted(values)[math.ceil(len(values)*q)-1],3)


def measure(speed, target, dpi, passes=12):
    path=Flight.plan((0,0),target,dpi=dpi,speed=speed)
    intervals=[]
    durations=[]
    callbacks=[]
    for _ in range(passes):
        rows=[]
        start=time.perf_counter()
        path.play(lambda x,y:rows.append((time.perf_counter(),(x,y))),lambda:None)
        if not rows or rows[-1][1]!=target or len({p for _,p in rows})!=len(rows):
            raise RuntimeError("incorrect trajectory")
        durations.append(1000*(rows[-1][0]-start))
        callbacks.append(len(rows))
        intervals.extend((b[0]-a[0])*1000 for a,b in zip(rows,rows[1:]))
    return dict(speed=speed,target=target,dpi=dpi,paths=passes,tick_ms=round(path.tick*1000,4),
                intended_ms=round(1000*path.seconds,3),median_ms=round(statistics.median(durations),3),
                late_p95_ms=round(quantile(durations,.95)-1000*path.seconds,3),
                median_gap_ms=quantile(intervals,.5),p95_gap_ms=quantile(intervals,.95),
                callbacks=sum(callbacks),exact_arrivals=passes)


if __name__=="__main__":
    print(json.dumps(dict(scope="Offline Python scheduler with a memory sink only. No desktop FPS.",
        results=[measure(rate,dest,dpi) for rate,dest,dpi in (
        ("balanced",(480,360),96),("deliberate",(960,720),192),
        ("balanced",(2290,940),144),(2500,(400,300),96))]),indent=2))
