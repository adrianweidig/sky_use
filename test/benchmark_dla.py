"""Offline test of an exact SkyUse edge filter expressed as two convolutions.

This test uses generated RGB only. No user model, stored engine, session or
network service is loaded. Runs in a fresh test process. NumPy and Pillow
are needed for the independent CPU evaluation. --tensor additionally uses
an already present NVIDIA TensorRT runtime and private CUDA context.
"""
from contextlib import ExitStack, contextmanager
import argparse
import ctypes as C
import gc
import importlib
import json
from pathlib import Path
import platform
import sys
import time

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import gpu_cuda,graphics
from skydive_pipeline.gpu_devices import NativeEdges,Unavailable,native_library,library

from skydive_pipeline.npu_filter import (
    SHAPES,benchmark,check,direct,finish,kernels,planar,synthetic,time_stats,
)


def emulate(raw,weights):
    # Evaluate the actual sparse taps rather than calling an edge operator.
    # All integral intermediate values are representable even in FP16.
    first,bias,last,offset=weights
    _,_,h,w=raw.shape
    src=np.pad(raw[0],((0,0),(1,1),(1,1)))
    out=np.full((h,w),offset[0],np.float32)
    for j,kernel in enumerate(first):
        plane=np.full((h,w),bias[j],np.float32)
        for ch,dy,dx in np.argwhere(kernel):
            plane+=src[ch,dy:dy+h,dx:dx+w]*kernel[ch,dy,dx]
        out+=np.maximum(plane,0)*last[0,j,0,0]
    return out[None,None]




def compare(size,dll):
    images,expected=synthetic(size)
    weights=kernels()
    for image,want in zip(images,expected):
        check(finish(emulate(planar(image),weights)).tobytes()==want,"invalid_expression")
    for operand in weights:
        check(np.array_equal(operand,operand.astype(np.float16).astype(np.float32)),"lossy_coefficient")
    row=dict(size=size,images=len(images),pixels=size[0]*size[1]*len(images),exact=True)
    rows=row["host_to_mask"]={}
    if dll is not None:
        backend=NativeEdges(dll)
        try:
            rows["native_cpu"]=benchmark(images,expected,direct(backend),31)
        finally:
            backend.close()
    else:
        rows["pillow"]=benchmark(images,expected,graphics.reference,31)
    # A lower bound for this version of the DLA path: no device work or
    # copies to a device. Isolate the actual host conversions.
    blanks=[np.frombuffer(want,np.uint8).reshape((1,1,size[1],size[0])).astype(np.float32)
            for want in expected]
    samples=[]
    for i in range(31):
        j=i%len(images)
        start=time.perf_counter_ns()
        p=planar(images[j])
        result=finish(blanks[j])
        samples.append((time.perf_counter_ns()-start)/1e6)
        check(result.tobytes()==expected[j] and p.flags.c_contiguous,"conversion_failed")
    row["cpu_conversion_only"]=time_stats(samples)
    if sys.platform=="win32":
        _,entries,_=graphics.discover(dll,"cuda")
        for idx,candidate in entries:
            backend=candidate.create()
            try:
                rows[f"cuda_{idx}"]=benchmark(images,expected,direct(backend),31)
            finally:
                backend.close()
    return row

@contextmanager
def private_context():
    """Only for this isolated test, never borrow another CUDA context."""
    p,i,u=C.c_void_p,C.c_int,C.c_uint32
    dll=library("nvcuda.dll","libcuda.so.1")
    def call(name,*types):
        return gpu_cuda._call(dll,name,*types)
    call("Init",u)(0)
    context=p()
    call("CtxGetCurrent",p)(C.byref(context))
    check(not context.value,"busy_context")
    count=i()
    call("DeviceGetCount",p)(C.byref(count))
    check(count.value==1,"need_one_local_cuda_device")
    ordinal=i()
    call("DeviceGet",p,i)(C.byref(ordinal),0)
    with ExitStack() as stack:
        destroy=call("CtxDestroy_v2",p)
        call("CtxCreate_v2",p,u,i)(C.byref(context),4,ordinal)
        stack.callback(destroy,context)
        yield call


