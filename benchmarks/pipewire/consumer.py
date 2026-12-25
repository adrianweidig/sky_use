"""Verify one synthetic PipeWire window and its lifetime in an isolated Linux guest."""
import json
import os
from pathlib import Path
import socket
import struct
import sys
import threading
from time import monotonic, sleep
from unittest.mock import patch


def check(ok, label):
    if not ok:
        raise RuntimeError(label)


def process_start(pid):
    try:
        # Field 3 is the state and field 22 is the start time. Never log the command.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (FileNotFoundError, ProcessLookupError):
        return None
    return None if fields[0] in ("X", "Z") else int(fields[19])


def fixture():
    env = os.environ
    check(sys.platform == "linux" and sys.flags.isolated and Path("/.dockerenv").is_file()
          and env.get("SKYUSE_PRIVATE_SOURCE_FIXTURE") == "1", "fixture_required")
    check(not any(env.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")),
          "desktop_present")
    check({name for _, name in socket.if_nameindex()} == {"lo"}, "network_not_isolated")
    runtime = Path(env["XDG_RUNTIME_DIR"])
    remote = runtime / "pipewire-0"
    check(runtime.is_absolute() and remote.resolve(strict=True) == remote and remote.is_socket()
          and env.get("PIPEWIRE_RUNTIME_DIR", str(runtime)) == str(runtime)
          and env.get("PIPEWIRE_REMOTE", "pipewire-0") == "pipewire-0", "fixture_socket_required")
    # Require the test socket to be visible in this network namespace.
    check(any(row.split()[7:] == [str(remote)] for row in Path("/proc/net/unix").read_text().splitlines()),
          "foreign_socket")
    ids = [int(env["SKYUSE_PW_" + k]) for k in ("RED_ID", "RED_SERIAL", "BLUE_ID", "BLUE_SERIAL", "BLUE_PID")]
    red, red_serial, blue, blue_serial, pid = ids
    check(min(ids) > 0 and red != blue and red_serial != blue_serial and pid != os.getpid(),
          "distinct_publishers_required")
    mode = env.get("SKYUSE_PW_STOP_MODE", "loss")
    check(mode in ("loss", "closed"), "unknown_stop_mode")
    return remote, blue, blue_serial, pid, mode


class PortalBus:
    """Simulate D-Bus only. Pass a real PipeWire socket via a Unix FD list."""

    session = "/org/freedesktop/portal/desktop/session/1_42/blue"

    def __init__(self, portal, gio, variant, remote, node, serial):
        self.p, self.gio, self.v = portal, gio, variant
        self.remote, self.node, self.serial = remote, node, serial
        self.callbacks = {}
        self.calls = []

    def get_unique_name(self):
        return ":1.42"

    def signal_subscribe(self, name, interface, member, path, arg, flags, callback, user):
        check(name == self.p.BUS and (interface, member, path) in (
            (self.p.REQUEST, "Response", None), (self.p.SESSION, "Closed", self.session)), "unexpected_signal")
        key = 1 if member == "Response" else 2
        self.callbacks[key] = callback
        return key

    def signal_unsubscribe(self, index):
        del self.callbacks[index]

    def closed(self):
        self.callbacks[2](self, self.p.BUS, self.session, self.p.SESSION, "Closed", self.v("()", ()), None)

    def call_sync(self, name, path, interface, method, args, *_):
        p, v = self.p, self.v
        self.calls.append(method)
        check(name == p.BUS, "unknown_bus")
        if method == "Close":
            check((path, interface) == (self.session, p.SESSION), "unexpected_session")
            return v("()", ())
        check(path == p.PATH, "unexpected_object")
        if method == "GetAll":
            check(args.unpack() == (p.API,), "unexpected_properties")
            return v("(a{sv})", ({"AvailableSourceTypes": v("u", 2)},))
        check(interface == p.API, "unexpected_interface")
        *params, opts = args.unpack()
        handle = p.PATH + "/request/1_42/" + opts["handle_token"]
        if method == "CreateSession":
            result = {"session_handle": v("s", self.session)}
        elif method == "SelectSources":
            check(params == [self.session] and opts["types"] == 2 and opts["multiple"] is False, "wrong_scope")
            result = {}
        else:
            check(method == "Start" and params == [self.session, ""], "unexpected_request")
            props = {"source_type": v("u", 2), "pipewire-serial": v("t", self.serial)}
            result = {"streams": v("a(ua{sv})", [(self.node, props)])}
        self.callbacks[1](self, p.BUS, handle, p.REQUEST, "Response", v("(ua{sv})", (0, result)), None)
        return v("(o)", (handle,))

    def call_with_unix_fd_list_sync(self, name, path, interface, method, args, *_):
        p = self.p
        check((name, path, interface, method) == (p.BUS, p.PATH, p.API, "OpenPipeWireRemote")
              and args.unpack() == (self.session, {}), "wrong_remote")
        self.calls.append(method)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.connect(str(self.remote))
            pid, _, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            check(pid > 0 and Path(f"/proc/{pid}/comm").read_text().strip() == "pipewire", "foreign_daemon")
            fds = self.gio.UnixFDList.new()
            handle = fds.append(conn.fileno())  # GUnixFDList owns a duplicate.
        return self.v("(h)", (handle,)), fds


def run():
    remote, node, serial, pid, mode = fixture()
    start = process_start(pid)
    check(start is not None, "blue_not_running")
    sys.path.insert(0, "/src/scripts")
    import desktop_portal as portal
    from portable_stream import Feed
    from gi.repository import Gio, GLib

    class AuditedFeed(Feed):
        # Check each frame here, even if a faster frame replaces it before read().
        checked = 0
        wrong = 0
        last_at = None
        first_rgb = None

        def push(self, pixels, at=None):
            super().push(pixels, at)
            frame = self.latest
            check(frame is not None and frame.frame == self.checked + 1, "invalid_frame_sequence")
            check(self.last_at is None or frame.at > self.last_at, "non_increasing_timestamp")
            self.last_at = frame.at
            with frame.crop() as rgb:
                self.first_rgb = self.first_rgb or rgb.getpixel((0, 0))
                red, green, blue = rgb.getextrema()
                if red[1] > 45 or green[1] > 45 or blue[0] < 205:
                    self.wrong += 1
            self.checked += 1

    def alive():
        return process_start(pid) == start

    bus = PortalBus(portal, Gio, GLib.Variant, remote, node, serial)
    errors = []

    def record_failure(args):
        errors.append(args.exc_type.__name__)

    with patch.object(Gio, "bus_get_sync", return_value=bus), patch.object(threading, "excepthook", record_failure):
        sub = portal.Subscription()
        try:
            check(sub.ready.wait(12) and not sub.reason, "subscription_failed")
            video = sub.pipeline.get_by_name("video")
            check(video.get_factory().get_name() == "pipewiresrc", "wrong_source")
            check(video.get_property("target-object") == str(serial), "wrong_serial")
            feed = AuditedFeed(1, sub.size)
            sub.feed = feed
            sub.attached.set()
            order = []
            for _ in range(5):
                frame = feed.read(after=order[-1] if order else 0, timeout=3)
                check(frame is not None and (not order or frame.frame > order[-1]), "missing_frame")
                order.append(frame.frame)
            deadline = monotonic() + 1
            while feed.checked < order[-1] and monotonic() < deadline:
                sleep(.005)
            check(feed.checked >= order[-1] and not feed.wrong and alive() and not feed.closed.is_set(), "not_blue")
            print("READY_BLUE", flush=True)
            if mode == "loss":
                deadline = monotonic() + 12
                while alive() and monotonic() < deadline:
                    sleep(.02)
                check(not alive(), "publisher_still_running")
                end = "source_loss"
            else:
                end = "explicit_closed"
                bus.closed()
            # In loss mode only the source disappearing may stop the worker.
            check(feed.closed.wait(3), "feed_still_open")
            sub.thread.join(3)
            check(not sub.thread.is_alive() and not errors, "worker_cleanup_failed")
            check(sub.stop.is_set() == (mode == "closed"), "unexpected_stop_path")
            check(not feed.wrong and feed.checked == feed.seq, "source_mismatch")
            check(feed.latest is None and feed.reason == sub.reason and sub.reason, "uncleared_feed")
            try:
                feed.read(timeout=0)
            except RuntimeError as err:
                check(str(err) == feed.reason, "inconsistent_stop_reason")
            else:
                raise RuntimeError("stale_frame_readable")
            check(not bus.callbacks and bus.calls == ["GetAll", "CreateSession", "SelectSources", "Start",
                  "OpenPipeWireRemote", "Close"], "session_not_closed")
            check(sub.pipeline.get_state(0)[1] == sub.gst.State.NULL, "pipeline_not_null")
            print(json.dumps({"result": "ok", "end": end, "blue_id": node, "blue_serial": serial, "size": feed.size,
                              "frames_read": order, "frames_checked": feed.checked, "wrong_frames": feed.wrong,
                              "first_rgb": feed.first_rgb, "feed_cleared": True, "worker_stopped": True}), flush=True)
        except Exception:
            print(json.dumps({"calls": bus.calls, "reason": sub.reason,
                              "frames_checked": getattr(sub.feed, "checked", 0),
                              "wrong_frames": getattr(sub.feed, "wrong", 0),
                              "first_rgb": getattr(sub.feed, "first_rgb", None),
                              "worker_errors": errors}), file=sys.stderr, flush=True)
            raise
        finally:
            sub.close()


if __name__ == "__main__":
    run()
