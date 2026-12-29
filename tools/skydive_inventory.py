"""Read a local Codex package and existing REA reports. Never launch either PE."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET


EVENT = "SkydiveTransceiver.SkydiveAppEvent"
TYPES = {
    EVENT, EVENT + ".Command.Kind", EVENT + ".Command.Keys", EVENT + ".Point",
    EVENT + ".Update.Keys", EVENT + ".Update.Operation", EVENT + ".SafetyOutcome",
    EVENT + ".FrameTelemetry", "DesktopControl.DesktopCommandRunner.RefusalReason",
    "DesktopControl.DesktopCommandRunner.InputGuard", "DesktopControl.CursorSample.Kind",
    "DesktopControl.CursorSpeed", "DesktopCapture.ScreenVideoEncoderWindows.InputPath",
    "DesktopCapture.ScreenAudioSource", "SkydiveSessions.UserInputInterruption.Activity",
}
SPELLINGS = ("op", "command", "command_id", "input_video_capture_ntp_ms", "type",
             "x", "y", "button", "dx", "dy", "from", "to", "begin", "delta", "ready",
             "cancelled", "move", "click", "drag", "scroll")
REQUIRED_FIELDS = {
    EVENT + ".Command.Kind": {"move", "click", "drag", "scroll"},
    EVENT + ".Command.Keys": {"type", "x", "y", "button", "dx", "dy", "from", "to"},
    EVENT + ".Point": {"x", "y"},
    EVENT + ".Update.Keys": {"op", "command", "id", "inputVideoCaptureNTPMilliseconds"},
    EVENT + ".Update.Operation": {"begin", "delta", "ready", "cancelled"},
    EVENT + ".SafetyOutcome": {"allowed", "blocked", "cancelled", "unavailable"},
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_package(root):
    """Match the installed files to the local block map, not a signature check."""
    identity = ET.parse(root / "AppxManifest.xml").find("{*}Identity")
    require(identity is not None and identity.get("Name") == "OpenAI.Codex", "wrong package")
    mapping = ET.parse(root / "AppxBlockMap.xml").getroot()
    require(mapping.get("HashMethod") == "http://www.w3.org/2001/04/xmlenc#sha256",
            "unsupported block hash")
    prefix = "app\\resources\\skydive\\"
    folder = root / "app" / "resources" / "skydive"
    files = {str(f.relative_to(root)).replace("/", "\\"): f
             for f in folder.rglob("*") if f.is_file()}
    rows = [e for e in mapping.findall("{*}File") if e.get("Name", "").startswith(prefix)]
    require(rows and len(rows) == len(files) and {e.get("Name") for e in rows} == files.keys(),
            "package inventory mismatch")
    count = size = whole = 0
    digests = {}
    for entry in rows:
        path = files[entry.attrib["Name"]]
        require(path.resolve().is_relative_to(folder.resolve()), "unexpected path")
        length = int(entry.attrib["Size"])
        require(path.stat().st_size == length, "file size mismatch")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in entry.findall("{*}Block"):
                chunk = stream.read(65536)
                require(chunk and hashlib.sha256(chunk).digest() ==
                        base64.b64decode(block.attrib["Hash"], validate=True), "block mismatch")
                digest.update(chunk)
                count += 1
            require(stream.tell() == length and not stream.read(1), "block count mismatch")
        file_hash = entry.find("{*}FileHash")
        if file_hash is not None:
            require(digest.digest() == base64.b64decode(file_hash.attrib["Hash"], validate=True),
                    "file hash mismatch")
            whole += 1
        size += length
        if entry.attrib["Name"] in (prefix + "Skydive.exe", prefix + "SkydiveRTC.dll"):
            digests[path.name] = digest.hexdigest()
    return dict(version=identity.attrib["Version"], files=len(files), blocks=count,
                bytes=size, whole_file_hashes=whole, sha256=digests)


def read_rea(directory, package):
    """Join only complete reports for the exact executable and companion library."""
    ids = {}

    def read(name, operation):
        path = directory / (name + "-" + operation.replace("_", "-") + ".json")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        digest = package["sha256"][name]
        require(data["operation"] == operation and data["subject"]["name"] == name
                and data["subject"]["identity"]["sha256"] == digest
                and re.fullmatch(r"ev_[a-f0-9]{64}", data["evidence_id"]), "wrong REA report")
        result = data["normalized_result"]
        require(result["coverage"]["status"] == "complete" and not result["issues"]
                and result["artifact"]["sha256"] == digest, "incomplete REA report")
        ids[operation] = data["evidence_id"]
        return result

    exe = read("Skydive.exe", "inspect_pe_imports")
    dll = read("SkydiveRTC.dll", "inspect_native_exports")
    require(exe["architecture"] == dll["architecture"] and exe["bits"] == dll["bits"],
            "architecture mismatch")
    tables = [row for row in exe["imports"] + exe["delay_imports"]
              if row["name"].casefold() == "skydivertc.dll"]
    require(tables, "RTC import table missing")
    requested = {f["name"] for table in tables for f in table["functions"]}
    provided = {f["name"] for f in dll["exports"] if f["forwarder"] is None}
    require(requested and provided and all(type(n) is str and
            re.fullmatch("skydive_rtc_[a-z0-9_]+", n) for n in requested | provided),
            "unsupported RTC symbol")
    return dict(architecture=exe["architecture"], bits=exe["bits"], evidence=ids,
                requested=sorted(requested), provided=len(provided),
                missing=sorted(requested - provided), additional=sorted(provided - requested))


class SwiftFields:
    """Narrow PE32+ reader for direct Swift type and field metadata references."""

    def __init__(self, data):
        self.data = data
        require(data.startswith(b"MZ"), "not a PE file")
        pe = self.unpack("I", 60)[0]
        require(data[pe:pe+4] == b"PE\0\0" and self.unpack("H", pe+24)[0] == 0x20B,
                "expected PE32+")
        first = pe + 24 + self.unpack("H", pe+20)[0]
        self.sections = {}
        for index in range(self.unpack("H", pe+6)[0]):
            name, size, va, length, raw = self.unpack("8s4I", first + index*40)
            require(raw + length <= len(data), "truncated PE section")
            self.sections[name.rstrip(b"\0")] = (va, min(size, length), raw)
        require({b".sw5tymd", b".sw5flmd", b".rdata"} <= self.sections.keys(), "missing metadata")

    def unpack(self, fmt, offset):
        require(0 <= offset <= len(self.data) - struct.calcsize("<" + fmt), "out of bounds")
        return struct.unpack_from("<" + fmt, self.data, offset)

    def offset(self, address, length=1):
        for va, size, raw in self.sections.values():
            if va <= address and address + length <= va + size:
                return raw + address - va
        raise ValueError("unmapped metadata")

    def relative(self, address):
        diff = self.unpack("i", self.offset(address, 4))[0]
        return address + diff if diff else 0

    def name(self, address):
        start = self.offset(address)
        end = self.data.find(b"\0", start, start + 512)
        require(end >= start, "unterminated name")
        return self.data[start:end].decode("utf-8")

    def qualified_name(self, address):
        parts = []
        for _ in range(8):
            if not address or address & 1:
                break
            kind = self.unpack("I", self.offset(address, 4))[0] & 31
            if kind not in (0, 16, 17, 18):
                break
            parts.append(self.name(self.relative(address + 8)))
            if kind == 0:
                return ".".join(reversed(parts))
            address = self.relative(address + 4)
        return None

    def inspect(self):
        result = {}
        start, length, _ = self.sections[b".sw5tymd"]
        fields, size, _ = self.sections[b".sw5flmd"]
        for pos in range(start, start + length - 3, 4):
            descriptor = self.relative(pos)
            if not descriptor or descriptor & 3:
                continue
            name = self.qualified_name(descriptor)
            if name not in TYPES:
                continue
            base = self.relative(descriptor + 16)
            require(fields <= base <= fields + size - 16, "bad field descriptor")
            kind, step, count = self.unpack("HHI", self.offset(base + 8, 8))
            require(step == 12 and base + 16 + step * count <= fields + size
                    and count <= 256 and name not in result, "unexpected Swift layout")
            names = [self.name(self.relative(base + 24 + i*step)) for i in range(count)]
            require(all(re.fullmatch(r"[a-zA-Z0-9_]+", key) for key in names), "unexpected field name")
            result[name] = dict(file_offset=hex(self.offset(base)), kind=kind, fields=names)
        _, length, raw = self.sections[b".rdata"]
        literals = {}
        for key in SPELLINGS:
            offset = self.data.find(b"\0" + key.encode() + b"\0", raw, raw + length)
            if offset >= 0:
                literals[key] = hex(offset + 1)
        missing_fields = {}
        for name, required in REQUIRED_FIELDS.items():
            if name in result:
                missing = required.difference(result[name]["fields"])
                if missing:
                    missing_fields[name] = sorted(missing)
        return dict(types=result, missing_types=sorted(TYPES - result.keys()),
                    missing_fields=missing_fields,
                    literal_offsets=literals, missing_literals=sorted(set(SPELLINGS) - literals.keys()))


def inventory(root, reports):
    package = verify_package(root)
    rtc = read_rea(reports, package)
    exe = (root / "app" / "resources" / "skydive" / "Skydive.exe").read_bytes()
    require(hashlib.sha256(exe).hexdigest() == package["sha256"]["Skydive.exe"], "changed executable")
    return dict(package=package, rtc=rtc, swift=SwiftFields(exe).inspect())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Local Codex installation root")
    parser.add_argument("reports", type=Path, help="Directory holding the two REA JSON reports")
    args = parser.parse_args()
    print(json.dumps(inventory(args.package, args.reports), indent=2))
