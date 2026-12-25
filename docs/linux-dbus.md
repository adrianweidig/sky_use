# Linux native client and D-Bus

The [optional client](../vendor/freefall/clients/linux) needs Rust 1.89 or newer. The other Rust packages keep their workspace minimum. The client uses [zbus 6.8.0](https://docs.rs/zbus/6.8.0/zbus/#synchronous-programs) on its existing synchronous workers. AT-SPI calls have a 1.5 s limit. Portal methods have a 10 s limit and the user has up to 120 s to answer a picker.

The client listens for a request's response before sending the method call. A timeout drops the stream and releases its subscription. The stop shortcut uses a separate worker and checks both the bound session and the shortcut identifier. A private Wayland session still requires a confirmed window source. The desktop controls access to the screen, input devices and global shortcuts.

zbus 6 incorporates the previously separate [zvariant](https://rustsec.org/advisories/RUSTSEC-2026-0370.html), [zbus_names](https://rustsec.org/advisories/RUSTSEC-2026-0371.html) and [zvariant_derive](https://rustsec.org/advisories/RUSTSEC-2026-0372.html) crates. These were maintenance notices. The [lockfile](../vendor/freefall/clients/Cargo.lock) no longer includes those crates and [cargo-deny](../vendor/freefall/clients/deny.toml) has no advisory exceptions.

## Private windows and background actions

Start with an open test application and a configured local companion. Replace `APP` with its process name. On Wayland, build with PipeWire and choose the matching window in the desktop picker. Start a guide before authorizing any background action.

```sh
skyuse native build --pipewire
skyuse native --private APP --mode guide --text "Show me the Save button"
skyuse native --private APP --mode background --text "Type Example into the Title field"
```

* **X11** matches windows to the bound process and checks its start time. Private capture blanks pixels outside those windows. The [GTK 4 integration](https://github.com/walidboulanouar/freefall/pull/2364) accounts for client-side shadows, scaling and separate popovers. Ambiguous screen matches are discarded.
* **Wayland** lets the portal choose the image source. It cannot certify that its owner matches the AT-SPI target. Stop if the selected window is wrong. A build without PipeWire rejects a Wayland run before the picker opens. A stale restore token allows one fresh request. Declining a picker ends the request. PipeWire frames retain the client callback time across repeated reads, so a cached frame captured before a command cannot become new evidence solely by being read again. This time measures delivery to the callback, not compositor latency.
* **Background** binds accessibility actions to the application. A button can expose `press #N` without supporting `type #N`. Following [the element capability change](https://github.com/walidboulanouar/freefall/pull/2408), a text-like control without AT-SPI EditableText reports `can_type: false`. Both the planner and the client reject direct insertion there. The client checks editability again when acting. An unsupported insertion does not trigger a fallback to global keystrokes.
* **Stop** with two Esc presses on X11, the specific shortcut printed by the client on Wayland, or `skyuse native stop` from another terminal on the same account. GNOME requests Ctrl+Super+Esc to avoid a reserved key combination. The compositor must confirm a usable binding. Check the printed alternatives if it declines. [Local spoken replies](voice-issues.md) require a separate `--tts system` choice.

### Remember a portal choice

By default the native Wayland client requests a selection without reading or storing restore tokens. Where supported, set `FREEFALL_PORTAL_REMEMBER=1` on each invocation that may remember or reuse a selection. The portal decides when to ask and whether reuse is permitted.

```sh
FREEFALL_PORTAL_REMEMBER=1 skyuse native --pipewire --private APP --mode guide --text "Show me the Save button"
```

The client separates screen, named application and input scopes. It never saves a PID-based choice. ScreenCast version 4 or RemoteDesktop version 2 is required for restoration. To choose again, omit the variable. Remove the corresponding local token under `~/.freefall/portal-restore/` to forget it and use the desktop's permissions panel to revoke a grant.

## Reproduce the checks

Use a disposable Linux environment with a writable checkout, a normal account listed in `/etc/passwd`, no host display or D-Bus socket, and no credentials. For Debian 13, prepare these packages and the pinned Cargo dependencies before taking the test environment offline.

```sh
apt-get install --no-install-recommends build-essential pkg-config dbus-daemon dbus-x11 \
  xvfb xauth at-spi2-core python3-gi gir1.2-gtk-3.0 gir1.2-gtk-4.0 \
  libpipewire-0.3-dev libclang1-19 libclang-common-19-dev
cd vendor/freefall/clients
cargo fetch --locked --target "$(rustc -vV | sed -n 's/^host: //p')"
```

Run the following as the unprivileged test user, from the clients directory. To include a loopback session with the scripted fake model, set `FREEFALL_PYTHON` to an interpreter containing the bundled Python companion and its dependencies. Leave it unset for the desktop-only test.

```sh
export CARGO_NET_OFFLINE=true
cargo test --locked -p freefall-linux --lib portal_dbus -- --include-ignored
FREEFALL_REQUIRE_GTK4=1 bash linux/scripts/e2e.sh
FREEFALL_PYTHON=python3 FREEFALL_E2E_STAY=1 bash linux/scripts/e2e.sh
FREEFALL_PYTHON=python3 FREEFALL_E2E_STAY=1 FREEFALL_E2E_WINDOW=1 bash linux/scripts/e2e.sh
export LIBCLANG_PATH=/usr/lib/llvm-19/lib
cargo test --locked -p freefall-linux --lib --features pipewire pw::
cargo build --locked -p freefall-linux --bin freefall-linux --features pipewire
```

The [portal tests](../vendor/freefall/clients/linux/src/portal_dbus/isolated.rs) each start a private Unix bus. A fixture returns a signal before the method reply, cancels a picker, withholds a response, advertises cursor capabilities and sends valid and unrelated shortcut activations. The [Xvfb tests](../vendor/freefall/clients/linux/tests/xvfb_e2e.rs) use GTK 3 and 4 windows on their own X server and bus. They check private capture, password-field redaction, AT-SPI button and text actions, popover placement and synthetic Escape events. The PipeWire tests use synthetic buffers. A real Wayland picker, compositor binding, Chrome session and live audio devices are outside these tests.

The two `FREEFALL_E2E_STAY` commands require Python with the companion's MCP extra. Each runs the Rust client against a loopback brain. The second also isolates one window within the target process. See the [MCP example and issue index](linux-issues.md).
