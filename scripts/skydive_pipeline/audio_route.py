"""Prefer the shared low-latency Windows endpoint for the same default device."""
from __future__ import annotations

from contextlib import contextmanager
import sys


@contextmanager
def device_thread():
    """PortAudio marshals WASAPI interfaces on the thread starting the stream."""
    if sys.platform != "win32":
        yield
        return
    import ctypes
    if not hasattr(ctypes, "WinDLL"):  # platform doubles on non-Windows test hosts
        yield
        return
    ole = ctypes.WinDLL("ole32.dll", winmode=0x800)
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    ole.CoInitializeEx.restype = ctypes.c_int32
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    result = ole.CoInitializeEx(None, 2)
    if result not in (0, 1, -2147417850):  # STA, existing STA, already in another apartment
        raise OSError("Audio initialization failed")
    try:
        yield
    finally:
        if result in (0, 1):
            ole.CoUninitialize()


def shared_default(sd, kind):
    """Resolve a single matching Windows default without opening either device."""
    if sys.platform != "win32" or kind not in ("input", "output"):
        return None
    try:
        hosts = sd.query_hostapis()
        field = f"default_{kind}_device"
        default = sd.query_devices(kind=kind)
        original = hosts[default["hostapi"]]
        if original[field] != default["index"]:
            return None
        api, = (h for h in hosts if h["name"] == "Windows WASAPI")
        index = api[field]
        if index < 0:
            return None
        device = sd.query_devices(index, kind=kind)
        if device["index"] != index or hosts[device["hostapi"]] != api:
            return None
        if original == api:
            return device
        if original["name"] != "MME":
            return None
        # WinMM shortens endpoint names to 31 characters. A partial name
        # must still pick exactly one endpoint in *each* backend.
        name = default["name"]
        if not name or not (device["name"] == name or len(name) == 31 and device["name"].startswith(name)):
            return None
        for host in (original, api):
            matches = [i for i in host["devices"] if sd.query_devices(i)[f"max_{kind}_channels"] > 0
                       and sd.query_devices(i)["name"].startswith(name)]
            if matches != [host[field]]:
                return None
        return device
    except Exception:
        # Metadata is optional. Do not retry an actual open, read or write.
        return None


def output_options(sd, rate):
    device = shared_default(sd, "output")
    if device:
        try:
            options = dict(device=device["index"], extra_settings=sd.WasapiSettings(auto_convert=True))
            sd.check_output_settings(**options, samplerate=rate, channels=1, dtype="int16")
            return options
        except Exception:
            pass
    return {}
