//! Wayland backends over xdg-desktop-portal (Linux only): ScreenCast capture
//! (frames from PipeWire), RemoteDesktop input for drive mode, and the
//! GlobalShortcuts stop shortcut.
//!
//! For real sessions this needs a portal backend (GNOME, KDE, wlroots,
//! Hyprland) and, for frames, the `pipewire` feature.

use std::collections::HashMap;
use std::rc::Rc;
use std::sync::mpsc::Sender;
use std::time::Duration;

use freefall_client_core::backend::{Capture, Frame, Input};
use freefall_client_core::marks::{FrameMarks, Layout};
use freefall_client_core::plan::{Held, PlannedEvent};
use freefall_client_core::privacy::{CapturePlan, TargetBinding, WindowInfo};
use freefall_client_core::protocol::{DisplayInfo, Mode};
use futures_lite::StreamExt;
use zbus::proxy::{CacheProperties, SignalStream};
use zbus::{Connection, DynamicType, ObjectPath, OwnedFd, OwnedObjectPath, OwnedVariant, Variant, block_on};

use crate::input::{self, Op};
use crate::keysyms;
use crate::monitor;
use crate::pixels::{self, Canvas};
use crate::portal::{self, DESTINATION, OBJECT, Stream};
use crate::restore;

fn e<E: std::fmt::Display>(err: E) -> String {
    format!("portal: {err}")
}

type Options<'a> = HashMap<&'a str, Variant<'a>>;

/// One run is the default even when an older installation saved a token.
#[derive(Clone, Copy)]
enum Restore<'a> {
    Once,
    Remember(Option<&'a str>),
}

fn may_remember(key: &restore::Key, opted_in: Option<&str>, version: impl FnOnce(&str) -> Option<u32>) -> bool {
    if opted_in != Some("1") || !key.remembered() {
        return false;
    }
    let (iface, minimum) = if key.remote { (RD, 2) } else { (SC, 4) };
    version(iface).is_some_and(|v| v >= minimum)
}

/// One portal session on the session bus (closed when dropped).
pub struct Portal {
    conn: Connection,
    tokens: u32,
}

/// A portal method call itself (not the user's answer) must not hang.
const CALL_TIMEOUT: Duration = Duration::from_secs(10);
/// How long a Response may take: the user may be looking at a picker.
const RESPONSE_TIMEOUT: Duration = Duration::from_secs(120);

/// Synchronous desktop workers own the zbus runtime boundary. A signal
/// subscription is established *before* a portal method can answer.
fn subscribe(
    conn: &Connection,
    path: &str,
    iface: &str,
    signal: &'static str,
) -> Result<SignalStream<'static>, String> {
    block_on(async {
        let proxy = zbus::proxy::Builder::<zbus::Proxy>::new(conn)
            .destination(DESTINATION)
            .path(path)
            .interface(iface)
            .cache_properties(CacheProperties::No)
            .build()
            .await
            .map_err(e)?;
        proxy.receive_signal(signal).await.map_err(e)
    })
}

fn portal_call<B: serde::Serialize + DynamicType>(
    conn: &Connection,
    iface: &str,
    method: &str,
    body: &B,
) -> Result<zbus::Message, String> {
    block_on(conn.call_method(Some(DESTINATION), OBJECT, Some(iface), method, body)).map_err(e)
}

fn await_response(
    mut responses: SignalStream<'_>,
    method: &str,
    timeout: Duration,
) -> Result<HashMap<String, OwnedVariant>, String> {
    // Use the same runtime as zbus. An abandoned picker drops the stream
    // and its match rule instead of leaving a thread waiting indefinitely.
    let runtime = zruntime::SharedRuntime::current().map_err(e)?;
    let msg = block_on(runtime.timeout(timeout, responses.next()))
        .map_err(|_| format!("the portal did not answer {method} within {} s", timeout.as_secs()))?
        .ok_or("the portal went away")?;
    let (code, results): (u32, HashMap<String, OwnedVariant>) = msg.body().deserialize().map_err(e)?;
    portal::response(code)?;
    Ok(results)
}

impl Portal {
    pub fn connect() -> Result<Portal, String> {
        let conn = block_on(
            zbus::connection::Builder::session()
                .method_timeout(CALL_TIMEOUT)
                .build(),
        )
        .map_err(e)?;
        Ok(Portal { conn, tokens: 0 })
    }