def memory_report(path):
    """Use public cuDLA hybrid mappings. CUDA alone moves the prepared bytes.

    Input and expected output are independent. The three planar FP16 channels
    are a transport fixture only, not Windows ARM DLA's padded CHW16.
    There is no DLA inference here. A trusted local library is mandatory.
    """
    check(sys.platform=="win32" and C.sizeof(C.c_void_p)==8,"unsupported_platform")
    p,ptr,u64,u32,size=C.c_void_p,C.POINTER,C.c_uint64,C.c_uint32,C.c_size_t
    check(path.is_absolute() and not str(path).startswith(("\\\\","//")) and
          path.name.casefold()=="cudla.dll" and path.is_file(),"local_cudla_required")
    library=C.WinDLL(str(path),winmode=0x900)
    def dla(name,*types):
        func=getattr(library,"cudla"+name)
        func.argtypes=types
        func.restype=C.c_int
        def invoke(*args):
            status=func(*args)
            check(status==0,"cudla_"+name+"_"+str(status))
        return invoke
    version,count=u64(),u64()
    dla("GetVersion",ptr(u64))(C.byref(version))
    dla("DeviceGetCount",ptr(u64))(C.byref(count))
    check(count.value==1,"need_one_local_dla")
    close=dla("DestroyDevice",p)
    register=dla("MemRegister",p,p,size,ptr(p),u32)
    unregister=dla("MemUnregister",p,p)
    report=dict(method="skyuse-cudla-mapping-v1",cudla=version.value,
                transport_only=True,source_layout="planar RGB, no CHW16 packing",
                devices=count.value,inference_executed=False,selected=False,results=[])
    with private_context() as call, ExitStack() as handle:
        dev=p()
        dla("CreateDevice",u64,ptr(p),u32)(0,C.byref(dev),0)
        check(dev.value,"null_dla")
        handle.callback(close,dev)
        alloc=call("MemAlloc_v2",p,size)
        free=call("MemFree_v2",u64)
        up=call("MemcpyHtoD_v2",u64,p,size)
        down=call("MemcpyDtoH_v2",p,u64,size)
        for dims in SHAPES:
            w,h=dims
            image=graphics.fixture(w,h)[0]
            for precision in (np.float32,np.float16):
                source=planar(image).astype(precision,copy=False)
                prepared=np.asarray(graphics.reference(image),dtype=precision)
                target=np.empty_like(prepared)
                with ExitStack() as buffers:
                    addresses=[]
                    overhead=[]
                    for data in (source,prepared):
                        addr=u64()
                        alloc(C.byref(addr),data.nbytes)
                        buffers.callback(free,addr)
                        check(addr.value and not addr.value&31,"misaligned_buffer")
                        mapping=p()
                        start=time.perf_counter_ns()
                        register(dev,addr.value,data.nbytes,C.byref(mapping),0)
                        overhead.append(round((time.perf_counter_ns()-start)/1e6,5))
                        check(mapping.value,"missing_mapping")
                        buffers.callback(unregister,dev,mapping)
                        addresses.append(addr)
                        up(addr,data.ctypes.data,data.nbytes)
                        back=np.empty_like(data)
                        down(back.ctypes.data,addr,data.nbytes)
                        check(back.tobytes()==data.tobytes(),"transfer_failed")
                    times=[]
                    for i in range(32):
                        target.fill(-1)
                        start=time.perf_counter_ns()
                        up(addresses[0],source.ctypes.data,source.nbytes)
                        down(target.ctypes.data,addresses[1],target.nbytes)
                        elapsed=(time.perf_counter_ns()-start)/1e6
                        if i:
                            times.append(elapsed)
                        check(np.array_equal(target,prepared),"transfer_failed")
                report["results"].append(dict(size=dims,precision=source.dtype.name,
                    registered_bytes=[source.nbytes,target.nbytes],register_ms=overhead,
                    cuda_copies_only=time_stats(times),contents_verified=True,unregistered=True))
    report["closed"]=True
    return report



def trial_logger(trt,evidence):
    """Keep the CLI JSON parseable. Do not copy vendor paths into a report."""
    class TrialLogger(trt.ILogger):
        def log(self,severity,message):
            if severity not in (trt.ILogger.Severity.ERROR,trt.ILogger.Severity.INTERNAL_ERROR):
                return
            text=message.casefold()
            if ("dla compiler" in text or "nvdla_compiler" in text) and (
                    "could not be loaded" in text or "not found" in text):
                evidence["compiler"]="unavailable"
            evidence["error_count"]=evidence.get("error_count",0)+1
    return TrialLogger()


