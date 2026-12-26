"""Build synthetic MCP bundles offline without launching a server or installing a client."""
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "distribution"))
import build_mcpb


PACKAGE = {
    "name": "skyuse", "version": "8.9.10", "homepage": "https://example.invalid/fixture/",
    "license": "PolyForm-Noncommercial-1.0.0", "extra": "never include",
}
LAUNCHER = "plugins/skyuse/launch.cjs"
ICON = "docs/media/skyuse-mcp.png"
FILES = {
    LAUNCHER: b"throw new Error('test fixture must never run')\n",
    ICON: b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="),
    "LICENSE": b"Fixture license",
    "COMMERCIAL.md": b"Fixture terms",
    "LICENSES.md": b"Fixture notices",
    "manifest.json": b"never include",
    "server.json": b"never include",
    "scripts/skytools.py": b"never include",
    "../other": b"never include",
}


class MCPBundleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="MCP Übung ")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network request")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("external command")))
        self.source = self.root / "source.zip"
        self.output = self.root / "SkyUse-8.9.10.mcpb"
        self.metadata = self.root / "server.json"

    def write_source(self, *, files=FILES, package=PACKAGE, prefix="sky_use/", symlink=None):
        with ZipFile(self.source, "w") as archive:
            for name, data in {"package.json": json.dumps(package), **files}.items():
                item = ZipInfo(prefix + name, (2026 if prefix else 2025, 1, 1, 0, 0, 0))
                if name == symlink:
                    item.create_system = 3
                    item.external_attr = 0o120777 << 16
                archive.writestr(item, data)

    def test_release_contains_only_the_launcher_icon_manifest_and_terms(self):
        self.write_source()
        build_mcpb.main(["--source", str(self.source), str(self.output)])
        self.assertFalse(self.metadata.exists())
        with ZipFile(self.output) as bundle:
            expected = {"server/launch.cjs": LAUNCHER, "icon.png": ICON, "LICENSE": "LICENSE",
                        "COMMERCIAL.md": "COMMERCIAL.md", "LICENSES.md": "LICENSES.md"}
            self.assertEqual(bundle.namelist(), sorted([*expected, "manifest.json"]))
            for path, original in expected.items():
                self.assertEqual(bundle.read(path), FILES[original])
            manifest = json.loads(bundle.read("manifest.json"))
            self.assertEqual(manifest["manifest_version"], "0.3")
            for field in ("version", "name", "homepage", "license"):
                self.assertEqual(manifest[field], PACKAGE[field])
            self.assertEqual(manifest["icon"], "icon.png")
            self.assertEqual(manifest["server"], {
                "type": "node", "entry_point": "server/launch.cjs",
                "mcp_config": {"command": "node", "args": ["${__dirname}/server/launch.cjs"]},
            })
            self.assertTrue(manifest["tools_generated"])
            self.assertNotIn("never include", json.dumps(manifest))
        self.assertFalse((self.root / "other").exists())

    def test_reproducible_across_export_prefix_order_and_time_with_exact_registry_digest(self):
        self.write_source()
        build_mcpb.main(["--source", str(self.source), str(self.output), "--metadata"])
        self.write_source(prefix="", files=dict(reversed(FILES.items())))
        second = self.root / "another"
        second.mkdir()
        other = second / self.output.name
        info = second / "registry.json"
        build_mcpb.main(["--source", str(self.source), "--metadata", str(info), str(other)])
        data = self.output.read_bytes()
        self.assertEqual(data, other.read_bytes())
        self.assertEqual(self.metadata.read_bytes(), info.read_bytes())
        entry = json.loads(self.metadata.read_bytes())
        self.assertEqual(entry["name"], "io.github.adrianweidig/skyuse")
        self.assertEqual(entry["version"], "8.9.10")
        self.assertEqual(entry["websiteUrl"], PACKAGE["homepage"])
        self.assertLessEqual(len(entry["description"]), 100)
        self.assertEqual(entry["packages"], [{
            "registryType": "mcpb",
            "identifier": "https://github.com/adrianweidig/sky_use/releases/download/v8.9.10/SkyUse-8.9.10.mcpb",
            "transport": {"type": "stdio"}, "fileSha256": sha256(data).hexdigest(),
        }])
        self.assertNotIn("remotes", entry)

    def test_optional_icon_and_required_files(self):
        for missing in ("LICENSE", "COMMERCIAL.md", "LICENSES.md", LAUNCHER):
            with self.subTest(missing=missing):
                self.write_source(files={k: v for k, v in FILES.items() if k != missing})
                self.assertRaises(ValueError, build_mcpb.assemble, self.source, self.output)
                self.assertFalse(self.output.exists())
        self.write_source(files={k: v for k, v in FILES.items() if k != ICON})
        build_mcpb.assemble(self.source, self.output)
        with ZipFile(self.output) as bundle:
            self.assertNotIn("icon", json.loads(bundle.read("manifest.json")))
            self.assertNotIn("icon.png", bundle.namelist())

    def test_ambiguous_or_invalid_releases_create_no_outputs(self):
        for settings in ({"symlink": LAUNCHER}, {"files": {**FILES, "license": b"ambiguous"}},
                         {"prefix": "", "files": {**FILES, "sky_use/package.json": b"{}"}},
                         {"package": {**PACKAGE, "version": "../test"}},
                         {"package": {**PACKAGE, "license": "other"}},
                         {"package": {**PACKAGE, "homepage": "file:///test"}}):
            with self.subTest(settings=settings):
                self.write_source(**settings)
                with self.assertRaises(ValueError):
                    build_mcpb.assemble(self.source, self.output, self.metadata)
                self.assertFalse(self.output.exists())
                self.assertFalse(self.metadata.exists())

    def test_never_replace_existing_outputs_or_leave_a_half_written_pair(self):
        self.write_source()
        self.metadata.write_bytes(b"existing metadata")
        with self.assertRaises(FileExistsError):
            build_mcpb.assemble(self.source, self.output, self.metadata)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.metadata.read_bytes(), b"existing metadata")
        self.output.write_bytes(b"existing bundle")
        with self.assertRaises(FileExistsError):
            build_mcpb.assemble(self.source, self.output)
        self.assertEqual(self.output.read_bytes(), b"existing bundle")


if __name__ == "__main__":
    unittest.main()
