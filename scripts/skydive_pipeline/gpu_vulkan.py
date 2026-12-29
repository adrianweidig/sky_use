"""Small 64-bit Vulkan 1.1 compute backend. No WSI, presentation or capture.

Only the structures used by this kernel are bound. All Vulkan handles are
pointer-sized on the supported ABIs. Definitions follow Vulkan-Headers.
"""
from __future__ import annotations

import ctypes as C
from contextlib import ExitStack, contextmanager
import sys

from .gpu_devices import Backend, Candidate, Device, LIMIT, Unavailable, library, model_name

u, i, p, q, ref = C.c_uint32, C.c_int32, C.c_void_p, C.c_uint64, C.byref
API_1_1 = (1 << 22) | (1 << 12)
COMPUTE = 0x20
STORAGE_BUFFER = 7


def _struct(name, fields, typed=True):
    head = [("sType",u),("pNext",p)] if typed else []
    return type(name,(C.Structure,),{"_fields_": head + fields})


def _plain(name, *fields):
    return _struct(name,[(f"v{n}",spec) for n,spec in enumerate(fields)],False)


Application = _struct("Application",[("name",C.c_char_p),("version",u),("engine",C.c_char_p),
                                    ("engineVersion",u),("api",u)])
InstanceInfo = _struct("InstanceInfo",[("flags",u),("app",p),("layers",u),("layerNames",p),
                                      ("extensions",u),("names",p)])
Identity = _struct("Identity",[("uuid",C.c_ubyte*16),("driver",C.c_ubyte*16),
                               ("luid",C.c_ubyte*8),("nodes",u),("valid",u)])
# Reserve the trailing space for the complete limits and sparse-property
# structures. Only the standard prefix through deviceName is read.
Properties = _struct("Properties",[("api",u),("driver",u),("vendor",u),("device",u),
                                   ("kind",u),("name",C.c_char*256),("unused",q*256)])
QueueFamily = _struct("QueueFamily",[("flags",u),("count",u),("timing",u),("granularity",u*3)],False)
QueueInfo = _struct("QueueInfo",[("flags",u),("family",u),("count",u),("priority",p)])
DeviceInfo = _struct("DeviceInfo",[("flags",u),("count",u),("queues",p),("layers",u),
                                   ("layerNames",p),("extensions",u),("names",p),("features",p)])
MemoryType = _struct("MemoryType",[("flags",u),("index",u)],False)
Heap = _plain("Heap",q,u)
Memory = _struct("Memory",[("count",u),("types",MemoryType*32),("heapCount",u),("heaps",Heap*16)],False)
Buffer = _struct("Buffer",[("flags",u),("size",q),("usage",u),("sharing",u),("count",u),("indices",p)])
Requirements = _struct("Requirements",[("size",q),("alignment",q),("types",u)],False)
Allocation = _struct("Allocation",[("size",q),("index",u)])
LayoutBinding = _plain("LayoutBinding",u,u,u,u,p)
Layout = _struct("Layout",[("flags",u),("count",u),("bindings",p)])
PoolSize = _plain("PoolSize",u,u)
Pool = _struct("Pool",[("flags",u),("sets",u),("count",u),("sizes",p)])
SetInfo = _struct("SetInfo",[("pool",p),("count",u),("layouts",p)])
BufferInfo = _plain("BufferInfo",p,q,q)
Write = _struct("Write",[("target",p),("binding",u),("element",u),("count",u),("type",u),
                         ("image",p),("info",p),("view",p)])
Push = _plain("Push",u,u,u)
PipelineLayout = _struct("PipelineLayout",[("flags",u),("count",u),("layouts",p),
                                           ("pushCount",u),("ranges",p)])
Shader = _struct("Shader",[("flags",u),("size",C.c_size_t),("code",p)])
Stage = _struct("Stage",[("flags",u),("stage",u),("module",p),("entry",C.c_char_p),("specialization",p)])
Pipeline = _struct("Pipeline",[("flags",u),("stage",Stage),("layout",p),("base",p),("index",i)])
CommandPool = _struct("CommandPool",[("flags",u),("family",u)])
CommandInfo = _struct("CommandInfo",[("pool",p),("level",u),("count",u)])
Begin = _struct("Begin",[("flags",u),("inherit",p)])
Barrier = _struct("Barrier",[("source",u),("destination",u)])
Fence = _struct("Fence",[("flags",u)])
Submit = _struct("Submit",[("wait",u),("waitObjects",p),("mask",p),("count",u),("commands",p),
                           ("signal",u),("signals",p)])


def _pointer(value):
    return C.addressof(value)


class API:
    def __init__(self):
        if (C.sizeof(p) != 8 or C.sizeof(Memory)!=520 or C.sizeof(Pipeline)!=96 or
                C.sizeof(Write)!=64 or C.sizeof(Submit)!=72):
            raise Unavailable("vulkan_abi")
        self.lib = library("vulkan-1.dll","libvulkan.so.1")
        self.functions = {}

    def fn(self, name, result, *types):
        if name not in self.functions:
            fn = getattr(self.lib,"vk"+name)
            fn.argtypes, fn.restype = types, result
            self.functions[name] = fn
        return self.functions[name]

    def call(self, name, types, *args):
        code = self.fn(name,i,*types)(*args)
        if code:
            raise Unavailable("vk_" + name.lower() + "_" + str(code))

    def void(self, name, types, *args):
        self.fn(name,None,*types)(*args)


