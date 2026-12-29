"""Synthetic PE metadata, package map and REA envelopes. No installed app required."""
import base64
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    from skydive_inventory import EVENT, SwiftFields, inventory, read_rea, verify_package
finally:
    sys.path.pop(0)


def synthetic_pe():
    """Only the header and direct descriptor fields understood by the reader."""
    data = bytearray(65537)

    def put(offset, fmt, *values):
        struct.pack_into("<" + fmt, data, offset, *values)

    put(0, "2s", b"MZ")
    put(60, "I", 128)
    put(128, "4sHH", b"PE\0\0", 0xAA64, 3)
    put(148, "H", 240)
    put(152, "H", 0x20B)
    for i, (name, start, size) in enumerate(((b".sw5tymd", 1024, 4), (b".sw5flmd", 2048, 64),
                                             (b".rdata", 3072, 1024))):
        put(392 + i*40, "8s4I", name, size, start + 4096, size, start)

    def ref(offset, target):
        put(offset, "i", target - offset)

    ref(1024, 3152)
    for i, key in enumerate(EVENT.split(".") + ["Point"]):
        addr = 3072 + i*40
        put(addr, "I", 17 if i else 0)
        if i:
            ref(addr+4, addr-40)
        text = key.encode()
        put(3400+i*50, f"{len(text)}s", text)
        ref(addr+8, 3400+i*50)
    ref(3168, 2048)
    put(2056, "HHI", 0, 12, 2)
    ref(2072, 3600)
    ref(2084, 3602)
    put(3600, "4s", b"x\0y\0")
    return data


def b64(data):
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "app" / "resources" / "skydive"
        self.folder.mkdir(parents=True)
        (self.root / "AppxManifest.xml").write_text(
            '<Package><Identity Name="OpenAI.Codex" Version="0.0.0.1"/></Package>', encoding="utf-8")
        mapping = ET.Element("BlockMap", HashMethod="http://www.w3.org/2001/04/xmlenc#sha256")
        for filename, payload, op in (("Skydive.exe", synthetic_pe(), "inspect_pe_imports"),
                                      ("SkydiveRTC.dll", b"fixture", "inspect_native_exports")):
            (self.folder / filename).write_bytes(payload)
            entry = ET.SubElement(mapping, "File", Name="app\\resources\\skydive\\" + filename,
                                  Size=str(len(payload)))
            for pos in range(0, len(payload), 65536):
                ET.SubElement(entry, "Block", Hash=b64(payload[pos:pos+65536]))
            ET.SubElement(entry, "FileHash", Hash=b64(payload))
            sha = hashlib.sha256(payload).hexdigest()
            result = dict(architecture="arm64", bits=64, issues=[], coverage=dict(status="complete"),
                          artifact=dict(sha256=sha))
            if filename.endswith(".exe"):
                result.update(imports=[dict(name="SkydiveRTC.dll",
                                            functions=[dict(name="skydive_rtc_example")])], delay_imports=[])
            else:
                result["exports"] = [dict(name="skydive_rtc_example", forwarder=None)]
            record = dict(evidence_id="ev_" + sha, operation=op, normalized_result=result,
                          subject=dict(name=filename, identity=dict(sha256=sha)))
            report = self.root / (filename + "-" + op.replace("_", "-") + ".json")
            report.write_text(json.dumps(record), encoding="utf-8")
        ET.ElementTree(mapping).write(self.root / "AppxBlockMap.xml")
        self.exports = self.root / "SkydiveRTC.dll-inspect-native-exports.json"

    def test_extracts_only_present_fields_and_matches_imports(self):
        result = inventory(self.root, self.root)
        self.assertEqual(result["package"]["blocks"], 3)
        self.assertEqual(result["package"]["whole_file_hashes"], 2)
        self.assertEqual(result["rtc"]["missing"], [])
        self.assertEqual(result["swift"]["types"][EVENT+".Point"]["fields"], ["x", "y"])
        self.assertIn(EVENT+".Command.Kind", result["swift"]["missing_types"])
        self.assertIn("ready", result["swift"]["missing_literals"])

    def test_reports_missing_and_additional_symbols(self):
        data = json.loads(self.exports.read_text(encoding="utf-8"))
        data["normalized_result"]["exports"][0]["name"] = "skydive_rtc_changed"
        self.exports.write_text(json.dumps(data), encoding="utf-8")
        result = read_rea(self.root, verify_package(self.root))
        self.assertEqual(result["missing"], ["skydive_rtc_example"])
        self.assertEqual(result["additional"], ["skydive_rtc_changed"])

    def test_literal_alone_does_not_prove_a_named_field(self):
        data = synthetic_pe()
        data[3602] = ord("z")
        data[3700:3703] = b"\0y\0"
        result = SwiftFields(data).inspect()
        self.assertIn("y", result["literal_offsets"])
        self.assertEqual(result["missing_fields"], {EVENT + ".Point": ["y"]})

    def test_rejects_mismatched_and_incomplete_reports(self):
        package = verify_package(self.root)
        original = self.exports.read_text(encoding="utf-8")
        for before, after in (("complete", "partial"), ("arm64", "x64"),
                              ("inspect_native_exports", "inspect_pe_imports"),
                              (package["sha256"]["SkydiveRTC.dll"], "0"*64)):
            self.exports.write_text(original.replace(before, after), encoding="utf-8")
            with self.subTest(before=before), self.assertRaises(ValueError):
                read_rea(self.root, package)

    def test_rejects_unlisted_file_and_modified_block(self):
        extra = self.folder / "extra"
        extra.write_bytes(b"test")
        with self.assertRaisesRegex(ValueError, "inventory"):
            verify_package(self.root)
        extra.unlink()
        (self.folder / "SkydiveRTC.dll").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "block mismatch"):
            verify_package(self.root)

    def test_truncated_and_invalid_metadata(self):
        for addr, value in ((2058, 16), (2060, 5000), (2072, 100000)):
            data = synthetic_pe()
            struct.pack_into("<I", data, addr, value)
            with self.subTest(offset=addr), self.assertRaises(ValueError):
                SwiftFields(data).inspect()
        with self.assertRaises(ValueError):
            SwiftFields(synthetic_pe()[:390])


if __name__ == "__main__":
    unittest.main()
