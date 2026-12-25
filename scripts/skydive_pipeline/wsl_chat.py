"""Read the lifetime of the Windows loopback listener without launching WSL."""
from __future__ import annotations

import ctypes as c
import os
from pathlib import Path
import socket
import struct
import sys


def _owner(data):
    count, = struct.unpack_from("<I", data)
    if count > (len(data) - 4) // 24:
        raise ValueError
    found = []
    for i in range(count):
        state, addr, port, _, _, pid = struct.unpack_from("<I4sIIII", data, 4 + 24*i)
        if socket.ntohs(port & 65535) == 8000 and addr in (b"\x7f\0\0\1", b"\0"*4):
            if addr != b"\x7f\0\0\1" or not pid or state != 2:
                raise ValueError
            found.append(pid)
    if len(found) != 1:
        raise ValueError
    return found[0]


def _listener():
    table = c.WinDLL("iphlpapi", use_last_error=True).GetExtendedTcpTable
    table.argtypes = [c.c_void_p, c.POINTER(c.c_uint32), c.c_int, c.c_uint32, c.c_int, c.c_uint32]
    table.restype = c.c_uint32
    size = c.c_uint32()
    data = None
    for _ in range(3):
        code = table(data, c.byref(size), False, socket.AF_INET, 3, 0)
        if code == 0 and data is not None:
            return _owner(data.raw[:size.value])
        if code != 122 or not 4 <= size.value <= 16 * 1024 * 1024:
            break
        data = c.create_string_buffer(size.value)
    raise ValueError


def generation():
    """Only recognize the machine-installed WSL relay, including process creation time."""
    if sys.platform != "win32":
        raise ValueError
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion",
                        0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        root, kind = winreg.QueryValueEx(key, "ProgramFilesDir")
    if kind != winreg.REG_SZ or not Path(root).is_absolute():
        raise ValueError
    expected = Path(root) / "WSL" / "wslrelay.exe"
    from .studio_launcher import _check_path
    _check_path(expected)
    if getattr(expected.lstat(), "st_file_attributes", 0) & 0x400:
        raise ValueError
    pid = _listener()
    kernel = c.WinDLL("kernel32", use_last_error=True)
    ptr, num = c.c_void_p, c.c_uint32
    opening = kernel.OpenProcess
    opening.argtypes, opening.restype = [num, c.c_int, num], ptr
    image = kernel.QueryFullProcessImageNameW
    image.argtypes, image.restype = [ptr, num, c.c_wchar_p, c.POINTER(num)], c.c_int
    times = kernel.GetProcessTimes
    times.argtypes, times.restype = [ptr] + [ptr]*4, c.c_int
    close = kernel.CloseHandle
    close.argtypes, close.restype = [ptr], c.c_int
    process = opening(0x1000, False, pid)
    if not process:
        raise ValueError
    try:
        path = c.create_unicode_buffer(32768)
        size = num(len(path))
        fields = [c.c_uint64() for _ in range(4)]
        if (not image(process, 0, path, c.byref(size))
                or os.path.normcase(path.value) != os.path.normcase(expected)
                or not times(process, *(c.byref(value) for value in fields))
                or not fields[0].value or fields[1].value or _listener() != pid):
            raise ValueError
        return f"{pid:016x}{fields[0].value:016x}"
    finally:
        close(process)
