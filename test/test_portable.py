"""Portable SkyUse package checks using only the standard library and temporary files."""
import importlib.util
import json
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/skyuse"


def read(path):
    return json.loads(path.read_bytes())


class Portable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = cls.enterClassContext(TemporaryDirectory(prefix="SkyUse Test "))
        cls.local = Path(tmp) / "Lokale Daten"
        spec = importlib.util.spec_from_file_location("portable_setup", ROOT / "bootstrap.py")
        cls.setup = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, LOCALAPPDATA=str(cls.local)):
            spec.loader.exec_module(cls.setup)
        # Inspect the Windows payload in memory, including on non-Windows build hosts.
        root=cls.local/"SkyUse"
        with patch.object(cls.setup, "WIN", True), \
                patch.object(cls.setup,"PYTHON",root/"pipeline-venv/Scripts/python.exe"), \
                patch.object(cls.setup,"SCRIPT",root/"scripts/skytools.py"), \
                patch.object(cls.setup.sysconfig,"get_platform",return_value="win-amd64"):
            cls.files = cls.setup.payload()
        cls.package = read(ROOT / "package.json")

    def test_client_manifests_and_versions(self):
        self.assertEqual(set(self.package["os"]),{"win32","darwin","linux"})
        for path in ("setup.sh","native/Cargo.toml","native/Cargo.lock","native/src/*.rs","scripts/x86/*.dll"):
            self.assertIn(path,self.package["files"])
        version = self.package["version"]
        self.assertEqual(self.setup.VERSION, version)
        self.assertEqual(runpy.run_path(str(ROOT / "scripts/skytools.py"))["VERSION"], version)
        for client, catalog in (("codex", ".agents/plugins"), ("claude", ".claude-plugin")):
            market = read(ROOT / catalog / "marketplace.json")
            self.assertEqual(market["name"], "skyuse-local")
            entry, = [p for p in market["plugins"] if p["name"] == "skyuse"]
            if client == "codex":
                self.assertEqual(entry["source"], {"source": "local", "path": "./plugins/skyuse"})
            else:
                self.assertEqual(entry["source"], "./plugins/skyuse")
                self.assertEqual(entry["version"], version)
            manifest = read(PLUGIN / f".{client}-plugin/plugin.json")
            self.assertEqual((manifest["name"], manifest["version"]), ("skyuse", version))
            self.assertEqual(manifest["mcpServers"], f"./{client}.mcp.json")
            spec = read(PLUGIN / manifest["mcpServers"])["mcpServers"]["skyuse"]
            launcher = "launch.cjs" if client == "claude" else "launch.cmd"
            if client == "claude":
                self.assertEqual((spec["command"], spec["args"]), ("node", ["${CLAUDE_PLUGIN_ROOT}/launch.cjs"]))
            self.assertTrue(spec["args"][-1].endswith("/" + launcher))
            self.assertTrue((PLUGIN / launcher).is_file())
        hermes = read(PLUGIN / "plugin.json")
        self.assertEqual((hermes["name"], hermes["version"]), ("skyuse", version))
        self.assertIn("skyuse", hermes["extensions"]["com.nousresearch.hermes"]["servers"])
        server = read(PLUGIN / "mcp.json")["mcpServers"]["skyuse"]
        self.assertEqual((server["cwd"], server["args"][-1]), ("${PLUGIN_ROOT}", "./launch.cmd"))
        self.assertIn(b'"%LOCALAPPDATA%\\SkyUse\\scripts\\skytools.py"', self.files["plugins/skyuse/launch.cmd"])

    def test_distribution_binaries_omit_local_user_paths(self):
        libs={key:payload for key,payload in self.files.items() if key.endswith(".dll")}
        self.assertEqual(len(libs),6)
        for key,payload in libs.items():
            with self.subTest(library=key):
                for encoding in ("ascii","utf-16le"):
                    raw=payload.lower()
                    for prefix in ("\\users\\","/users/","/home/"):
                        self.assertFalse(prefix.encode(encoding) in raw,"Local profile path in binary")

    def test_setup_and_npm_file_list_cover_runtime_sources(self):
        included = set()
        for pattern in self.package["files"]:
            for path in ROOT.glob(pattern):
                for file in path.rglob("*") if path.is_dir() else [path]:
                    if file.is_file():
                        included.add(file.relative_to(ROOT).as_posix())
        required = set(self.files) - {"skyuse.cmd", "mcp.json"}
        required.update({self.package["bin"]["skyuse"], "setup.cmd", "bootstrap.py",
                         "requirements-core.txt", "plugins/skyuse/skills/skyuse/SKILL.md"})
        self.assertFalse(required - included, sorted(required - included))
        # A nonempty CLI invocation (including benchmark --graphics) must
        # reach bootstrap with every argument. No GUI is required for Core.
        commands = self.files["setup.cmd"].decode("utf-8-sig").splitlines()
        assignments = [line for line in commands if 'set "entry=' in line.lower()]
        self.assertEqual(assignments, [
            'set "entry=bootstrap.py"',
            'if "%~1"=="" if exist "%~dp0setup_studio.py" set "entry=setup_studio.py"',
        ])
        for launcher in ("py.exe -3", "python.exe"):
            command = launcher + ' -I -B -X utf8 "%~dp0%entry%" %*'
            self.assertIn(command, commands)
            self.assertGreater(commands.index(command), commands.index(assignments[-1]))
        unix = self.files["setup.sh"].decode("utf-8").splitlines()
        self.assertIn('entry=bootstrap.py', unix)
        self.assertIn('if [ "$#" -eq 0 ] && [ -f "$base/setup_studio.py" ]; then entry=setup_studio.py; fi', unix)
        self.assertTrue(unix[-1].endswith(' "$base/$entry" "$@"'))

    def test_installed_mcp_preserves_paths_with_spaces_as_single_arguments(self):
        root = self.local / "SkyUse"
        expected = {"command": str(root / "pipeline-venv/Scripts/python.exe"),
                    "args": ["-I", "-B", "-X", "utf8", str(root / "scripts/skytools.py")]}
        for name in ("mcp.json", "plugins/skyuse/codex.mcp.json", "plugins/skyuse/claude.mcp.json"):
            self.assertEqual(json.loads(self.files[name])["mcpServers"]["skyuse"], expected)

    def test_posix_clients_use_native_argv_and_exclude_windows_helpers(self):
        root=self.local/"Library"/"Application Support"/"SkyUse"
        with patch.object(self.setup,"WIN",False), patch.object(self.setup.sys,"platform","darwin"), \
                patch.object(self.setup.platform,"mac_ver",return_value=("14.4",(),"arm64")), \
                patch.object(self.setup,"PYTHON",root/"pipeline-venv/bin/python"), \
                patch.object(self.setup,"SCRIPT",root/"scripts/skytools.py"), \
                patch.object(self.setup,"native_build",return_value=("scripts/libskyuse_vision.dylib",b"fixture")):
            files=self.setup.payload()
        self.assertFalse(any(f.endswith((".dll",".cmd")) for f in files))
        for cfg in ("mcp.json","codex.mcp.json","claude.mcp.json"):
            item=json.loads(files["plugins/skyuse/"+cfg])["mcpServers"]["skyuse"]
            self.assertEqual(item["command"],str(root/"pipeline-venv/bin/python"))
            self.assertEqual(item["args"][-1],str(root/"scripts/skytools.py"))
        self.assertEqual(files["scripts/libskyuse_vision.dylib"],b"fixture")

    def test_mapped_dll_changes_without_closing_the_client(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            marker=folder/"install.json"
            lib=folder/"sample.dll"
            self.setup.deploy(folder, {"sample.dll":b"v1"}, marker)
            replace=Path.replace
            def blocked(src,dest):
                if dest==lib:raise PermissionError("mapped image")
                return replace(src,dest)
            with patch.object(Path,"replace",blocked):
                self.setup.deploy(folder, {"sample.dll":b"v2"}, marker)
            self.assertEqual(lib.read_bytes(),b"v2")
            held,=folder.glob("sample.dll.*.in-use.disabled")
            self.assertEqual(held.read_bytes(),b"v1")
            self.assertEqual(self.setup.deploy(folder, {"sample.dll":b"v2"}, marker),0)

    def test_update_preserves_local_edits_and_never_writes_a_partial_update(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            marker = folder / "install.json"
            original = {"first.txt": b"one", "second.txt": b"two"}
            self.assertEqual(self.setup.deploy(folder, original, marker), 2)
            self.assertEqual(self.setup.deploy(folder, original, marker), 0)
            before = marker.read_bytes()
            (folder / "second.txt").write_bytes(b"local edit")
            with self.assertRaises(RuntimeError):
                self.setup.deploy(folder, {"first.txt": b"new", "second.txt": b"other"}, marker)
            self.assertEqual((folder / "first.txt").read_bytes(), original["first.txt"])
            self.assertEqual((folder / "second.txt").read_bytes(), b"local edit")
            self.assertEqual(marker.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
