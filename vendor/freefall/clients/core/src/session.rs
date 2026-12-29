//! One client session with the brain: send frames and element tables, run the
//! brain's commands through the mode gate, answer confirmations and queries.
//!
//! Defaults are the safe ones: dry-run mode (plan, post nothing), full-screen
//! capture unless the user picks Private mode, confirmations denied by a
//! client without UI, Esc twice stops everything.

use std::collections::VecDeque;
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{Value, json};

use crate::backend::{AxAction, Backends};
use crate::lines::{self, Line};
use crate::marks::FrameMarks;
use crate::media::{self, MediaKind};
use crate::owner;
use crate::plan::{self, Mapping};
use crate::privacy::{self, CaptureScope, FrameGuard, TargetBinding};
use crate::protocol::*;
use crate::safety::{self, ConfirmPolicy, Decision, InputArbiter, UserEvent};
use crate::transport::{Incoming, Transport};
use crate::typed::without_typed_text;

mod recognized;

#[derive(Debug, Clone)]
pub struct ClientConfig {
    /// `client` in session.create, e.g. "freefall-windows/0.2".
    pub client_name: String,
    pub mode: Mode,
    pub scope: CaptureScope,
    pub drive_consent: bool,
    pub confirm: ConfirmPolicy,
    /// `platform` in session.create (macos, windows, linux): the brain plans
    /// ctrl shortcuts on Windows and Linux. From the client name by default.
    pub platform: Option<String>,
    /// The token the launcher started the brain with. Set: `start` sends
    /// the owner proof and fails unless the brain proves the same token, so
    /// nothing is captured for a program that only holds the port.
    pub owner_token: Option<String>,
    /// Black out password manager windows in every frame (on by default;
    /// `--show-password-managers` turns it off).
    pub hide_password_managers: bool,
}

impl ClientConfig {
    pub fn new(client_name: &str) -> Self {
        ClientConfig {
            client_name: client_name.to_string(),
            mode: Mode::DryRun,
            scope: CaptureScope::FullScreen { display: 1 },
            drive_consent: false,
            confirm: ConfirmPolicy::Deny,
            platform: platform_of(client_name).map(str::to_string),
            owner_token: None,
            hide_password_managers: true,
        }
    }
}

/// `start` with an owner token, when the brain did not prove it holds it.
pub const NOT_OURS: &str = "brain not verified: the program at the brain's address did not prove it is the brain \
     this launch started, so nothing was sent. Another program may hold the port; close Freefall and start it again";

/// The brain's close reason when it serves only the app that started it
/// (in the brain's server/__init__.py).
const OWNER_ONLY_REASON: &str = "serves only the app that started it";

/// Said instead of a bare close when another Freefall's brain holds the port.
pub const ANOTHER_FREEFALL: &str = "another Freefall is running, and its brain serves only the Freefall that started it, \
     so this run sent nothing. Close that Freefall first (on Windows, the \"Freefall brain\" window on the taskbar), \
     then start Freefall again";

fn closed(reason: Option<String>) -> String {
    match reason {
        Some(r) => format!("brain closed the session: {r}"),
        None => "brain closed the session".into(),
    }
}

/// A session refused because another Freefall started the brain gets the
/// plain words; any other error stays as it is.
fn another_freefall(error: String) -> String {
    if error.contains(OWNER_ONLY_REASON) {
        ANOTHER_FREEFALL.into()
    } else {
        error
    }
}

/// Drains the user's input since the last call (the OS monitor).
pub type UserMonitor = Box<dyn FnMut() -> Vec<UserEvent>>;

/// A key name as the planner reads it: Return or Space, under any alias.
fn submit_key(key: &str) -> Option<&'static str> {
    match key {
        "return" | "enter" | "ret" | "↩" => Some("return"),
        "space" | "spacebar" => Some("space"),
        _ => None,
    }
}

/// Lines whose keys go into the focused field: typing, Return with any
/// modifiers (Ctrl+Return can submit a form), Space with Shift at most
/// (Ctrl+Space and Win+Space are shortcuts), pressed or held.
fn into_focused_field(line: &Line) -> bool {
    match line {
        Line::Type { .. } => true,
        Line::Press { keys } => {
            keys.iter().any(|k| submit_key(k) == Some("return"))
                || (keys.iter().any(|k| submit_key(k) == Some("space"))
                    && keys.iter().all(|k| submit_key(k) == Some("space") || k == "shift"))
        }
        Line::Hold { key } => submit_key(key).is_some(),
        _ => false,
    }
}

/// Typed text that leaves the field (Tab, backtab, Escape or another control
/// character but a line break) and then types or presses more.
fn leaves_field_then_types(line: &Line) -> bool {
    let Line::Type { text } = line else {
        return false;
    };
    let breaks = ['\n', '\r'];
    match text
        .char_indices()
        .find(|(_, ch)| ch.is_control() && !breaks.contains(ch))
    {
        Some((i, ch)) => text[i + ch.len_utf8()..]
            .chars()
            .any(|c| breaks.contains(&c) || !c.is_control()),
        None => false,
    }
}

// A local planner can take more than 16 one-second refreshes. Retain the
// geometry, never the pixels, and still reject moved private regions.
const KEEP_FRAMES: usize = 1024;
const KEEP_TABLES: usize = 8;

const POINTER_REFUSAL_HINT: &str =
    "Background pointer input refused. Check that the requested point is inside the target window and unobstructed.";
const KEYBOARD_REFUSAL_HINT: &str = "Background keyboard/text input refused. Check that the target window is still open and the intended field is selected.";

struct InputRefusal {
    cmd_id: String,
    hint: &'static str,
}

/// Only attribute refusals when the plan identifies exactly one input family.
fn refusal_hint(events: &[plan::PlannedEvent]) -> Option<&'static str> {
    let (mut pointer, mut keys) = (false, false);
    for e in events {
        match e {
            plan::PlannedEvent::MouseMove { .. }
            | plan::PlannedEvent::MouseDown { .. }
            | plan::PlannedEvent::MouseUp { .. }
            | plan::PlannedEvent::Scroll { .. } => pointer = true,
            plan::PlannedEvent::KeyDown { .. }
            | plan::PlannedEvent::KeyUp { .. }
            | plan::PlannedEvent::Unicode { .. } => keys = true,
            plan::PlannedEvent::Sleep { .. } => {}
        }
    }
    match (pointer, keys) {
        (true, false) => Some(POINTER_REFUSAL_HINT),
        (false, true) => Some(KEYBOARD_REFUSAL_HINT),
        _ => None,
    }
}