def verify_dla_layers(trt,engine):
    """Verify the optimized engine too. Requested placement is not evidence."""
    inspector=engine.create_engine_inspector()
    check(inspector is not None,"inspector_unavailable")
    try:
        info=json.loads(inspector.get_engine_information(trt.LayerInformationFormat.JSON))
        layers=info["Layers"]
        kinds=[layer["LayerType"] for layer in layers]
    except (TypeError,KeyError,ValueError):
        raise Unavailable("invalid_engine_inspection") from None
    check(kinds and len(kinds)==engine.num_layers and all(k=="DLA" for k in kinds),
          "not_exclusively_dla")
    return kinds


def build(trt,logger,w,h,device,evidence,*,packed=False):
    builder=trt.Builder(logger)
    config=builder.create_builder_config()
    network=builder.create_network(0)
    use_dla=device=="dla"
    check(not packed or use_dla,"packed_requires_dla")
    if use_dla:
        evidence["builder_cores"]=builder.num_DLA_cores
        check(builder.num_DLA_cores>0,"no_dla_core")
        config.default_device_type=trt.DeviceType.DLA
        config.DLA_core=0
        config.clear_flag(trt.BuilderFlag.GPU_FALLBACK)
        config.profiling_verbosity=trt.ProfilingVerbosity.DETAILED
        check(not config.get_flag(trt.BuilderFlag.GPU_FALLBACK),"gpu_fallback")
        evidence.update(gpu_fallback=False,dla_layers=[])
    weights=kernels()
    source=network.add_input("screen",trt.float16 if packed else trt.float32,(1,3,h,w))
    # Windows ARM DLA uses FP16 internally, including the ReLU output.
    # External bindings use linear FP32 or packed FP16. Every integer tap,
    # bias and intermediate sum in this filter is exactly representable.
    layers=[]
    image=source
    if use_dla:
        halves=tuple(k.astype(np.float16) for k in weights)
        check(all(np.array_equal(a,b) for a,b in zip(weights,halves)),"lossy_coefficient")
        weights=halves
        if not packed:
            to_half=network.add_cast(source,trt.float16)
            layers.append(("input_half",to_half))
            image=to_half.get_output(0)
    edges=network.add_convolution_nd(image,12,(3,3),weights[0],weights[1])
    edges.padding_nd=(1,1)
    threshold=network.add_activation(edges.get_output(0),trt.ActivationType.RELU)
    reduce=network.add_convolution_nd(threshold.get_output(0),1,(1,1),weights[2],weights[3])
    layers.extend((("contrast",edges),("threshold",threshold),("combine",reduce)))
    output=reduce.get_output(0)
    if use_dla:
        if not packed:
            to_float=network.add_cast(output,trt.float32)
            layers.append(("score_float",to_float))
            output=to_float.get_output(0)
        evidence["compute"]="FP16"
    output.name="score"
    network.mark_output(output)
    for tensor in (source,output):
        tensor.allowed_formats=1<<int(trt.TensorFormat.CHW16 if packed else trt.TensorFormat.LINEAR)
    for name,layer in layers:
        layer.name=name
        if use_dla:
            config.set_device_type(layer,trt.DeviceType.DLA)
            check(config.get_device_type(layer)==trt.DeviceType.DLA,"wrong_layer_device")
            evidence["dla_layers"].append(name)
    # Only deserialize the graph just created in this process.
    plan=builder.build_serialized_network(network,config)
    check(evidence.get("compiler")!="unavailable","dla_compiler_unavailable")
    check(plan is not None,"build_rejected")
    runtime=trt.Runtime(logger)
    if use_dla:
        check(runtime.num_DLA_cores>0,"runtime_dla_unavailable")
        runtime.DLA_core=0
        check(runtime.DLA_core==0,"wrong_dla_core")
        evidence.update(runtime_cores=runtime.num_DLA_cores,core=runtime.DLA_core)
    engine=runtime.deserialize_cuda_engine(plan)
    check(engine is not None,"deserialize_failed")
    evidence["engine_layers"]=engine.num_layers
    if use_dla:
        evidence["optimized_layer_types"]=verify_dla_layers(trt,engine)
    return runtime,engine


def linear_io(trt,engine,context,w,h):
    """CPU conversion path accepts only tightly packed linear FP32."""
    return tensor_io(trt,engine,context,w,h,packed=False)


