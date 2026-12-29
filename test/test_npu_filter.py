"""NPU eligibility and assignment checks. No real device, runtime or network."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import npu
try:
    from skydive_pipeline import npu_filter as f
except ImportError as exc:
    if exc.name!="numpy":
        raise
    f=None


def target(name,kind=2,index=3):
    return Record(ep_name=name,device=Record(type=kind,vendor_id=2,device_id=index))


def assignment(device):
    graph=Record(ep_name=device.ep_name,
                 get_nodes=lambda:[Record(name=n) for n in ("contrast","threshold","score")])
    session=Mock()
    session.get_provider_graph_assignment_info.return_value=[graph]
    session.get_input_epdevices.return_value=[device]
    return session


@unittest.skipIf(f is None,"local NumPy is optional")
class ProviderTests(unittest.TestCase):
    def test_graph_uses_all_three_labels_on_same_physical_device(self):
        device=target("LocalNpu")
        session=assignment(device)
        self.assertEqual(f._assigned(session,device),3)
        for bad in (target("LocalNpu",1),target("LocalNpu",2,4),target("Other")):
            session.get_input_epdevices.return_value=[bad]
            with self.assertRaisesRegex(f.Unavailable,"other_device"):
                f._assigned(session,device)
        for bad in ([],[Record(ep_name="CPUExecutionProvider",get_nodes=lambda:[1])],
                    [Record(ep_name=device.ep_name,get_nodes=lambda:[])],
                    [Record(ep_name=device.ep_name,get_nodes=lambda:[Record(name="contrast")])]):
            session=assignment(device)
            session.get_provider_graph_assignment_info.return_value=bad
            with self.assertRaises(f.Unavailable):
                f._assigned(session,device)

    def test_no_cpu_fallback_or_silent_provider_change(self):
        device=target("LocalNpu")
        rt=Mock()
        rt.OrtHardwareDeviceType=Record(CPU=0,GPU=1,NPU=2)
        session=assignment(device)
        rt.InferenceSession.return_value=session
        session.run.return_value=[f.np.zeros((1,1,192,320),dtype=f.np.float32)]
        image=f.Image.new("RGB",(320,192))
        row=f._evaluate(rt,device,image.size,[image],[bytes(192*320)])
        options=rt.SessionOptions.return_value
        options.add_provider_for_devices.assert_called_once_with([device],{})
        options.add_session_config_entry.assert_any_call("session.disable_cpu_ep_fallback","1")
        self.assertFalse(rt.InferenceSession.call_args.kwargs["enable_fallback"])
        session.disable_fallback.assert_called_once()
        self.assertTrue(row["verified"])
        for bad in (target("CPUExecutionProvider"),target("Gpu",1)):
            with self.assertRaisesRegex(f.Unavailable,"unsupported_device"):
                f._evaluate(rt,bad,image.size,[image],[])
        session.get_provider_graph_assignment_info.return_value=[]
        with self.assertRaises(f.Unavailable):
            f._evaluate(rt,device,image.size,[image],[])

    def test_an_intermittent_wrong_pixel_rejects_all_timings(self):
        image=f.Image.new("L",(4,3))
        bad=image.copy()
        bad.putpixel((0,2),255)
        run=Mock(side_effect=[image,image,bad])
        with self.assertRaisesRegex(f.Unavailable,"unstable_pixels"):
            f.benchmark([image],[image.tobytes()],run,3)
        with self.assertRaises(f.Unavailable):
            f.onnx_graph((0,0))


@unittest.skipIf(f is None,"local NumPy is optional")
class IsolatedTensorTests(unittest.TestCase):
    """Test stream ordering and failure cleanup without claiming hardware execution."""
    def fixture(self,w=4,h=3):
        trt=Record(float32="float32",TensorIOMode=Record(INPUT="input",OUTPUT="output"),
                   TensorLocation=Record(DEVICE="device"),TensorFormat=Record(LINEAR="linear"))
        engine=Mock(num_io_tensors=2)
        context=engine.create_execution_context.return_value
        engine.get_tensor_name.side_effect=("score","screen").__getitem__
        engine.get_tensor_mode.side_effect={"screen":"input","score":"output"}.__getitem__
        engine.is_shape_inference_io.return_value=False
        engine.get_tensor_location.return_value="device"
        channels={"screen":3,"score":1}
        for obj in (engine,context):
            obj.get_tensor_shape.side_effect=lambda name:(1,channels[name],h,w)
        engine.get_tensor_dtype.return_value="float32"
        engine.get_tensor_format.return_value="linear"
        engine.get_tensor_vectorized_dim.return_value=-1
        engine.get_tensor_components_per_element.return_value=1
        engine.get_tensor_bytes_per_component.return_value=4
        context.get_tensor_strides.side_effect=lambda name:(channels[name]*w*h,w*h,w,1)
        context.get_max_output_size.return_value=w*h*4
        addresses={}
        context.set_tensor_address.side_effect=lambda name,addr:addresses.update({name:addr}) or True
        context.get_tensor_address.side_effect=addresses.__getitem__
        return trt,engine,context

    def test_fp32_vector_metadata_must_be_consistent(self):
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        trt,engine,context=self.fixture()
        for count,width in ((-1,-1),(-1,4),(1,-1),(16,2)):
            engine.get_tensor_components_per_element.return_value=count
            engine.get_tensor_bytes_per_component.return_value=width
            if (count,width)==(-1,-1):
                result=bench.linear_io(trt,engine,context,4,3)
                self.assertEqual(result["score"]["bytes"],4*3*4)
            else:
                with self.assertRaises(f.Unavailable):
                    bench.linear_io(trt,engine,context,4,3)
        context.set_tensor_address.assert_not_called()

    def test_chw16_binds_full_vectors_and_no_missing_metadata(self):
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        trt,engine,context=self.fixture()
        trt.float16="half"
        trt.TensorFormat.CHW16="packed"
        engine.get_tensor_dtype.return_value="half"
        engine.get_tensor_format.return_value="packed"
        engine.get_tensor_vectorized_dim.return_value=1
        engine.get_tensor_components_per_element.return_value=16
        engine.get_tensor_bytes_per_component.return_value=2
        context.get_tensor_strides.side_effect=lambda name:(12,12,4,1)
        context.get_max_output_size.return_value=12*32
        result=bench.tensor_io(trt,engine,context,4,3,packed=True)
        for name in ("screen","score"):
            self.assertEqual(result[name]["bytes"],12*32)
        for bad in (12*2,12*6,12*32+2):
            context.get_max_output_size.return_value=bad
            with self.assertRaises(f.Unavailable):
                bench.tensor_io(trt,engine,context,4,3,packed=True)
        context.get_max_output_size.return_value=12*32
        engine.get_tensor_components_per_element.return_value=-1
        engine.get_tensor_bytes_per_component.return_value=-1
        with self.assertRaises(f.Unavailable):
            bench.tensor_io(trt,engine,context,4,3,packed=True)

    def test_linear_fp32_device_sizes_before_binding(self):
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        for w,h,input_bytes,output_bytes in ((320,192,737280,245760),(640,384,2949120,983040),
                                            (1024,640,7864320,2621440)):
            with self.subTest(size=(w,h)):
                trt,engine,context=self.fixture(w,h)
                io=bench.linear_io(trt,engine,context,w,h)
                self.assertEqual(io["screen"]["bytes"],input_bytes)
                self.assertEqual(io["score"]["bytes"],output_bytes)
                self.assertEqual(io["screen"]["strides_elements"],(3*w*h,w*h,w,1))
                context.set_tensor_address.assert_not_called()

    def test_bad_metadata_stops_before_device_allocation_or_binding(self):
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        for which,method,bad,reason in (
                ("engine","get_tensor_mode","none","wrong_tensor_binding"),
                ("engine","get_tensor_location","host","wrong_tensor_binding"),
                ("engine","is_shape_inference_io",True,"wrong_tensor_binding"),
                ("engine","get_tensor_dtype","float16","unsupported_tensor_layout"),
                ("engine","get_tensor_format","CHW16","unsupported_tensor_layout"),
                ("engine","get_tensor_format","DLA_LINEAR","unsupported_tensor_layout"),
                ("engine","get_tensor_vectorized_dim",1,"unsupported_tensor_layout"),
                ("engine","get_tensor_shape",(1,1,-1,4),"wrong_tensor_shape"),
                ("context","get_tensor_shape",(1,2,3,4),"wrong_tensor_shape"),
                ("context","get_tensor_strides",(24,24,8,1),"noncontiguous_tensor"),
                ("engine","get_tensor_components_per_element",16,"wrong_element_size"),
                ("engine","get_tensor_bytes_per_component",2,"wrong_element_size"),
                ("context","get_max_output_size",47,"unexpected_output_bound"),
                ("context","get_max_output_size",64,"unexpected_output_bound")):
            for name in (("score",) if method=="get_max_output_size" else ("screen","score")):
                with self.subTest(tensor=name,method=method,bad=bad):
                    trt,engine,context=self.fixture()
                    obj=engine if which=="engine" else context
                    good=getattr(obj,method)
                    setattr(obj,method,lambda t:bad if t==name else good(t))
                    call=Mock()
                    with patch.object(bench,"trial_logger"),patch.object(bench,"build",return_value=(None,engine)):
                        with self.assertRaisesRegex(f.Unavailable,reason):
                            with bench.tensor_filter(call,trt,(4,3),"dla",{}):
                                self.fail("unexpected execution")
                    call.assert_not_called()
                    context.set_tensor_address.assert_not_called()

    def test_invalid_upload_rejected_and_bound_addresses_checked(self):
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        for fault in ("misalignment","readback","dtype","shape","strides"):
            with self.subTest(fault=fault):
                trt,engine,context=self.fixture()
                calls=[]
                def call(name,*types):
                    def invoke(*args):
                        calls.append(name)
                        if name=="StreamCreate":args[0]._obj.value=11
                        if name=="MemAlloc_v2":
                            args[0]._obj.value=256 if args[1]==144 else (513 if fault=="misalignment" else 512)
                    return invoke
                if fault=="readback":
                    context.get_tensor_address.side_effect=lambda name:0
                bad=f.np.zeros((1,3,3,4),dtype=f.np.float32)
                if fault=="dtype":bad=bad.astype(f.np.float16)
                if fault=="shape":bad=bad.reshape(1,1,9,4)
                if fault=="strides":bad=bad[:,:,:,::-1]
                reason={"misalignment":"misaligned_tensor_buffer","readback":"tensor_bind_failed"}.get(
                    fault,"wrong_host_tensor")
                with patch.object(bench,"trial_logger"),patch.object(bench,"build",return_value=(None,engine)), \
                        patch.object(bench,"planar",return_value=bad):
                    with self.assertRaisesRegex(f.Unavailable,reason):
                        with bench.tensor_filter(call,trt,(4,3),"dla",{}) as (execute,_,_):
                            execute(f.Image.new("RGB",(4,3)))
                if fault=="misalignment":context.set_tensor_address.assert_not_called()
                self.assertNotIn("MemcpyHtoD_v2",calls)
                self.assertEqual(calls.count("MemFree_v2"),2)
                context.execute_async_v3.assert_not_called()

    def test_transfer_order_and_cleanup_on_invalid_score(self):
        import ctypes as c
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        events=[]
        def call(name,*types):
            def invoke(*args):
                if name=="StreamCreate":
                    args[0]._obj.value=11
                elif name=="MemAlloc_v2":
                    args[0]._obj.value=256 if args[1]==144 else 512
                elif name=="StreamSynchronize":
                    events.append("copy_ready" if args[0] is None else "compute_ready")
                elif name=="MemcpyDtoH_v2":
                    events.append("download")
                    c.memset(args[0],255,args[2]) # all FP32 NaNs
                else:
                    events.append(name)
            return invoke
        trt,engine,context=self.fixture()
        context.execute_async_v3.side_effect=lambda stream:events.append("execute") or True
        image=f.Image.new("RGB",(4,3))
        with patch.object(bench,"trial_logger"),patch.object(bench,"build",return_value=(None,engine)):
            with self.assertRaisesRegex(f.Unavailable,"nonfinite_output"):
                with bench.tensor_filter(call,trt,image.size,"dla",{}) as (execute,_,_):
                    execute(image)
        self.assertEqual(events,["MemcpyHtoD_v2","copy_ready","execute","compute_ready","download",
                                 "compute_ready","MemFree_v2","MemFree_v2","StreamDestroy_v2"])

    def test_compiler_unavailable_skips_other_sizes_without_claiming_success(self):
        from contextlib import nullcontext
        with patch.object(sys,"path",[str(Path(__file__).parent),*sys.path]):
            import benchmark_dla as bench
        def call(*args):
            return lambda out,attr,ordinal:setattr(out._obj,"value",12 if attr==75 else 1)
        def reject(call,trt,size,device,evidence):
            evidence["compiler"]="unavailable"
            raise f.Unavailable("build_rejected")
        with patch.object(bench,"private_context",return_value=nullcontext(call)), \
                patch.object(bench,"tensor_trial",side_effect=reject) as attempt, \
                patch.object(bench.platform,"machine",return_value="ARM64"), \
                patch.object(sys,"platform","win32"),patch.dict(sys.modules,{"tensorrt":Record(__version__="fixture")}):
            report=bench.tensor_report()
        self.assertEqual(attempt.call_count,1)
        self.assertFalse(report["dla_inference_verified"] or report["selected"])
        self.assertEqual([r.get("skipped",False) for r in report["results"]],[False,True,True])
        self.assertTrue(all(r["reason"]=="dla_compiler_unavailable" for r in report["results"]))


class OptionalTests(unittest.TestCase):
    def test_ordinary_probe_does_not_run_graph(self):
        with patch.object(npu,"verify") as verify, patch.object(npu,"native_library",return_value=None), \
                patch.object(sys,"stdout",new_callable=io.StringIO) as stdout:
            self.assertEqual(npu.cli(["--json"]),0)
            self.assertFalse(json.loads(stdout.getvalue())["inference_executed"])
            verify.assert_not_called()

    def test_no_runtime_is_a_diagnostic(self):
        with patch.dict(sys.modules,{"onnxruntime":None}):
            self.assertEqual(npu.verify(None)["reason"],"optional_onnxruntime_or_numpy_missing")

    def test_verified_cpu_is_not_a_verified_npu(self):
        fake=dict(npu_verified=False,results=[dict(ort_cpu={"verified":True},npu=[])])
        with patch.object(npu,"verify",return_value=fake), patch.object(npu,"native_library",return_value=None), \
                patch.object(sys,"stdout",new_callable=io.StringIO) as stdout:
            self.assertEqual(npu.cli(["--verify","--json"]),0)
            report=json.loads(stdout.getvalue())
            self.assertTrue(report["inference_executed"])
            self.assertFalse(report["npu_inference_verified"])
            self.assertFalse(report["selected"])