const REPEATED_SUBMIT: &str =
    "input_unverified: this submission key was already posted without a fresh, changed frame. Check the result.";

pub struct Client<T: Transport> {
    pub cfg: ClientConfig,
    t: T,
    /// Passive notifications received while the user was answering.
    startup: VecDeque<BrainEvent>,
    stay: Option<(Instant, Duration)>,
    b: Backends,
    started: Instant,
    ids: u64,
    pub session: Option<String>,
    seq: u32,
    frames: VecDeque<(u32, Mapping)>,
    /// Only the frame identity, never the JPEG. A newer sequence number
    /// can still show the same image in a confirmed Return loop (#2997).
    latest_view: Option<u64>,
    /// Old mappings can outlive a slow turn only while the same view remains.
    unchanged_since: u32,
    confirmed_submit: Option<(&'static str, u32, Option<u64>)>,
    guard: FrameGuard,
    tables: VecDeque<(String, Vec<AxElement>)>,
    last_table: Option<([u32; 2], bool)>,
    marks: bool,
    pub(crate) local_ocr: Option<crate::local_ocr::Policy>,
    table_serial: u32,
    arbiter: InputArbiter,
    /// Commands not finished yet, the running one first.
    queue: VecDeque<WireCommand>,
    /// When the `wait` at the front of the queue is over.
    wake: Option<Instant>,
    /// Results not sent yet.
    finished: Vec<CommandResult>,
    stopped: bool,
    /// The OS user-input monitor (low-level hooks on Windows), polled between
    /// brain messages and before every command, so takeover and Esc twice
    /// fire while a batch runs.
    monitor: Option<UserMonitor>,
    /// The last pixel click this client posted, with the frame it was in:
    /// a password field under it has focus for the `type` after it.
    clicked: Option<((i64, i64), Mapping)>,
    /// The last element line acted on a password field (`focus #N`,
    /// `press #N`, a confirmed `type #N`).
    secure_focus: bool,
    /// Local-only notes (never sent to the brain or a model).
    pub log: Vec<String>,
    pub said: Vec<String>,
    pub(crate) speech: Option<crate::speech::Playback>,
    /// Complete latest answer for this request. Never treat it as input,
    /// link it to clipboard ownership, or include it in diagnostic logs.
    pub data_result: Option<DataResult>,
    pub labels: Vec<String>,
    pub results: Vec<CommandResult>,
    /// Local Windows diagnostics, kept separate from the session log and wire results.
    refusals: Vec<InputRefusal>,
}

impl<T: Transport> Client<T> {
    pub fn new(cfg: ClientConfig, t: T, b: Backends) -> Self {
        let guard = FrameGuard::new(&cfg.scope);
        Client {
            cfg,
            t,
            startup: VecDeque::new(),
            stay: None,
            b,
            started: Instant::now(),
            ids: 0,
            session: None,
            seq: 0,
            frames: VecDeque::new(),
            latest_view: None,
            unchanged_since: 0,
            confirmed_submit: None,
            guard,
            tables: VecDeque::new(),
            last_table: None,
            marks: false,
            local_ocr: None,
            table_serial: 0,
            arbiter: InputArbiter::new(),
            queue: VecDeque::new(),
            wake: None,
            finished: Vec::new(),
            stopped: false,
            monitor: None,
            clicked: None,
            secure_focus: false,
            log: Vec::new(),
            said: Vec::new(),
            speech: None,
            data_result: None,
            labels: Vec::new(),
            results: Vec::new(),
            refusals: Vec::new(),
        }
    }

    pub fn now(&self) -> f64 {
        self.started.elapsed().as_secs_f64()
    }

    pub fn stopped(&self) -> bool {
        self.stopped
    }

    fn send(&mut self, kind: &str, data: &impl Serialize) -> Result<(), String> {
        if self.stay_expired() {
            return Ok(());
        }
        self.ids += 1;
        let text = encode(kind, self.session.as_deref(), self.now(), self.ids, data);
        self.t.send_text(text)
    }

    fn binding(&self) -> Option<TargetBinding> {
        self.cfg.scope.binding()
    }

    /// Send `session.create` and wait for `session.created`.
    pub fn start(&mut self, timeout: Duration) -> Result<SessionCreated, String> {
        let mut modes = vec![Mode::DryRun];
        if self.cfg.mode != Mode::DryRun {
            modes.push(self.cfg.mode);
        }
        let target_app = match &self.cfg.scope {
            CaptureScope::Private { name, .. } => Some(name.clone()),
            CaptureScope::FullScreen { .. } => None,
        };
        let mut capabilities = vec![CAPABILITIES[0].to_string(), CAPABILITIES[2].to_string()];
        if target_app.is_some() {
            capabilities.push(CAPABILITIES[1].to_string()); // element tables need a bound target
        }
        // The brain uses the first display until the frame metadata arrives.
        let mut displays = self.b.capture.displays();
        if self.cfg.platform.as_deref() == Some("windows")
            && let CaptureScope::Private { display, .. } = self.cfg.scope
            && let Some(index) = displays.iter().position(|d| d.id == display)
        {
            displays[..=index].rotate_right(1);
        }
        let mut create = SessionCreate {
            client: self.cfg.client_name.clone(),
            displays,
            modes,
            mode: self.cfg.mode,
            input_backend: if self.cfg.mode.posts_nothing() {
                "dry-run".into()
            } else {
                self.b.input.name().into()
            },
            target_app,
            capabilities,
            drive_consent: (self.cfg.mode == Mode::Drive).then_some(self.cfg.drive_consent),
            platform: self.cfg.platform.clone(),
            // This one-shot client has no conversation UI. Keep the
            // server's own policy, including its headless defaults.
            act_min_confidence: None,
            owner_nonce: None,
            owner_proof: None,
        };
        let mut expected = None;
        if let Some(token) = &self.cfg.owner_token {
            let nonce = owner::random_hex()?;
            create.owner_proof = Some(owner::proof(token, owner::Role::App, &nonce));
            expected = Some(owner::proof(token, owner::Role::Brain, &nonce));
            create.owner_nonce = Some(nonce);
        }
        self.send(ev::SESSION_CREATE, &create)?;
        let deadline = Instant::now() + timeout;
        let failed = |why: String| {
            another_freefall(if expected.is_some() {
                format!("{NOT_OURS} ({why})")
            } else {
                why
            })
        };
        // No command, element query or confirmation before identity and
        // recipient checks, including a manually selected (tokenless) brain.
        while Instant::now() < deadline {
            let text = match self.t.recv(deadline.saturating_duration_since(Instant::now())) {
                Ok(None) | Ok(Some(Incoming::Binary(_))) => continue,
                Ok(Some(Incoming::Text(t))) => t,
                Ok(Some(Incoming::Closed)) => return Err(failed(closed(self.t.close_reason()))),
                Err(e) => return Err(failed(e)),
            };
            let Ok(BrainEvent::SessionCreated(c)) = BrainEvent::parse(&text) else {
                continue;
            };
            if let Some(expected) = &expected
                && !c.owner_proof.as_deref().is_some_and(|p| owner::matches(p, expected))
            {
                return Err(NOT_OURS.into());
            }
            self.handle(&BrainEvent::SessionCreated(c.clone()))?;
            return Ok(c);
        }
        Err(failed("no session.created from the brain".into()))
    }