def tensor_io(trt,engine,context,w,h,*,packed):
    """Validate layout, shape and contiguous storage before binding either I/O."""
    check(engine.num_io_tensors==2 and
          {engine.get_tensor_name(i) for i in range(2)}=={"screen","score"},"unexpected_tensor_names")
    check(w>0 and h>0 and (32 if packed else 12)*w*h<=C.c_size_t(-1).value,"invalid_tensor_size")
    result={}
    for name,channels,mode in (("screen",3,trt.TensorIOMode.INPUT),("score",1,trt.TensorIOMode.OUTPUT)):
        shape=(1,channels,h,w)
        check(engine.get_tensor_mode(name)==mode and not engine.is_shape_inference_io(name) and
              engine.get_tensor_location(name)==trt.TensorLocation.DEVICE,"wrong_tensor_binding")
        check(tuple(engine.get_tensor_shape(name))==shape and
              tuple(context.get_tensor_shape(name))==shape,"wrong_tensor_shape")
        check(engine.get_tensor_dtype(name)==(trt.float16 if packed else trt.float32) and
              engine.get_tensor_format(name)==(trt.TensorFormat.CHW16 if packed else trt.TensorFormat.LINEAR) and
              engine.get_tensor_vectorized_dim(name)==(1 if packed else -1),"unsupported_tensor_layout")
        components=engine.get_tensor_components_per_element(name)
        width=engine.get_tensor_bytes_per_component(name)
        # TensorRT 11.5 on Windows ARM reports -1 for both vector-only
        # queries on non-vectorized FP32. The type and layout above must
        # already match. Partial sentinels, other types and padding fail.
        if not packed and (components,width)==(-1,-1):
            components,width=1,np.dtype(np.float32).itemsize
        check((components,width)==((16,2) if packed else (1,4)),"wrong_element_size")
        # TensorRT counts elements, which are groups of 16 for kCHW16.
        groups=(channels+components-1)//components
        strides=tuple(context.get_tensor_strides(name))
        check(strides==(groups*h*w,h*w,w,1),"noncontiguous_tensor")
        span=1+sum((d-1)*s for d,s in zip((1,groups,h,w),strides))
        length=span*components*width
        check(length==(32 if packed else channels*4)*h*w,"wrong_tensor_bytes")
        result[name]=dict(shape=shape,strides_elements=strides,bytes=length,
                          dtype="FP16" if packed else "FP32",
                          format="kCHW16" if packed else "kLINEAR",location="DEVICE")
    # For this fixed graph we require an unambiguous exact size. A larger
    # upper bound may be valid elsewhere, but is outside this experiment.
    check(context.get_max_output_size("score")==result["score"]["bytes"],"unexpected_output_bound")
    return result


def check_host_tensor(data,layout):
    check(data.dtype==np.float32 and data.shape==layout["shape"] and
          data.flags.c_contiguous and data.nbytes==layout["bytes"],"wrong_host_tensor")


@contextmanager
def tensor_filter(call,trt,size,device,evidence):
    """Keep the plan, context and fixed addresses local to a single trial."""
    w,h=size
    p,u,buf,n=C.c_void_p,C.c_uint32,C.c_uint64,C.c_size_t
    start=time.perf_counter_ns()
    logger=trial_logger(trt,evidence)
    runtime,engine=build(trt,logger,w,h,device,evidence)
    context=engine.create_execution_context()
    check(context is not None,"execution_context_failed")
    io=linear_io(trt,engine,context,w,h)
    output=np.empty(io["score"]["shape"],np.float32)
    check_host_tensor(output,io["score"])
    evidence.update(io="FP32 LINEAR",batch=1,tensors=io)
    setup_ms=(time.perf_counter_ns()-start)/1e6
    stream=p()
    alloc=call("MemAlloc_v2",p,n)
    free=call("MemFree_v2",buf)
    stop=call("StreamDestroy_v2",p)
    wait=call("StreamSynchronize",p)
    upload=call("MemcpyHtoD_v2",buf,p,n)
    download=call("MemcpyDtoH_v2",p,buf,n)
    with ExitStack() as stack:
        call("StreamCreate",p,u)(C.byref(stream),1)
        stack.callback(stop,stream)
        pointers={}
        for name,layout in io.items():
            address=buf()
            alloc(C.byref(address),layout["bytes"])
            check(address.value,"missing_tensor_buffer")
            stack.callback(free,address)
            check(address.value%256==0,"misaligned_tensor_buffer")
            pointers[name]=address
        for name,address in pointers.items():
            check(context.set_tensor_address(name,address.value) and
                  context.get_tensor_address(name)==address.value,"tensor_bind_failed")
        durations=[]
        def execute(image):
            check(image.mode=="RGB" and image.size==size,"wrong_input")
            source=planar(image)
            check_host_tensor(source,io["screen"])
            upload(pointers["screen"],source.ctypes.data,source.nbytes)
            # Pageable host copies can return before DMA completes. Our
            # nonblocking inference stream does not wait on the default one.
            wait(None)
            start=time.perf_counter_ns()
            check(context.execute_async_v3(stream.value),"launch_failed")
            wait(stream)
            elapsed=(time.perf_counter_ns()-start)/1e6
            download(output.ctypes.data,pointers["score"],output.nbytes)
            check(np.isfinite(output).all(),"nonfinite_output")
            durations.append(elapsed)
            return finish(output)
        # A caller's local variable may retain the closure beyond the trial.
        # Release its captured context before buffers and the private driver
        # context, including on an exception just after asynchronous launch.
        try:
            yield execute,durations,setup_ms
        finally:
            try:
                wait(stream)
            finally:
                del context


