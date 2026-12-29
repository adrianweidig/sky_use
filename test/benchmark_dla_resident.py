"""Measure real DLA inference from a synthetic GPU-resident SkyUse scene.

Requires the full Windows ARM64 TensorRT SDK, its matching Python bindings,
the local CUDA runtime and the two test libraries built next to this module.
Run in a private process. No captured content, live model or OS input.
"""
from contextlib import contextmanager, ExitStack
import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
import benchmark_dla as dla
from benchmark_parallel import Activity, SIZES, background, block, check, graphics, native_library
from benchmark_resident import Resident

P,U,A,N=C.c_void_p,C.c_uint32,C.c_uint64,C.c_size_t
SOURCE=Path(__file__).with_name("dla_resident.ptx")


def kernel(call,module,name,n,stream):
    entry=P()
    call("ModuleGetFunction",P,P,C.c_char_p)(C.byref(entry),module,name)
    check(entry.value,"missing_ptx_kernel")
    launch=call("LaunchKernel",P,U,U,U,U,U,U,U,P,P,P)
    def run(*values):
        params=(P*len(values))(*(C.addressof(v) for v in values))
        launch(entry,(n+127)//128,1,1,128,1,1,0,stream,params,None)
    return run


@contextmanager
def shared_buffer(lib,call):
    """Match the physical adapter and register one buffer for both formats."""
    key,nodes=A(),U()
    call("DeviceGetLuid",P,P,C.c_int)(C.byref(key),C.byref(nodes),0)
    check(key.value and nodes.value,"no_adapter_identity")
    lib.sky_scene_buffer.argtypes=[P]
    lib.sky_scene_buffer.restype=P
    lib.sky_scene_begin.argtypes=[U]
    lib.sky_scene_receive.argtypes=[P,U]
    buf=lib.sky_scene_buffer(C.byref(key))
    check(buf,"wrong_direct3d_device")
    resource=P()
    retire=call("GraphicsUnregisterResource",P)
    call("GraphicsD3D11RegisterResource",P,P,U)(C.byref(resource),buf,0)
    check(resource.value,"no_graphics_resource")
    try:
        yield resource
    finally:
        retire(resource)


class DirectSearch(Resident):
    def trial(self):
        value=super().trial()
        self.elapsed.append(value)
        return value

    def next_layout(self):
        if self.layout_path not in self.accelerators:
            return super().next_layout()
        check(self.frame<self.current,"no_successor")
        self.frame=self.current
        self.reads+=1
        mask=self.accelerators[self.layout_path](self.frame-1)
        self.actual.append(mask)
        return self.pixels,mask


def audit_buffers(call,screen,score,io,raw,size,index,packed):
    """Verify all 16 input lanes and the actual DLA score, outside the timer."""
    w,h=size
    dtype=np.float16 if packed else np.float32
    image=Image.frombytes("RGB",size,bytes(raw),"raw","BGRX")
    rgb=np.asarray(image)
    if packed:
        expected=np.zeros((h,w,16),dtype)
        expected[:,:,:3]=rgb
        result=np.empty_like(expected)
    else:
        expected=dla.planar(image)
        result=np.empty((1,1,h,w),np.float32)
    observed=np.empty_like(expected)
    download=call("MemcpyDtoH_v2",P,A,N)
    for name,ptr,array in (("screen",screen,observed),("score",score,result)):
        check(array.nbytes==io[name]["bytes"],"audit_size")
        download(array.ctypes.data,ptr,array.nbytes)
    check(observed.tobytes()==expected.tobytes(),"wrong_input_or_padding")
    actual=result[:,:,0] if packed else result[0,0]
    want=dla.emulate(dla.planar(image),dla.kernels())[0,0]
    check(np.array_equal(want,actual),"incorrect_dla_score_"+str(index))


@contextmanager
def accelerator(scene,call,trt,resource,packed,details):
    """One CUDA stream orders D3D11 read, packing, TensorRT DLA and unpacking."""
    w,h=scene.size
    n=w*h
    begin=time.perf_counter()
    logger=dla.trial_logger(trt,details)
    runtime,engine=dla.build(trt,logger,w,h,"dla",details,packed=packed)
    ctx=engine.create_execution_context()
    check(ctx is not None,"no_execution_context")
    io=dla.tensor_io(trt,engine,ctx,w,h,packed=packed)
    details.update(tensors=io,same_adapter=True,tensorrt=trt.__version__)
    with ExitStack() as stack:
        stream=P()
        close=call("StreamDestroy_v2",P)
        wait=call("StreamSynchronize",P)
        call("StreamCreate",P,U)(C.byref(stream),1)
        stack.callback(close,stream)
        module=P()
        unload=call("ModuleUnload",P)
        call("ModuleLoadData",P,P)(C.byref(module),SOURCE.read_bytes()+b"\0")
        stack.callback(unload,module)
        pack=kernel(call,module,b"pack_rgb",n,stream)
        finish=kernel(call,module,b"read_score",n,stream)
        alloc=call("MemAlloc_v2",P,N)
        free=call("MemFree_v2",A)
        def reserve(length):
            address=A()
            alloc(C.byref(address),length)
            check(address.value,"missing_buffer")
            stack.callback(free,address)
            check(address.value%256==0,"misaligned_buffer")
            return address
        screen=reserve(io["screen"]["bytes"])
        score=reserve(io["score"]["bytes"])
        mask=reserve(n)
        for name,ptr in (("screen",screen),("score",score)):
            check(ctx.set_tensor_address(name,ptr.value) and
                  ctx.get_tensor_address(name)==ptr.value,"failed_to_bind_tensor")
        acquire=call("GraphicsMapResources",U,P,P)
        release=call("GraphicsUnmapResources",U,P,P)
        pointer=call("GraphicsResourceGetMappedPointer_v2",P,P,P)
        read=call("MemcpyDtoH_v2",P,A,N)
        lib=scene.lib
        count,vector,width=U(n),U(int(packed)),U(w)
        def infer(index):
            check(lib.sky_scene_begin(index)==0,"dispatch_failed")
            acquire(1,C.byref(resource),stream)
            try:
                raw,length=A(),N()
                pointer(C.byref(raw),C.byref(length),resource)
                check(raw.value and length.value==4*n,"wrong_mapped_buffer")
                pack(raw,screen,count,vector)
            finally:
                release(1,C.byref(resource),stream)
            check(ctx.execute_async_v3(stream.value),"dla_enqueue_failed")
            finish(score,mask,count,vector,width)
            check(lib.sky_scene_receive(scene.pixel_ptr,4*n)==0,"scene_receive_failed")
            wait(stream)
            read(scene.mask,mask,n)
            return Image.frombytes("L",scene.size,bytes(scene.mask))
        details["setup_ms"]=round((time.perf_counter()-begin)*1000,3)
        try:
            for index in range(2):
                check(infer(index).tobytes()==scene.expected[index],"preflight_mask")
                expected=bytearray(scene.screens[index][0])
                expected[3::4]=b"\xff"*n
                check(scene.pixels==expected,"preflight_pixels")
                audit_buffers(call,screen,score,io,scene.pixels,scene.size,index,packed)
            details.update(score_audits=2,exact_scores=True,exact_input=True)
            yield infer
        finally:
            try:wait(stream)
            finally:del ctx


def summarize(segments):
    samples=[value for group in segments for value in group["samples_ms"]]
    seconds=sum(g["elapsed_ms"] for g in segments)/1000
    check(seconds>0 and len(samples)==64,"incomplete_trials")
    def npu(g):
        return max((value for key,value in (g["process_gpu_engine_pct"] or {}).items()
                    if key.upper().startswith("NPU")),default=0)
    return dict(latency=dla.time_stats(samples),tasks_per_s=round(len(samples)/seconds,2),
                npu_engine_pct=round(sum(npu(g)*g["elapsed_ms"] for g in segments)/1000/seconds,3),
                verified_tasks=len(samples),exact_masks=2*len(samples),blocks=segments)


def run(folder):
    import tensorrt as trt
    check(__debug__ and sys.platform=="win32" and folder.is_absolute()
          and not str(folder).startswith("\\\\"),"local_windows_folder_required")
    scene_path,load_path=(folder/name for name in ("layout_scene.dll","layout_load.dll"))
    check(scene_path.is_file() and load_path.is_file(),"missing_test_libraries")
    devices,found,_=graphics.discover(native_library(),"cuda")
    cuda=[c for idx,c in found if idx==0 and c.api=="cuda"]
    check(len(devices)==1 and len(cuda)==1,"single_cuda_adapter_required")
    routes=("native_cpu","d3d11_fused","dla_fp32","dla_fp16")
    # Each route runs once per position. Each ordered pair of different
    # routes is adjacent once. One warm-up, then 16 measured searches per block.
    orders=[[routes[(i+j)%4] for j in (0,1,3,2)] for i in range(4)]
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
            (SOURCE,Path(__file__),Path(dla.__file__),scene_path,load_path)}
    report=dict(method="skyuse-dla-resident-search-v1",hashes=hashes,
                synthetic=True,simulated_input=True,os_input=False,live_capture=False,
                selected=False,source="D3D11 doubled texture",reads=5,mask_reads=2,
                background_target_per_s=dict(cuda=120,d3d11=120),results=[])
    with ExitStack() as stack:
        activity=Activity()
        stack.callback(activity.close)
        for size,cols,rows in SIZES:
            scene=DirectSearch(cols,rows,size=size)
            scene.controls=cols*rows
            scene.accelerators={}
            with scene.textures(scene_path),dla.private_context() as call, \
                    shared_buffer(scene.lib,call) as resource,ExitStack() as engines:
                evidence={}
                for name in routes[2:]:
                    details=evidence[name]={}
                    scene.accelerators[name]=engines.enter_context(
                        accelerator(scene,call,trt,resource,name=="dla_fp16",details))
                for loaded in (False,True):
                    with ExitStack() as phase:
                        counts=phase.enter_context(background(load_path,cuda[0])) if loaded else {}
                        records={name:[] for name in routes}
                        for order in orders:
                            for name in (order[::-1] if loaded else order):
                                scene.elapsed=[]
                                result=block(scene,name,activity,counts,16)
                                check(len(scene.elapsed)==17,"incomplete_block")
                                result["samples_ms"]=[round(t,6) for t in scene.elapsed[1:]]
                                records[name].append(result)
                        row=dict(size=size,controls=scene.controls,load=loaded,placement=evidence,
                                 routes={name:summarize(records[name]) for name in routes})
                        report["results"].append(row)
                scene.accelerators.clear()
    report.update(inference_verified=True,dla_inference_verified=True)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("folder",type=Path)
    print(json.dumps(run(parser.parse_args().folder),indent=2,allow_nan=False))
