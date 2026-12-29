"""Long-lived local visual inference. No image files, clips, HTTP frames or deferred frame queue."""
import ctypes as C
import json
import os
from pathlib import Path
import struct
import subprocess
import threading
import time
from collections import deque

ROOT=Path(__file__).resolve().parent
clock=time.perf_counter
WIDTH,HEIGHT=320,192
CELLS=60
ACK=struct.Struct("<IIf120f")
HEADER=struct.Struct("<II")


class Encoder:
    def __init__(self,dll):
        self.api=dll.sky_frame
        self.api.argtypes=[C.c_uint,C.c_uint,C.c_void_p]
        self.api.restype=C.c_int
        self.condition=threading.Condition()
        self.closed=threading.Event()
        self.proc=None
        self.state="warming"
        self.info={}
        self.started=clock()
        self.since=self.latest=0
        self.count=self.skipped=self.generation=self.serial=0
        self.recent=deque(maxlen=96)
        self.arrivals=deque(maxlen=1024)  # Local processing timestamps, current window only.
        self.changes=[0]*CELLS
        self.costs=deque(maxlen=90)
        self.job=threading.Thread(target=self.pump,name="skydive-vision",daemon=True)
        self.job.start()

    def pump(self):
        raise RuntimeError("Modellencoder ist deaktiviert. NativeEncoder verwenden.")

    def report(self):
        with self.condition:
            d=dict(self.info,state=self.state,processed=self.count,skipped=self.skipped,
                   generation=self.generation,frame=self.serial,grid=[10,6])
            if self.since:
                now=clock()
                d.update(last_ms=round((now-self.latest)*1000,1),
                         processed_last_second=sum(stamp>now-1 for stamp in self.arrivals),
                         rate_scope="session_average",
                         frames_per_second=round((self.count-1)/max(.001,self.latest-self.since),1),
                         compute_ms=round(sum(x[0] for x in self.costs)/len(self.costs),2),
                         pipe_ms=round(sum(x[1] for x in self.costs)/len(self.costs),2))
            return d

    def wait(self,generation,after=0,threshold=0,timeout=30,indices=None):
        deadline=clock()+timeout
        with self.condition:
            while not self.closed.is_set() and self.state!="error":
                if self.generation==generation:
                    for n,scores in reversed(self.recent):
                        if n<=after:continue
                        cell=max(range(CELLS) if indices is None else indices,key=scores.__getitem__)
                        if scores[cell]>=threshold:
                            return dict(frame=n,change=round(scores[cell],4),cell=[cell%10,cell//10])
                left=deadline-clock()
                if left<=0:break
                self.condition.wait(left)
            if self.state=="error":raise RuntimeError(self.info.get("detail","Vision-Fehler."))
            return None

    def fresh(self,gen,frame,cell):
        with self.condition:
            return (self.state=="live" and self.generation==gen and self.serial>=frame and
                    self.changes[cell]<=frame and clock()-self.latest<.25)

    def signal(self):
        self.closed.set()
        with self.condition:self.condition.notify_all()

    def close(self):
        self.signal()
        self.job.join(.25)
        if self.job.is_alive() and self.proc and self.state=="warming":
            try:self.proc.stdin.close()
            except OSError:pass
        # Allow the pipe owner to reap the CUDA child and close stdout first.
        self.job.join(5.5)
        self.state="closed"


class NativeEncoder(Encoder):
    """Local visual change ranking over GPU-downscaled capture frames."""

    def __init__(self,dll):
        self.grid=getattr(dll,"sky_motion_grid",None)
        if self.grid is not None:
            self.grid.argtypes=[C.c_uint,C.c_uint,C.POINTER(C.c_uint),C.c_uint]
            self.grid.restype=C.c_int
        super().__init__(dll)

    def pump(self):
        if self.grid is not None:
            target=(C.c_uint*64)()
        else:
            from PIL import Image, ImageChops, ImageFilter
            packet=bytearray(8+WIDTH*HEIGHT*4)
            target=(C.c_char*len(packet)).from_buffer(packet)
        previous=None
        generation=serial=0
        try:
            while not self.closed.is_set():
                result=(self.grid(generation,serial,target,len(target)) if self.grid is not None
                        else self.api(generation,serial,target))
                if self.closed.is_set():break
                if result<0:raise RuntimeError("GPU-Stream unterbrochen (%08x)."%(result&0xffffffff))
                if not result:continue
                t=clock()
                native_ms=0.
                if self.grid is not None:
                    gen,seq,driver,micros=target[:4]
                    if (not gen or not seq or gen==generation and seq<=serial or driver not in (1,2)
                            or max(target[4:])>255 or gen!=generation and any(target[4:])):
                        raise RuntimeError("Ungültiges Änderungsraster.")
                    scores=[v/255.0 for v in target[4:]]
                    method="d3d11" if driver==1 else "warp"
                    native_ms=micros/1000
                else:
                    gen,seq=HEADER.unpack_from(packet)
                    method="pillow"
                    frame=Image.frombytes("RGB",(WIDTH,HEIGHT),bytes(packet[8:]),"raw","RGBX")
                    if previous is None or gen!=generation:
                        scores=[0.0]*CELLS
                    else:
                        delta=ImageChops.difference(frame,previous)
                        red,green,blue=delta.split()
                        delta=ImageChops.lighter(ImageChops.lighter(red,green),blue)
                        peaks=delta.resize((40,24),Image.Resampling.BOX).filter(ImageFilter.MaxFilter(5))
                        scores=[v/255.0 for v in peaks.resize((10,6),Image.Resampling.NEAREST).tobytes()]
                    previous=frame
                with self.condition:
                    now=clock()
                    if self.generation!=gen:
                        self.recent.clear()
                        self.arrivals.clear()
                        self.changes=[0]*CELLS
                    else:self.skipped+=max(0,seq-self.serial-1)
                    if not self.since:
                        self.since=now
                        self.info.update(warmup_ms=round((now-self.started)*1000))
                    self.latest=now
                    self.generation,self.serial=gen,seq
                    self.count+=1
                    self.state="live"
                    cost=native_ms+(now-t)*1000
                    self.costs.append((cost,cost))
                    self.arrivals.append(now)
                    self.recent.append((seq,scores))
                    self.changes=[seq if v>=.055 else old for old,v in zip(self.changes,scores)]
                    self.info.update(backend="native-motion",change=round(max(scores),4),
                                     drift=0.0,motion_method=method,
                                     readback_bytes=240 if self.grid is not None else WIDTH*HEIGHT*4)
                    self.condition.notify_all()
                generation,serial=gen,seq
        except Exception as exc:
            with self.condition:
                if not self.closed.is_set():
                    self.state="error"
                    self.info["detail"]=str(exc)[:180]
                self.condition.notify_all()

    def close(self):
        self.signal()
        self.job.join(.4)
        self.state="closed"

    def report(self):
        result=super().report()
        # There is no model pipe in this backend.
        result.pop("pipe_ms",None)
        return result