    /// The socket must answer pings even if the terminal question takes minutes.
    /// Only transport reads run on the helper. No capture, query, confirmation or
    /// command can run there, or be replayed as part of the task after the yes.
    pub(crate) fn before_capture(
        &mut self,
        gate: &mut crate::consent::Gate,
        recipients: &[String],
        output: &mut dyn FnMut(String),
    ) -> Result<(), String>
    where
        T: Send,
    {
        let transport = &mut self.t;
        let mut inbox = Vec::new();
        let mut remaining = 1024 * 1024;
        let mut receive = |timeout| -> Result<bool, String> {
            match transport.recv(timeout)? {
                None => return Ok(false),
                Some(Incoming::Closed) => return Err(closed(transport.close_reason())),
                Some(Incoming::Binary(_)) => return Err("unexpected media before the first task".into()),
                Some(Incoming::Text(text)) => {
                    if inbox.len() >= 64 || text.len() > remaining {
                        return Err("too much data while waiting for consent".into());
                    }
                    remaining -= text.len();
                    inbox.push(text);
                }
            }
            Ok(true)
        };
        gate.check_with(recipients, output, |ask, question| {
            std::thread::scope(|scope| {
                // Dropping the sender stops the reader even if ask unwinds.
                let (done, waiting) = std::sync::mpsc::channel::<()>();
                let read = &mut receive;
                let reader = std::thread::Builder::new()
                    .spawn_scoped(scope, move || -> Result<(), String> {
                        loop {
                            // Take one turn even on an immediate answer. The
                            // peer may have sent Close just after its greeting.
                            read(Duration::from_millis(50))?;
                            if !matches!(waiting.try_recv(), Err(std::sync::mpsc::TryRecvError::Empty)) {
                                return Ok(());
                            }
                        }
                    })
                    .map_err(|e| format!("cannot start consent reader: {e}"))?;
                let answer = ask(question);
                drop(done);
                reader.join().map_err(|_| "consent reader failed")??;
                Ok(answer)
            })
        })?;
        // Also drain a Close queued behind a label for an immediate or cached
        // yes. Apply the same limits and policy as during an interactive ask.
        while receive(Duration::ZERO)? {}
        for text in inbox {
            match BrainEvent::parse(&text)? {
                event @ (BrainEvent::Label(_) | BrainEvent::Say(_)) => self.startup.push_back(event),
                BrainEvent::QueueUpdated(_) | BrainEvent::RoutineDraft(_) | BrainEvent::Other(_) => {}
                _ => return Err("unexpected task message before the first frame".into()),
            }
        }
        if self.poll_user()? != Decision::Ignore || self.stopped {
            return Err("no screen sent: stopped before the first frame".into());
        }
        Ok(())
    }

    pub fn send_text(&mut self, text: &str) -> Result<(), String> {
        self.stop_speech();
        self.data_result = None;
        self.confirmed_submit = None;
        self.send(ev::INPUT_TEXT_APPEND, &json!({ "text": text }))
    }

    pub(crate) fn stay_for(&mut self, budget: Duration) {
        self.stay = Some((Instant::now(), budget));
    }

    pub(crate) fn stay_left(&self) -> Option<Duration> {
        self.stay.map(|(start, budget)| budget.saturating_sub(start.elapsed()))
    }

    fn stay_expired(&self) -> bool {
        self.stay_left() == Some(Duration::ZERO)
    }

    pub(crate) fn clear_history(&mut self) {
        self.refusals.clear();
        self.labels.clear();
        self.said.clear();
    }

    pub(crate) fn stop_speech(&mut self) {
        if let Some(voice) = &mut self.speech {
            voice.stop();
        }
    }

    pub(crate) fn pending_update(&self) -> bool {
        self.b.capture.pending_update()
    }