@contextmanager
def _instance(api):
    version = u()
    api.call("EnumerateInstanceVersion",[p],ref(version))
    if version.value < API_1_1:
        raise Unavailable("vulkan_version")
    app = Application(0,None,b"SkyUse",1,None,0,API_1_1)
    info = InstanceInfo(1,None,0,_pointer(app))
    instance = p()
    destroy = api.fn("DestroyInstance",None,p,p)
    api.call("CreateInstance",[p,p,p],ref(info),None,ref(instance))
    try:
        yield instance
    finally:
        destroy(instance,None)


def _list(api, instance):
    count = u()
    api.call("EnumeratePhysicalDevices",[p,p,p],instance,ref(count),None)
    if not 0 < count.value <= 32:
        return
    devices = (p*count.value)()
    api.call("EnumeratePhysicalDevices",[p,p,p],instance,ref(count),devices)
    for handle in devices[:count.value]:
        identity = Identity(1000071004)
        props = Properties(1000059001,_pointer(identity))
        api.void("GetPhysicalDeviceProperties2",[p,p],handle,ref(props))
        # Integrated, discrete and virtual devices only. A software Vulkan
        # CPU renderer is never advertised as physical GPU acceleration.
        if props.api < API_1_1 or props.kind not in (1,2,3):
            continue
        luid = bytes(identity.luid) if identity.valid and identity.nodes else None
        if sys.platform=="win32" and (not luid or not any(luid)):
            continue
        token = bytes(identity.uuid)
        if not any(token):
            continue
        n = u()
        api.void("GetPhysicalDeviceQueueFamilyProperties",[p,p,p],handle,ref(n),None)
        if not 0 < n.value <= 256:
            continue
        queues = (QueueFamily*n.value)()
        api.void("GetPhysicalDeviceQueueFamilyProperties",[p,p,p],handle,ref(n),queues)
        valid = [(bool(row.flags & 1),index) for index,row in enumerate(queues[:n.value])
                 if row.count and row.flags & 2]
        if valid:
            device = Device(model_name(props.name.decode("utf8","replace")),props.vendor,luid)
            version = f"{(props.api>>22)&127}.{(props.api>>12)&1023}.{props.api&4095}"
            yield device,token,handle,min(valid)[1],version


def candidates():
    api = API()
    with _instance(api) as instance:
        return [Candidate("vulkan",dev,lambda d=dev,k=key: Vulkan(d,k),version)
                for dev,key,_,_,version in _list(api,instance)]


