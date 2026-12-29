"""Neutral, fixed-size convolution equivalent to the host RGB edge filter.

Only import this for explicit verification on an existing NumPy installation.
The model is constructed in memory from the local algorithm. No learned
weights, input files, plugin registration or device selection live here.
"""
from math import ceil
from statistics import median
import time

import numpy as np
from PIL import Image,ImageDraw

from . import graphics
from .gpu_devices import NativeEdges,Unavailable,model_name


SHAPES=((320,192),(640,384),(1024,640))


def check(ok,reason):
    if not ok:
        raise Unavailable(reason)


def kernels():
    # A channel difference of 23 must stay off. A difference of 24 or
    # more contributes at least one, in either direction and on either axis.
    first=np.zeros((12,3,3,3),np.float32)
    for channel in range(3):
        for index,(y,x) in enumerate(((1,0),(0,1))):
            i=channel*4+index*2
            first[i,channel,1,1]=1
            first[i,channel,y,x]=-1
            first[i+1]=-first[i]
    return (first,np.full(12,-23,np.float32),
            np.ones((1,12,1,1),np.float32),np.zeros(1,np.float32))


def cases(w,h):
    yield graphics.fixture(w,h)[0]
    for background,line in (("#142338","#E1E9FF"),("#F0F6FF","#192F51")):
        img=Image.new("RGB",(w,h),background)
        pen=ImageDraw.Draw(img)
        for y in range(8,h-12,32):
            for x in range(3,w-12,83):
                pen.rounded_rectangle((x,y,x+64,y+22),radius=6,outline=line,width=2)
                pen.rectangle((x+7,y+9,x+28,y+12),fill=line)
        yield img
    # Red-only, green-only, blue-only and all 256 gray values against
    # each other on both axes. Opposite orders catch sign mistakes.
    yy,xx=np.indices((h,w))
    for channel in range(3):
        rgb=np.full((h,w,3),95,np.uint8)
        rgb[:,:,channel]=np.where(xx%2,yy,xx//2).astype(np.uint8)
        yield Image.fromarray(rgb)
    rng=np.random.default_rng(w*h)
    for _ in range(3):
        yield Image.fromarray(rng.integers(0,256,(h,w,3),dtype=np.uint8))
    # Impulses at both limits, thin near-threshold edges and a flat control.
    for value in (0,23,24,25,255):
        data=np.zeros((h,w,3),np.uint8)
        data[1::4,1::3,:]=value
        data[-1,-1]=value
        data[0,0]=value
        yield Image.fromarray(data)


def planar(image):
    return np.ascontiguousarray(np.asarray(image).transpose(2,0,1)[None],dtype=np.float32)


def finish(data):
    mask=(data[0,0]>.5).astype(np.uint8)
    mask[0,:]=0
    mask[:,0]=0
    mask*=255
    return Image.fromarray(mask)


def time_stats(samples):
    ordered=sorted(samples)
    return dict(n=len(samples),median_ms=round(median(samples),5),
                p95_ms=round(ordered[ceil(.95*len(ordered))-1],5))


def benchmark(images,expected,fn,n):
    for image,want in zip(images,expected):
        check(fn(image).tobytes()==want,"incorrect_pixels")
    times=[]
    for j in range(n):
        i=j%len(images)
        start=time.perf_counter_ns()
        result=fn(images[i])
        elapsed=time.perf_counter_ns()-start
        check(result.tobytes()==expected[i],"unstable_pixels")
        times.append(elapsed/1e6)
    return time_stats(times)


def direct(backend):
    def run(image):
        return Image.frombytes("L",image.size,backend.run(*image.size,image.tobytes("raw","RGBX")))
    return run


def synthetic(size):
    images=list(cases(*size))
    expected=[graphics.reference(img).tobytes() for img in images]
    return images,expected


def _varint(value):
    # Only nonnegative constants used by the fixed graph below.
    if type(value) is not int or not 0<=value<1<<31:
        raise ValueError("invalid_field")
    out=bytearray()
    while value>127:
        out.append(value&127|128)
        value>>=7
    out.append(value)
    return bytes(out)


def _field(key,value):
    if type(value) is int:
        return _varint(8*key)+_varint(value)
    if type(value) is str:
        value=value.encode("ascii")
    return _varint(8*key+2)+_varint(len(value))+value


def onnx_graph(size):
    """Emit the fixed opset 13 graph using the public onnx.proto field numbers.

    ORT inference installs often omit the separate ONNX editor package.
    This small writer covers only positive integers and length-delimited
    messages. There is no model reader or custom operator.
    """
    check(size in SHAPES,"unsupported_shape")
    w,h=size
    f=_field

    def info(name,channels):
        dims=b"".join(f(1,f(1,n)) for n in (1,channels,h,w))
        tensor=f(1,1)+f(2,dims)  # Tensor.FLOAT, shape
        return f(1,name)+f(2,f(1,tensor))

    def initializer(name,data):
        return (b"".join(f(1,d) for d in data.shape)+f(2,1)+f(8,name)
                +f(9,data.astype("<f4",copy=False).tobytes()))

    def node(op,inputs,out,pad=False):
        result=b"".join(f(1,x) for x in inputs)+f(2,out)+f(3,out)+f(4,op)
        if pad:
            result+=f(5,f(1,"pads")+f(8,1)*4+f(20,7))  # AttributeProto.INTS
        return f(1,result)
    graph=(node("Conv",("screen","taps","bias"),"contrast",pad=True)
           +node("Relu",("contrast",),"threshold")
           +node("Conv",("threshold","sum","zero"),"score")
           +f(2,"SkyUseEdges"))
    for name,value in zip(("taps","bias","sum","zero"),kernels()):
        graph+=f(5,initializer(name,value))
    graph+=f(11,info("screen",3))+f(12,info("score",1))
    return f(1,8)+f(2,"SkyUse")+f(7,graph)+f(8,f(2,13))

def _same_device(left,right):
    return (left.ep_name==right.ep_name and left.device.type==right.device.type
            and left.device.vendor_id==right.device.vendor_id
            and left.device.device_id==right.device.device_id)


def _assigned(session,target):
    # Provider order and a driver name do not establish where inference ran.
    groups=session.get_provider_graph_assignment_info()
    check(groups and all(s.ep_name==target.ep_name and s.get_nodes() for s in groups),
          "other_provider")
    device=session.get_input_epdevices()
    check(len(device)==1 and _same_device(device[0],target),"other_device")
    nodes=[n for group in groups for n in group.get_nodes()]
    check({n.name for n in nodes}=={"contrast","threshold","score"}
          and len(nodes)==3,"incomplete_assignment")
    return len(nodes)


def _evaluate(rt,target,size,images,expected):
    cpu=target.device.type==rt.OrtHardwareDeviceType.CPU and target.ep_name=="CPUExecutionProvider"
    check(cpu or target.device.type==rt.OrtHardwareDeviceType.NPU
          and target.ep_name!="CPUExecutionProvider","unsupported_device")
    opts=rt.SessionOptions()
    opts.intra_op_num_threads=2
    opts.inter_op_num_threads=1
    opts.log_severity_level=3
    opts.enable_mem_pattern=False
    opts.add_session_config_entry("session.intra_op.allow_spinning","0")
    opts.add_session_config_entry("session.record_ep_graph_assignment_info","1")
    if not cpu:
        opts.add_session_config_entry("session.disable_cpu_ep_fallback","1")
    opts.add_provider_for_devices([target],{})
    t=time.perf_counter_ns()
    session=rt.InferenceSession(onnx_graph(size),sess_options=opts,enable_fallback=False)
    session.disable_fallback()
    setup=(time.perf_counter_ns()-t)/1e6
    assigned=_assigned(session,target)
    w,h=size
    def run(image):
        score,=session.run(["score"],{"screen":planar(image)})
        check(score.shape==(1,1,h,w) and score.dtype==np.float32
              and np.isfinite(score).all(),"invalid_score")
        return finish(score)
    times=benchmark(images,expected,run,31)
    _assigned(session,target)
    return dict(assigned_nodes=assigned,verified=True,verified_frames=len(images)+31,
                setup_ms=round(setup,3),host_to_mask=times)


def compare_ort(rt,dll):
    """Only registered, explicitly NPU-reported devices. No auto EP selection."""
    targets=list(rt.get_ep_devices())
    check(len(targets)<=256,"too_many_devices")
    npu=[d for d in targets if d.device.type==rt.OrtHardwareDeviceType.NPU
         and d.ep_name!="CPUExecutionProvider"]
    cpu=next((d for d in targets if d.device.type==rt.OrtHardwareDeviceType.CPU
              and d.ep_name=="CPUExecutionProvider"),None)
    check(len(npu)<=16,"too_many_providers")
    result=dict(method="skyuse-ort-edges-v1",npu_devices=len(npu),npu_verified=False,
                runtime=rt.__version__,synthetic=True,selected=False,results=[])
    if not npu:
        result["reason"]="no_registered_npu_provider"
    for size in SHAPES:
        images,expected=synthetic(size)
        row=dict(size=size,npu=[],pixels_checked=size[0]*size[1]*len(images))
        if cpu is not None:
            row["ort_cpu"]=_evaluate(rt,cpu,size,images,expected)
        backend=None
        try:
            if dll is not None:
                backend=NativeEdges(dll)
        except (Unavailable,OSError,AttributeError):
            pass
        try:
            row["host_api"]="native_cpu" if backend is not None else "pillow"
            run=direct(backend) if backend is not None else graphics.reference
            row["host"]=benchmark(images,expected,run,31)
        finally:
            if backend is not None:
                backend.close()
        for i,dev in enumerate(npu):
            try:
                trial=_evaluate(rt,dev,size,images,expected)
                base=row["host"]
                cost=trial["host_to_mask"]
                trial["faster_than_host"]=(cost["median_ms"]+.06<.85*base["median_ms"]
                                           and cost["p95_ms"]+.06<base["p95_ms"])
            except Unavailable as e:
                trial=dict(verified=False,reason=str(e))
            except Exception:
                trial=dict(verified=False,reason="provider_failed")
            row["npu"].append(dict(trial,index=i,provider=model_name(dev.ep_name)))
        result["results"].append(row)
    result["verified_devices"]=[i for i in range(len(npu)) if all(
        r["npu"][i]["verified"] for r in result["results"])]
    result["npu_verified"]=bool(result["verified_devices"])
    return result
