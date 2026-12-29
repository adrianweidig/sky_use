"""Neutral images, anonymous synthetic adapters, no live devices."""
import hashlib
import io
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from skydive_pipeline import gpu_devices as devices, graphics as g, image_compute as compute
from skydive_pipeline import gpu_cuda, gpu_vulkan, edge_spirv
from skyuse_companion import command


def dev(name,vendor,key):
    return devices.Device(name,vendor,key.to_bytes(8,"little"))


def choice(api,gpu=None,create=lambda:None):
    return devices.Candidate(api,gpu,create)


def timing(api,duration,tail=None,verified=True,size=(1280,900)):
    return dict(api=api,verified=verified,timings=[dict(size=size,median_ms=duration,
                                                       p95_ms=duration if tail is None else tail)])


class Adapters(unittest.TestCase):
    def test_routing_is_not_a_vendor_table(self):
        for api in ("d3d12","vulkan","cuda"):
            rows = [timing("native_cpu",1),timing(api,.51)]
            self.assertEqual(g.decision(rows,"auto",0),1)
            self.assertEqual(g.decision(rows,"cpu",0),0)
            rows[1] = timing(api,.9)
            self.assertEqual(g.decision(rows,"auto",0),0)
            self.assertEqual(g.decision(rows,api,0),1)
            rows[1]["verified"]=False
            self.assertEqual(g.decision(rows,api,0),0)

    def test_tail_risk_and_small_crops_keep_cpu(self):
        rows = [timing("native_cpu",1,1.3)]
        for gpu in (timing("cuda",.2,3),timing("vulkan",.2,size=(128,64)),
                    timing("vulkan",float("nan")),timing("d3d12",.1,verified=False)):
            self.assertEqual(g.decision(rows+[gpu],"auto",0),0)
        self.assertEqual(g.decision(rows+[timing("cuda",.3),timing("d3d12",.1)],"auto",0),2)

    def test_two_identically_named_cards_in_opposite_order(self):
        a,b = dev("Adapter",0x10DE,1001),dev("Adapter",0x10DE,2002)
        npu = dev("Auxiliary",0x10DE,3003)
        with patch.object(sys,"platform","win32"), patch.object(g,"dxgi",return_value=[(a,None),(b,None)]), \
                patch.object(gpu_vulkan,"candidates",return_value=[choice("vulkan",b),choice("vulkan",a)]), \
                patch.object(gpu_cuda,"candidates",return_value=[choice("cuda",npu),choice("cuda",b)]):
            found,rows,skipped = g.discover(None,"auto")
        self.assertEqual(found,[a,b])
        self.assertEqual([(i,c.api) for i,c in rows],[(1,"vulkan"),(0,"vulkan"),(1,"cuda")])
        self.assertEqual(skipped["cuda"],"unmatched_device")
        self.assertEqual(set(a.summary()),{"vendor","name"})
        self.assertNotIn("luid",repr(a))

    def test_integrated_mixed_and_unknown_hardware(self):
        for vendor in (0x8086,0x1002,0x5143,0x13b5,0xffff):
            gpu = dev("Test",vendor,12)
            dx = choice("d3d12",gpu)
            with patch.object(sys,"platform","win32"), patch.object(g,"dxgi",return_value=[(gpu,dx)]), \
                    patch.object(gpu_vulkan,"candidates",return_value=[choice("vulkan",gpu)]), \
                    patch.object(gpu_cuda,"candidates") as cuda:
                found,rows,_=g.discover(None,"auto")
            self.assertEqual(found,[gpu])
            self.assertEqual([c.api for _,c in rows],["d3d12","vulkan"])
            cuda.assert_not_called()

    def test_no_windows_device_no_driver_initialization(self):
        with patch.object(sys,"platform","win32"), patch.object(g,"dxgi",return_value=[]), \
                patch.object(gpu_vulkan,"candidates") as vulkan,patch.object(gpu_cuda,"candidates") as cuda:
            self.assertEqual(g.discover(None,"auto")[1],[])
            self.assertEqual(g.discover(None,"cpu"),([],[],{}))
            vulkan.assert_not_called()
            cuda.assert_not_called()

    def test_portable_and_failed_runtime(self):
        with patch.object(sys,"platform","linux"), \
                patch.object(gpu_vulkan,"candidates",return_value=[choice("vulkan",dev("Local",0x1002,0))]), \
                patch.object(gpu_cuda,"candidates",side_effect=OSError("private path")):
            hardware,entries,skipped = g.discover(None,"auto")
        self.assertEqual(len(hardware),1)
        self.assertEqual(entries[0][1].api,"vulkan")
        self.assertEqual(skipped,{"cuda":"runtime_unavailable"})
        with patch.object(sys,"platform","darwin"), \
                patch("skydive_pipeline.gpu_metal.candidates",side_effect=ImportError("optional")):
            self.assertEqual(g.discover(None,"auto")[1],[])
            with patch("skydive_pipeline.motion.library",side_effect=OSError("optional")) as lib:
                self.assertIsNone(devices.native_library())
                lib.assert_called_once_with("features.dll")

    def test_native_architecture_uses_its_packaged_library(self):
        stub=type("Fixture",(),{"sky_edges_apply":True})()
        for system,file in [("win32","stream-31.dll"),("darwin","features.dll"),("linux","features.dll")]:
            with patch.object(sys,"platform",system),patch("skydive_pipeline.motion.library",return_value=stub) as lib:
                self.assertIs(devices.native_library(),stub)
                lib.assert_called_once_with(file)

    def test_no_unrecognized_override_activates_a_driver(self):
        with patch.dict("os.environ",{"SKYUSE_COMPUTE":"unrecognized"}):
            self.assertEqual(compute.Router().mode,"cpu")
        self.assertRaises(ValueError,g.discover,None,"unrecognized")

    def test_generated_shader_tracks_source(self):
        source=(ROOT/"scripts/edge_mask.hlsl").read_text(encoding="utf-8").encode()
        self.assertEqual(hashlib.sha256(source).hexdigest(),edge_spirv.SOURCE_SHA256)
        self.assertEqual(edge_spirv.SPIRV[:4],bytes.fromhex("03022307"))
        self.assertEqual(len(edge_spirv.SPIRV)%4,0)

    def test_cli_has_no_model_or_screen_dependency(self):
        result = g.Calibration(dict(method="fixture",synthetic=True),[],[])
        with patch.object(g,"native_library",return_value=None), \
                patch.object(g,"calibrate",return_value=result) as benchmark,redirect_stdout(io.StringIO()) as out:
            self.assertEqual(command(ROOT,"benchmark",["--graphics","--json","--backend","cpu"]),0)
            benchmark.assert_called_once_with(None,"cpu")
            self.assertEqual(json.loads(out.getvalue()),result.report)


