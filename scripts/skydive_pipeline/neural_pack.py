"""Opt-in fixed voice assets. Listing and speech generation never download files."""
from __future__ import annotations

import hashlib
from importlib.util import find_spec
import os
from pathlib import Path
import stat
import tempfile

from . import live_voice
from .neural_catalog import NAMES, REVISION, SOURCE
from .studio_launcher import _check_path

# The original release (3cadd1ee6394) and the official archive contain
# identical blobs. Preserve the local directory across the upstream move.
PACK = "supertonic-3-3cadd1ee6394"
MARKER = ".enabled"
RECEIPT = ("openrail-m " + REVISION + "\n").encode("ascii")
# Raw byte sizes and SHA-256 values of the fixed archive, never model data.
FILES = {
    "LICENSE": (15007, "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f"),
    "onnx/duration_predictor.onnx": (3700147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    "onnx/text_encoder.onnx": (36416150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    "onnx/tts.json": (8253, "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
    "onnx/unicode_indexer.json": (277676, "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
    "onnx/vector_estimator.onnx": (256534781, "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    "onnx/vocoder.onnx": (101424195, "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    "voice_styles/F1.json": (292046, "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
    "voice_styles/F2.json": (292423, "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6"),
    "voice_styles/F3.json": (290794, "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
    "voice_styles/F4.json": (291808, "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b"),
    "voice_styles/F5.json": (291479, "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"),
    "voice_styles/M1.json": (291748, "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
    "voice_styles/M2.json": (292055, "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50"),
    "voice_styles/M3.json": (290198, "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b"),
    "voice_styles/M4.json": (291522, "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303"),
    "voice_styles/M5.json": (291469, "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2"),
}


def directory() -> Path:
    return live_voice.settings_path().parent / "voices" / PACK


def _check_file(path, size):
    _check_path(path)
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_size != size or st.st_nlink != 1
            or getattr(st, "st_file_attributes", 0) & 0x400):
        raise ValueError("Invalid voice asset")
    return st


def _windows_sha256(data: bytes) -> str:
    """Hash the exact buffer passed to ONNX with the Windows system provider."""
    import ctypes as c
    from ctypes import wintypes as w

    # BCryptHash takes an explicit ULONG length, including embedded NULs.
    if not isinstance(data, bytes) or len(data) > 0xFFFFFFFF:
        raise ValueError("Invalid asset buffer")
    lib = c.WinDLL("bcrypt.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    acquire = lib.BCryptOpenAlgorithmProvider
    acquire.argtypes = (c.POINTER(w.HANDLE), w.LPCWSTR, w.LPCWSTR, w.ULONG)
    acquire.restype = w.LONG
    release = lib.BCryptCloseAlgorithmProvider
    release.argtypes = (w.HANDLE, w.ULONG)
    release.restype = w.LONG
    compute = lib.BCryptHash
    compute.argtypes = (w.HANDLE, c.c_void_p, w.ULONG, c.c_char_p, w.ULONG, c.c_void_p, w.ULONG)
    compute.restype = w.LONG
    handle = w.HANDLE()
    if acquire(c.byref(handle), "SHA256", "Microsoft Primitive Provider", 0) != 0:
        raise OSError("System SHA-256 provider unavailable")
    try:
        result = c.create_string_buffer(32)
        if compute(handle, None, 0, data, len(data), result, len(result)) != 0:
            raise OSError("System SHA-256 operation failed")
        return result.raw.hex()
    finally:
        release(handle, 0)


def _asset_sha256(data: bytes) -> str:
    # The native provider cuts first-utterance setup on Windows ARM64.
    # On a missing API, verify the very same bytes using the portable path.
    if len(data) >= 1024 * 1024:
        import sysconfig
        if sysconfig.get_platform().casefold() == "win-arm64":
            try:
                return _windows_sha256(data)
            except (AttributeError, OSError):
                pass
    return hashlib.sha256(data).hexdigest()


def _read(path, size, digest):
    before = _check_file(path, size)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        if not os.path.samestat(before, os.fstat(f.fileno())):
            raise ValueError("Changed voice asset")
        data = f.read(size + 1)
    if len(data) != size or _asset_sha256(data) != digest:
        raise ValueError("Voice asset verification failed")
    return data


def asset(root, name):
    return _read(root/name, *FILES[name])


def _consent(root):
    return _read(root/MARKER, len(RECEIPT), hashlib.sha256(RECEIPT).hexdigest())


class CacheConflict(ValueError):
    """Unrecognized local data must be left intact during setup."""


class MissingRuntime(ValueError):
    """The local speech environment must be ready before downloading voices."""


def _available():
    return all(find_spec(m) is not None for m in ("onnxruntime", "numpy", "sounddevice"))


def installed() -> bool:
    # Only inspect file metadata here. Verify the bytes before each model
    # is first loaded in a speech worker.
    try:
        folder = directory()
        _consent(folder)
        for key, (size, _) in FILES.items():
            _check_file(folder/key, size)
        return _available()
    except (OSError, KeyError, ValueError, ImportError, RuntimeError):
        return False


def choices():
    return [{"name": name, "language": "mul"} for name in NAMES] if installed() else []


def _before(request):
    u = request.url
    allowed = any(u.host == end or u.host.endswith("." + end) for end in ("huggingface.co", "hf.co"))
    if u.scheme != "https" or not allowed or u.port not in (443, None) or u.userinfo:
        raise ValueError("Untrusted voice download")
    for h in ("authorization", "cookie", "proxy-authorization"):
        request.headers.pop(h, None)


def _publish(target, payload, expected):
    # Publish a complete file exclusively. A concurrent setup may have won.
    _check_path(target)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".voice-") as work:
        staged = Path(work)/"data"
        with staged.open("xb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        _check_path(target)
        try:
            os.link(staged, target)
        except FileExistsError:
            _read(target, len(payload), expected)


def _fetch(client, name):
    size, digest = FILES[name]
    data = bytearray()
    with client.stream("GET", f"{SOURCE}/resolve/{REVISION}/{name}") as response:
        if response.status_code != 200:
            raise ValueError("Unavailable voice asset")
        for chunk in response.iter_bytes(256 * 1024):
            if len(data) + len(chunk) > size:
                raise ValueError("Unexpected voice asset length")
            data.extend(chunk)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Voice asset verification failed")
    return data


def install(*, accept_openrail: bool):
    """Only invoked by the explicit voice installer after consent."""
    if accept_openrail is not True:
        raise ValueError("Review and accept the voice model terms first")
    if not _available():
        raise MissingRuntime
    import httpx

    root = directory()
    missing = []
    try:
        _check_path(root/MARKER)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            _consent(root)
        except FileNotFoundError:
            pass
        # Check the entire local cache before any network request. Leave conflicts intact.
        for name in FILES:
            try:
                asset(root, name)
            except FileNotFoundError:
                missing.append(name)
    except (ValueError, FileExistsError, NotADirectoryError) as error:
        raise CacheConflict from error
    if missing:
        _download(root, missing, httpx)
    _publish(root/MARKER, RECEIPT, hashlib.sha256(RECEIPT).hexdigest())
    return installed()


def _download(root, missing, httpx):
    with httpx.Client(timeout=40.0, trust_env=False, follow_redirects=True, max_redirects=6,
                      event_hooks={"request": [_before]}) as client:
        for name in missing:
            target = root/name
            _check_path(target)
            target.parent.mkdir(mode=0o700, exist_ok=True)
            _publish(target, _fetch(client, name), FILES[name][1])