    /// Capture and send one frame if the scope allows it, then the target's
    /// element table (Private mode). Returns whether a frame was sent.
    pub fn capture_once(&mut self) -> Result<bool, String> {
        let last_view = self.local_ocr.as_mut().and_then(|p| p.view.take());
        if self.stopped || self.stay_expired() || self.guard.tripped().is_some() {
            return Ok(false);
        }
        // Live layout first (#748): bounds, windows and input must agree
        // with the OS right now, not with startup coordinates.
        self.b.capture.refresh();
        let display = self.cfg.scope.display();
        let bounds = self.b.capture.display_bounds(display).ok_or("unknown display")?;
        let windows = self.b.capture.windows();
        let mut plan = match privacy::plan_capture(&self.cfg.scope, bounds, &windows) {
            Ok(p) => p,
            Err(why) => {
                self.log.push(format!("no frame: {why:?}"));
                return Ok(false);
            }
        };
        if self.local_ocr.is_some() {
            crate::local_ocr::crop(&mut plan)?;
        }
        if self.cfg.hide_password_managers {
            // Read before the grab; the backend reads again after it (CapturePlan::hidden_after_grab).
            plan.hide = privacy::hidden_rects(&self.b.capture.password_manager_windows(), plan.region);
            plan.hide_password_managers = true;
        }
        // A buffered frame may have arrived before the last command, even
        // when we read it afterwards. Never treat its send time as evidence
        // of a post-command change (#1733).
        let before_grab = self.now();
        let target = self.binding();
        let mut marks = target
            .filter(|_| self.marks || self.local_ocr.is_some())
            .map(|t| FrameMarks::new(t, &plan, self.b.ax.as_mut(), self.b.probe.as_ref()));
        if self.local_ocr.is_some()
            && let Some(m) = &mut marks
        {
            m.enable_text(self.marks);
        }
        let frame = self.b.capture.grab_with_marks(display, &plan, marks.as_mut())?;
        let snapshot = marks.and_then(|m| m.snapshot);
        let captured = match frame.captured_at {
            Some(at) => at.saturating_duration_since(self.started).as_secs_f64().min(self.now()),
            None => before_grab,
        };
        if !self.guard.allow(frame.owner, self.b.probe.as_ref()) {
            self.log
                .push(format!("capture stopped: {}", self.guard.tripped().unwrap_or("guard")));
            return Ok(false);
        }
        self.seq += 1;
        let seq = self.seq;
        if self.windows_background() {
            use std::hash::{DefaultHasher, Hasher};
            let mut signature = DefaultHasher::new();
            signature.write(&frame.jpeg);
            let view = signature.finish();
            if self.latest_view != Some(view) {
                self.unchanged_since = seq;
            }
            self.latest_view = Some(view);
        }
        let size = [frame.width, frame.height];
        let marked = snapshot.as_ref().is_some_and(|s| s.painted);
        let table = if let Some(snapshot) = snapshot {
            if snapshot.size != size {
                return Err("marks and encoded frame have different sizes".into());
            }
            if let Some(policy) = &mut self.local_ocr {
                if let Some(observation) = snapshot.ocr {
                    self.log.push(format!(
                        "Windows OCR: {} rows in {} ms",
                        snapshot.elements.len(),
                        observation.elapsed.as_millis()
                    ));
                    policy.view = observation.view;
                }
                // Identical words on a changed window must never reuse the
                // previous grant or stale table reference.
                if last_view != policy.view {
                    self.last_table = None;
                }
            }
            Some(self.prepare_table(seq, size, snapshot.elements, snapshot.truncated))
        } else {
            None
        };
        if self.stay.is_some() && (self.stay_expired() || self.poll_user()? != Decision::Ignore) {
            return Ok(false);
        }
        self.t
            .send_binary(media::encode(MediaKind::ScreenFrame, self.now(), seq, &frame.jpeg))?;
        let private = plan.keep.is_some();
        let meta = FrameMeta {
            seq,
            width: frame.width,
            height: frame.height,
            display,
            display_index: None,
            display_count: None,
            pointer: None,
            scale: frame.width as f64 / plan.region[2],
            changed_rect: None,
            region: private.then_some(plan.region),
            windows: plan.windows,
            captured: Some(captured),
            marks: marked.then_some(true),
            marks_table: table.as_ref().filter(|_| marked).map(|t| t.table.clone()),
        };
        self.send(ev::FRAME_META, &meta)?;
        self.frames.push_back((
            seq,
            Mapping {
                region: plan.region,
                frame: size,
            },
        ));
        while self.frames.len() > KEEP_FRAMES {
            self.frames.pop_front();
        }
        if let Some(table) = table {
            self.send(ev::AX_ELEMENTS, &table)?;
        } else if let Some(target) = target {
            // Unmarked frames still reach the brain immediately. Reading AX
            // can be much slower than grabbing the frame on a busy desktop.
            let tree = self.b.ax.tree(target, plan.region, size)?;
            let (elements, truncated) = privacy::element_table(&tree, target, size);
            let table = self.prepare_table(seq, size, elements, truncated);
            self.send(ev::AX_ELEMENTS, &table)?;
        }
        Ok(true)
    }

    fn prepare_table(&mut self, seq: u32, size: [u32; 2], elements: Vec<AxElement>, truncated: bool) -> AxElements {
        let truncated = truncated || self.b.ax.cut_short();
        // A newly truncated list has different semantics even if the first
        // 150 rows are identical. Compare the stored list without cloning it.
        if self.last_table == Some((size, truncated))
            && let Some((table, previous)) = self.tables.back()
            && *previous == elements
        {
            return AxElements {
                table: table.clone(),
                frame_seq: seq,
                frame: size,
                elements: None,
                truncated: None,
                unchanged: Some(true),
            };
        }
        if self.tables.is_empty()
            && elements.is_empty()
            && self.cfg.mode == Mode::Background
            && self.cfg.platform.as_deref() == Some("linux")
        {
            self.log.push(
                "first frame has no usable accessibility elements for Linux Background mode. \
                Check that the selected app exposes controls through AT-SPI."
                    .into(),
            );
        }
        if truncated && !matches!(self.last_table, Some((_, true))) {
            self.log
                .push("accessibility list incomplete: some controls are outside the current read limit".into());
        }
        self.table_serial += 1;
        let table = format!("t{}", self.table_serial);
        self.tables.push_back((table.clone(), elements.clone()));
        while self.tables.len() > KEEP_TABLES {
            self.tables.pop_front();
        }
        self.last_table = Some((size, truncated));
        AxElements {
            table,
            frame_seq: seq,
            frame: size,
            elements: Some(elements),
            truncated: truncated.then_some(true),
            unchanged: None,
        }
    }

    /// Receive and handle at most one message, and carry on after a `wait`
    /// that is over. Returns early when a `wait` ends before `timeout`.
    pub fn pump(&mut self, timeout: Duration) -> Result<Option<BrainEvent>, String> {
        if let Some(event) = self.startup.pop_front() {
            self.handle(&event)?;
            return Ok(Some(event));
        }
        let left = |t: Instant| t.saturating_duration_since(Instant::now());
        let timeout = self.wake.map_or(timeout, |t| timeout.min(left(t)));
        let text = match self.t.recv(timeout)? {
            // Only when nothing has arrived: a stop already sent comes first.
            None => return self.run_queue().map(|_| None),
            Some(Incoming::Binary(_)) => return Ok(None), // agent voice: not in this skeleton
            Some(Incoming::Closed) => return Err(closed(self.t.close_reason())),
            Some(Incoming::Text(t)) => t,
        };
        let event = BrainEvent::parse(&text)?;
        self.handle(&event)?;
        Ok(Some(event))
    }