    fn token(&mut self) -> String {
        self.tokens += 1;
        format!("freefall_{}_{}", std::process::id(), self.tokens)
    }

    /// Call a portal method that answers through a Request object, and wait
    /// for its Response (the user may be looking at a dialog).
    fn request<B>(
        &self,
        iface: &str,
        method: &str,
        token: &str,
        body: &B,
    ) -> Result<HashMap<String, OwnedVariant>, String>
    where
        B: serde::Serialize + DynamicType,
    {
        let unique = self
            .conn
            .unique_name()
            .ok_or("no unique name on the session bus")?
            .to_string();
        let path = portal::request_path(&unique, token);
        let responses = subscribe(&self.conn, &path, "org.freedesktop.portal.Request", "Response")?;
        portal_call(&self.conn, iface, method, body).map_err(|why| format!("{method}: {why}"))?;
        await_response(responses, method, RESPONSE_TIMEOUT).map_err(|why| format!("{method}: {why}"))
    }

    fn session_handle(results: &HashMap<String, OwnedVariant>) -> Result<OwnedObjectPath, String> {
        let v = results.get("session_handle").ok_or("no session handle")?;
        let s: String = match &**v {
            Variant::Str(s) => s.to_string(),
            Variant::ObjectPath(p) => p.to_string(),
            _ => return Err("bad session handle".into()),
        };
        OwnedObjectPath::try_from(s).map_err(e)
    }

    fn create_session(&mut self, iface: &str) -> Result<OwnedObjectPath, String> {
        let token = self.token();
        let session_token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Variant::from(token.as_str()));
        o.insert("session_handle_token", Variant::from(session_token.as_str()));
        let r = self.request(iface, "CreateSession", &token, &(o,))?;
        Self::session_handle(&r)
    }

    /// Start a screencast (and, for drive mode, remote input in the same
    /// session). `private` is the `--private` name in Private mode (a window
    /// source), None for full screen. Shows the compositor's picker unless a
    /// saved restore token for this kind of session still works (public
    /// #2608, `restore`).
    pub fn start(mut self, private: Option<&str>, remote: bool) -> Result<PortalSession, String> {
        let key = restore::Key::new(remote, private);
        let opted_in = std::env::var("FREEFALL_PORTAL_REMEMBER").ok();
        let store = if may_remember(&key, opted_in.as_deref(), |iface| self.property_u32(iface, "version")) {
            restore::store_for(&key)
        } else {
            None
        };
        if store.is_some() {
            eprintln!("Remembering this portal selection if the desktop permits it (FREEFALL_PORTAL_REMEMBER=1).");
        }
        let (session, restored) = restore::start_with(store.as_ref(), &key, |token| {
            let policy = if store.is_some() {
                Restore::Remember(token)
            } else {
                Restore::Once
            };
            self.start_once(private.is_some(), remote, policy)
        })?;
        // A remembered window skips the picker: say which, and how to pick again.
        if let (true, Some(s)) = (restored, &store)
            && let Some(line) = restore::restored_line(&key, s)
        {
            println!("{line}");
        }
        Ok(session)
    }

    /// One try at the whole portal sequence, sending `restore_token` when
    /// given: the session and the new token `Start` returned.
    fn start_once(
        &mut self,
        private: bool,
        remote: bool,
        policy: Restore<'_>,
    ) -> Result<(PortalSession, Option<String>), String> {
        let session = self.create_session(if remote { RD } else { SC })?;
        let started = self.select_and_start(&session, private, remote, policy);
        if started.is_err() {
            // A session left open would keep its grant (and an indicator).
            close_session(&self.conn, &session);
        }
        let (stream, fd, new_token) = started?;
        Ok((
            PortalSession {
                conn: self.conn.clone(),
                handle: session,
                stream,
                fd: Some(fd),
            },
            new_token,
        ))
    }

    fn property_u32(&self, iface: &str, name: &str) -> Option<u32> {
        let reply = portal_call(&self.conn, "org.freedesktop.DBus.Properties", "Get", &(iface, name));
        match &*reply.ok()?.body().deserialize::<OwnedVariant>().ok()? {
            Variant::U32(value) => Some(*value),
            _ => None,
        }
    }

    /// Ask about cursor support *before* SelectSources. Some portals
    /// invalidate the entire session on one unsupported option (#2381).
    fn embedded_cursor(&self) -> bool {
        self.property_u32(SC, "AvailableCursorModes")
            .is_some_and(|flags| flags & portal::CURSOR_EMBEDDED != 0)
    }

    fn select_and_start(
        &mut self,
        session: &OwnedObjectPath,
        private: bool,
        remote: bool,
        policy: Restore<'_>,
    ) -> Result<(Stream, OwnedFd, Option<String>), String> {
        let handle = ObjectPath::from(session);
        if remote {
            let token = self.token();
            let mut o = Options::new();
            o.insert("handle_token", Variant::from(token.as_str()));
            o.insert("types", Variant::from(portal::DEVICE_KEYBOARD | portal::DEVICE_POINTER));
            add_restore(&mut o, remote, restore::Step::SelectDevices, policy);
            self.request(RD, "SelectDevices", &token, &(&handle, o))?;
        }
        let token = self.token();
        let mut sources = Options::new();
        sources.insert("handle_token", Variant::from(token.as_str()));
        sources.insert("types", Variant::from(portal::source_type(private)));
        sources.insert("multiple", Variant::from(false));
        if self.embedded_cursor() {
            sources.insert("cursor_mode", Variant::from(portal::CURSOR_EMBEDDED));
        }
        add_restore(&mut sources, remote, restore::Step::SelectSources, policy);
        self.request(SC, "SelectSources", &token, &(&handle, sources))?;
        let token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Variant::from(token.as_str()));
        let results = self.request(if remote { RD } else { SC }, "Start", &token, &(&handle, "", o))?;
        let streams = results.get("streams").map(|v| parse_streams(v)).unwrap_or_default();
        let stream = streams.into_iter().next().ok_or("the portal started no stream")?;
        if private {
            portal::validate_private_source(&stream)?;
        }
        let new_token = results.get("restore_token").and_then(|v| match &**v {
            Variant::Str(s) => Some(s.to_string()),
            _ => None,
        });
        let fd: OwnedFd = portal_call(&self.conn, SC, "OpenPipeWireRemote", &(&handle, Options::new()))
            .map_err(|why| format!("OpenPipeWireRemote: {why}"))?
            .body()
            .deserialize()
            .map_err(|why| format!("OpenPipeWireRemote: {why}"))?;
        Ok((stream, fd, new_token))
    }
}

