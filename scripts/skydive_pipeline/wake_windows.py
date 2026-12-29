"""Independent FP32 check for a contiguous sequence of wake windows.

Only the hash-checked stock embedding graph is eligible. Keep all 63
computational nodes and all their weights byte-for-byte. Replace just the
two fixed batch reshapes by the corresponding input/output tensor views
in memory. Nothing is written to the installed model or an ORT cache.
"""
from functools import lru_cache
import hashlib

EMBEDDING = "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f"


def _parts(data):
    # The verified ModelProto, GraphProto and NodeProto messages use only
    # varints and length-delimited fields. No parsing of user model files.
    i = 0

    def integer():
        nonlocal i
        result = 0
        for offset in range(0, 70, 7):
            byte = data[i]
            i += 1
            result |= (byte & 127) << offset
            if byte < 128:
                return result
        raise ValueError("invalid varint")

    while i < len(data):
        start = i
        number, wire = divmod(integer(), 8)
        if wire == 0:
            value = integer()
        elif wire == 2:
            length = integer()
            value = data[i:i+length]
            if len(value) != length:
                raise ValueError("short field")
            i += length
        else:
            raise ValueError("unsupported field")
        yield number, value, data[start:i]


def _one(data, tag):
    value, = (x for k, x, _ in _parts(data) if k == tag)
    return value


def _varint(value):
    if value < 128:
        return bytes([value])
    return bytes([128 | (value & 127)]) + _varint(value >> 7)


def _field(key, data):
    if isinstance(data, bytes):
        return _varint(8*key + 2) + _varint(len(data)) + data
    return _varint(8*key) + _varint(data)


def _binding(name, channels, height, width):
    shape = b"".join(_field(1, _field(1 if isinstance(d, int) else 2, d))
                     for d in (1, channels, height, width))
    tensor_type = _field(1, 1) + _field(2, shape)  # TensorProto.FLOAT
    return _field(1, name) + _field(2, _field(1, tensor_type))


def contiguous(data):
    if len(data) != 1326578 or hashlib.sha256(data).hexdigest() != EMBEDDING:
        raise ValueError("unapproved embedding graph")
    graph = _one(data, 7)
    nodes = [value for key, value, _ in _parts(graph) if key == 1]
    if len(nodes) != 65 or _one(nodes[0], 4) != b"Reshape" or _one(nodes[-1], 4) != b"Reshape":
        raise ValueError("unsupported graph layout")
    body = b"".join(_field(1, node) for node in nodes[1:-1])
    body += b"".join(raw for key, _, raw in _parts(graph) if key not in (1, 11, 12))
    body += _field(11, _binding(_one(nodes[0], 2), 1, b"time", 32))
    body += _field(12, _binding(_one(nodes[-2], 2), 96, b"steps", 1))
    return b"".join(_field(7, body) if key == 7 else raw for key, _, raw in _parts(data))


@lru_cache(maxsize=1)
def _session(home):
    import onnxruntime as rt
    path = home / "voice-trials/openwakeword-v0.5.1/embedding_model.onnx"
    if path.resolve(strict=True) != path or path.stat().st_size != 1326578:
        raise ValueError("unexpected embedding source")
    options = rt.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    engine = rt.InferenceSession(contiguous(path.read_bytes()), sess_options=options,
                                 providers=["CPUExecutionProvider"])
    return engine, engine.get_inputs()[0].name


def cpu(home, spec):
    import numpy as np
    if (spec.ndim != 2 or spec.shape[1] != 32 or not 76 <= len(spec) <= 647
            or spec.dtype != np.float32 or not np.isfinite(spec).all()):
        raise ValueError("bad spectrogram")
    engine, key = _session(home)
    vectors, = engine.run(None, {key:spec[None,None]})
    n = (len(spec) - 76)//8 + 1
    if vectors.shape != (1,96,n,1) or not np.isfinite(vectors).all():
        raise ValueError("bad vectors")
    return np.ascontiguousarray(vectors[0,:,:,0].T)