class Vulkan(Backend):
    def __init__(self, device, key):
        super().__init__()
        self._cleanup = ExitStack()
        self.api = API()
        api = self.api
        with ExitStack() as stack:
            instance = stack.enter_context(_instance(api))
            matches = [(handle,family) for gpu,uid,handle,family,_ in _list(api,instance)
                       if uid==key and gpu==device]
            if len(matches) != 1:
                raise Unavailable("vulkan_device_changed")
            physical, family = matches[0]
            priority = C.c_float(0.5)
            queue = QueueInfo(2,None,0,family,1,_pointer(priority))
            info = DeviceInfo(3,None,0,1,_pointer(queue))
            self.device, self.queue = p(),p()
            destroy = api.fn("DestroyDevice",None,p,p)
            api.call("CreateDevice",[p,p,p,p],physical,ref(info),None,ref(self.device))
            stack.callback(destroy,self.device,None)
            api.void("GetDeviceQueue",[p,u,u,p],self.device,family,0,ref(self.queue))
            memory = Memory()
            api.void("GetPhysicalDeviceMemoryProperties",[p,p],physical,ref(memory))
            src,self.source = self._buffer(stack,memory,4*LIMIT,False)
            dst,self.target = self._buffer(stack,memory,LIMIT,True)
            self._pipeline(stack,src,dst)
            pool = self._make(stack,"CommandPool",CommandPool(39,None,2,family))
            allocate = CommandInfo(40,None,pool,0,1)
            self.cmd = p()
            api.call("AllocateCommandBuffers",[p,p,p],self.device,ref(allocate),ref(self.cmd))
            self.fence = self._make(stack,"Fence",Fence(8))
            self._cleanup = stack.pop_all()

    def _make(self, stack, name, info):
        handle = p()
        destroy = self.api.fn("Destroy"+name,None,p,p,p)
        self.api.call("Create"+name,[p,p,p,p],self.device,ref(info),None,ref(handle))
        stack.callback(destroy,self.device,handle,None)
        return handle

    def _buffer(self, stack, memory, size, reading):
        api, device = self.api, self.device
        with ExitStack() as pending:
            buf = self._make(pending,"Buffer",Buffer(12,None,0,size,0x20))  # Storage buffer
            spec = Requirements()
            api.void("GetBufferMemoryRequirements",[p,p,p],device,buf,ref(spec))
            # Require visible coherent memory, preferring cached readback and
            # device-local input. Never presume discrete or unified topology.
            preferred = 8 if reading else 1
            choices = [(not bool(row.flags & preferred),index)
                       for index,row in enumerate(memory.types[:memory.count])
                       if spec.types & (1<<index) and row.flags & 6 == 6]
            if not choices or not size <= spec.size <= 32*1024*1024:
                raise Unavailable("vulkan_memory")
            allocation = Allocation(5,None,spec.size,min(choices)[1])
            block, mapped = p(),p()
            free = api.fn("FreeMemory",None,p,p,p)
            unmap = api.fn("UnmapMemory",None,p,p)
            api.call("AllocateMemory",[p,p,p,p],device,ref(allocation),None,ref(block))
            stack.callback(free,device,block,None)
            # Reverse teardown order is unmap, destroy buffer, free memory.
            stack.callback(pending.pop_all().close)
            api.call("BindBufferMemory",[p,p,p,q],device,buf,block,0)
            api.call("MapMemory",[p,p,q,q,u,p],device,block,0,size,0,ref(mapped))
            stack.callback(unmap,device,block)
            return buf,mapped

    def _pipeline(self, stack, src, dst):
        from .edge_spirv import SPIRV
        api, device = self.api,self.device
        bindings = (LayoutBinding*2)(*(LayoutBinding(k,STORAGE_BUFFER,1,COMPUTE,None) for k in (0,1)))
        layout = self._make(stack,"DescriptorSetLayout",Layout(32,None,0,2,_pointer(bindings)))
        sizes = PoolSize(STORAGE_BUFFER,2)
        pool = self._make(stack,"DescriptorPool",Pool(33,None,0,1,1,_pointer(sizes)))
        allocate = SetInfo(34,None,pool,1,_pointer(layout))
        self.group = p()
        api.call("AllocateDescriptorSets",[p,p,p],device,ref(allocate),ref(self.group))
        buffers = [BufferInfo(src,0,4*LIMIT),BufferInfo(dst,0,LIMIT)]
        writes = (Write*2)(*(Write(35,None,self.group,k,0,1,STORAGE_BUFFER,None,_pointer(buf),None)
                              for k,buf in enumerate(buffers)))
        api.void("UpdateDescriptorSets",[p,u,p,u,p],device,2,writes,0,None)
        push = Push(COMPUTE,0,8)
        info = PipelineLayout(30,None,0,1,_pointer(layout),1,_pointer(push))
        self.layout = self._make(stack,"PipelineLayout",info)
        binary = (u*(len(SPIRV)//4)).from_buffer_copy(SPIRV)
        module = self._make(stack,"ShaderModule",Shader(16,None,0,len(SPIRV),_pointer(binary)))
        stage = Stage(18,None,0,COMPUTE,module,b"main",None)
        program = Pipeline(29,None,0,stage,self.layout,None,-1)
        self.program = p()
        destroy = api.fn("DestroyPipeline",None,p,p,p)
        api.call("CreateComputePipelines",[p,p,u,p,p,p],device,None,1,ref(program),None,ref(self.program))
        stack.callback(destroy,device,self.program,None)

    def run(self, w, h, pixels):
        self.check(w,h,pixels)
        api, cmd = self.api, self.cmd
        count = w*h
        api.call("ResetCommandBuffer",[p,u],cmd,0)
        api.call("BeginCommandBuffer",[p,p],cmd,ref(Begin(42,None,1,None)))
        api.void("CmdBindPipeline",[p,u,p],cmd,1,self.program)
        api.void("CmdBindDescriptorSets",[p,u,p,u,u,p,u,p],cmd,1,self.layout,0,1,ref(self.group),0,None)
        geometry = (u*2)(w,count)
        api.void("CmdPushConstants",[p,p,u,u,u,p],cmd,self.layout,COMPUTE,0,8,geometry)
        api.void("CmdDispatch",[p,u,u,u],cmd,(count+511)//512,1,1)
        # Shader writes become host-readable before the fence is observed.
        barrier = Barrier(46,None,0x40,0x2000)
        api.void("CmdPipelineBarrier",[p,u,u,u,u,p,u,p,u,p],cmd,0x800,0x4000,0,1,ref(barrier),0,None,0,None)
        api.call("EndCommandBuffer",[p],cmd)
        api.call("ResetFences",[p,u,p],self.device,1,ref(self.fence))
        submit = Submit(4,None,0,None,None,1,_pointer(cmd),0,None)
        C.memmove(self.source,pixels,len(pixels))
        try:
            api.call("QueueSubmit",[p,u,p,p],self.queue,1,ref(submit),self.fence)
            try:
                api.call("WaitForFences",[p,u,p,u,q],self.device,1,ref(self.fence),1,1000000000)
            except Unavailable:
                api.call("DeviceWaitIdle",[p],self.device)
                raise
            return C.string_at(self.target,count)
        finally:
            C.memset(self.source,0,len(pixels))
            C.memset(self.target,0,(count+3)&~3)

    def close(self):
        super().close()
        self._cleanup.close()
