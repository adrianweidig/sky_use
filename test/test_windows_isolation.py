"""Check the default WSB allowlist without opening it or calling a Windows API."""
from pathlib import Path
import unittest
import sys
import tempfile
from unittest.mock import patch
from xml.etree import ElementTree


sys.path.insert(0,str(Path(__file__).resolve().parent))
import make_windows_lab as lab


class SandboxProfile(unittest.TestCase):
    def test_guest_payload_has_one_read_only_mapping_and_no_startup_command(self):
        image = b"MZ" + bytes(58) + b"\x40\0\0\0PE\0\0\x64\xaa"
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve()
            (folder/"test").mkdir()
            (folder/"scripts").mkdir()
            (folder/"scripts"/lab.DLL).write_bytes(image)
            (folder/"test"/"SkyUse-Labor.wsb").write_bytes(
                Path(__file__).with_name("SkyUse-Labor.wsb").read_bytes())
            source = folder/lab.PROBE
            source.write_bytes(image)
            (folder/"private.txt").write_text("Excluded")
            target = folder/"New & clean"
            with patch.object(lab,"HERE",folder/"test"):
                profile = lab.package(source,target)
                with self.assertRaises(FileExistsError):
                    lab.package(source,target)
            root = ElementTree.parse(profile).getroot()
            self.assertIsNone(root.find("LogonCommand"))
            self.assertEqual(len(root.findall(".//MappedFolder")),1)
            mapping = root.find("./MappedFolders/MappedFolder")
            self.assertEqual(mapping.findtext("ReadOnly"),"true")
            self.assertEqual(mapping.findtext("SandboxFolder"),lab.GUEST)
            self.assertEqual(Path(mapping.findtext("HostFolder")),target/"Guest")
            self.assertEqual({p.name for p in (target/"Guest").iterdir()},{lab.PROBE,lab.DLL})

    def test_empty_offline_guest(self):
        root = ElementTree.parse(Path(__file__).with_name("SkyUse-Labor.wsb")).getroot()
        expected = {key: "Disable" for key in ("vGPU", "Networking", "AudioInput", "VideoInput",
                                              "ClipboardRedirection", "PrinterRedirection")}
        expected.update(ProtectedClient="Enable", MemoryInMB="8192")
        self.assertEqual(root.tag, "Configuration")
        self.assertEqual(len(root), len(expected))
        self.assertFalse(root.attrib or (root.text or "").strip())
        self.assertEqual({e.tag:e.text for e in root}, expected)
        for entry in root:
            self.assertFalse(len(entry) or entry.attrib or (entry.tail or "").strip())
