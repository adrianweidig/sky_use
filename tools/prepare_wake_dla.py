"""Prepare the optional Windows ARM64 wake accelerator in an empty scratch area.

Run explicitly with isolated companion Python, the full NVIDIA SDK ZIP,
a directory with the matching NVIDIA CUDA libraries, and the public stock
embedding graph. No downloads, registration, installation or activation.
The generated files and the SDK must remain outside the repository.
"""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import sys
import zipfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.wake_dla_worker import FILES, SIZES, check, driver, verify_pack
from skydive_pipeline.wake_windows import EMBEDDING as ENCODER

ZIP_SHA256 = "662edd495c0f243495e9dfcb35d7827e27aaaff716c3034f23140c6e551d2bf4"
RELEASE = "11.5.0.63"
BUILD_FILES = {
    "nvdla_compiler.dll": "1195c01ad90ed9ea2230ac48105079d823703c73baa92391fe908048655d4470",
    "nvinfer_11.dll": "5b3a0a0c9b3a5e55d95553679f704247219ae91cb3294a3e08148b3dcc2d8236",
    "nvonnxparser_11.dll": "84c54fcec8ff7cff9459e9a214e9af767bd305326df6ebe9753d57ba80c01f3d",
    "nvinfer_plugin_11.dll": "c893802c8156ca09613280f0fffad13bda29b90d76a46be47435df97d859528c",
    "tensorrt/tensorrt.cp313-win_arm64.pyd": "b05cc773790d2d5295c02aa92b56d542749bf5663d282b9772bd47ad0467bbca",
    "tensorrt/__init__.py": "db6b20b18192155c24a0d6f49018233b622d1683c9cbee43240c88d8d6371983",
    "cudla.dll": "de5fdd33c63b66da37d1d74e6d8ceeec2df33a2fe6105674fb2b48393981e9ed",
    "cudart64_13.dll": "ba691fd784b94f0b49a4d1aa5def573278d25c5149e0e084c454fc998d2342b2"
}


def put(root, name, data, allowed):
    check(hashlib.sha256(data).hexdigest() == allowed[name], "unqualified file: " + name)
    with (root / name).open("xb") as file:
        file.write(data)


def stage(archive, cuda, compiler, pack):
    with archive.open("rb") as file:
        check(hashlib.file_digest(file, "sha256").hexdigest() == ZIP_SHA256, "wrong SDK ZIP")
        file.seek(0)
        prefix = f"TensorRT-{RELEASE}"
        with zipfile.ZipFile(file) as sdk:
            for dest, allowed, module in ((compiler, BUILD_FILES, "tensorrt"),
                                          (pack, FILES, "tensorrt_lean")):
                (dest / module).mkdir()
                wheel = f"{prefix}/python/{module}-{RELEASE}-cp313-none-win_arm64.whl"
                with zipfile.ZipFile(BytesIO(sdk.read(wheel))) as whl:
                    for name in allowed:
                        if name.endswith(".plan"):
                            continue
                        if name.startswith(module + "/"):
                            data = whl.read(name)
                        elif name in ("cudla.dll", "cudart64_13.dll"):
                            src = cuda / name
                            check(src.stat().st_size < 1_000_000, "wrong CUDA runtime")
                            data = src.read_bytes()
                        else:
                            data = sdk.read(f"{prefix}/bin/{name}")
                        put(dest, name, data, allowed)
                        del data


