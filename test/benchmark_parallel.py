"""Offline SkyUse comparison with concurrent Direct3D 11 and CUDA work.

No desktop, process handles, network, model or input. All images are generated.
Pass the absolute path to the project's own layout_load.dll test build.
Use --dla separately, only after standalone graph verification on this host.
"""
import argparse
from contextlib import contextmanager, ExitStack
import ctypes as C
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
from benchmark_window_flow import Fixture
from skydive_pipeline import graphics
from skydive_pipeline.gpu_devices import native_library,NativeEdges
from skydive_pipeline.npu_filter import check,direct,time_stats

clock=time.perf_counter
SIZES=[((640,384),4,3),((1024,640),6,6)]


class Value(C.Structure):
    _fields_=[("status",C.c_uint32),("percent",C.c_double)]


class Item(C.Structure):
    _fields_=[("instance",C.c_wchar_p),("value",Value)]


class Activity:
    """PDH GPU Engine percentages over one block, restricted to this PID."""
    def __init__(self):
        api=C.WinDLL("pdh.dll",winmode=0x800)
        ptr,dword=C.c_void_p,C.c_uint32
        def fn(name,*args):
            f=getattr(api,"Pdh"+name)
            f.argtypes,f.restype=args,dword
            return f
        self.query,self.counter=ptr(),ptr()
        self.close_query=fn("CloseQuery",ptr)
        self.collect=fn("CollectQueryData",ptr)
        self.array=fn("GetFormattedCounterArrayW",ptr,dword,ptr,ptr,ptr)
        self.prefix=f"pid_{os.getpid()}_"
        self.ready=False
        if fn("OpenQueryW",ptr,C.c_size_t,ptr)(None,0,C.byref(self.query)):
            return
        path=r"\GPU Engine(*)\Utilization Percentage"
        self.ready=not fn("AddEnglishCounterW",ptr,C.c_wchar_p,C.c_size_t,ptr)(
            self.query,path,0,C.byref(self.counter))

    def close(self):
        if self.query:self.close_query(self.query)

    def start(self):
        self.ok=self.ready and not self.collect(self.query)

    def read(self):
        if not self.ok or self.collect(self.query):return None
        size,n=C.c_uint32(),C.c_uint32()
        def get(dst):
            return self.array(self.counter,0x200,C.byref(size),C.byref(n),dst)
        if get(None)!=0x800007d2 or not 0<size.value<=32*1024*1024:return None
        buf=C.create_string_buffer(size.value)
        if get(buf) or n.value*C.sizeof(Item)>len(buf):return None
        items=C.cast(buf,C.POINTER(Item))
        result={}
        for i in range(n.value):
            name=items[i].instance or ""
            if not name.startswith(self.prefix) or "_engtype_" not in name:continue
            val=items[i].value
            if val.status not in (0,1) or not math.isfinite(val.percent):continue
            kind=name.rsplit("_engtype_",1)[1]
            # Busiest engine of each type. Parallel engines do not add to a
            # device-wide percentage. Do not retain instance IDs or LUIDs.
            result[kind]=max(result.get(kind,0),round(val.percent,3))
        return result or None


@contextmanager
def work(api,path,cuda):
    if api=="cuda":
        _,raw,mask=graphics.fixture(1024,640)
        device=cuda.create()
        try:
            def invoke():
                check(device.run(1024,640,raw)==mask,"cuda_background_mismatch")
            yield invoke
        finally:
            device.close()
    else:
        lib=C.CDLL(str(path),winmode=0x900)
        for f in (lib.sky_load_open,lib.sky_load_frame,lib.sky_load_close):f.argtypes=[]
        lib.sky_load_close.restype=None
        status=lib.sky_load_open()
        check(status==0,"d3d11_open_"+str(status))
        try:
            def invoke():
                check(lib.sky_load_frame()==0,"d3d11_background_failed")
            yield invoke
        finally:
            lib.sky_load_close()


@contextmanager
def background(path,cuda):
    stop=threading.Event()
    ready=threading.Barrier(3,timeout=25)
    failures=[]
    counts={"cuda":0,"d3d11":0}
    def worker(api,period):
        try:
            with work(api,path,cuda) as run:
                run()
                ready.wait()
                deadline=clock()
                while not stop.is_set():
                    run()
                    counts[api]+=1
                    deadline=max(clock(),deadline+period)
                    stop.wait(max(0.,deadline-clock()))
        except Exception as e:
            failures.append(e)
            ready.abort()
            stop.set()
    workers=[threading.Thread(target=worker,args=(api,1/120),daemon=True)
             for api in counts]
    for thread in workers:thread.start()
    try:
        try:ready.wait()
        except threading.BrokenBarrierError:
            if failures:raise failures[0]
            raise
        yield counts
    finally:
        stop.set()
        for thread in workers:thread.join(10)
        check(not any(t.is_alive() for t in workers),"worker_timeout")
        if failures:raise failures[0]


