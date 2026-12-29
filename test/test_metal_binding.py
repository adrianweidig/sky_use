"""Exercise the Metal bridge contract in memory. This cannot compile MSL or test a Mac."""
from contextlib import nullcontext
import ctypes
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import gpu_metal as metal, graphics
from skydive_pipeline.gpu_devices import Unavailable


class Buffer:
    def __init__(self,length,mode):
        self.data=bytearray(length)
        self.mode=mode

    def length(self):
        return len(self.data)

    def storageMode(self):
        return self.mode

    def contents(self):
        return SimpleNamespace(as_buffer=lambda length:memoryview(self.data)[:length])


class Device:
    def __init__(self):
        self.buffers={}
        self.result=4

    def name(self):
        return "Test Metal"

    def newLibraryWithSource_options_error_(self,source,opts,error):
        if "kernel void outline(" not in source:
            raise ValueError
        return SimpleNamespace(newFunctionWithName_=lambda name: name),None

    def newComputePipelineStateWithFunction_error_(self,fn,error):
        return SimpleNamespace(maxTotalThreadsPerThreadgroup=lambda:128),None

    def newCommandQueue(self):
        return SimpleNamespace(commandBuffer=lambda:self)

    def newBufferWithLength_options_(self,length,mode):
        return Buffer(length,mode)

    def computeCommandEncoder(self):
        return self

    def setComputePipelineState_(self,program):
        self.program=program

    def setBuffer_offset_atIndex_(self,buf,offset,index):
        assert offset==0
        self.buffers[index]=buf.data

    def dispatchThreadgroups_threadsPerThreadgroup_(self,groups,lanes):
        self.groups,self.lanes=groups,lanes

    def endEncoding(self):
        pass

    def commit(self):
        width,n=struct.unpack("<II",self.buffers[2])
        assert self.groups==((n+127)//128,1,1) and self.lanes==(128,1,1)
        image=Image.frombytes("RGB",(width,n//width),bytes(self.buffers[0][:4*n]),"raw","RGBX")
        self.buffers[1][:n]=graphics.reference(image).tobytes()

    def waitUntilCompleted(self):
        pass

    def status(self):
        return self.result


class MetalBridge(unittest.TestCase):
    def test_existing_bridge_and_single_hardware_instance(self):
        device=Device()
        with patch.object(sys,"platform","darwin"),patch.dict(sys.modules,{
                "objc":SimpleNamespace(autorelease_pool=nullcontext),
                "Metal":SimpleNamespace(MTLCopyAllDevices=lambda:[device])}):
            devices,rows,skipped=graphics.discover(None,"auto")
            self.assertEqual(len(devices),1)
            self.assertEqual(rows[0][1].api,"metal")
            self.assertEqual(skipped,{})
            kernel=rows[0][1].create()
            try:
                _,pixels,expected=graphics.fixture(243,17)
                self.assertEqual(kernel.run(243,17,pixels),expected)
                for data in device.buffers.values():
                    self.assertFalse(any(data))
                device.result=5
                self.assertRaises(Unavailable,kernel.run,243,17,pixels)
                for data in device.buffers.values():
                    self.assertFalse(any(data))
            finally:
                kernel.close()
            self.assertEqual(kernel._buffers,())

    def test_shared_cpu_view_and_scope(self):
        buffer=Buffer(128,0)
        data=(ctypes.c_ubyte*128).from_buffer(buffer.data)
        buffer.contents=lambda:ctypes.addressof(data)
        metal._shared(buffer,128)[0]=99
        self.assertEqual(buffer.data[0],99)
        self.assertRaises(Unavailable,metal._shared,buffer,129)
        self.assertRaises(Unavailable,metal._shared,Buffer(128,2),128)
        buffer.contents=lambda:0
        self.assertRaises(Unavailable,metal._shared,buffer,128)

    def test_system_framework_without_optional_wrapper(self):
        device=Device()
        paths=[]
        def symbols(bundle,scope,rows):
            self.assertTrue(rows[0][3]["retval"]["already_retained"])
            scope["MTLCopyAllDevices"]=lambda:[device]
        foundation=SimpleNamespace(NSBundle=SimpleNamespace(
            bundleWithPath_=lambda path:paths.append(path) or "local"))
        with patch.object(sys,"platform","darwin"),patch.dict(sys.modules,{
                "objc":SimpleNamespace(autorelease_pool=nullcontext,loadBundleFunctions=symbols),
                "Metal":None,"Foundation":foundation}):
            self.assertEqual(metal.candidates()[0].device.name,"Test Metal")
        self.assertEqual(paths,["/System/Library/Frameworks/Metal.framework"])