def build(trt, logger, data, frames):
    """Compile the fixed encoder over the union of overlapping windows.

    One output consumes 76 rows. All time padding is zero-width, the total
    stride of the three vertical pools is eight. Replacing the leading and
    trailing batch reshapes by one time axis avoids repeated convolutions.
    Only the exact stock graph with these properties is allowed.
    """
    check(frames in SIZES and hashlib.sha256(data).hexdigest() == ENCODER, "encoder mismatch")
    builder = trt.Builder(logger)
    source = builder.create_network(0)
    parser = trt.OnnxParser(source, logger)
    check(parser.parse(data) and source.num_layers == 66, "unexpected graph")
    config = builder.create_builder_config()
    config.default_device_type = trt.DeviceType.DLA
    config.set_flag(trt.BuilderFlag.VERSION_COMPATIBLE)
    config.set_flag(trt.BuilderFlag.EXCLUDE_LEAN_RUNTIME)
    config.DLA_core = 0
    config.clear_flag(trt.BuilderFlag.GPU_FALLBACK)
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED
    check(builder.num_DLA_cores == 1 and not config.get_flag(trt.BuilderFlag.GPU_FALLBACK),
          "no exclusive DLA")
    net = builder.create_network(0)
    weights = []

    def half(values):
        array = np.ascontiguousarray(values, dtype=np.float16)
        check(np.isfinite(array).all(), "invalid coefficient")
        weights.append(array)
        return array

    def add(layer):
        check(layer is not None, "unsupported layer")
        config.set_device_type(layer, trt.DeviceType.DLA)
        check(config.get_device_type(layer) == trt.DeviceType.DLA, "fallback")
        return layer.get_output(0)

    height = 76 + 8 * (frames - 1)
    inp = net.add_input("spectrum", trt.float32, (1, 1, height, 32))
    x = add(net.add_cast(inp, trt.float16))
    kind = trt.LayerType
    for i in range(1, source.num_layers - 1):
        layer = source.get_layer(i)
        if layer.type == kind.CONVOLUTION:
            layer.__class__ = trt.IConvolutionLayer
            check(layer.num_groups == 1 and tuple(layer.stride_nd) == (1, 1)
                  and tuple(layer.dilation_nd) == (1, 1)
                  and tuple(layer.pre_padding) == tuple(layer.post_padding)
                  and layer.pre_padding[0] == 0, "unexpected convolution")
            bias = layer.bias if layer.bias.size else np.zeros(layer.num_output_maps)
            op = net.add_convolution_nd(x, layer.num_output_maps, layer.kernel_size_nd,
                                        half(layer.kernel), half(bias))
            check(op is not None, "invalid convolution")
            op.padding_nd = layer.pre_padding
            x = add(op)
        elif layer.type == kind.ACTIVATION:
            layer.__class__ = trt.IActivationLayer
            check(layer.type == trt.ActivationType.LEAKY_RELU, "unexpected activation")
            op = net.add_activation(x, layer.type)
            op.alpha = layer.alpha
            x = add(op)
        elif layer.type == kind.CONSTANT:
            layer.__class__ = trt.IConstantLayer
            check(layer.weights.size == 1 and abs(float(layer.weights[0]) + .4) < 1e-6,
                  "unexpected floor")
            low = add(net.add_constant((1, 1, 1, 1), half(layer.weights)))
            high = add(net.add_constant((1, 1, 1, 1), half(-layer.weights)))
        elif layer.type == kind.ELEMENTWISE:
            layer.__class__ = trt.IElementWiseLayer
            check(layer.op == trt.ElementWiseOperation.MAX, "unexpected operation")
            # This DLA rejects elementwise MAX. max(x,-a) = ReLU(x+a)-a.
            x = add(net.add_elementwise(x, high, trt.ElementWiseOperation.SUM))
            x = add(net.add_activation(x, trt.ActivationType.RELU))
            x = add(net.add_elementwise(x, low, trt.ElementWiseOperation.SUM))
        elif layer.type == kind.POOLING:
            layer.__class__ = trt.IPoolingLayer
            check(tuple(layer.pre_padding) == tuple(layer.post_padding) == (0, 0)
                  and layer.type == trt.PoolingType.MAX, "unexpected pooling")
            op = net.add_pooling_nd(x, layer.type, layer.window_size_nd)
            op.stride_nd = layer.stride_nd
            x = add(op)
        else:
            raise ValueError("unsupported operation")
    check(tuple(x.shape) == (1, 96, frames, 1), "unexpected embedding shape")
    result = add(net.add_cast(x, trt.float32))
    result.name = "vector"
    net.mark_output(result)
    for tensor in (inp, result):
        tensor.allowed_formats = 1 << int(trt.TensorFormat.LINEAR)
    plan = builder.build_serialized_network(net, config)
    check(plan is not None, "DLA compilation failed")
    plan = bytes(plan)
    check(hashlib.sha256(plan).hexdigest() == FILES[f"wake-{frames}.plan"], "unqualified plan")
    runtime = trt.Runtime(logger)
    runtime.DLA_core = 0
    check(runtime.num_DLA_cores == 1 and runtime.DLA_core == 0, "wrong core")
    engine = runtime.deserialize_cuda_engine(plan)
    check(engine is not None and engine.num_io_tensors == 2, "no engine")
    inspector = engine.create_engine_inspector()
    layers = json.loads(inspector.get_engine_information(trt.LayerInformationFormat.JSON))["Layers"]
    check(len(layers) == engine.num_layers == 1 and all(l["LayerType"] == "DLA" for l in layers),
          "non-DLA computation")
    for name in ("spectrum", "vector"):
        check(engine.get_tensor_format(name) == trt.TensorFormat.LINEAR
              and engine.get_tensor_dtype(name) == trt.float32, "unexpected format")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("archive", "cuda", "embedding", "scratch"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    check(sys.platform == "win32" and platform.machine().lower() == "arm64"
          and sys.version_info[:2] == (3, 13) and sys.flags.isolated
          and sys.dont_write_bytecode, "use isolated Windows ARM64 Python 3.13 with -I -B")
    for path in vars(args).values():
        check(path.is_absolute() and not str(path).startswith("\\\\")
              and path.resolve() == path, "use absolute local paths")
    check(not args.scratch.is_relative_to(Path(__file__).resolve().parents[1]),
          "use a fresh directory outside the project")
    check(args.embedding.stat().st_size == 1326578, "wrong encoder")
    data = args.embedding.read_bytes()
    check(hashlib.sha256(data).hexdigest() == ENCODER, "wrong encoder")
    args.scratch.mkdir()
    compiler, pack = args.scratch / "compiler", args.scratch / "wake-dla-1"
    compiler.mkdir()
    pack.mkdir()
    stage(args.archive, args.cuda, compiler, pack)
    system = Path(os.environ["SystemRoot"]) / "System32"
    os.environ.update(PATH=os.pathsep.join(map(str, (compiler, system))), CUDA_CACHE_DISABLE="1",
                      TRT_LOG_FOUND_DLLS="0")
    os.chdir(system)
    with os.add_dll_directory(str(compiler)):
        sys.path.insert(0, str(compiler))
        try:
            import tensorrt as trt
        finally:
            sys.path.pop(0)
        check(Path(trt.__file__).resolve() == compiler / "tensorrt/__init__.py"
              and trt.__version__ == RELEASE, "unexpected compiler")
        with driver():
            logger = trt.Logger(trt.Logger.ERROR)
            for frames in SIZES:
                plan = build(trt, logger, data, frames)
                put(pack, f"wake-{frames}.plan", plan, FILES)
    verify_pack(pack)
    print(json.dumps(dict(tensorrt=RELEASE, compiled=list(SIZES), gpu_fallback=False,
                          layers=["DLA"], enabled=False, files=FILES), indent=2))


if __name__ == "__main__":
    main()
