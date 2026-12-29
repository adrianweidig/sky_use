"""Time a complete synthetic search starting with a resident D3D11 texture.

Pass the absolute folder containing both freshly built test libraries.
Only generated data, private buffers and a simulated click are used.
"""
import argparse
from contextlib import contextmanager, ExitStack
import ctypes as C
import json
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
from benchmark_parallel import (Activity, Search, SIZES, background, block,
                                check, graphics, native_library)


class Resident(Search):
    """Borrow one replaceable pixel buffer, as in frames.RegionStream."""
    @contextmanager
    def textures(self,library):
        size=self.size[0]*self.size[1]
        self.pixels=bytearray(size*4)
        self.pixel_ptr=(C.c_ubyte*len(self.pixels)).from_buffer(self.pixels)
        self.mask=(C.c_ubyte*size)()
        self.expected=[mask.tobytes() for _,mask in self.screens]
        self.device=None
        self.lib=lib=C.CDLL(str(library),winmode=0x900)
        signature=[C.c_uint,C.c_uint,C.c_void_p,C.c_void_p]
        lib.sky_scene_open.argtypes=lib.sky_scene_read.argtypes=signature
        lib.sky_scene_close.argtypes=[]
        lib.sky_scene_close.restype=None
        inputs=[bytes(buf) for buf,_ in self.screens]
        check(len(inputs)==2 and all(len(buf)==4*size for buf in inputs),"wrong_fixture")
        status=lib.sky_scene_open(*self.size,*inputs)
        check(status==0,"scene_open_"+str(status))
        try:
            # Compare both complete textures after readback in all three modes.
            for idx,raw in enumerate(inputs):
                expected=bytearray(raw)
                for path in (0,1,2):
                    self.read_scene(idx,path)
                    expected[3::4]=self.expected[idx] if path==2 else b"\xff"*size
                    check(self.pixels==expected,"incorrect_scene_pixels")
                    if path:
                        check(bytes(self.mask)==self.expected[idx],"incorrect_scene_mask")
            yield
        finally:
            lib.sky_scene_close()

    def read_scene(self,idx,path):
        result=self.lib.sky_scene_read(idx,path,self.pixel_ptr,self.mask if path else None)
        check(result==0,"scene_read_"+str(result))

    def read(self,path):
        check(self.frame<self.current,"no_successor")
        self.frame=self.current
        self.reads+=1
        self.read_scene(self.frame-1,path)
        return self.pixels

    def next(self):
        return self.read(0)

    def next_layout(self):
        path={"native_cpu":1,"d3d11_fused":2}.get(self.layout_path,0)
        raw=self.read(path)
        if path:
            try:
                mask=Image.frombytes("L",self.size,bytes(self.mask))
            finally:
                C.memset(self.mask,0,len(self.mask))
        else:
            # Both direct filters are channel-order invariant and ignore X.
            mask=Image.frombytes("L",self.size,self.device.run(*self.size,bytes(raw)))
        self.actual.append(mask)
        return raw,mask


def run(folder):
    check(sys.platform=="win32" and folder.is_absolute() and not str(folder).startswith("\\\\")
          and __debug__,"local_windows_folder_and_assertions_required")
    scene_path,load_path=(folder/name for name in ("layout_scene.dll","layout_load.dll"))
    check(scene_path.is_file() and load_path.is_file(),"missing_test_libraries")
    devices,found,_=graphics.discover(native_library(),"auto")
    entries={candidate.api:candidate for idx,candidate in found if idx==0}
    check(len(devices)==1 and "cuda" in entries and "d3d12" in entries,"single_cuda_dx_adapter_required")
    report=dict(method="skyuse-resident-search-v1",device=devices[0].name,synthetic=True,
                source="2x resident D3D11 BGRA8",reads_per_search=5,mask_reads_per_search=2,
                simulated_input=True,os_input=False,live_capture=False,selected=False,
                load_target_per_s={"cuda":120,"d3d11":120},results=[])
    routes=("native_cpu","d3d11_fused","cuda","d3d12")
    with ExitStack() as stack:
        activity=Activity()
        stack.callback(activity.close)
        for index,(size,cols,rows) in enumerate(SIZES):
            scene=Resident(cols,rows,size=size)
            scene.controls=cols*rows
            with scene.textures(scene_path):
                order=routes[2:]+routes[:2] if index else routes
                for loaded in (False,True):
                    with ExitStack() as phase:
                        counts=(phase.enter_context(background(load_path,entries["cuda"])) if loaded else {})
                        for route in (order[::-1] if loaded else order):
                            with ExitStack() as owner:
                                if route in ("cuda","d3d12"):
                                    scene.device=entries[route].create()
                                    owner.callback(scene.device.close)
                                report["results"].append(block(scene,route,activity,counts,61))
                                scene.device=None
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("folder",type=Path)
    print(json.dumps(run(parser.parse_args().folder),indent=2,allow_nan=False))