const SC: &str = "org.freedesktop.portal.ScreenCast";
const RD: &str = "org.freedesktop.portal.RemoteDesktop";
const GS: &str = "org.freedesktop.portal.GlobalShortcuts";

/// `persist_mode` and the saved `restore_token`, on the call `restore`
/// says this kind of session is remembered on.
fn add_restore(o: &mut Options<'_>, remote: bool, step: restore::Step, policy: Restore<'_>) {
    let Restore::Remember(token) = policy else {
        return;
    };
    for (k, v) in restore::options(remote, step, token) {
        let v = match v {
            restore::Opt::U32(n) => Variant::from(n),
            restore::Opt::Str(s) => Variant::from(s),
        };
        o.insert(k, v);
    }
}

fn close_session(conn: &Connection, handle: &OwnedObjectPath) {
    let _ = block_on(conn.call_method(
        Some(DESTINATION),
        handle,
        Some("org.freedesktop.portal.Session"),
        "Close",
        &(),
    ));
}

fn parse_streams(v: &Variant) -> Vec<Stream> {
    let v = if let Variant::Variant(inner) = v { &**inner } else { v };
    let Variant::Array(items) = v else { return Vec::new() };
    let mut out = Vec::new();
    for item in items.iter() {
        let item = if let Variant::Variant(inner) = item {
            &**inner
        } else {
            item
        };
        let Variant::Structure(s) = item else { continue };
        let (Some(Variant::U32(node)), Some(Variant::Dict(props))) = (s.fields().first(), s.fields().get(1)) else {
            continue;
        };
        let mut stream = Stream {
            node: *node,
            ..Default::default()
        };
        for (k, val) in props.iter() {
            let val = if let Variant::Variant(inner) = val {
                &**inner
            } else {
                val
            };
            let pair = |v: &Variant| match v {
                Variant::Structure(p) => match p.fields() {
                    [Variant::I32(a), Variant::I32(b)] => Some([*a, *b]),
                    _ => None,
                },
                _ => None,
            };
            match (k, val) {
                (Variant::Str(k), v) if k.as_str() == "position" => stream.position = pair(v),
                (Variant::Str(k), v) if k.as_str() == "size" => stream.size = pair(v),
                (Variant::Str(k), Variant::U32(t)) if k.as_str() == "source_type" => stream.source_type = Some(*t),
                (Variant::Str(k), Variant::U64(n)) if k.as_str() == "pipewire-serial" => stream.serial = Some(*n),
                _ => {}
            }
        }
        out.push(stream);
    }
    out
}

