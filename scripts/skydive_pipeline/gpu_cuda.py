"""An optional CUDA Driver API kernel. No toolkit, model runtime or primary context."""
from __future__ import annotations

import ctypes as C
import sys
from contextlib import ExitStack

from .gpu_devices import Backend, Candidate, Device, LIMIT, Unavailable, library, model_name

# One lane per pixel. Ignore the alpha channel. Keep the PTX in source form so
# the installed driver can compile for the actual GPU without shipping cubins.
_PTX = br"""
.version 6.0
.target sm_52
.address_size 64
.visible .entry outline(
    .param .u64 source, .param .u64 target,
    .param .u32 width, .param .u32 count)
{
    .reg .b64 %d<8>;
    .reg .b32 %r<24>;
    .reg .pred %p<6>;
    ld.param.u64 %d0,[source];
    ld.param.u64 %d1,[target];
    ld.param.u32 %r0,[width];
    ld.param.u32 %r1,[count];
    mov.u32 %r2,%ctaid.x;
    mov.u32 %r3,%ntid.x;
    mov.u32 %r4,%tid.x;
    mad.lo.u32 %r5,%r2,%r3,%r4;
    setp.ge.u32 %p0,%r5,%r1;
    @%p0 bra done;
    cvt.u64.u32 %d2,%r5;
    add.u64 %d3,%d1,%d2;
    mov.u32 %r6,0;
    setp.le.u32 %p1,%r5,%r0;
    @%p1 bra store;
    rem.u32 %r7,%r5,%r0;
    setp.eq.u32 %p2,%r7,0;
    @%p2 bra store;
    mul.wide.u32 %d4,%r5,4;
    add.u64 %d5,%d0,%d4;
    mul.wide.u32 %d6,%r0,4;
    sub.u64 %d7,%d5,%d6;
    ld.global.u32 %r8,[%d5];
    sub.u64 %d4,%d5,4;
    ld.global.u32 %r9,[%d4];
    ld.global.u32 %r10,[%d7];
    mov.u32 %r11,3;
channel:
    and.b32 %r12,%r8,255;
    and.b32 %r13,%r9,255;
    and.b32 %r14,%r10,255;
    sub.s32 %r15,%r12,%r13;
    sub.s32 %r16,%r12,%r14;
    abs.s32 %r17,%r15;
    abs.s32 %r18,%r16;
    max.u32 %r19,%r17,%r18;
    max.u32 %r6,%r6,%r19;
    shr.u32 %r8,%r8,8;
    shr.u32 %r9,%r9,8;
    shr.u32 %r10,%r10,8;
    sub.u32 %r11,%r11,1;
    setp.ne.u32 %p3,%r11,0;
    @%p3 bra channel;
    setp.ge.u32 %p4,%r6,24;
    selp.u32 %r6,255,0,%p4;
store:
    st.global.u8 [%d3],%r6;
done:
    ret;
}
"""


def _call(dll, name, *argtypes):
    fn = getattr(dll,"cu"+name)
    fn.restype, fn.argtypes = C.c_int, argtypes
    def invoke(*args):
        result = fn(*args)
        if result:
            raise Unavailable("cuda_" + name.lower() + "_" + str(result))
    return invoke


_p, _i, _u, _size, _ptr = C.c_void_p, C.c_int32, C.c_uint32, C.c_size_t, C.c_uint64


def _identity(dll, ordinal):
    if sys.platform != "win32":
        return None
    key, nodes = (C.c_ubyte*8)(), _u()
    _call(dll,"DeviceGetLuid",_p,_p,_i)(key,C.byref(nodes),ordinal)
    if not nodes.value or not any(key):
        raise Unavailable("cuda_identity")
    return bytes(key)


def candidates():
    dll = library("nvcuda.dll","libcuda.so.1")
    _call(dll,"Init",_u)(0)
    count, version = _i(), _i()
    _call(dll,"DeviceGetCount",_p)(C.byref(count))
    _call(dll,"DriverGetVersion",_p)(C.byref(version))
    api = f"{version.value//1000}.{(version.value%1000)//10}"
    result = []
    for index in range(min(count.value,32)):
        try:
            ordinal, name, major, minor = _i(), C.create_string_buffer(256), _i(), _i()
            _call(dll,"DeviceGet",_p,_i)(C.byref(ordinal),index)
            _call(dll,"DeviceGetName",_p,_i,_i)(name,256,ordinal)
            attribute = _call(dll,"DeviceGetAttribute",_p,_i,_i)
            attribute(C.byref(major),75,ordinal)
            attribute(C.byref(minor),76,ordinal)
            if (major.value,minor.value) < (5,2):
                continue
            gpu = Device(model_name(name.value.decode("utf8","replace")),0x10DE,_identity(dll,ordinal))
            create = lambda n=ordinal.value, key=gpu.luid: CUDA(dll,n,key)
            result.append(Candidate("cuda",gpu,create,f"{api} / SM {major.value}.{minor.value}"))
        except Unavailable:
            continue
    return result


class CUDA(Backend):
    def __init__(self, dll, ordinal, key):
        super().__init__()
        self._cleanup = ExitStack()
        self._current = _call(dll,"CtxGetCurrent",_p)
        self._ctx = _p()
        # A caller's existing CUDA context may own a model. Never replace,
        # synchronize, configure, retain or reset that context.
        if self._active() or _identity(dll,ordinal) != key:
            raise Unavailable("cuda_busy_or_changed")
        with ExitStack() as stack:
            destroy = _call(dll,"CtxDestroy_v2",_p)
            _call(dll,"CtxCreate_v2",_p,_u,_i)(C.byref(self._ctx),4,ordinal)
            stack.callback(destroy,self._ctx)
            module, self._function = _p(), _p()
            _call(dll,"ModuleLoadData",_p,_p)(C.byref(module),_PTX)
            _call(dll,"ModuleGetFunction",_p,_p,_p)(C.byref(self._function),module,b"outline")
            allocate = _call(dll,"MemAlloc_v2",_p,_size)
            self._src, self._dst = _ptr(), _ptr()
            allocate(C.byref(self._src),LIMIT*4)
            allocate(C.byref(self._dst),LIMIT)
            self._upload = _call(dll,"MemcpyHtoD_v2",_ptr,_p,_size)
            self._download = _call(dll,"MemcpyDtoH_v2",_p,_ptr,_size)
            self._launch = _call(dll,"LaunchKernel",_p,_u,_u,_u,_u,_u,_u,_u,_p,_p,_p)
            self._zero = _call(dll,"MemsetD8_v2",_ptr,C.c_ubyte,_size)
            self._sync = _call(dll,"CtxSynchronize")
            self._cleanup = stack.pop_all()

    def _active(self):
        handle = _p()
        self._current(C.byref(handle))
        return handle.value

    def run(self, w, h, pixels):
        self.check(w,h,pixels)
        if self._active() != self._ctx.value:
            raise Unavailable("cuda_context_changed")
        width, size = _u(w), _u(w*h)
        params = (_p*4)(*(C.addressof(x) for x in (self._src,self._dst,width,size)))
        output = (C.c_ubyte*(w*h))()
        try:
            self._upload(self._src,pixels,len(pixels))
            self._launch(self._function,(w*h+127)//128,1,1,128,1,1,0,None,params,None)
            self._download(output,self._dst,w*h)
        finally:
            self._zero(self._src,0,len(pixels))
            self._zero(self._dst,0,w*h)
            self._sync()
        return bytes(output)

    def close(self):
        super().close()
        self._cleanup.close()