    fn handle(&mut self, event: &BrainEvent) -> Result<(), String> {
        if self.stay_expired() {
            return Ok(());
        }
        match event {
            BrainEvent::SessionCreated(c) => {
                if self.session.is_some() {
                    return Err("server attempted to replace the current session".into());
                }
                self.session = Some(c.session.clone());
                self.marks = c.marks == Some(true);
            }
            BrainEvent::Label(l) => {
                if matches!(l.label.as_str(), "Paused" | "Listening") {
                    // The task ended. As on macOS, what is left never runs and
                    // nothing stays held; the brain forgets its holds here too.
                    self.queue.clear();
                    self.wake = None;
                    self.release_input();
                }
                self.labels.push(l.label.clone());
            }
            BrainEvent::Say(s) => {
                self.said.push(s.text.clone());
                if let (false, Some(voice)) = (self.stopped, &mut self.speech) {
                    voice.queue(crate::runner::terminal_text(&without_typed_text(&s.text)));
                }
            }
            BrainEvent::TaskUpdated(t) if t.state == "stopped" => self.stop_speech(),
            BrainEvent::DataResult(data) => self.data_result = Some(data.clone()),
            BrainEvent::Error(e) => self
                .log
                .push(without_typed_text(&format!("brain error {}: {}", e.code, e.message))),
            BrainEvent::Commands(c) => {
                self.queue.extend(c.cmds.iter().cloned());
                self.run_queue()?;
            }
            BrainEvent::ConfirmRequest(r) => {
                let approved = self.cfg.confirm == ConfirmPolicy::Approve && !self.stopped;
                // The summary is the line asked about: a typed value prints as its length.
                self.log
                    .push(without_typed_text(&format!("confirm {:?}: {}", approved, r.summary)));
                self.send(
                    ev::CONFIRM_REPLY,
                    &ConfirmReply {
                        confirm_id: r.confirm_id.clone(),
                        approved,
                    },
                )?;
            }
            BrainEvent::AxQuery(q) => {
                // Only the bound target's elements; without one, nothing (no other app is read).
                let (elements, frame) = match (self.binding(), self.frames.back().map(|(_, m)| *m)) {
                    (Some(target), Some(m)) => {
                        let tree = self.b.ax.tree(target, m.region, m.frame)?;
                        (privacy::element_table(&tree, target, m.frame).0, Some(m.frame))
                    }
                    _ => (Vec::new(), None),
                };
                let app = match &self.cfg.scope {
                    CaptureScope::Private { name, .. } => Some(name.clone()),
                    CaptureScope::FullScreen { .. } => None,
                };
                self.send(
                    ev::AX_RESULT,
                    &AxResult {
                        query_id: q.query_id.clone(),
                        app,
                        elements,
                        frame,
                    },
                )?;
            }
            // These are notifications only. A draft can never turn into
            // an input command or be registered without user review.
            BrainEvent::QueueUpdated(_)
            | BrainEvent::RoutineDraft(_)
            | BrainEvent::TaskUpdated(_)
            | BrainEvent::Other(_) => {}
        }
        Ok(())
    }

    /// Run queued commands up to a `wait` that is not over, and send their
    /// results. It never sleeps: frames, queries and stop go on meanwhile.
    fn run_queue(&mut self) -> Result<(), String> {
        while let Some(c) = self.queue.front().cloned() {
            if self.stay_expired() {
                self.queue.clear();
                self.wake = None;
                break;
            }
            // The user moves first: a takeover or Esc twice since the last
            // command NACKs the rest, which then never run.
            if self.poll_user()? != Decision::Ignore {
                break;
            }
            let parsed = lines::parse_for_platform(&c.line, self.cfg.platform.as_deref());
            if let Ok(Line::Wait { ms }) = &parsed
                && !self.stopped
            {
                let now = Instant::now();
                if now < *self.wake.get_or_insert(now + Duration::from_millis(*ms)) {
                    break;
                }
                self.wake = None;
            }
            let result = self.execute(&c, parsed);
            use crate::backend::{EDIT_UNCHANGED, ESCAPE_STOP, INPUT_INTERRUPTED};
            let interruption = match result.error.as_deref() {
                // A failed cleanup can append detail. Do not lose the
                // interruption or allow a later command in the same batch.
                Some(e) if e.starts_with(INPUT_INTERRUPTED) => Some((Some(NackScope::UserInput), INPUT_INTERRUPTED)),
                Some(e) if e.starts_with(ESCAPE_STOP) => Some((Some(NackScope::Escape), ESCAPE_STOP)),
                Some(EDIT_UNCHANGED) => Some((None, EDIT_UNCHANGED)),
                Some(REPEATED_SUBMIT) => Some((None, REPEATED_SUBMIT)),
                _ => None,
            };
            self.finished.push(result);
            self.queue.pop_front();
            if let Some((scope, message)) = interruption {
                self.stopped = true;
                self.cancel_pending(scope, "bad_command: cancelled after an input interruption")?;
                return Err(message.into());
            }
        }
        self.send_results()
    }

    fn send_results(&mut self) -> Result<(), String> {
        if self.finished.is_empty() {
            return Ok(());
        }
        let results = std::mem::take(&mut self.finished);
        self.results.extend(results.iter().cloned());
        self.send(ev::COMMAND_RESULTS, &CommandResults { results })
    }

    fn execute(&mut self, c: &WireCommand, parsed: Result<Line, String>) -> CommandResult {
        let outcome = self.run_parsed(c, parsed);
        let at = self.now();
        match outcome {
            Ok(observed) => CommandResult {
                cmd_id: c.cmd_id.clone(),
                ok: true,
                at,
                error: None,
                observed: Some(observed),
            },
            Err(error) => CommandResult {
                cmd_id: c.cmd_id.clone(),
                ok: false,
                at,
                error: Some(error),
                observed: None,
            },
        }
    }

    fn windows_background(&self) -> bool {
        self.cfg.mode == Mode::Background && self.cfg.platform.as_deref() == Some("windows")
    }

    #[cfg(test)]
    fn run(&mut self, c: &WireCommand) -> Result<Value, String> {
        self.run_parsed(c, lines::parse_for_platform(&c.line, self.cfg.platform.as_deref()))
    }

