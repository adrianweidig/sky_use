"""Verify the printed configuration without a Codex client or a desktop."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import codex_linux


class LinuxConfig(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp) / "SkyUse plugin with spaces"
        folder = self.root / "server"
        folder.mkdir(parents=True)
        for name in ("index", "session", "contract", "backend"):
            (folder / f"{name}.cjs").write_text("throw Error('must never run')", encoding="utf-8")
        self.manifest = json.loads((Path(__file__).resolve().parents[1] / "distribution/codex/plugin.json").read_bytes())
        self.write("plugin.json", self.manifest)
        self.server = dict(type="stdio", command="node", args=["${PLUGIN_ROOT}/server/index.cjs"],
                           cwd="${PLUGIN_ROOT}")
        self.write("mcp.json", {"mcpServers": {"skyuse": self.server}})

    def write(self, name, data):
        (self.root / name).write_text(json.dumps(data), encoding="utf-8")

    def reject(self, path, hint):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
            codex_linux.main(["--plugin", str(path)])
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn(hint, err.getvalue())
        self.assertNotIn(str(path), err.getvalue())

    def test_exact_section_preserves_path_and_passes_names_only(self):
        names = ["DISPLAY", "XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS",
                 "XDG_RUNTIME_DIR", "XAUTHORITY", "XDG_DATA_HOME"]
        out, err = StringIO(), StringIO()
        with patch.dict(os.environ, dict.fromkeys(names + ["OTHER"], "synthetic-value")), \
                redirect_stdout(out), redirect_stderr(err):
            codex_linux.main(["--plugin", str(self.root)])
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("synthetic-value", out.getvalue())
        expected = dict(command="node", args=[str(self.root.resolve() / "server/index.cjs")],
                        env_vars=names, tool_timeout_sec=135)
        self.assertEqual(tomllib.loads(out.getvalue()), {"mcp_servers": {"skyuse": expected}})

    def test_invalid_path_and_wrong_level_do_not_trigger_discovery(self):
        self.reject(self.root / "missing", "directory")
        self.reject(self.root / "plugin.json", "directory")
        self.reject(self.root.parent, "plugin.json")
        self.reject(self.root / "server", "plugin.json")

    def test_first_preview_still_uses_the_same_section(self):
        current = codex_linux.section(self.root)
        self.write("plugin.json", {"name": "skyuse", "version": "4.5.0"})
        self.assertEqual(codex_linux.section(self.root), current)

    def test_wrong_plugin_and_invalid_json(self):
        for name, version in (("other", self.manifest["version"]), ("skyuse", "4.4.0"),
                              ("skyuse", "4.6.0"), ("skyuse", "4.6.1-dev")):
            self.write("plugin.json", dict(name=name, version=version))
            self.reject(self.root, "plugin.json")
        (self.root / "plugin.json").write_text("{", encoding="utf-8")
        self.reject(self.root, "plugin.json")

    def test_alternate_server_or_incomplete_package_is_rejected(self):
        for change in (dict(command="other"), dict(args=["different.cjs"]), dict(env={"OTHER": "x"})):
            self.write("mcp.json", {"mcpServers": {"skyuse": dict(self.server, **change)}})
            self.reject(self.root, "mcp.json")
        self.write("mcp.json", {"mcpServers": {"skyuse": self.server}})
        (self.root / "server/index.cjs").unlink()
        self.reject(self.root, "server/index.cjs")


if __name__ == "__main__":
    unittest.main()
