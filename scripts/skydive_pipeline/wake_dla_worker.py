"""Optional offline accelerator for one verified, bundled acoustic encoder.

Private to a single voice process. Only fixed-size log-mel features and
embedding vectors cross anonymous pipes. No microphone, speaker, network or wake
decision. Only two exact, independently inspected plans are accepted. A failure closes the pipes and leaves CPU in use.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import ctypes as C
import hashlib
import os
from pathlib import Path
import platform
import sys

import numpy as np


# A plan is executable code. Accept only the exact bytes inspected with
# the full SDK, including their graph and I/O format. A local configuration
# file, a tool argument or a caller cannot supply a path or a digest.
FILES = {
    "nvinfer_lean_11.dll": "dffde6dd5269cf856ccf35c6abd829268172d3ed60f8d32e71f3659408c44883",
    "cudla.dll": "de5fdd33c63b66da37d1d74e6d8ceeec2df33a2fe6105674fb2b48393981e9ed",
    "tensorrt_lean/tensorrt_lean.cp313-win_arm64.pyd": "a9ebc793cf6086ca4a39eca5ef6c275639e5f28fced72c35fd3e374f0aba2bc8",
    "tensorrt_lean/__init__.py": "4eaeb959bccc7f18e3edca90977f0526fef67df8a649249a7baf8673f16f2aae",
    "wake-48.plan": "9e91947645c7d9cb8ed7cba6b0c8dffe86bd61b6fd9b82a33eedd8ec0fdb32d1",
    "wake-72.plan": "6e5a8b46b413d04035a918d1f6f7f38e8e533385d63cf74418b67f8b5fa323ee",
}
SIZES = (48, 72)


def check(valid, error):
    if not valid:
        raise ValueError(error)


def checked_file(root, relative):
    path = root / relative
    check(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1,
          "not a regular local file")
    return path


def verify_pack(root):
    check(root.is_absolute() and not str(root).startswith("\\\\")
          and root.resolve(strict=True) == root, "untrusted directory")
    for folder in (root, root / "tensorrt_lean"):
        check(folder.resolve(strict=True) == folder and folder.is_dir(), "unexpected path")
        for file in folder.iterdir():
            check(file.relative_to(root).as_posix() in (*FILES, "tensorrt_lean", "qualified.json"),
                  "unexpected file in runtime")
    for relative, expected in FILES.items():
        path = checked_file(root, relative)
        check(path.stat().st_size <= 32 * 1024 * 1024, "oversize file")
        with path.open("rb") as file:
            check(hashlib.file_digest(file, "sha256").hexdigest() == expected, "pack mismatch")


@contextmanager
def libraries(root):
    check(sys.platform == "win32" and platform.machine().lower() == "arm64"
          and sys.version_info[:2] == (3, 13) and sys.flags.isolated
          and sys.dont_write_bytecode, "unsupported worker")
    verify_pack(root)
    system = Path(os.environ["SystemRoot"]) / "System32"
    os.environ.update(PATH=os.pathsep.join(map(str, (root, system))), CUDA_CACHE_DISABLE="1",
                      TRT_LOG_FOUND_DLLS="0")
    os.chdir(system)
    with os.add_dll_directory(str(root)):
        # Restrict native lookups to this directory and the Windows driver.
        cudla = C.WinDLL(str(root / "cudla.dll"), winmode=0x900)
        lean = C.WinDLL(str(root / "nvinfer_lean_11.dll"), winmode=0x900)
        sys.path.insert(0, str(root))
        try:
            import tensorrt_lean as trt
        finally:
            sys.path.pop(0)
        check(Path(trt.__file__).resolve() == root / "tensorrt_lean/__init__.py"
              and trt.__version__ == "11.5.0.63", "unexpected TensorRT")
        yield trt
        del lean, cudla


@contextmanager
def driver():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from skydive_pipeline.gpu_cuda import _call
    finally:
        sys.path.pop(0)
    dll = C.WinDLL("nvcuda.dll", winmode=0x800)
    def call(name, *args):
        return _call(dll, name, *args)
    p, i, u = C.c_void_p, C.c_int, C.c_uint
    call("Init", u)(0)
    context, count, device = p(), i(), i()
    call("CtxGetCurrent", p)(C.byref(context))
    call("DeviceGetCount", p)(C.byref(count))
    check(not context.value and count.value == 1, "ambiguous adapter")
    call("DeviceGet", p, i)(C.byref(device), 0)
    attr = call("DeviceGetAttribute", p, i, i)
    capability = []
    for key in (75, 76):
        value = i()
        attr(C.byref(value), key, device)
        capability.append(value.value)
    check(capability == [12, 1], "unqualified adapter")
    destroy = call("CtxDestroy_v2", p)
    call("CtxCreate_v2", p, u, i)(C.byref(context), 4, device)
    try:
        yield call
    finally:
        destroy(context)


def load_engine(trt, logger, root, frames):
    check(frames in SIZES, "unexpected size")
    name = f"wake-{frames}.plan"
    path = checked_file(root, name)
    check(path.stat().st_size < 5_000_000, "oversize plan")
    plan = path.read_bytes()
    check(hashlib.sha256(plan).hexdigest() == FILES[name], "unapproved plan")
    runtime = trt.Runtime(logger)
    runtime.DLA_core = 0
    check(runtime.num_DLA_cores == 1 and runtime.DLA_core == 0
          and not runtime.engine_host_code_allowed, "wrong execution mode")
    engine = runtime.deserialize_cuda_engine(plan)
    # The lean Python library lacks the full inspector. The approved digests
    # are from an offline inspection of one DLA layer, with GPU fallback off.
    check(engine is not None and engine.num_layers == 1 and engine.num_io_tensors == 2,
          "unexpected engine")
    return runtime, engine


@contextmanager
def encoder(call, trt, logger, root, frames):
    runtime, engine = load_engine(trt, logger, root, frames)
    ctx = engine.create_execution_context()
    check(ctx is not None, "no execution context")
    height = 76 + 8 * (frames - 1)
    output = np.empty((1, 96, frames, 1), np.float32)
    ptr, address, size = C.c_void_p, C.c_uint64, C.c_size_t
    stream = ptr()
    alloc = call("MemAlloc_v2", ptr, size)
    free = call("MemFree_v2", address)
    stop = call("StreamDestroy_v2", ptr)
    wait = call("StreamSynchronize", ptr)
    up = call("MemcpyHtoD_v2", address, ptr, size)
    down = call("MemcpyDtoH_v2", ptr, address, size)
    zero = call("MemsetD8_v2", address, C.c_ubyte, size)
    with ExitStack() as stack:
        call("StreamCreate", ptr, C.c_uint)(C.byref(stream), 1)
        stack.callback(stop, stream)
        pointers = {}
        for name, shape, mode in (("spectrum", (1, 1, height, 32), trt.TensorIOMode.INPUT),
                                  ("vector", output.shape, trt.TensorIOMode.OUTPUT)):
            check(engine.get_tensor_mode(name) == mode and not engine.is_shape_inference_io(name)
                  and engine.get_tensor_location(name) == trt.TensorLocation.DEVICE
                  and engine.get_tensor_dtype(name) == trt.float32
                  and engine.get_tensor_format_desc(name) == "Row major linear FP32 format (kLINEAR)"
                  and engine.get_tensor_vectorized_dim(name) == -1
                  and tuple(engine.get_tensor_shape(name)) == tuple(ctx.get_tensor_shape(name)) == shape,
                  "invalid binding")
            strides = tuple(int(np.prod(shape[i+1:])) for i in range(len(shape)))
            check(tuple(ctx.get_tensor_strides(name)) == strides, "padded tensor")
            length = int(np.prod(shape)) * 4
            if name == "vector":
                check(ctx.get_max_output_size(name) == length == output.nbytes, "wrong output size")
            device = address()
            alloc(C.byref(device), length)
            check(device.value, "allocation failed")
            stack.callback(free, device)
            check(device.value % 256 == 0 and ctx.set_tensor_address(name, device.value)
                  and ctx.get_tensor_address(name) == device.value, "address mismatch")
            pointers[name] = device

        def encode(x):
            check(x.shape == (height, 32) and x.dtype == np.float32
                  and x.flags.c_contiguous and np.isfinite(x).all(), "invalid features")
            up(pointers["spectrum"], x.ctypes.data, x.nbytes)
            wait(None)
            check(ctx.execute_async_v3(stream.value), "execution failed")
            wait(stream)
            down(output.ctypes.data, pointers["vector"], output.nbytes)
            zero(pointers["spectrum"], 0, x.nbytes)
            zero(pointers["vector"], 0, output.nbytes)
            wait(None)
            check(np.isfinite(output).all(), "invalid response")
            result = np.ascontiguousarray(output[0, :, :, 0].T)
            output.fill(0)
            return result
        try:
            yield encode
        finally:
            try:
                wait(stream)
            finally:
                del ctx


def serve(home, source, sink):
    check(home.resolve(strict=True) == home and home.is_absolute(), "invalid home")
    root = home / "accelerators/wake-dla-1"
    with libraries(root) as trt, driver() as call, ExitStack() as stack:
        logger = trt.Logger(trt.Logger.ERROR)
        engines = {n: stack.enter_context(encoder(call, trt, logger, root, n)) for n in SIZES}
        sink.write(b"SKYDLA2\n" + os.getpid().to_bytes(4, "little"))
        sink.flush()
        while head := source.read(1):
            count = head[0]
            check(count in SIZES, "unsupported request")
            size = (76 + 8 * (count - 1)) * 32 * 4
            raw = source.read(size)
            check(len(raw) == size, "short input")
            x = np.frombuffer(raw, np.float32).reshape(-1, 32)
            vectors = engines[count](x)
            sink.write(vectors.tobytes())
            sink.flush()
            vectors.fill(0)
            del x, raw, vectors


if __name__ == "__main__":
    try:
        # Keep buffered reads so a fragmented anonymous pipe is read in full.
        serve(Path(os.environ["LOCALAPPDATA"]) / "SkyUse", sys.stdin.buffer, sys.stdout.buffer)
    except Exception:
        sys.exit(1)