/// BindShortcuts results: `shortcuts` is `a(sa{sv})`; each id with its
/// `trigger_description` (empty when the compositor gives none).
fn parse_shortcuts(v: &Variant) -> Vec<(String, String)> {
    let v = if let Variant::Variant(inner) = v { &**inner } else { v };
    let Variant::Array(items) = v else { return Vec::new() };
    let mut out = Vec::new();
    for item in items.iter() {
        let item = if let Variant::Variant(inner) = item {
            &**inner
        } else {
            item
        };
        let Variant::Structure(s) = item else { continue };
        let (Some(Variant::Str(id)), Some(Variant::Dict(props))) = (s.fields().first(), s.fields().get(1)) else {
            continue;
        };
        let mut trigger = String::new();
        for (k, val) in props.iter() {
            let val = if let Variant::Variant(inner) = val {
                &**inner
            } else {
                val
            };
            if let (Variant::Str(k), Variant::Str(t)) = (k, val)
                && k.as_str() == "trigger_description"
            {
                trigger = t.to_string();
            }
        }
        out.push((id.to_string(), trigger));
    }
    out
}

/// A started screencast (and remote desktop) session.
pub struct PortalSession {
    conn: Connection,
    handle: OwnedObjectPath,
    pub stream: Stream,
    /// The PipeWire remote; taken by the frame source.
    pub fd: Option<OwnedFd>,
}

impl PortalSession {
    fn notify<B>(&self, method: &str, body: &B) -> Result<(), String>
    where
        B: serde::Serialize + DynamicType,
    {
        portal_call(&self.conn, RD, method, body).map(|_| ())
    }
}

impl Drop for PortalSession {
    fn drop(&mut self) {
        close_session(&self.conn, &self.handle);
    }
}

// ------------------------------------------------------------------ frames

pub use crate::frames::RawFrame;

/// Frames of the portal stream. There is no way to read the newest frame
/// without waiting: in Private mode the source holds only drawn frames, and
/// [`FrameSource::wait_frame`] is the one way pixels come out.
pub trait FrameSource {
    fn latest_size(&self) -> Result<Option<[u32; 2]>, String>;
    fn wait_frame(&self, timeout: Duration) -> Result<RawFrame, String>;
    fn validate_pending(&self, expected: [u32; 2]) -> Result<(), String> {
        match self.latest_size()? {
            Some(size) if size == expected => Ok(()),
            _ => Err("the compositor changed or withdrew the source during capture".into()),
        }
    }
}

/// Capture over a portal stream.
pub struct PortalCapture {
    session: Rc<PortalSession>,
    frames: Box<dyn FrameSource>,
    /// Private mode: the app instance the user picked the window for.
    target: Option<TargetBinding>,
    /// Last known valid frame dimensions, so `display_bounds` remains defined
    /// during a resize or after stream termination and `grab` surfaces the real
    /// stream error instead of `"unknown display"`.
    last_size: [u32; 2],
    /// Frame snapshot captured by [`Capture::refresh`] so `display_bounds`,
    /// `windows`, and `grab` all observe the same frame dimensions in one cycle.
    pending: Option<Result<RawFrame, String>>,
}

