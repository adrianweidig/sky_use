"""Passive Wayland discovery with a fake session bus and no portal, display or models."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import desktop_portal as portal
import skyportable


class BusError(Exception):
    pass


class Capabilities(unittest.TestCase):
    def setUp(self):
        self.address = "unix:path=/run/user/1234/bus"
        self.enterContext(patch.dict(os.environ, DBUS_SESSION_BUS_ADDRESS=self.address))
        self.enterContext(patch.object(portal, "Subscription", side_effect=AssertionError("picker")))
        self.timer = self.enterContext(patch.object(portal.threading, "Timer"))
        self.cancel = Mock()
        self.cancel.is_cancelled.return_value = False
        self.bus = Mock()
        self.bus.call_sync.side_effect = self.read
        self.connect = Mock(return_value=self.bus)
        gio = SimpleNamespace(
            Cancellable=SimpleNamespace(new=lambda: self.cancel),
            DBusConnectionFlags=SimpleNamespace(AUTHENTICATION_CLIENT=1, MESSAGE_BUS_CONNECTION=8),
            DBusConnection=SimpleNamespace(new_for_address_sync=self.connect),
            DBusCallFlags=SimpleNamespace(NO_AUTO_START=2),
            DBusError=SimpleNamespace(get_remote_error=lambda error: error.args[0]),
            dbus_is_unique_name=lambda name: name.startswith(":"))
        glib = SimpleNamespace(Error=BusError, Variant=lambda sig, value: (sig, value),
                               VariantType=SimpleNamespace(new=lambda sig: sig))
        repository = SimpleNamespace(Gio=gio, GLib=glib)
        self.enterContext(patch.dict(sys.modules, {"gi": SimpleNamespace(repository=repository),
                                                    "gi.repository": repository}))
        self.owners = iter([":1.8", ":1.8"])
        self.props = {
            portal.API: {"version": 6, "AvailableSourceTypes": 3},
            portal.REMOTE: {"version": 2, "AvailableDeviceTypes": 7},
        }

    def read(self, destination, path, interface, method, params, reply, flags, timeout, cancel):
        self.assertEqual(flags, 2)
        self.assertIs(cancel, self.cancel)
        self.assertTrue(0 < timeout <= 250)
        if method == "GetNameOwner":
            self.assertEqual((destination, path, interface, params, reply),
                             (portal.DBUS, "/org/freedesktop/DBus", portal.DBUS, ("(s)", (portal.BUS,)), "(s)"))
            owner = next(self.owners)
            if owner is None:
                raise BusError(portal.DBUS + ".Error.NameHasNoOwner")
            return SimpleNamespace(unpack=lambda: (owner,))
        self.assertEqual((destination, path, interface, method, reply),
                         (":1.8", portal.PATH, "org.freedesktop.DBus.Properties", "GetAll", "(a{sv})"))
        self.assertEqual(params[0], "(s)")
        values = self.props[params[1][0]]
        if isinstance(values, Exception):
            raise values

        def lookup(key, expected):
            self.assertEqual(expected, "u")
            value = values.get(key)
            if type(value) is int and 0 <= value < 2**32:
                return SimpleNamespace(get_uint32=lambda: value)
        return SimpleNamespace(get_child_value=lambda i: SimpleNamespace(lookup_value=lookup))

    def probe(self, reason):
        result = portal.capabilities()
        self.assertEqual(result["reason"], reason)
        self.assertTrue(result["next_action"])
        self.assertFalse(result["input"])
        self.assertEqual(result["input_blockers"], ["window_confinement_not_guaranteed", "escape_not_guaranteed"])
        for value in (self.address, ":1.8", "private"):
            self.assertNotIn(value, json.dumps(result))
        return result

    def test_reads_only_running_owner_and_never_grants_input(self):
        report = self.probe("window_offered")
        self.assertEqual(report["screencast"], self.props[portal.API])
        self.assertEqual(report["remote_desktop"], self.props[portal.REMOTE])
        self.assertEqual(report["next_action"], "select_one_window")
        self.connect.assert_called_once_with(self.address, 9, None, self.cancel)
        self.assertEqual(self.bus.call_sync.call_count, 4)
        self.bus.close_sync.assert_called_once_with(None)
        self.timer.return_value.cancel.assert_called_once()
        self.timer.return_value.join.assert_called_once()

    def test_no_discovery_launch_or_network_fallback(self):
        for address in ("", "autolaunch:", "tcp:host=localhost,port=123", "unix:tmpdir=/tmp",
                        self.address + ";autolaunch:", self.address + ",other=value", "unix:path=relative"):
            with self.subTest(address=address), patch.dict(os.environ, DBUS_SESSION_BUS_ADDRESS=address):
                self.probe("unsupported_bus_address" if address else "session_bus_missing")
        with patch.dict(sys.modules, {"gi.repository": None}):
            self.probe("gio_unavailable")
        self.connect.assert_not_called()
        self.timer.assert_not_called()

    def test_no_owner_no_portal_methods(self):
        self.owners = iter([None])
        self.probe("portal_not_running")
        self.assertEqual(self.bus.call_sync.call_count, 1)
        self.bus.close_sync.assert_called_once_with(None)

    def test_owner_change_discards_both_results(self):
        for end in (None, ":1.9"):
            with self.subTest(end=end):
                self.owners = iter([":1.8", end])
                result = self.probe("portal_changed")
                self.assertNotIn("screencast", result)
                self.assertNotIn("remote_desktop", result)
        self.owners = iter([portal.BUS])
        self.probe("probe_failed")

    def test_old_monitor_only_and_malformed_sources(self):
        for version, mask, expected in ((2, 2, "source_type_unavailable"), (3, 5, "window_not_offered"),
                                        (0, 3, "screencast_unavailable"), (5, True, "screencast_unavailable"),
                                        (5, -1, "screencast_unavailable")):
            with self.subTest(version=version, mask=mask):
                self.owners = iter([":1.8", ":1.8"])
                self.props[portal.API] = dict(version=version, AvailableSourceTypes=mask)
                self.probe(expected)

    def test_optional_remote_desktop_absence_does_not_hide_window_support(self):
        self.props[portal.REMOTE] = BusError(portal.DBUS + ".Error.UnknownInterface")
        self.assertEqual(self.probe("window_offered")["remote_desktop"], {"reason": "not_exposed"})
        self.owners = iter([":1.8", ":1.8"])
        self.props[portal.API] = BusError("private")
        self.props[portal.REMOTE] = {"version": 2, "AvailableDeviceTypes": "private"}
        result = self.probe("screencast_unavailable")
        self.assertEqual(result["screencast"], {"reason": "unavailable"})
        self.assertEqual(result["remote_desktop"], {"reason": "invalid_properties"})

    def test_failed_connection_and_expired_budget_are_safe(self):
        self.connect.side_effect = BusError("private")
        self.probe("probe_failed")
        self.bus.close_sync.assert_not_called()
        self.connect.side_effect = None
        self.cancel.is_cancelled.return_value = True
        self.bus.call_sync.side_effect = BusError("private")
        self.bus.close_sync.side_effect = BusError("private")
        self.probe("probe_timeout")
        self.timer.assert_called_with(.8, self.cancel.cancel)
        self.bus.close_sync.assert_called_once_with(None)

    def test_status_is_passive_and_specific_to_wayland(self):
        pool = skyportable.Sessions()
        self.addCleanup(pool.close)
        self.enterContext(patch.object(skyportable.Settings, "load", return_value=SimpleNamespace(decision=None)))
        self.enterContext(patch("skydive_pipeline.task.connection_status", return_value={}))
        self.enterContext(patch.object(skyportable, "architecture", return_value="fixture"))
        self.enterContext(patch.object(skyportable.shutil, "which", return_value=None))
        pool.discovery.driver = portal.Driver()
        status = pool.invoke("skyuse_status", {})
        self.assertEqual(status["wayland"]["reason"], "window_offered")
        self.assertEqual(status["session_modes"], ["observe"])
        self.assertTrue(status["read_only"])
        self.assertFalse(status["input"] or status["active"])
        self.assertIsNone(pool.discovery.driver.source)
        pool.discovery.driver = Mock(read_only=False, input=True)
        self.assertNotIn("wayland", pool.invoke("skyuse_status", {}))
        self.connect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
