"""Package an opt-in Windows Sandbox test. Never opens a profile or runs a binary."""
import argparse
from pathlib import Path
import struct
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
PROBE = "SkyUse-Fenstertest.exe"
DLL = "stream-31.dll"
GUEST = r"C:\SkyUseLab"


def machine(data):
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("Missing PE image")
    offset = struct.unpack_from("<I", data, 60)[0]
    if offset + 6 > len(data) or data[offset:offset+4] != b"PE\0\0":
        raise ValueError("Invalid PE image")
    return struct.unpack_from("<H", data, offset + 4)[0]


def profile():
    base = ET.parse(HERE / "SkyUse-Labor.wsb")
    root = base.getroot()
    expected = {key: "Disable" for key in ("vGPU", "Networking", "AudioInput", "VideoInput",
                                          "ClipboardRedirection", "PrinterRedirection")}
    expected.update(ProtectedClient="Enable", MemoryInMB="8192")
    if (root.tag != "Configuration" or root.attrib or len(root) != len(expected)
            or {e.tag:e.text for e in root} != expected or (root.text or "").strip()
            or any(len(e) or e.attrib or (e.tail or "").strip() for e in root)):
        raise ValueError("Unexpected Sandbox settings")
    return base


def package(executable, output):
    base = profile()
    probe = executable.read_bytes()
    arch = machine(probe)
    if arch not in (0xAA64, 0x8664):
        raise ValueError("Build for the ARM64 or x64 guest")
    scripts = HERE.parent / "scripts"
    directory = scripts if arch == 0xAA64 else scripts / "x64"
    stream = (directory / DLL).read_bytes()
    if machine(stream) != arch:
        raise ValueError("Architecture mismatch")
    output = output.resolve()
    if output.drive.startswith("\\\\") or "%" in str(output):
        raise ValueError("Use a new local directory without environment references")
    # Never map the build, checkout, home or an existing folder. Do not follow
    # a pre-existing directory link, or turn the guest output into a host write.
    output.mkdir()
    guest = output / "Guest"
    guest.mkdir()
    for name, data in ((PROBE,probe), (DLL,stream)):
        with (guest / name).open("xb") as file:
            file.write(data)
    mapping = ET.SubElement(ET.SubElement(base.getroot(),"MappedFolders"),"MappedFolder")
    ET.SubElement(mapping,"HostFolder").text = str(guest)
    ET.SubElement(mapping,"SandboxFolder").text = GUEST
    ET.SubElement(mapping,"ReadOnly").text = "true"
    ET.indent(base)
    target = output / "SkyUse-Fenstertest.wsb"
    with target.open("xb") as file:
        base.write(file,encoding="utf-8")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_directory",type=Path)
    parser.add_argument("new_output_directory",type=Path)
    args = parser.parse_args()
    print(package(args.build_directory / PROBE, args.new_output_directory))
