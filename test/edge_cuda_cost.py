"""Synthetic CUDA phase timings. No models, screens, system settings or installations."""
import ctypes as C
from contextlib import ExitStack
import json
from pathlib import Path
import random
from statistics import median
import sys
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import gpu_cuda as cuda
from skydive_pipeline.gpu_devices import library
from PIL import Image, ImageChops


def expected(raw, w, h):
    image = Image.frombytes("RGB",(w,h),raw,"raw","RGBX")
    mask = Image.new("L",image.size)
    for dx,dy in [(0,1),(1,0)]:
        for channel in ImageChops.difference(image,ImageChops.offset(image,dx,dy)).split():
            mask = ImageChops.lighter(mask,channel)
    mask.paste(0,(0,0,w,1))
    mask.paste(0,(0,0,1,h))
    return mask.point([0]*24+[255]*232).tobytes()


def sample(gpu, dll, w, h):
    n = w*h
    raw = random.Random(351+w).randbytes(4*n).translate(bytes(i%37 for i in range(256)))
    ref = expected(raw,w,h)
    if gpu.run(w,h,raw) != ref:
        raise ValueError("unexpected_mask")
    p, u, byref = C.c_void_p, C.c_uint32, C.byref
    width, count = u(w),u(n)
    args = (p*4)(*(C.addressof(x) for x in (gpu._src,gpu._dst,width,count)))
    output = (C.c_ubyte*n)()

    def submit():
        gpu._launch(gpu._function,(n+127)//128,1,1,128,1,1,0,None,args,None)

    def upload():
        gpu._upload(gpu._src,raw,len(raw))

    def download():
        gpu._download(output,gpu._dst,n)

    def clear():
        gpu._zero(gpu._src,0,4*n)
        gpu._zero(gpu._dst,0,n)
        gpu._sync()

    create = cuda._call(dll,"EventCreate",p,u)
    release = cuda._call(dll,"EventDestroy_v2",p)
    mark = cuda._call(dll,"EventRecord",p,p)
    wait = cuda._call(dll,"EventSynchronize",p)
    elapsed = cuda._call(dll,"EventElapsedTime",p,p,p)
    with ExitStack() as stack:
        start,stop = p(),p()
        for event in (start,stop):
            create(byref(event),0)
            stack.callback(release,event)
        stack.callback(clear)
        ms = C.c_float()
        records = {"resident_per_dispatch":[],"upload_and_wait":[],"dispatch_and_wait":[],
                   "download":[],"clear_and_wait":[],"run_including_python":[]}
        for _ in range(31):
            a = perf_counter_ns()
            if gpu.run(w,h,raw) != ref:
                raise ValueError("wrong_mask")
            # This path includes comparison of the returned bytes in Python.
            records["run_including_python"].append((perf_counter_ns()-a)/1e6)
            a = perf_counter_ns()
            upload()
            gpu._sync()
            b = perf_counter_ns()
            submit()
            gpu._sync()
            c = perf_counter_ns()
            download()
            d = perf_counter_ns()
            if bytes(output) != ref:
                raise ValueError("wrong_readback")
            records["upload_and_wait"].append((b-a)/1e6)
            records["dispatch_and_wait"].append((c-b)/1e6)
            records["download"].append((d-c)/1e6)
            # Event interval includes any launch gaps. It is not a GPU clock
            # counter for shader instructions. No copies inside the interval.
            mark(start,None)
            for _ in range(32):
                submit()
            mark(stop,None)
            wait(stop)
            elapsed(byref(ms),start,stop)
            records["resident_per_dispatch"].append(ms.value/32)
            t = perf_counter_ns()
            clear()
            records["clear_and_wait"].append((perf_counter_ns()-t)/1e6)
        return {"size":[w,h],"equal":True,"samples":31,"dispatch_batch":32,
                "median_ms":{k:round(median(v),6) for k,v in records.items()}}


if __name__=="__main__":
    dll = library("nvcuda.dll","libcuda.so.1")
    for ordinal,candidate in enumerate(cuda.candidates()):
        with ExitStack() as stack:
            gpu = candidate.create()
            stack.callback(gpu.close)
            for size in [(128,64),(320,192),(640,640),(1280,900)]:
                print(json.dumps({"adapter":ordinal,**sample(gpu,dll,*size)}))