    fn run_parsed(&mut self, c: &WireCommand, parsed: Result<Line, String>) -> Result<Value, String> {
        if self.stopped {
            return Err("bad_command: stopped by the user".into());
        }
        let line = parsed.map_err(|e| format!("bad_command: {e}"))?;
        if !line.posts_input() {
            return Ok(json!({ "via": "noop" }));
        }
        let target = self.binding();
        safety::check_mode(self.cfg.mode, c.mode, self.cfg.drive_consent, target.is_some())?;
        if self.local_ocr.is_some() {
            return self.run_recognized(c, &line);
        }
        if line.is_element() {
            let observed = self.run_element(c, &line)?;
            self.confirmed_submit = None;
            return Ok(observed);
        }
        if matches!(&line, Line::Release { key } if key == "all") {
            if self.cfg.mode == Mode::DryRun {
                return Ok(json!({ "via": "dry-run", "planned": ["release all"] }));
            }
            // The brain's own `release all` ends a drag where the pointer is.
            let released = self.release(false);
            return Ok(json!({ "via": "hid-events", "released": released }));
        }
        if let Line::Open { target } = &line {
            return self.open(target);
        }
        let mapping = if plan::needs_mapping(&line) {
            let seq = c.frame_seq.or(c.seq).ok_or("no_frame_mapping")?;
            let mapping = self
                .frames
                .iter()
                .find(|(s, _)| *s == seq)
                .map(|(_, m)| *m)
                .ok_or("no_frame_mapping")?;
            // A retained pointer coordinate belongs to its original
            // private region. A newer moved/resized region is not the
            // same target even if the old point still lands in the app.
            if self.windows_background()
                && ((self.seq.saturating_sub(seq) >= 16 && seq < self.unchanged_since)
                    || self
                        .frames
                        .back()
                        .is_some_and(|(_, last)| last.region != mapping.region))
            {
                return Err("stale_target".into());
            }
            Some(mapping)
        } else {
            None
        };
        let events = match mapping {
            Some(mapping) => plan::plan(&line, &mapping)?,
            None => plan::plan_unmapped(&line)?,
        };
        if self.cfg.mode == Mode::DryRun {
            let planned: Vec<String> = events.iter().map(ToString::to_string).collect();
            return Ok(json!({ "via": "dry-run", "planned": planned }));
        }
        // Fail closed: typing into a password field needs the user's yes on
        // this very line, whatever the brain could name. Nothing is typed;
        // the brain asks and sends the line again with `confirmed`.
        // Return submits the field and Space presses what has focus, so they
        // need the yes too; text that leaves the field with Tab and goes on
        // lands in a field this read never saw, so it needs one whatever the
        // focus (found in review).
        // On a frame this client no longer holds (or none named), those
        // lines stay refused even with the yes, as before keys and text ran
        // without their frame: credentials are only typed against the frame
        // the user saw. Keys and text into any other field still run.
        let frame_retained = c
            .frame_seq
            .or(c.seq)
            .is_some_and(|seq| self.frames.iter().any(|(s, _)| *s == seq));
        if mapping.is_none()
            && !frame_retained
            && (leaves_field_then_types(&line) || (into_focused_field(&line) && self.types_into_secure()))
        {
            return Err("no_frame_mapping".into());
        }
        if c.confirmed != Some(true)
            && (leaves_field_then_types(&line) || (into_focused_field(&line) && self.types_into_secure()))
        {
            return Err(privacy::SECURE_FIELD.into());
        }
        let submit = match &line {
            Line::Press { keys } if self.windows_background() && keys.len() == 1 => submit_key(&keys[0]),
            _ => None,
        };
        if let (Some(key), Some((previous, previous_seq, previous_view))) = (submit, self.confirmed_submit)
            && key == previous
            && (c.frame_seq.or(c.seq).unwrap_or(self.seq) <= previous_seq || self.latest_view == previous_view)
        {
            return Err(REPEATED_SUBMIT.into());
        }
        let via = self.post(&c.cmd_id, &events, target)?;
        if let Some(key) = submit
            && c.confirmed == Some(true)
        {
            self.confirmed_submit = Some((key, self.seq, self.latest_view));
        } else if !matches!(line, Line::Wait { .. } | Line::Move { .. }) {
            self.confirmed_submit = None;
        }
        if self.windows_background() && via == "pid-events" && matches!(line, Line::Type { .. }) {
            let effect = if self.b.input.edit_change_observed() {
                "edit-position"
            } else {
                "unverified"
            };
            return Ok(json!({ "via": via, "effect": effect }));
        }
        match line {
            Line::Click { x, y, .. } | Line::Double { x, y } => {
                self.clicked = Some(((x, y), mapping.expect("click requires a frame mapping")));
                self.secure_focus = false;
            }
            _ => {}
        }
        Ok(json!({ "via": via }))
    }

    fn post(
        &mut self,
        cmd_id: &str,
        events: &[plan::PlannedEvent],
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        if self.stay_expired() {
            return Err("stay_expired".into());
        }
        self.b.input.post(events, self.cfg.mode, target).inspect_err(|e| {
            // Part of the events may have gone out: let go of anything
            // the agent still holds before reporting the failure.
            let released = self.release_input();
            if !released.is_empty() {
                self.log.push(format!("released after a failed post: {released:?}"));
            }
            if self.cfg.platform.as_deref() == Some("windows")
                && self.cfg.mode == Mode::Background
                && e == "off_target_window"
                && let Some(hint) = refusal_hint(events)
            {
                self.refusals.push(InputRefusal {
                    cmd_id: cmd_id.to_string(),
                    hint,
                });
            }
        })
    }

    /// Whether keys would land in a password field of the bound target: the
    /// last element line focused one, it has keyboard focus, or the last
    /// click landed in one. Reads roles, frames and focus only (no value).
    /// Fails closed: a read that fails (a timeout, a dead bus) or no frame
    /// to read it for counts as a password field. Without a target nothing
    /// is read (no other app's tree): Background needs a target, and this
    /// client refuses Drive, so it counts as one too.
    fn types_into_secure(&mut self) -> bool {
        if self.secure_focus {
            return true;
        }
        let Some(target) = self.binding() else {
            return true;
        };
        let (clicked, m) = match self.clicked {
            Some((p, m)) => (Some(p), m),
            None => match self.frames.back() {
                Some((_, m)) => (None, *m),
                None => return true,
            },
        };
        match self.b.ax.tree(target, m.region, m.frame) {
            Ok(tree) => privacy::types_into_secure(&tree, target, clicked),
            Err(e) => {
                self.log
                    .push(format!("focus read failed, counted as a password field: {e}"));
                true
            }
        }
    }

    /// Let go of every key and button the agent holds (drive mode), as a stop
    /// does: a held mouse button goes back to where it went down first.
    /// Returns the names released; a failure is logged, never fatal.
    pub fn release_input(&mut self) -> Vec<String> {
        self.release(true)
    }

    fn release(&mut self, back: bool) -> Vec<String> {
        if self.cfg.mode.posts_nothing() {
            return Vec::new();
        }
        let res = if back {
            self.b.input.let_go()
        } else {
            self.b.input.release_all()
        };
        match res {
            Ok(names) => names,
            Err(e) => {
                self.log.push(format!("release failed: {e}"));
                Vec::new()
            }
        }
    }

    /// The OS user-input monitor, polled between brain messages and before
    /// every command.
    pub fn set_user_monitor(&mut self, monitor: UserMonitor) {
        self.monitor = Some(monitor);
    }

    /// Feed everything the user did since the last poll to the session.
    /// Returns the strongest decision (KillAll over Interrupt over Ignore).
    pub fn poll_user(&mut self) -> Result<Decision, String> {
        let events = match self.monitor.as_mut() {
            Some(m) => m(),
            None => return Ok(Decision::Ignore),
        };
        let mut strongest = Decision::Ignore;
        for e in events {
            match self.on_user_event(e)? {
                Decision::KillAll => strongest = Decision::KillAll,
                Decision::Interrupt if strongest == Decision::Ignore => strongest = Decision::Interrupt,
                _ => {}
            }
        }
        Ok(strongest)
    }