impl PortalCapture {
    /// Wait for the stream's first valid frame so display dimensions and scale
    /// are known before the session starts.
    pub fn new(
        session: Rc<PortalSession>,
        frames: Box<dyn FrameSource>,
        target: Option<TargetBinding>,
    ) -> Result<Self, String> {
        let first = frames.wait_frame(portal::FIRST_FRAME_TIMEOUT)?;
        Ok(PortalCapture {
            session,
            frames,
            target,
            last_size: [first.width, first.height],
            pending: None,
        })
    }

    fn frame_size(&self) -> [u32; 2] {
        if let Some(Ok(ref f)) = self.pending {
            return [f.width, f.height];
        }
        self.frames.latest_size().ok().flatten().unwrap_or(self.last_size)
    }

    fn bounds_for(&self, size: [u32; 2]) -> Option<[f64; 4]> {
        let b = self.session.stream.bounds(Some(size))?;
        // A window stream is its own display: origin at 0,0.
        Some(if self.target.is_some() {
            [0.0, 0.0, b[2], b[3]]
        } else {
            b
        })
    }

    fn bounds(&self) -> Option<[f64; 4]> {
        self.bounds_for(self.frame_size())
    }
}

impl Capture for PortalCapture {
    fn refresh(&mut self) {
        let next = self.frames.wait_frame(portal::REFRESH_FRAME_TIMEOUT);
        if let Ok(ref frame) = next {
            self.last_size = [frame.width, frame.height];
        }
        self.pending = Some(next);
    }

    fn displays(&self) -> Vec<DisplayInfo> {
        let size = self.frame_size();
        let Some(b) = self.bounds_for(size) else {
            return Vec::new();
        };
        let scale = size[0] as f64 / b[2];
        vec![DisplayInfo {
            id: 1,
            width_pt: b[2],
            height_pt: b[3],
            scale,
            origin: [b[0], b[1]],
        }]
    }

    fn display_bounds(&self, display: u32) -> Option<[f64; 4]> {
        (display == 1).then(|| self.bounds()).flatten()
    }

    fn windows(&self) -> Vec<WindowInfo> {
        match self.target {
            Some(t) => portal::private_window(&self.session.stream, t, Some(self.frame_size())),
            None => Vec::new(),
        }
    }

    fn grab(&mut self, display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        self.grab_with_marks(display, plan, None)
    }

    fn grab_with_marks(
        &mut self,
        _display: u32,
        plan: &CapturePlan,
        marks: Option<&mut FrameMarks<'_>>,
    ) -> Result<Frame, String> {
        let f = match self.pending.take() {
            Some(res) => res?,
            None => self.frames.wait_frame(portal::REFRESH_FRAME_TIMEOUT)?,
        };
        // Private mode, second check after the frame source's own: never send
        // the picked window while it is undrawn (all black).
        if self.target.is_some() && !pixels::is_drawn(&f.data, f.width, f.height, f.stride) {
            return Err(crate::frames::Skip::Undrawn.explain().into());
        }
        self.last_size = [f.width, f.height];
        let bounds = self.bounds_for([f.width, f.height]).ok_or("unknown stream size")?;
        let rgb = pixels::to_rgb(&f.data, f.width, f.height, f.stride, f.format)?;
        let full = Canvas {
            width: f.width,
            height: f.height,
            rgb,
        };
        // The plan's region in buffer pixels (HiDPI buffers are larger than points).
        let region = [
            plan.region[0] - bounds[0],
            plan.region[1] - bounds[1],
            plan.region[2],
            plan.region[3],
        ];
        let r = pixels::to_canvas(region, [0.0, 0.0, bounds[2], bounds[3]], [f.width, f.height]);
        let mut canvas = Canvas::black(r[2].max(1) as u32, r[3].max(1) as u32);
        canvas.paste(&full.rgb, full.width, full.height, -r[0], -r[1], [0, 0, r[2], r[3]]);
        let owner = match (plan.keep.is_some(), self.target) {
            (false, _) => None,
            // The compositor streams only the picked window.
            (true, Some(t)) if self.session.stream.source_type == Some(portal::SOURCE_WINDOW) => Some(t),
            (true, _) => return Err("Private mode without a window stream".into()),
        };
        let mut canvas = canvas.fit_width(pixels::frame_width());
        if let Some(marks) = marks {
            marks.paint(
                &mut canvas.rgb,
                [canvas.width, canvas.height],
                Layout::Rgb,
                owner,
                &plan.hide,
            )?;
        }
        // The stream may have ended or been renegotiated while its snapshot
        // was in use. Do not send pixels under a superseded mapping.
        let jpeg = canvas.jpeg(pixels::JPEG_QUALITY)?;
        self.frames.validate_pending([f.width, f.height])?;
        Ok(Frame {
            captured_at: f.captured_at,
            jpeg,
            width: canvas.width,
            height: canvas.height,
            owner,
        })
    }
}