class SimulatedGPU(devices.Backend):
    def __init__(self,fail=None):
        super().__init__()
        self.fail=fail
        self.ran=threading.Event()
        self.released=threading.Event()
        self.block=threading.Event()

    def run(self,w,h,pixels):
        self.check(w,h,pixels)
        if (w,h)==(256,48):
            self.ran.set()
            if self.fail=="driver":
                raise OSError("private path")
            if self.fail=="stall":
                self.block.wait(1)
            if self.fail=="length":
                return b""
        image=Image.frombytes("RGB",(w,h),pixels,"raw","RGBX")
        return g.reference(image).tobytes()

    def close(self):
        super().close()
        self.released.set()


class Routing(unittest.TestCase):
    def setUp(self):
        self.image = g.fixture(256,48)[0]
        self.expected = g.reference(self.image).tobytes()
        no_device=patch.object(compute,"native_library",return_value=None)
        no_device.start()
        self.addCleanup(no_device.stop)

    def test_buffer_contract_and_closed_backend(self):
        gpu = SimulatedGPU()
        for data in [(0,1,b""),(16385,1,b""),(True,1,b"xxxx"),(1,1,bytearray(4)),(1,1,b"")]:
            with self.assertRaises(ValueError):
                gpu.run(*data)
        gpu.close()
        self.assertRaises(devices.Unavailable,gpu.run,1,1,b"xxxx")

    def test_read_only_picture_returns_outline_and_layout_without_capture(self):
        from skydive_pipeline.local_interop import Picture
        from PIL import ImageDraw
        frame=Image.new("RGB",(276,124),(23,34,40))
        ImageDraw.Draw(frame).rectangle((27,17,75,55),fill="white")
        body=io.BytesIO()
        frame.save(body,format="JPEG",quality=95)
        picture=Picture(3,232,frame.size,body.getvalue())
        self.assertEqual(picture.outline().mode,"L")
        boxes=picture.layout()
        self.assertEqual(len(boxes),1)
        self.assertTrue(boxes[0][0]<50<boxes[0][2])
        broken=Picture(3,232,(10,20),body.getvalue())
        self.assertRaises(ValueError,broken.outline)
        self.assertRaises(ValueError,broken.layout)

    def test_exact_rgb_first_row_and_equal_luminance(self):
        image = Image.new("RGB",(16,16),(255,0,0))
        image.putpixel((7,7),(0,130,0))
        r=compute.Router("cpu")
        out = r.edges(image)
        self.assertEqual(out.getpixel((7,7)),255)
        self.assertEqual(out.getpixel((8,7)),255)
        self.assertEqual(out.getpixel((7,8)),255)
        self.assertEqual(out.histogram()[255],3)
        self.assertEqual(r.status()["last"],"pillow")

    def test_incorrect_kernel_is_not_selected(self):
        class Bad(SimulatedGPU):
            def run(self,w,h,pixels):
                return bytes([255])*(w*h)
        measured = g.measure(0,choice("vulkan",create=Bad),[],1)
        self.assertFalse(measured["verified"])
        self.assertEqual(measured["reason"],"incorrect_pixels")

    def test_on_battery_quiet_and_cpu_mode_never_launch(self):
        for mode in ("auto","cpu"):
            r=compute.Router(mode)
            with patch.object(compute,"_on_battery",return_value=True),patch.object(g,"calibrate") as cal:
                for _ in range(10):
                    r._plan(640*640,None)
                cal.assert_not_called()
                self.assertIsNone(r.worker)
            r.close()

    def _trial(self, failure):
        opened=[]
        def create():
            backend = SimulatedGPU(failure)
            opened.append(backend)
            return backend
        candidate=choice("vulkan",create=create)
        calibrated=g.Calibration({},[(None,candidate)],[0,0])
        r=compute.Router("vulkan")
        self.addCleanup(r.close)
        with patch.object(g,"calibrate",return_value=calibrated):
            self.assertEqual(r.edges(self.image).tobytes(),self.expected)
            deadline=time.monotonic()+2
            while r.status()["state"]=="checking" and time.monotonic()<deadline:
                time.sleep(.002)
            self.assertEqual(r.status()["state"],"ready")
            gpu=opened[0]
            self.assertEqual(r.edges(self.image).tobytes(),self.expected)
            self.assertTrue(gpu.ran.is_set())
            self.assertEqual(r.status()["last"],"pillow" if failure else "vulkan")
            self.assertNotEqual(gpu._owner,threading.get_ident())
            gpu.block.set()
            r.close()
            self.assertTrue(gpu.released.wait(1))
            self.assertEqual(r.state,"cpu")

    def test_worker_returns_exact_result_and_releases(self):
        self._trial(None)

    def test_driver_fault_or_wrong_length_recomputes_on_cpu(self):
        for failure in ("driver","length"):
            with self.subTest(failure=failure):
                self._trial(failure)

    def test_driver_stall_is_bounded(self):
        self._trial("stall")