    /// `open "name"`: no input events. A session with a target app opens only
    /// that app (`Notepad` is `notepad.exe`). Dry-run plans it; the clients
    /// have no launcher yet, so acting says so instead of acknowledging it.
    fn open(&self, name: &str) -> Result<Value, String> {
        let app = |s: &str| s.trim().to_lowercase().trim_end_matches(".exe").to_string();
        if let CaptureScope::Private { name: target, .. } = &self.cfg.scope
            && app(name) != app(target)
        {
            return Err("off_target_app".into());
        }
        if self.cfg.mode == Mode::DryRun {
            return Ok(json!({ "via": "dry-run", "planned": ["open"] }));
        }
        Err("bad_command: this client cannot open apps or folders yet".into())
    }

    fn run_element(&mut self, c: &WireCommand, line: &Line) -> Result<Value, String> {
        let target = self.binding().ok_or("no_target_app")?;
        let r = c.element.as_ref().ok_or("bad_command: element line without a table")?;
        let n = match line {
            Line::PressElement { n } | Line::TypeElement { n, .. } | Line::FocusElement { n } => *n,
            _ => unreachable!(),
        };
        if n != r.n {
            return Err("bad_command: element id differs from the table reference".into());
        }
        let (_, table) = self.tables.iter().find(|(t, _)| *t == r.table).ok_or("stale_target")?;
        let el = table.iter().find(|e| e.n == Some(n)).cloned().ok_or("stale_target")?;
        // Re-read: the element must still be there with the same role, name and frame.
        let m = self.frames.back().map(|(_, m)| *m).ok_or("no_frame_mapping")?;
        let tree = self.b.ax.tree(target, m.region, m.frame)?;
        let (now, _) = privacy::element_table(&tree, target, m.frame);
        let same = |e: &AxElement| {
            e.role == el.role
                && (
                    e.title.as_ref(),
                    e.label.as_ref(),
                    e.placeholder.as_ref(),
                    e.id.as_ref(),
                ) == (
                    el.title.as_ref(),
                    el.label.as_ref(),
                    el.placeholder.as_ref(),
                    el.id.as_ref(),
                )
                && e.dialog == el.dialog
                && e.x.abs_diff(el.x) <= 1
                && e.y.abs_diff(el.y) <= 1
                && e.w.abs_diff(el.w) <= 1
                && e.h.abs_diff(el.h) <= 1
        };
        // A button can retain its label, id and location when the surrounding
        // prompt changes. A duplicated match is equally unsafe to dispatch.
        let mut candidates = now.into_iter().filter(same);
        let current = candidates.next().ok_or("stale_target")?;
        if candidates.next().is_some() {
            return Err("stale_target".into());
        }
        let action = match line {
            Line::PressElement { .. } => AxAction::Press,
            Line::FocusElement { .. } => AxAction::Focus,
            Line::TypeElement { text, .. } => AxAction::Insert(text.clone()),
            _ => unreachable!(),
        };
        if current.enabled == Some(false) && action != AxAction::Focus {
            return Err("element_disabled".into());
        }
        if matches!(action, AxAction::Insert(_)) && (el.can_type == Some(false) || current.can_type == Some(false)) {
            return Err("bad_command: element takes no text".into());
        }
        // Background mode must not steal foreground focus (#747): a Focus
        // action (or Press on a text field, which focuses) is refused
        // recoverably so the planner can use coordinates or ask for Drive.
        // Dry-run above already planned it without posting anything.
        // A password row: every element line on it would focus it (`type #N`
        // focuses it before the keys), so in Background it is refused here,
        // before the `secure_field` check, whether or not the line carries the
        // yes: the user is never asked for a line that cannot run.
        let secure_row = current.role == privacy::SECURE_ROLE;
        if self.cfg.mode == Mode::Background && secure_row {
            return Err(privacy::SECURE_BACKGROUND_FOCUS.into());
        }
        if self.cfg.mode == Mode::Background
            && (matches!(action, AxAction::Focus)
                || (matches!(action, AxAction::Press)
                    && matches!(current.role.as_str(), "field" | "combobox" | "document")))
        {
            let hint = if self.cfg.platform.as_deref() == Some("linux") {
                "use press #N on a control or type #N on an editable field"
            } else {
                "use coordinates or Drive mode"
            };
            return Err(format!(
                "background_focus: focusing would steal the foreground in Background mode; {hint}"
            ));
        }
        let read_back = json!({ "role": current.role, "title": current.title, "label": current.label });
        if self.cfg.mode == Mode::DryRun {
            let verb = match action {
                AxAction::Press => "press",
                AxAction::Focus => "focus",
                AxAction::Insert(_) => "insert",
            };
            return Ok(json!({ "via": "dry-run", "planned": [format!("ax {verb} #{n}")], "element": read_back }));
        }
        // Focus moves to this element (or stays where it was if acting fails).
        self.clicked = None;
        let secure = current.role == privacy::SECURE_ROLE;
        if secure && let AxAction::Insert(text) = &action {
            // Never typed into without the user's yes on this line. With it:
            // AX focus, then the keys (a password field's value is never read
            // or set through accessibility).
            if c.confirmed != Some(true) {
                return Err(privacy::SECURE_FIELD.into());
            }
            self.b.ax.act(target, &current, &AxAction::Focus)?;
            self.secure_focus = true;
            let events = plan::plan(&Line::Type { text: text.clone() }, &m)?;
            let via = self.post(&c.cmd_id, &events, Some(target))?;
            return Ok(json!({ "via": via, "element": read_back }));
        }
        if self.stay_expired() {
            return Err("stay_expired".into());
        }
        let via = self.b.ax.act(target, &current, &action)?;
        self.secure_focus = secure;
        Ok(json!({ "via": via, "element": read_back }))
    }

    /// Feed one user input event from the OS monitor. Esc twice stops the
    /// session for good; other user input NACKs what is in flight.
    ///
    /// Takeover follows the macOS client: it applies while commands are in
    /// flight or the agent holds a key or button, and not in background or
    /// guide mode (the user keeps working elsewhere there). Esc twice applies
    /// in every mode. Both let go of whatever the agent holds.
    pub fn on_user_event(&mut self, e: UserEvent) -> Result<Decision, String> {
        let interrupts = !matches!(self.cfg.mode, Mode::Background | Mode::Guide);
        let busy = interrupts && (!self.queue.is_empty() || !self.b.input.held().is_empty());
        let d = self.arbiter.observe(e, busy);
        let scope = match d {
            Decision::Ignore => return Ok(d),
            Decision::Interrupt => NackScope::UserInput,
            Decision::KillAll => {
                self.stopped = true;
                NackScope::Escape
            }
        };
        if self.cfg.mode == Mode::DryRun && d == Decision::Interrupt && !self.queue.is_empty() {
            use safety::UserEventKind::*;
            let reason = match e.kind {
                MouseMove => "mouse movement",
                MouseDown | MouseUp => "a mouse click",
                KeyDown { .. } | KeyUp => "a key press",
                Scroll => "scrolling",
            };
            self.log.push(format!(
                "dry-run: {reason} interrupted the preview. Queued commands were cancelled."
            ));
        }
        self.stop_speech();
        self.cancel_pending(Some(scope), "bad_command: interrupted by the user")?;
        Ok(d)
    }

