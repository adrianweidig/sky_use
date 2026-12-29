"""Optional macOS compute. Use only a local Metal device and shared buffers."""
from __future__ import annotations

import ctypes as C
import struct
import sys

from .gpu_devices import Backend, Candidate, Device, LIMIT, Unavailable, model_name

_SOURCE = """
#include <metal_stdlib>
using namespace metal;
kernel void outline(device const uchar4 *pixels [[buffer(0)]],
                    device uchar *edges [[buffer(1)]],
                    constant uint2 &geometry [[buffer(2)]],
                    uint i [[thread_position_in_grid]]) {
    uint w=geometry.x;
    if (i>=geometry.y) return;
    if (i<=w || i%w==0) {
        edges[i]=0;
        return;
    }
    int3 a=int3(pixels[i].xyz);
    int3 dl=a-int3(pixels[i-1].xyz);
    int3 dt=a-int3(pixels[i-w].xyz);
    edges[i]=any(max(max(dl,-dl),max(dt,-dt))>=int3(24)) ? 255 : 0;
}
"""


def _devices():
    # The optional preinstalled Metal bridge supplies additional signatures.
    # Otherwise use the existing PyObjC framework loader and the system Metal.
    try:
        from Metal import MTLCopyAllDevices
    except ImportError:
        import objc
        from Foundation import NSBundle
        bundle = NSBundle.bundleWithPath_("/System/Library/Frameworks/Metal.framework")
        if not bundle:
            raise Unavailable("metal_framework")
        symbols = {}
        objc.loadBundleFunctions(bundle,symbols,[
            ("MTLCopyAllDevices",b"@","",{"retval":{"already_retained":True}})])
        MTLCopyAllDevices = symbols["MTLCopyAllDevices"]
    return MTLCopyAllDevices()


def candidates():
    if sys.platform!="darwin":
        raise Unavailable("unsupported_platform")
    from objc import autorelease_pool
    with autorelease_pool():
        rows=[]
        for device in _devices():
            if len(rows)>=32:
                break
            name=model_name(str(device.name()))
            # Keep the actual device object. The display name is diagnostic only.
            create=lambda gpu=device: Metal(gpu,autorelease_pool)
            rows.append(Candidate("metal",Device(name,0),create))
        return rows


def _result(value):
    # With bridge metadata an optional NSError out parameter is a second item.
    obj=value[0] if isinstance(value,tuple) else value
    if obj is None:
        raise Unavailable("metal_program")
    return obj


def _shared(buffer,size):
    if buffer is None or buffer.length()<size or buffer.storageMode()!=0:
        raise Unavailable("metal_buffer")
    contents=buffer.contents()
    if hasattr(contents,"as_buffer"):
        contents=contents.as_buffer(size)
    elif type(contents) is int:
        # Without the optional metadata wrapper, PyObjC represents a typed
        # shared MTLBuffer's void* as an integer. The owning buffer stays live.
        if not 4096 <= contents <= sys.maxsize-size:
            raise Unavailable("metal_mapping")
        contents=(C.c_ubyte*size).from_address(contents)
    view=memoryview(contents).cast("B")
    if len(view)<size or view.readonly:
        raise Unavailable("metal_mapping")
    return view[:size]


class Metal(Backend):
    def __init__(self, device, pool):
        super().__init__()
        self._pool=pool
        with pool():
            library=_result(device.newLibraryWithSource_options_error_(_SOURCE,None,None))
            fn=_result(library.newFunctionWithName_("outline"))
            self._pipeline=_result(device.newComputePipelineStateWithFunction_error_(fn,None))
            self._queue=_result(device.newCommandQueue())
            self._lanes=min(256,int(self._pipeline.maxTotalThreadsPerThreadgroup()))
            if self._lanes<=0:
                raise Unavailable("metal_threads")
            sizes=(4*LIMIT,LIMIT,8)
            self._buffers=tuple(device.newBufferWithLength_options_(length,0) for length in sizes)
            self._views=tuple(_shared(buf,n) for buf,n in zip(self._buffers,sizes))
            self._zeros=bytes(4*LIMIT)

    def run(self,w,h,pixels):
        self.check(w,h,pixels)
        src,dst,layout=self._views
        count=w*h
        with self._pool():
            cmd=_result(self._queue.commandBuffer())
            enc=_result(cmd.computeCommandEncoder())
            enc.setComputePipelineState_(self._pipeline)
            for index,buf in enumerate(self._buffers):
                enc.setBuffer_offset_atIndex_(buf,0,index)
            groups=(count+self._lanes-1)//self._lanes
            enc.dispatchThreadgroups_threadsPerThreadgroup_((groups,1,1),(self._lanes,1,1))
            enc.endEncoding()
            layout[:]=struct.pack("<II",w,count)
            src[:4*count]=pixels
            try:
                cmd.commit()
                cmd.waitUntilCompleted()
                if int(cmd.status())!=4:
                    raise Unavailable("metal_dispatch")
                return bytes(dst[:count])
            finally:
                zero=memoryview(self._zeros)
                src[:4*count]=zero[:4*count]
                dst[:count]=zero[:count]
                layout[:]=zero[:8]

    def close(self):
        super().close()
        with self._pool():
            self._views=()
            self._buffers=()
            self._queue=self._pipeline=self._zeros=None