// ------------------------------------------------------------------ drive-mode input

/// RemoteDesktop portal input for drive mode (the user allowed it in the
/// compositor's dialog). Tracks what the agent holds and lets go of it on a
/// stop.
pub struct RemoteInput {
    session: Rc<PortalSession>,
    /// Private mode: the stream is the picked window, so points are already
    /// relative to it.
    private: bool,
    held: Held,
}

impl RemoteInput {
    pub fn new(session: Rc<PortalSession>, private: bool) -> Self {
        RemoteInput {
            session,
            private,
            held: Held::default(),
        }
    }

    fn release_with(&mut self, events_for: fn(&Held) -> Vec<PlannedEvent>) -> Result<Vec<String>, String> {
        let (session, private) = (&self.session, self.private);
        input::release_with(&mut self.held, events_for, |event| send_event(session, private, event))
    }
}

/// Post one planned event through the RemoteDesktop portal.
fn send_event(s: &PortalSession, private: bool, event: &PlannedEvent) -> Result<(), String> {
    let handle = ObjectPath::from(&s.handle);
    let origin = s.stream.origin(private);
    for op in input::ops(std::slice::from_ref(event))? {
        match op {
            Op::Motion { x, y } => s.notify(
                "NotifyPointerMotionAbsolute",
                &(&handle, Options::new(), s.stream.node, x - origin[0], y - origin[1]),
            )?,
            Op::Button { button, press } => s.notify(
                "NotifyPointerButton",
                &(&handle, Options::new(), keysyms::evdev_button(button), press as u32),
            )?,
            Op::Scroll { x_button, count } => {
                let axis: u32 = if x_button >= 6 { 1 } else { 0 };
                let steps = if x_button == 4 || x_button == 6 {
                    -(count as i32)
                } else {
                    count as i32
                };
                s.notify("NotifyPointerAxisDiscrete", &(&handle, Options::new(), axis, steps))?
            }
            Op::Key { keysym, press } => s.notify(
                "NotifyKeyboardKeysym",
                &(&handle, Options::new(), keysym as i32, press as u32),
            )?,
            Op::Sleep { ms } => std::thread::sleep(std::time::Duration::from_millis(ms)),
        }
    }
    Ok(())
}

impl Input for RemoteInput {
    fn name(&self) -> &'static str {
        "portal-remote-desktop"
    }

    fn post(
        &mut self,
        events: &[PlannedEvent],
        mode: Mode,
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        if mode != Mode::Drive {
            return input::ElementsOnly.post(events, mode, target);
        }
        let (session, private) = (&self.session, self.private);
        input::drive_post(&mut self.held, events, |event| send_event(session, private, event))
    }

    fn held(&self) -> Vec<String> {
        self.held.names()
    }

    fn release_all(&mut self) -> Result<Vec<String>, String> {
        self.release_with(Held::release_events)
    }

    fn let_go(&mut self) -> Result<Vec<String>, String> {
        self.release_with(Held::let_go_events)
    }
}

// ------------------------------------------------------------------ stop shortcut