    fn cancel_pending(&mut self, scope: Option<NackScope>, message: &str) -> Result<(), String> {
        let released = self.release_input();
        self.wake = None;
        let cmd_ids: Vec<String> = self.queue.drain(..).map(|c| c.cmd_id).collect();
        let at = self.now();
        self.finished.extend(cmd_ids.iter().map(|id| CommandResult {
            cmd_id: id.clone(),
            ok: false,
            at,
            error: Some(message.into()),
            observed: None,
        }));
        // A missing result is not evidence that the user took over.
        if let Some(scope) = scope {
            let nack = InputNack {
                scope,
                cmd_ids,
                released,
            };
            self.send(ev::INPUT_NACK, &nack)?;
        }
        self.send_results()
    }

    /// `client.state` with the pointer and held keys. `frontmost` is the
    /// frontmost app instance; only the target's name is ever sent.
    pub fn send_state(
        &mut self,
        held: Vec<String>,
        pointer: Point,
        frontmost: Option<TargetBinding>,
    ) -> Result<(), String> {
        let state = ClientState {
            held,
            frontmost_app: privacy::frontmost_for_wire(frontmost, &self.cfg.scope),
            pointer,
            drive_consent: (self.cfg.mode == Mode::Drive).then_some(self.cfg.drive_consent),
        };
        self.send(ev::CLIENT_STATE, &state)
    }

    /// The CLI prints these once at exit, after releasing input.
    pub fn refusal_hints(&self) -> impl Iterator<Item = String> + '_ {
        self.refusals.iter().map(|r| format!("{}: {}", r.cmd_id, r.hint))
    }
}

/// Exit, an error or a panic: never leave a key or button down.
impl<T: Transport> Drop for Client<T> {
    fn drop(&mut self) {
        self.stop_speech();
        let _ = self.release_input();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn windows_fixture() -> (Client<crate::transport::MemTransport>, crate::fakes::FakeHandles) {
        let app = TargetBinding {
            pid: 111,
            start_time: 9,
        };
        let mut cfg = ClientConfig::new("freefall-windows/0.1");
        cfg.mode = Mode::Background;
        cfg.scope = CaptureScope::Private {
            display: 1,
            binding: app,
            name: "Sample".into(),
        };
        let (backend, handles) = crate::fakes::backends(Some(app));
        let mut client = Client::new(cfg, crate::transport::mem_pair().0, backend);
        client.seq = 1;
        client.latest_view = Some(10);
        client.frames.push_back((
            1,
            Mapping {
                region: [0.0, 0.0, 80.0, 60.0],
                frame: [80, 60],
            },
        ));
        (client, handles)
    }

    fn raw(line: &str, seq: u32) -> WireCommand {
        serde_json::from_value(json!({"cmd_id":format!("s{seq}"),"line":line,"mode":"background",
            "confirmed":true,"frame_seq":seq}))
        .unwrap()
    }

    #[test]
    fn expired_external_driver_cannot_capture_or_post_input() {
        let (mut client, h) = windows_fixture();
        client.stay_for(Duration::ZERO);
        assert!(!client.capture_once().unwrap());
        assert_eq!(client.run(&raw("click 20 25", 1)).unwrap_err(), "stay_expired");
        assert_eq!(*h.grabs.borrow(), 0);
        assert!(h.posted.borrow().is_empty());
    }

    #[test]
    fn a_slow_pointer_turn_cannot_reuse_a_changed_window() {
        let (mut client, h) = windows_fixture();
        client.seq = 62;
        client.unchanged_since = 2;
        client.frames.push_back((2, client.frames[0].1));
        assert_eq!(client.run(&raw("click 20 25", 1)).unwrap_err(), "stale_target");
        assert!(h.posted.borrow().is_empty());
        assert!(client.run(&raw("click 20 25", 2)).is_ok());
    }

    #[test]
    fn moved_private_region_rejects_old_pointer_positions_but_not_unmapped_keys() {
        let (mut client, h) = windows_fixture();
        let mut moved = client.frames[0].1;
        moved.region[0] = 15.0;
        client.frames.push_back((2, moved));
        assert_eq!(client.run(&raw("click 20 25", 1)).unwrap_err(), "stale_target");
        assert!(h.posted.borrow().is_empty());
        assert!(client.run(&raw("click 20 25", 2)).is_ok());
        assert!(client.run(&raw("press a", 1)).is_ok());
    }

    #[test]
    fn confirmed_submit_needs_a_fresh_reference_after_a_changed_view() {
        let (mut client, _) = windows_fixture();
        assert!(client.run(&raw("press return", 1)).is_ok());
        client.seq = 2;
        client.latest_view = Some(11);
        client.frames.push_back((2, client.frames[0].1));
        assert_eq!(client.run(&raw("press return", 1)).unwrap_err(), REPEATED_SUBMIT);
        assert!(client.run(&raw("press return", 2)).is_ok());
    }

    #[test]
    fn a_refusal_hint_needs_one_unambiguous_input_family() {
        use crate::lines::parse;
        use crate::plan::plan;
        let m = Mapping {
            region: [0.0, 0.0, 10.0, 10.0],
            frame: [10, 10],
        };
        let planned = |l: &str| plan(&parse(l).unwrap(), &m).unwrap();
        assert_eq!(refusal_hint(&planned("click 1 1")), Some(POINTER_REFUSAL_HINT));
        assert_eq!(refusal_hint(&planned(r#"type "x""#)), Some(KEYBOARD_REFUSAL_HINT));
        assert_eq!(refusal_hint(&planned("press a")), Some(KEYBOARD_REFUSAL_HINT));
        assert_eq!(refusal_hint(&planned("wait 10")), None, "sleeps only");
        assert_eq!(refusal_hint(&[]), None, "nothing to post");
        let mixed = [planned("click 1 1"), planned("press a")].concat();
        assert_eq!(refusal_hint(&mixed), None, "both families: no guess");
    }
}
