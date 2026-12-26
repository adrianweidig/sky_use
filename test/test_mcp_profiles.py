"""Offline MCP profile checks with synthetic paths and no installed host."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.mcp_profiles import CLIENTS, profile


class MCPProfiles(unittest.TestCase):
    def test_config_uses_installed_files_and_round_trips_the_import_url(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from tempfile import TemporaryDirectory
        from urllib.parse import unquote
        from skydive_pipeline.mcp_profiles import cli, launcher

        with TemporaryDirectory() as folder:
            python = Path(folder) / "Python & Test"
            script = Path(folder) / "Äpp #1.py"
            server = launcher(python, script)
            with self.assertRaises(RuntimeError):
                cli(server, [])
            python.touch()
            script.touch()
            for client in (None, *CLIENTS):
                with self.subTest(client=client), redirect_stdout(StringIO()) as out:
                    self.assertEqual(cli(server, ["--client", client] if client else []), 0)
                    self.assertEqual(json.loads(out.getvalue()), profile(client or "claude", server))
            with redirect_stdout(StringIO()) as out:
                cli(server, ["--client", "vscode", "--link"])
            link = out.getvalue().strip()
            self.assertTrue(link.startswith("vscode:mcp/install?"))
            self.assertNotIn("#", link)
            self.assertEqual(json.loads(unquote(link.split("?")[1])),
                             {"name": "skyuse", "type": "stdio", **server})
            self.assertEqual(set(Path(folder).iterdir()), {python, script})

    def test_explicit_new_cline_profile_is_idempotent_and_preserves_every_existing_file(self):
        from tempfile import TemporaryDirectory
        from skydive_pipeline.mcp_profiles import connect_cline
        with TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "data/settings/cline_mcp_settings.json"
            entry = {"command": "/test", "args": ["only"]}
            self.assertTrue(connect_cline(entry, target))
            self.assertEqual(json.loads(target.read_bytes()), profile("cline-cli", entry))
            self.assertFalse(connect_cline(entry, target))
            target.write_bytes(b'{"mcpServers":{"other":{}}}')
            with self.assertRaises(RuntimeError):
                connect_cline(entry, target)
            self.assertEqual(target.read_bytes(), b'{"mcpServers":{"other":{}}}')
            self.assertEqual(list(target.parent.iterdir()), [target])
            with self.assertRaises(ValueError):
                connect_cline(entry, target.with_name("another.json"))

    def test_exact_client_formats_only_include_the_local_launcher(self):
        tools = ["skyuse_status", "skyuse_windows", "skyuse_start", "skyuse_inspect",
                 "skyuse_observe", "skyuse_run", "skyuse_stop"]
        paths = (
            (r"C:\Test Gerät\SkyUse\Scripts\python.exe", r"C:\Test Gerät\SkyUse\scripts\skytools.py"),
            ("/Test/Library/Application Support/試験/bin/python", "/Test/Library/Application Support/試験/skytools.py"),
            ("/opt/données test/bin/python", "/opt/données test/scripts/skytools.py"),
        )
        for command, script in paths:
            args = ["-I", "-B", "-X", "utf8", script]
            local = {"command": command, "args": args}
            supplied = {**local, "type": "http", "url": "https://example.invalid", "env": {"TOKEN": "dummy"},
                        "headers": {"Authorization": "dummy"}, "cwd": "/other", "autoApprove": ["*"],
                        "trust": True, "tools": ["*"], "enabledTools": ["*"]}
            before = json.dumps(supplied)
            stdio = {"type": "stdio", **local}
            cline_cli = stdio if command.startswith("/") else {
                "type": "stdio", "command": f'"{command}"', "args": [*args[:-1], f'"{script}"']}
            expected = {
                "vscode": {"servers": {"skyuse": stdio}},
                "cline": {"mcpServers": {"skyuse": local}},
                "cline-cli": {"mcpServers": {"skyuse": {"transport": cline_cli}}},
                "cursor": {"mcpServers": {"skyuse": stdio}},
                "claude": {"mcpServers": {"skyuse": local}},
                "gemini": {"mcpServers": {"skyuse": local}},
                "zed": {"context_servers": {"skyuse": local}},
                "antigravity": {"mcpServers": {"skyuse": {**local, "enabledTools": tools}}},
                "copilot": {"mcpServers": {"skyuse": {"type": "local", **local, "tools": tools}}},
                "opencode": {"mcp": {"servers": {"skyuse": {"type": "local", "command": [command, *args]}}}},
            }
            self.assertEqual(CLIENTS, tuple(expected))
            for client, wanted in expected.items():
                with self.subTest(client=client, command=command):
                    rendered = json.dumps(profile(client, supplied), ensure_ascii=False)
                    self.assertEqual(json.loads(rendered), wanted)
                    self.assertEqual(json.dumps(supplied), before)

    def test_only_cline_cli_protects_windows_shell_paths(self):
        data = {"command": r"C:\Demo&QA\python.exe", "args": ["-I", r"C:\Work(2)\skytools.py"]}
        actual = profile("cline-cli", data)["mcpServers"]["skyuse"]["transport"]
        self.assertEqual(actual["command"], '"'+data["command"]+'"')
        self.assertEqual(actual["args"], ['-I', '"'+data["args"][1]+'"'])
        self.assertEqual(profile("cline", data)["mcpServers"]["skyuse"], data)
        for unsafe in ("%TEMP%", "!var!", '"', "\r\n", "a\\"):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                profile("cline-cli", {**data, "args": ["-I", unsafe]})

    def test_results_share_no_mutable_lists(self):
        local = {"command": "python", "args": ["skytools.py"]}
        for client, key in (("antigravity", "enabledTools"), ("copilot", "tools")):
            entry = profile(client, local)["mcpServers"]["skyuse"]
            entry["args"].clear()
            entry[key].append("*")
            fresh = profile(client, local)["mcpServers"]["skyuse"]
            self.assertEqual(fresh["args"], ["skytools.py"])
            self.assertNotIn("*", fresh[key])

    def test_invalid_inputs_fail_without_echoing_configuration(self):
        local = {"command": "python", "args": ["skytools.py"]}
        with self.assertRaisesRegex(ValueError, "Unknown MCP client"):
            profile("other", local)
        for server in (None, {}, {"url": "https://example.invalid"}, {"command": "python"},
                       {**local, "command": " "}, {**local, "command": 123},
                       {**local, "command": "https://example.invalid"},
                       {**local, "args": "skytools.py"}, {**local, "args": ["example\0invalid"]},
                       {**local, "args": [None]}):
            with self.subTest(server=server):
                with self.assertRaises(ValueError) as raised:
                    profile("cline", server)
                self.assertNotIn("example", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
