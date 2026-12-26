# Check single-window sharing on Wayland

SkyUse can observe one window that you choose in the desktop portal. Run `skyuse_status` without a session ID and read `wayland.reason` and `wayland.next_action`. A status check never opens the window picker. Only an explicit `skyuse_start` asks you to share a window.

If you see `window_offered`, use the portal entry from `skyuse_windows` as the window for `skyuse_start`. Choose `access="observe"`, omit `activate` and select exactly one window in the system dialog. The adapter checks the returned source type and rejects an entire display, a virtual monitor or multiple sources. Use `skyuse_stop` to end your own session.

## Status and next steps

| `wayland.reason` | `next_action` | What to do |
|---|---|---|
| `window_offered` | `select_one_window` | Request observation when you are ready to share. The portal advertises window selection. Permission, PipeWire and GStreamer still need to work. |
| `window_not_offered` | `use_window_capable_portal` | Check whether your desktop's ScreenCast backend supports individual windows. Sharing a monitor would exceed this scope. |
| `source_type_unavailable` | `update_desktop_portal` | Check for a ScreenCast implementation with interface version 3 or later. SkyUse needs the selected stream's source type. |
| `session_bus_missing` | `use_desktop_session` | Run the client from your existing graphical login with its session bus environment. |
| `unsupported_bus_address` | `check_session_bus` | Check that the client inherits a single direct local Unix bus address. The probe skips discovery, autolaunch, network addresses and address lists. |
| `gio_unavailable` | `check_python_gi` | Check that the Python interpreter running SkyUse can import Gio and GLib from PyGObject. |
| `portal_not_running` or `screencast_unavailable` | `check_desktop_portal` | Check the desktop's XDG portal and ScreenCast backend. An idle portal may be installed without currently owning its bus name. |
| `portal_changed` or `probe_timeout` | `retry_status` | Retry after the desktop session has settled. The probe discarded the incomplete snapshot. |
| `probe_failed` | `check_session_bus` or `check_desktop_portal` | Check the indicated component and its session access policy. |

When available, `wayland.screencast` reports `version` and `AvailableSourceTypes`. Bit 2 means window selection. `wayland.remote_desktop` reports `version` and `AvailableDeviceTypes`. The masks for keyboard, pointer and touchscreen are 1, 2 and 4 respectively. Each interface can instead report `reason` as `not_exposed`, `unavailable` or `invalid_properties`. A missing RemoteDesktop interface does not prevent ScreenCast observation. [ScreenCast properties and stream metadata](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) and [RemoteDesktop devices and input methods](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html).

## Why input stays disabled

The [RemoteDesktop interface](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html) can grant access to classes of devices. Button and keyboard notifications address a session. For absolute pointer movement a stream identifies the coordinate space. With EIS, the [ScreenCast stream's `mapping_id`](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) can identify a matching libei device region. SkyUse needs two additional guarantees that these interfaces leave unspecified. Every event must reach only the selected window, and SkyUse must independently detect Escape throughout a sequence.

SkyUse therefore reports `input=false`, `read_only=true` and `session_modes=["observe"]` even if all device types are advertised. The two `wayland.input_blockers` are `window_confinement_not_guaranteed` and `escape_not_guaranteed`. The action `use_supported_x11_session` refers to a separate, authorized [X11 desktop session](platforms.md) with the normal safety checks. XWayland within a Wayland login does not enable input.

## What the probe reads

The probe uses a short-lived private connection to the Unix address in `DBUS_SESSION_BUS_ADDRESS`. It checks the current owner of `org.freedesktop.portal.Desktop`, reads the two public property sets from that unique owner and checks ownership again. Each call sets `NO_AUTO_START`. The probe starts no portal service, requests no devices or session and reads no windows or pixels. It returns no bus names, addresses or raw exception messages. [D-Bus activation and name ownership](https://dbus.freedesktop.org/doc/dbus-specification.html) and [Gio call flags](https://docs.gtk.org/gio/flags.DBusCallFlags.html).

The `wayland` probe itself contacts no model. The general status tool separately checks configured model connections. An existing session's regular status reads skip the portal probe. The [regression tests](../test/test_wayland_capabilities.py) use a simulated bus. They do not establish end-to-end compatibility with any particular compositor.
