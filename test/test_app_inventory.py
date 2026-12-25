"""Synthetic application-registration fixtures. No OS catalog or programs opened."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import json
from pathlib import Path
import plistlib
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))
from skydive_pipeline import app_inventory as apps


AUMID = "Fixture.Editor_123456789abcd!App"
EXE = r"C:\Example Suite\Fixture.exe"


class ProcessBindingTests(unittest.TestCase):
    def test_require_the_same_owner_before_and_after_the_query(self):
        state = dict(pid=21,closed=0)

        def owner(hwnd, out):
            self.assertEqual(hwnd,77)
            out._obj.value = state["pid"]
            return 1

        def acquire(access,inherit,pid):
            self.assertEqual((access,inherit,pid),(0x1000,False,21))
            return 99

        def close(proc):
            self.assertEqual(proc,99)
            state["closed"] += 1

        def image(proc,flags,dest,size):
            dest.value = EXE
            return True

        def appid(proc,size,dest):
            dest.value = AUMID
            if state.get("changed"):
                state["pid"] = 22
            return 0

        with patch.object(apps,"_process_api",return_value=(owner,acquire,close,image,appid)):
            self.assertTrue(apps.matches_window("77.21","windows_exe",EXE.lower()))
            self.assertFalse(apps.matches_window("77.21","windows_exe",r"D:\Other\Fixture.exe"))
            self.assertTrue(apps.matches_window("77.21","windows_aumid",AUMID))
            self.assertFalse(apps.matches_window("77.21","windows_aumid",AUMID+"2"))
            state["changed"] = True
            self.assertFalse(apps.matches_window("77.21","windows_aumid",AUMID))
            self.assertFalse(apps.matches_window("77.21","windows_aumid",AUMID))
            self.assertEqual(state["closed"],5)

    def test_missing_process_api_or_invalid_id_has_no_fallback(self):
        with patch.object(apps,"_process_api",return_value=None) as api:
            for value in (None, "0.12", "99.0", "77.4294967296", "18446744073709551616.77", "77.12-"):
                self.assertFalse(apps.matches_window(value,"windows_exe",EXE))
            api.assert_not_called()
            self.assertFalse(apps.matches_window("77.12","windows_aumid",AUMID))
            api.assert_called_once()


def shortcut(path=EXE, flags=0x9B, *, unicode=True, remote=False):
    """Minimal local LinkInfo with an ID list and empty path suffix."""
    header = bytearray(76)
    header[:20] = apps._HEADER
    struct.pack_into("<I", header, 20, flags)
    ansi = path.encode("ascii", "replace") + b"\0"
    wide = path.encode("utf-16le") + b"\0\0"
    info = bytearray(36 if unicode else 28)
    start = len(info)
    info.extend(ansi + b"\0")
    if unicode:
        pos = len(info)
        info.extend(wide + b"\0\0")
        struct.pack_into("<II", info, 28, pos, pos + len(wide))
    struct.pack_into("<7I", info, 0, len(info), start, 3 if remote else 1, 0, start, 0, start + len(ansi))
    return bytes(header + b"\x02\0\0\0" + info)


class Registry:
    HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE = "user", "machine"
    KEY_READ, KEY_WOW64_32KEY, KEY_WOW64_64KEY, REG_SZ = 1, 2, 4, 1

    def __init__(self):
        self.opened = set()
        self.entries = {
            "App Paths": {
                "Fixture.exe": {"": '"' + EXE + '"'},
                "Other.exe": {"": EXE},
                "Plugin.exe": {"": '"C:\\Example Suite\\Plugin.exe" --option'},
            },
            "Uninstall": {
                "one": {"DisplayName": "Fixture Studio"},
                "two": {"DisplayName": "Fixture Tools"},
                "three": {"DisplayName": "Fixture Component", "SystemComponent": 1},
                "four": {"DisplayName": "not-a-program.pdf"},
            },
        }

    @contextmanager
    def OpenKey(self, root, key, reserved, mode):
        if isinstance(root, dict):
            if key not in root:
                raise FileNotFoundError(key)
            yield root[key]
        else:
            section = key.split("\\")[-1]
            self.opened.add((root, mode, section))
            yield self.entries[section]

    @staticmethod
    def QueryInfoKey(root):
        return (len(root),)

    @staticmethod
    def EnumKey(root, idx):
        return list(root)[idx]

    @staticmethod
    def QueryValueEx(root, name):
        if name not in ("SystemComponent", "DisplayName", ""):
            raise AssertionError("Unexpected registry value requested")
        if name not in root:
            raise FileNotFoundError
        return root[name], 1


class InventoryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def test_windows_shortcut_parses_local_paths_without_shell(self):
        with patch.object(apps, "_local", return_value=True), patch.object(Path, "is_file", return_value=True):
            self.assertEqual(apps._shortcut(shortcut()), EXE)
            self.assertEqual(apps._shortcut(shortcut(unicode=False)), EXE)
            name = r"C:\Example Suite\Prüfung.exe"
            self.assertEqual(apps._shortcut(shortcut(name)), name)
        with patch.object(apps, "_local", side_effect=AssertionError("Rejected before filesystem access")):
            for data in (shortcut(flags=0xBB), shortcut(flags=0x209B), shortcut(remote=True),
                         shortcut()[:-5], b"bad", shortcut(r"\\host\share\x.exe"), shortcut("example.txt")):
                self.assertEqual(apps._shortcut(data), "")
            for target in (EXE + " /arg", r"C:\Temp\Fixture.exe", r"C:\Example\..\Fixture.exe",
                           r"C:\Example\cmd.exe", r"C:\Example\unins001.exe", r"C:\Example\app.exe:part.exe",
                           r"\\?\C:\Fixture.exe", r"\\server\Fixture.exe", "relative.exe", "file:///test.exe"):
                self.assertEqual(apps._exe(target), "")

    def test_windows_catalog_merges_aliases_and_uses_both_registry_views(self):
        reg = Registry()
        menu = self.root / "Programs"
        menu.mkdir()
        (menu / "Fixture Studio.lnk").write_bytes(shortcut())
        (menu / "Do not run.lnk").write_bytes(shortcut(flags=0xBB))
        packages = [{"Name": "Fixture Paint", "AppID": AUMID},
                    {"Name": "Bad", "AppID": AUMID + " --bad"}, {"Name": "Document.txt", "AppID": AUMID}]
        original = apps._local
        def local(path, mounts=()):
            return str(path) == EXE or original(path, mounts)
        with (patch.dict(sys.modules, {"winreg": reg}), patch.object(apps.sys, "platform", "win32"),
              patch.object(apps, "_package_api", return_value=None),
              patch.object(apps, "_menus", return_value=[menu]), patch.object(apps, "_start_apps", return_value=packages),
              patch.object(apps, "_local", side_effect=local), patch.object(Path, "is_file", return_value=True)):
            rows, warnings = apps.inventory()
            self.assertFalse(warnings)
            self.assertEqual([x["name"] for x in rows], ["Fixture Paint", "Fixture Studio", "Fixture Tools"])
            self.assertEqual([x["target"] for x in rows], [AUMID, EXE, ""])
            self.assertIn("Fixture.exe", rows[1]["aliases"])
            self.assertEqual(rows[1]["source"], "start_menu")
            self.assertEqual(len(reg.opened), 8)
            reg.opened.clear()
            with patch.object(apps, "_read", wraps=apps._read) as files:
                self.assertTrue(apps.valid_target("windows_exe", EXE))
                files.assert_not_called()
                self.assertEqual({key[-1] for key in reg.opened}, {"App Paths"})
                self.assertTrue(apps.valid_target("windows_exe", EXE, "Fixture Studio"))
                files.assert_called_once_with(menu / "Fixture Studio.lnk")
            self.assertTrue(apps.valid_target("windows_exe", EXE, "fixture.exe"))
            self.assertFalse(apps.valid_target("windows_exe", EXE, "Fixture Tools"))
            self.assertFalse(apps.valid_target("windows_exe", r"C:\Example Suite\Unknown.exe"))
            self.assertTrue(apps.valid_target("windows_aumid", AUMID))
            self.assertTrue(apps.valid_target("windows_aumid", AUMID, "Fixture Paint"))
            self.assertFalse(apps.valid_target("windows_aumid", AUMID, "Other"))
            self.assertFalse(apps.valid_target("windows_aumid", "Fixture.Other_123456789abcd!App"))
            self.assertFalse(apps.valid_target("windows_aumid", AUMID + "/test"))
            self.assertFalse(apps.valid_target("installed", EXE))

    def test_windows_package_failures_do_not_expose_diagnostics(self):
        with (patch.dict(sys.modules, {"winreg": Registry()}), patch.object(apps.sys, "platform", "win32"),
              patch.object(apps, "_package_api", return_value=None),
              patch.object(apps, "_menus", return_value=[]), patch.object(apps, "_registry"),
              patch.object(apps, "_start_apps", side_effect=subprocess.TimeoutExpired("sensitive-example", 1))):
            self.assertEqual(apps.inventory(), ([], ["start_apps_unavailable"]))
            self.assertFalse(apps.valid_target("windows_aumid", AUMID))

    def test_native_lookup_binds_id_name_and_balances_com(self):
        state = dict(init=0, package=122, parsed=0, identifier=AUMID, name="Fixture Editor", named=0)
        released, allocated, done, calls = [], [], [], []

        def packages(family, count, names, size, buf):
            self.assertEqual(family, AUMID.partition("!")[0])
            self.assertIsNone(names)
            self.assertIsNone(buf)
            count._obj.value, size._obj.value = 1, 25
            calls.append("family")
            return state["package"]

        def initialize(reserved, mode):
            self.assertEqual(mode, 2)
            calls.append("initialize")
            return state["init"]

        def parse(path, ctx, item, flags, attrs):
            self.assertEqual(path, "shell:AppsFolder\\" + AUMID)
            self.assertEqual((ctx, flags, attrs), (None, 0, None))
            calls.append("parse")
            if not state["parsed"]:
                item._obj.value = 123
            return state["parsed"]

        def get_name(item, form, out):
            self.assertEqual(item.value, 123)
            self.assertIn(form, (0x80018001, 0))
            calls.append(form)
            text = ctypes.create_unicode_buffer(state["identifier"] if form else state["name"])
            allocated.append(text)
            out._obj.value = ctypes.addressof(text)
            return state["named"] if not form else 0

        api = (initialize, lambda: done.append(1), lambda p: released.append(p.value),
               packages, parse, get_name)
        with (patch.object(apps.sys, "platform", "win32"), patch.object(apps, "_package_api", return_value=api),
              patch.object(apps, "_start_apps", side_effect=AssertionError("No PowerShell for native rejections"))):
            for value in (AUMID + "/extra", "shell:AppsFolder\\" + AUMID, "file:///example", AUMID + " --arg"):
                self.assertFalse(apps.valid_target("windows_aumid", value, "Fixture Editor"))
            self.assertEqual(calls, [])
            for init in (0, 1, -2147417850):
                state["init"] = init
                self.assertTrue(apps.valid_target("windows_aumid", AUMID, "fixture editor"))
                self.assertEqual(calls, ["family", "initialize", "parse", 0x80018001, 0])
                self.assertEqual(released, [ctypes.addressof(x) for x in allocated] + [123])
                self.assertEqual(len(done), int(init in (0, 1)))
                calls.clear()
                done.clear()
                released.clear()
                allocated.clear()

            state["init"] = 0
            self.assertFalse(apps.valid_target("windows_aumid", AUMID, "Another Name"))
            state["named"] = -1
            self.assertFalse(apps.valid_target("windows_aumid", AUMID))
            state["identifier"] = "Fixture.Other_123456789abcd!App"
            self.assertFalse(apps.valid_target("windows_aumid", AUMID))
            state["parsed"] = -1
            self.assertFalse(apps.valid_target("windows_aumid", AUMID))
            self.assertEqual(len(done), 4)
            self.assertEqual(len(released), 3 + 3 + 2)
            state["package"] = 0
            calls.clear()
            self.assertFalse(apps.valid_target("windows_aumid", AUMID))
            self.assertEqual(calls, ["family"])

    def test_powershell_launch_is_fixed_native_and_profile_free(self):
        class Kernel:
            @staticmethod
            def GetSystemWindowsDirectoryW(buf, count):
                buf.value = r"C:\SystemRoot"
                return len(buf.value)
            @staticmethod
            def GetCurrentProcess():
                return -1
            @staticmethod
            def IsWow64Process(proc, wow):
                wow._obj.value = 1
                return 1
        result = SimpleNamespace(stdout=json.dumps({"Name": "Fixture", "AppID": AUMID}).encode("utf-8"))
        with (patch.object(apps.ctypes, "windll", SimpleNamespace(kernel32=Kernel()), create=True),
              patch.object(subprocess, "run", return_value=result) as run):
            self.assertEqual(apps._start_apps(), [{"Name": "Fixture", "AppID": AUMID}])
        argv = run.call_args.args[0]
        self.assertIn("Sysnative", argv[0])
        self.assertIn("-NoProfile", argv)
        self.assertIn("StartLayout\\Get-StartApps", argv[-1])
        self.assertNotIn(AUMID, argv[-1])
        self.assertFalse(run.call_args.kwargs.get("shell"))
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_linux_hidden_overrides_and_unsafe_commands(self):
        user, standard = self.root / "user", self.root / "system"
        user.mkdir()
        standard.mkdir()
        def write(root, key, content):
            entry = root / (key + ".desktop")
            entry.write_text("[Desktop Entry]\nType=Application\nName=Fixture " + key + "\n" + content,
                             encoding="utf-8")
            return entry
        active = write(standard, "Editor", "Exec=fixture %U\nTryExec=fixture")
        write(standard, "Disabled", "Exec=fixture")
        write(user, "Disabled", "Hidden=true")
        write(user, "Hidden", "NoDisplay=true\nExec=fixture")
        write(user, "Terminal", "Exec=fixture\nTerminal=true")
        write(user, "Script", "Exec=sh -c 'echo demo'")
        write(user, "Args", "Exec=fixture --unsafe")
        write(user, "Unavailable", "Exec=fixture\nTryExec=missing")
        write(user, "Malformed", "Name=duplicate")
        write(user, "DBus", "Exec=fixture\nDBusActivatable=true")
        write(user, "Path", "Exec=fixture\nPath=/tmp")
        with (patch.object(apps.sys, "platform", "linux"), patch.object(apps, "_xdg_roots", return_value=[user, standard]),
              patch.object(apps, "_remote_mounts", return_value=()),
              patch.object(apps, "_program", side_effect=lambda token, m: "/usr/bin/fixture" if token == "fixture" else None)):
            rows, warnings = apps.inventory()
            self.assertFalse(warnings)
            self.assertEqual([x["target"] for x in rows if x["target"]], [str(active)])
            self.assertEqual(len(rows), 6)
            self.assertTrue(apps.valid_target("linux_desktop", str(active)))
            self.assertFalse(apps.valid_target("linux_desktop", str(active), "Other"))
            identity = next(x["exec_id"] for x in rows if x["target"])
            self.assertTrue(apps.valid_target("linux_desktop", str(active), exec_id=identity))
            with patch.object(apps, "_program", return_value="/usr/local/bin/fixture"):
                self.assertFalse(apps.valid_target("linux_desktop", str(active), exec_id=identity))
            write(user, "Editor", "Hidden=true")
            self.assertFalse(apps.valid_target("linux_desktop", str(active)))
        with patch.object(apps, "_local", side_effect=AssertionError("No path lookup for shell commands")):
            for cmd in ("sh", "env", "bash", "/tmp/tool", "subfolder/tool", "cmd", "python3"):
                self.assertFalse(apps._program(cmd, ()))

    def test_network_and_redirected_entries_are_skipped(self):
        with patch.object(Path, "lstat", side_effect=AssertionError("No remote stat")):
            self.assertFalse(apps._local(self.root / "network/application", (self.root / "network",)))
            self.assertFalse(apps._local(Path("relative")))
            self.assertFalse(apps._local(Path("//host/share/item")))
        original = Path.lstat
        redirect = self.root / "redirect"
        redirect.mkdir()
        (redirect / "bad.desktop").write_bytes(b"fixture")
        def lstat(path):
            if path == redirect:
                return SimpleNamespace(st_file_attributes=0x400, st_mode=0o040755)
            return original(path)
        with patch.object(Path, "lstat", lstat):
            self.assertEqual(list(apps._walk(self.root, ".desktop")), [])
            self.assertFalse(apps._local(redirect / "bad.desktop"))

    def test_mac_bundles_require_local_executable_and_valid_metadata(self):
        def bundle(name, binary):
            app = self.root / (name + ".app")
            folder = app / "Contents/MacOS"
            folder.mkdir(parents=True)
            data = dict(CFBundleDisplayName="Fixture " + name, CFBundleExecutable=binary, CFBundlePackageType="APPL")
            (app / "Contents/Info.plist").write_bytes(plistlib.dumps(data))
            return app
        app = bundle("Editor", "Perform")
        exe = app / "Contents/MacOS/Perform"
        exe.write_bytes(b"neutral fixture")
        exe.chmod(0o755)
        bundle("Missing", "missing")
        bundle("Traversal", "../out")
        with patch.object(apps.sys, "platform", "darwin"), patch.object(apps, "_mac_roots", return_value=[self.root]):
            rows, warnings = apps.inventory()
            self.assertFalse(warnings)
            self.assertEqual(rows, [dict(name="Fixture Editor", kind="mac_bundle", target=str(app),
                                         source="applications", aliases=["Editor", "Perform"])])
            self.assertTrue(apps.valid_target("mac_bundle", str(app)))
            self.assertTrue(apps.valid_target("mac_bundle", str(app), "Perform"))
            self.assertFalse(apps.valid_target("mac_bundle", str(app), "Other"))
            exe.unlink()
            self.assertFalse(apps.valid_target("mac_bundle", str(app)))
            self.assertFalse(apps.valid_target("linux_desktop", str(app)))

    def test_unknown_platform_and_bounded_reads(self):
        file = self.root / "large"
        file.write_bytes(bytes(apps._MAX_FILE + 1))
        self.assertEqual(apps._read(file), b"")
        with patch.object(apps.sys, "platform", "unknown"):
            self.assertEqual(apps.inventory(), ([], ["unsupported_platform"]))
            self.assertFalse(apps.valid_target("windows_exe", EXE))


if __name__ == "__main__":
    unittest.main()