def tensor_trial(call,trt,size,device,evidence):
    """Include input/layout conversion, device transfer and CPU result in wall time."""
    images,expected=synthetic(size)
    with tensor_filter(call,trt,size,device,evidence) as (execute,durations,setup_ms):
        measured=benchmark(images,expected,execute,127)
        return dict(api=device,verified=True,verified_frames=len(durations),motifs=len(images),
                    host_to_mask=measured,enqueue_and_wait=time_stats(durations[len(images):]),
                    build_and_create_ms=round(setup_ms,3))


def tensor_report():
    report=dict(method="skyuse-dla-edges-v3",machine=platform.machine(),
                inference_verified=False,dla_inference_verified=False,
                selected=False,synthetic=True,results=[])
    try:
        # Optional module import is explicit. No network, downloads or installs.
        trt=importlib.import_module("tensorrt")
    except (ImportError,OSError):
        report["reason"]="tensorrt_unavailable"
        return report
    report["tensorrt"]=str(trt.__version__)
    with private_context() as call:
        major,minor=C.c_int(),C.c_int()
        attr=call("DeviceGetAttribute",C.c_void_p,C.c_int,C.c_int)
        attr(C.byref(major),75,0)
        attr(C.byref(minor),76,0)
        report["compute_capability"]=f"{major.value}.{minor.value}"
        # Windows ARM, SM 12.1 has no TensorRT GPU target. Use SkyUse's
        # independent CUDA PTX implementation as the GPU baseline there.
        dla_only=(sys.platform=="win32" and platform.machine().lower() in ("arm64","aarch64")
                  and (major.value,minor.value)==(12,1))
        if dla_only:
            report["gpu_baseline"]="separate_cuda_direct_filter"
        missing_compiler=False
        for size in SHAPES:
            for device in (("dla",) if dla_only else ("gpu","dla")):
                if device=="dla" and missing_compiler:
                    report["results"].append(dict(api=device,size=size,verified=False,
                        skipped=True,reason="dla_compiler_unavailable"))
                    continue
                details={}
                try:
                    row=tensor_trial(call,trt,size,device,details)
                except Unavailable as e:
                    row=dict(api=device,verified=False,reason=str(e))
                except Exception as e:
                    row=dict(api=device,verified=False,reason=type(e).__name__)
                if device=="dla" and details.get("compiler")=="unavailable":
                    missing_compiler=True
                    row=dict(api=device,verified=False,reason="dla_compiler_unavailable")
                report["results"].append(dict(row,size=size,placement=details))
                gc.collect()
    report["inference_verified"]=all(row["verified"] for row in report["results"])
    trials=[row for row in report["results"] if row["api"]=="dla"]
    report["dla_inference_verified"]=bool(trials) and all(t["verified"] for t in trials)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--tensor",action="store_true",help="Test the installed TensorRT GPU and DLA compilers")
    group.add_argument("--memory",type=Path,metavar="CUDLA_DLL",
                       help="Explicit trusted cuDLA library for CUDA memory handoff only")
    option=parser.parse_args()
    if option.memory:
        print(json.dumps(memory_report(option.memory),indent=2))
    elif option.tensor:
        print(json.dumps(tensor_report(),indent=2))
    else:
        dll=native_library()
        print(json.dumps([compare(size,dll) for size in SHAPES],indent=2))