/// Bind the stop shortcut through the GlobalShortcuts portal and report its
/// activations from a thread: the keys the compositor bound. Fails when the
/// portal backend lacks it or binds no keys.
pub fn start_shortcut_monitor(tx: Sender<monitor::Signal>) -> Result<String, String> {
    let mut p = Portal::connect()?;
    // An unsandboxed client must name an app id on the bus before it can bind
    // GlobalShortcuts; GNOME refuses with "An app id is required" (public
    // #906). Registering must be the connection's first portal call, and it
    // is best-effort: older portals have no Registry (monitor::bind_error).
    let app_id = monitor::app_id(std::env::var("FREEFALL_APP_ID").ok());
    let registered = portal_call(
        &p.conn,
        "org.freedesktop.host.portal.Registry",
        "Register",
        &(app_id.as_str(), Options::new()),
    )
    .map(|_| ());
    let session = p
        .create_session(GS)
        .map_err(|why| monitor::bind_error(why, &app_id, &registered))?;
    let token = p.token();
    let mut o = Options::new();
    o.insert("handle_token", Variant::from(token.as_str()));
    let mut props: HashMap<&str, Variant> = HashMap::new();
    props.insert("description", Variant::from("Stop Freefall (everything it is doing)"));
    let gnome = monitor::gnome(std::env::var("XDG_CURRENT_DESKTOP").ok().as_deref());
    props.insert("preferred_trigger", Variant::from(monitor::preferred_trigger(gnome)));
    let shortcuts = vec![(monitor::STOP_SHORTCUT_ID, props)];
    let results = p
        .request(
            GS,
            "BindShortcuts",
            &token,
            &(ObjectPath::from(&session), shortcuts, "", o),
        )
        .map_err(|err| monitor::bind_error(err, &app_id, &registered))?;
    // Only a shortcut the compositor bound to real keys can stop the agent.
    let bound = results.get("shortcuts").map(|v| parse_shortcuts(v)).unwrap_or_default();
    let keys = monitor::usable_trigger(&bound, gnome).map_err(|err| monitor::bind_error(err, &app_id, &registered))?;
    let activated = subscribe(&p.conn, OBJECT, GS, "Activated")?;
    std::thread::Builder::new()
        .name("freefall-stop-shortcut".into())
        .spawn(move || {
            let _keep = p;
            block_on(forward_shortcuts(activated, session, tx));
        })
        .map_err(|err| format!("shortcut thread: {err}"))?;
    Ok(keys)
}

async fn forward_shortcuts(
    mut activated: impl futures_lite::Stream<Item = zbus::Message> + Unpin,
    session: OwnedObjectPath,
    tx: Sender<monitor::Signal>,
) {
    while let Some(msg) = activated.next().await {
        let Ok((handle, id, _ts, _o)) = msg
            .body()
            .deserialize::<(OwnedObjectPath, String, u64, HashMap<String, OwnedVariant>)>()
        else {
            continue;
        };
        if handle == session
            && let Some(ev) = monitor::shortcut_activated(&id)
            && tx.send(ev).is_err()
        {
            return;
        }
    }
}

#[cfg(test)]
mod isolated;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_disconnected_or_changed_stream_invalidates_a_pending_frame() {
        struct Source(Result<Option<[u32; 2]>, String>);
        impl FrameSource for Source {
            fn latest_size(&self) -> Result<Option<[u32; 2]>, String> {
                self.0.clone()
            }
            fn wait_frame(&self, _: Duration) -> Result<RawFrame, String> {
                unreachable!()
            }
        }
        let size = [800, 600];
        assert!(Source(Ok(Some(size))).validate_pending(size).is_ok());
        assert!(Source(Ok(Some([900, 600]))).validate_pending(size).is_err());
        assert!(Source(Ok(None)).validate_pending(size).is_err());
        assert_eq!(
            Source(Err("closed".into())).validate_pending(size).unwrap_err(),
            "closed"
        );
    }

    fn streams(props: HashMap<&'static str, Variant<'static>>) -> Vec<Stream> {
        parse_streams(&Variant::Variant(Box::new(Variant::from(vec![(99u32, props)]))))
    }

    #[test]
    fn a_stream_keeps_its_pipewire_serial() {
        let props = HashMap::from([
            ("source_type", Variant::from(portal::SOURCE_MONITOR)),
            ("pipewire-serial", Variant::from(4242u64)),
        ]);
        let want = Stream {
            node: 99,
            source_type: Some(portal::SOURCE_MONITOR),
            serial: Some(4242),
            ..Default::default()
        };
        assert_eq!(streams(props), vec![want]);
    }

    #[test]
    fn a_stream_without_a_serial_still_parses() {
        let props = HashMap::from([("size", Variant::from((1920i32, 1080i32)))]);
        let want = Stream {
            node: 99,
            size: Some([1920, 1080]),
            ..Default::default()
        };
        assert_eq!(streams(props), vec![want]);
    }
}