class Search(Fixture):
    def next_layout(self):
        raw=self.next()
        image=Image.frombytes("RGB",self.size,raw,"raw","BGRX")
        mask=self.filter(image)
        # Compare after the timer. The real search, both target reviews,
        # JPEG selection and proof all use this freshly computed mask.
        self.actual.append(mask)
        return raw,mask

    def trial(self):
        self.actual=[]
        t=clock()
        result=self.run()
        dt=clock()-t
        check(result["effect"]=="expected_visual" and self.reads==5 and len(self.actual)==2,
              "incomplete_search")
        check(all(value.tobytes()==want for value,want in zip(self.actual,self.expected)),
              "incorrect_foreground_mask")
        return dt*1000


def block(scene,api,active,counts,n):
    scene.layout_path=api
    with scene.offline():
        scene.trial()
        active.start()
        baseline=counts.copy()
        p0,t0=time.process_time(),clock()
        samples=[scene.trial() for _ in range(n)]
        elapsed,cpu=clock()-t0,time.process_time()-p0
        completed={k:counts[k]-value for k,value in baseline.items()}
        percent=active.read()
    check(all(value>0 for value in completed.values()),"missing_parallel_work")
    return dict(api=api,load=bool(counts),size=scene.size,controls=scene.controls,
                latency=time_stats(samples),elapsed_ms=round(elapsed*1000,3),
                checked_tasks_per_s=round(n/elapsed,3),verified_tasks=n,
                exact_masks=n*2,background_completed=completed,
                background_per_s={k:round(value/elapsed,2) for k,value in completed.items()},
                process_cpu_s_per_s=round(cpu/elapsed,4),process_gpu_engine_pct=percent)


@contextmanager
def foreground(api,dll,entries,size,evidence):
    if api=="dla":
        from benchmark_dla import private_context,tensor_filter
        import tensorrt as trt
        with private_context() as call, tensor_filter(call,trt,size,api,evidence) as trial:
            evidence.update(tensorrt=trt.__version__,setup_ms=round(trial[2],3))
            yield trial[0]
    else:
        device=NativeEdges(dll) if api=="native_cpu" else entries[api].create()
        try:
            yield direct(device)
        finally:
            device.close()


def run(path,dla):
    check(sys.platform=="win32" and path.is_absolute() and not str(path).startswith("\\\\")
          and path.name=="layout_load.dll" and path.is_file(),"local_test_library_required")
    check(__debug__,"assertions_required")
    dll=native_library()
    devices,found,_=graphics.discover(dll,"auto")
    entries={candidate.api:candidate for idx,candidate in found if idx==0}
    check(len(devices)==1 and "cuda" in entries and "d3d12" in entries,"single_cuda_dx_adapter_required")
    report=dict(method="skyuse-parallel-search-v1",device=devices[0].name,synthetic=True,
                simulated_input=True,os_input=False,live_capture=False,selected=False,
                load_target_per_s={"cuda":120,"d3d11":120},results=[])
    routes=["dla"] if dla else ["native_cpu","cuda","d3d12"]
    with ExitStack() as stack:
        activity=Activity()
        stack.callback(activity.close)
        for index,(size,cols,rows) in enumerate(SIZES):
            scene=Search(cols,rows,size=size)
            scene.controls=cols*rows
            scene.expected=[value.tobytes() for _,value in scene.screens]
            # Reverse order for the other size, then again with parallel load.
            order=routes[::-1] if index else routes
            for loaded in (False,True):
                with ExitStack() as phase:
                    counts=(phase.enter_context(background(path,entries["cuda"])) if loaded else {})
                    for api in (order[::-1] if loaded else order):
                        placement={}
                        with foreground(api,dll,entries,size,placement) as execute:
                            scene.filter=execute
                            try:
                                row=block(scene,api,activity,counts,61)
                            finally:
                                scene.filter=None
                        if placement:row["placement"]=placement
                        report["results"].append(row)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("fixture",type=Path)
    parser.add_argument("--dla",action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.fixture,args.dla),indent=2,allow_nan=False))
