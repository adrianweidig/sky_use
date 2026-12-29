//! The command line both client binaries share.
//!
//! ```text
//! freefall-windows [--fake] [--brain ws://127.0.0.1:8765/v1/session] [--text "..."]
//!                  [--mode dry-run|background|guide] [--private NAME] [--seconds N]
//!                  [--expect-provider SPEC]
//!                  [--show-password-managers] [--show-data] [--tts off|system]
//! ```
//!
//! Password manager windows are blacked out of every frame unless
//! `--show-password-managers` is given.
//!
//! Dry-run is the default. `--fake` uses the fake backends (fixture frame,
//! scripted accessibility tree, input recorder): nothing on this machine is
//! captured or touched. Without `--fake` the OS backends are used once they
//! exist. A headless client denies every confirmation.

use std::time::{Duration, Instant};

use crate::backend::Backends;
use crate::consent;
use crate::disclosure;
use crate::fakes;
use crate::owner;
use crate::privacy::{CaptureScope, TargetBinding, WindowInfo, private_display};
use crate::protocol::{BrainEvent, CommandResult, DEFAULT_BRAIN_URL, DisplayInfo, Mode};
use crate::session::{ANOTHER_FREEFALL, Client, ClientConfig, UserMonitor};
use crate::speech::{OpenSpeech, Playback};
use crate::transport::{Transport, WsTransport};

#[derive(Debug, Clone, PartialEq)]
pub struct Args {
    pub brain: String,
    /// An explicitly selected endpoint must never start a replacement server.
    pub brain_explicit: bool,
    pub expect_provider: Option<String>,
    pub text: Option<String>,
    /// External local driver, no task of this client's own. Seconds after consent.
    pub stay: Option<u64>,
    pub mode: Mode,
    pub private: Option<String>,
    pub fake: bool,
    pub seconds: u64,
    /// Accept the recipients the run names without being asked (real runs
    /// ask in the terminal before the first frame).
    pub yes: bool,
    /// Send password manager windows as they are (`--show-password-managers`);
    /// by default every frame blacks them out.
    pub show_password_managers: bool,
    /// Include the last structured answer's exact text in a JSON line on
    /// stdout. Independent of sharing consent, even for --yes and --fake.
    pub show_data: bool,
    /// Only the private SkyUse launcher can authorize local OCR.
    pub local_ocr: bool,
    pub ocr_press: Option<String>,
    /// One verified private session, no consent readback or persistence.
    pub share_app_with_mcp: bool,
    /// Only a local, interruptible voice explicitly requested by the user.
    pub tts: bool,
}

pub fn parse_args(args: &[String]) -> Result<Args, String> {
    let mut a = Args {
        brain: DEFAULT_BRAIN_URL.into(),
        brain_explicit: false,
        expect_provider: None,
        text: None,
        stay: None,
        mode: Mode::DryRun,
        private: None,
        fake: false,
        seconds: 30,
        yes: false,
        show_password_managers: false,
        show_data: false,
        local_ocr: false,
        ocr_press: None,
        share_app_with_mcp: false,
        tts: false,
    };
    let mut it = args.iter();
    let mut seconds_given = false;
    while let Some(flag) = it.next() {
        let mut value = || it.next().cloned().ok_or(format!("{flag} needs a value"));
        match flag.as_str() {
            "--brain" => {
                a.brain = value()?;
                a.brain_explicit = true;
            }
            "--expect-provider" => {
                let expected = value()?;
                if !disclosure::model_id(&expected) {
                    return Err("--expect-provider needs a provider spec such as ollama:example:7b".into());
                }
                a.expect_provider = Some(expected);
            }
            arg if matches!(arg.split('=').next(), Some("--provider" | "--model")) => {
                return Err(format!(
                    "Start the brain with --provider PROVIDER:MODEL to select its planner.\n\
                     Connect with --brain URL and check the planner with --expect-provider SPEC.\n{USAGE}"
                ));
            }
            "--text" => a.text = Some(value()?),
            "--stay" => {
                if a.stay.is_some() {
                    return Err("give --stay SECONDS only once".into());
                }
                a.stay = Some(
                    value()?
                        .parse()
                        .ok()
                        .filter(|n| *n > 0)
                        .ok_or("--stay needs positive seconds")?,
                );
            }
            "--tts" => {
                a.tts = match value()?.as_str() {
                    "system" => true,
                    "off" => false,
                    _ => return Err("--tts must be off or system".into()),
                };
            }
            "--voice" | "--mic" | "--speak" => {
                return Err("This terminal client takes --text. Use --tts system for local spoken replies. For microphone input, open SkyUse Studio and choose Live. No audio device was opened.".into());
            }
            "--mode" => a.mode = Mode::parse(&value()?).ok_or("mode is dry-run, background, guide or drive")?,
            "--private" => a.private = Some(value()?),
            "--seconds" => {
                seconds_given = true;
                a.seconds = value()?.parse().map_err(|_| "seconds must be a number")?;
            }
            "--fake" => a.fake = true,
            "--yes" => a.yes = true,
            "--show-password-managers" => a.show_password_managers = true,
            "--show-data" => a.show_data = true,
            "--local-ocr" => a.local_ocr = true,
            "--ocr-press" => a.ocr_press = Some(value()?),
            "--share-app-with-mcp" => a.share_app_with_mcp = true,
            "--help" | "-h" => return Err(USAGE.into()),
            other => return Err(format!("unknown argument {other}\n{USAGE}")),
        }
    }
    // TODO(drive): drive stays refused until (1) a consent flow exists and
    // (2) the drive fixes from the #55 review have run on a real Windows
    // desktop: held keys left out of the modifier guard and released on Esc
    // twice, takeover, a cut-short SendInput and exit (plan::Held,
    // Input::release_all, Client's Drop); takeover firing while a batch runs
    // (Client::poll_user before every command); drive points and keys
    // refused outside the target in Private mode (keys::require_on_target).
    // All are built and tested with fakes; none has run on Windows yet.
    if a.mode == Mode::Drive {
        return Err("drive mode needs the app's consent flow, which this headless client does not have".into());
    }
    if a.stay.is_some() {
        if !a.brain_explicit || a.private.is_none() {
            return Err("--stay requires an explicit --brain URL and --private APP".into());
        }
        crate::transport::loopback_addr(&a.brain)?;
        if a.text.is_some() || seconds_given || a.show_password_managers {
            return Err("--stay excludes --text, --seconds and --show-password-managers".into());
        }
    }
    // Background acts only on a bound app, and only --private binds one: a full
    // screen session would answer every acting line with no_target_app (#1155).
    if a.mode == Mode::Background && a.private.is_none() {
        return Err("background mode acts on one app: add --private APP, for example --private notepad".into());
    }
    if a.text.as_ref().is_some_and(|text| text.trim().is_empty()) {
        return Err("--text needs a non-empty request".into());
    }
    if a.private
        .as_ref()
        .is_some_and(|name| !(1..=256).contains(&name.chars().count()) || name.trim().is_empty())
    {
        return Err("--private needs a nonempty app name or path of at most 256 characters".into());
    }
    if a.expect_provider.is_some() && !a.brain_explicit {
        return Err("--expect-provider requires --brain URL".into());
    }
    if a.fake && a.tts {
        return Err("--fake never opens an audio device. Use --tts off.".into());
    }
    if a.ocr_press.is_some() && !a.local_ocr {
        return Err("--ocr-press requires --local-ocr".into());
    }
    if a.share_app_with_mcp
        && (a.stay.is_none()
            || a.yes
            || a.fake
            || a.tts
            || a.show_data
            || !matches!(a.mode, Mode::DryRun | Mode::Background))
    {
        return Err("--share-app-with-mcp requires a private --stay run without unrelated permissions".into());
    }
    if a.local_ocr {
        if !cfg!(windows)
            || !a.brain_explicit
            || a.private.is_none()
            || a.text.is_none()
            || a.show_password_managers
            || a.fake
            || a.yes
            || a.stay.is_some()
        {
            return Err("--local-ocr requires the private Windows launcher, --private APP, --text and consent".into());
        }
        crate::transport::loopback_addr(&a.brain)?;
        if a.ocr_press.is_some() != (a.mode == Mode::Background)
            || a.ocr_press
                .as_ref()
                .is_some_and(|label| !crate::local_ocr::valid_label(label))
        {
            return Err("--ocr-press LABEL requires Background mode and an exact label".into());
        }
    }
    Ok(a)
}

/// Platforms whose `--private` session starts on the display showing the
/// bound app (`private_display`) instead of display 1. On Windows and X11
/// the app can sit on any monitor; a Wayland window stream is one display,
/// which this picks too. macOS keeps display 1.
fn picks_private_display(platform: Option<&str>) -> bool {
    matches!(platform, Some("windows" | "linux"))
}

/// The display a `--private` session starts on when there are several: the
/// one showing most of the bound app's top window. On Linux a window may not
/// count as on screen yet at startup (X11 marks a window it starts tracking
/// as not painted until Damage reports it drawn), so with none found the
/// session starts on display 1, as before; capture still checks the bound
/// instance on every frame. Windows keeps refusing (None).
fn startup_private_display(
    platform: Option<&str>,
    binding: TargetBinding,
    displays: &[DisplayInfo],
    windows: &[WindowInfo],
) -> Option<u32> {
    private_display(binding, displays, windows).or_else(|| (platform == Some("linux")).then_some(1))
}

pub const USAGE: &str = "usage: [--fake] [--brain URL [--expect-provider SPEC]] [--text TEXT | --stay SECONDS] \
    [--mode dry-run|background|guide] [--private NAME] [--seconds N] [--yes] [--show-password-managers] [--show-data] [--tts off|system]\n\
    Terminal client. The server selects the planner. The default task limit is 30 seconds.\n\
    --stay shares one --private APP with an explicit local --brain URL for a bounded external session.\n\
    --tts system reads say replies aloud with a local voice. Defaults to off. No microphone.\n\
    --show-data includes the extracted text in the data.result JSON line. By default only format and row count are shown.";

/// The fake app instance `--private` binds to in fake runs.
pub const FAKE_TARGET: TargetBinding = TargetBinding {
    pid: 4242,
    start_time: 1,
};
/// Brain errors that refuse the request itself: the model has no key, a
/// scripted demo model was asked to act outside dry-run, or the model spec
/// can never work (a vendor with no model, public #2487).
const REFUSED_REQUEST: [&str; 4] = ["missing_key", "dry_run_only", "bad_config", "missing_model"];
/// What a run without `--text` prints: it captured nothing.
pub const NO_SCREEN_SENT: &str = "connected, no screen sent (no --text: connection check only)";
/// Printed for a brain this launch did not start: it holds no token we
/// gave it, so it cannot prove what it is.
pub const NOT_VERIFIED: &str = "brain not verified: this launch did not start the brain";

/// The binaries' exit code for a run: 0 when the task finished (or there was
/// no task, only a connection check), 3 when another Freefall's brain refused
/// the run, 1 with the reason on stderr otherwise.
/// Lines already went to stdout, so a failed task still shows its results.
pub fn exit_code(result: Result<(), String>) -> i32 {
    match result {
        Ok(()) => 0,
        Err(e) => {
            eprintln!("error: {e}");
            if e.starts_with(ANOTHER_FREEFALL) {
                ANOTHER_FREEFALL_EXIT
            } else {
                1
            }
        }
    }
}

/// The exit code when another Freefall's brain refused this run: the Start
/// menu entry tells the user to close that Freefall instead of starting a
/// second brain that cannot get the port.
pub const ANOTHER_FREEFALL_EXIT: i32 = 3;

pub fn main(client_name: &str, real: fn() -> Result<Backends, String>) -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let a = match parse_args(&args) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return 2;
        }
    };
    let backends = if a.fake {
        fakes::backends(a.private.as_ref().map(|_| FAKE_TARGET)).0
    } else {
        match real() {
            Ok(b) => b,
            Err(e) => {
                eprintln!("{e}");
                return 2;
            }
        }
    };
    let mut hooks = RunHooks::fake();
    if !a.fake {
        hooks.consent = Some(consent::Gate::terminal(a.yes));
    }
    exit_code(run_with_output(client_name, &a, backends, hooks, |line| {
        println!("{line}")
    }))
}

/// What an OS binary adds to [`run`]: the real Private-mode target and the
/// user-input monitor (low-level hooks on Windows).
pub struct RunHooks {
    /// The app instance `--private NAME` binds to.
    pub target: TargetBinding,
    /// User input from the OS monitor. The session owns it and polls it
    /// between brain messages and before every command (Esc twice stops
    /// everything, other input takes over).
    pub user_events: UserMonitor,
    /// The consent step before the first frame. None only for `--fake`
    /// runs, which send the fixture frame, never this computer's screen.
    pub consent: Option<consent::Gate>,
    /// The owner token of the brain this run started itself (Windows starts
    /// the bundled brain). None: the token a launcher put in the environment
    /// for this brain URL, if any (`owner::from_env`).
    pub owner_token: Option<String>,
}

impl RunHooks {
    /// The hooks of a `--fake` run: the fake target, no user input, no
    /// consent step.
    pub fn fake() -> Self {
        RunHooks {
            target: FAKE_TARGET,
            user_events: Box::new(Vec::new),
            consent: None,
            owner_token: None,
        }
    }
}

/// Connect, send one request, answer the brain until the task ends or time is up.
/// A timeout or a task the brain stopped is an error; its lines are dropped
/// (the binaries use [`run_with_output`], which prints them first).
pub fn run(client_name: &str, a: &Args, backends: Backends) -> Result<Vec<String>, String> {
    run_with(client_name, a, backends, RunHooks::fake())
}

/// [`run`] with a real target and a user-input monitor.
pub fn run_with(client_name: &str, a: &Args, backends: Backends, hooks: RunHooks) -> Result<Vec<String>, String> {
    let mut lines = Vec::new();
    run_with_output(client_name, a, backends, hooks, |line| lines.push(line))?;
    Ok(lines)
}

/// [`run_with`] that hands each line to `output` as it comes, so command
/// results and replies stay visible even when the task fails.
pub fn run_with_output(
    client_name: &str,
    a: &Args,
    backends: Backends,
    hooks: RunHooks,
    output: impl FnMut(String),
) -> Result<(), String> {
    run_with_speech(client_name, a, backends, hooks, output, None)
}

/// A platform may offer a local voice only when it also monitors stop input.
pub fn run_with_speech(
    client_name: &str,
    a: &Args,
    backends: Backends,
    mut hooks: RunHooks,
    mut output: impl FnMut(String),
    open: Option<OpenSpeech>,
) -> Result<(), String> {
    // Don't submit a task the client would abandon at once.
    if a.text.is_some() && a.seconds == 0 {
        return Err("no task submitted: --seconds must be positive with --text".into());
    }
    let mut cfg = ClientConfig::new(client_name);
    // A brain this launch started proves its token before anything is sent
    // (Session::start fails otherwise); any other brain is named unverified.
    cfg.owner_token = match &hooks.owner_token {
        Some(token) => Some(token.clone()),
        None => owner::from_launcher(&a.brain)?,
    };
    let verified = cfg.owner_token.is_some();
    if a.share_app_with_mcp && (!verified || hooks.consent.is_none()) {
        return Err("local MCP requires a verified private launch".into());
    }
    if a.local_ocr && (!verified || cfg.platform.as_deref() != Some("windows") || hooks.consent.is_none()) {
        return Err("local_ocr: a private verified Windows launch is required".into());
    }
    cfg.mode = a.mode;
    cfg.hide_password_managers = !a.show_password_managers;
    if let Some(name) = &a.private {
        // Select once. Capture still checks the bound instance on every frame.
        let display = if picks_private_display(cfg.platform.as_deref()) {
            match backends.capture.displays().as_slice() {
                [] => return Err("no display".into()),
                [only] => only.id,
                displays => startup_private_display(
                    cfg.platform.as_deref(),
                    hooks.target,
                    displays,
                    &backends.capture.windows(),
                )
                .ok_or_else(|| format!("no visible window of {name:?} on any display"))?,
            }
        } else {
            1
        };
        cfg.scope = CaptureScope::Private {
            display,
            binding: hooks.target,
            name: name.clone(),
        };
    }
    let t = WsTransport::connect(&a.brain, Duration::from_secs(5))?;
    let mut c = Client::new(cfg, t, backends);
    c.set_user_monitor(hooks.user_events);
    let created = c.start(Duration::from_secs(5))?;
    output(format!(
        "session {} with {}",
        identifier(&created.session),
        identifier(&created.brain)
    ));
    if verified {
        output("brain verified: it is the brain this launch started".into());
    } else {
        output(format!("{NOT_VERIFIED} at {}", terminal_text(&a.brain)));
    }
    let planner = disclosure::planner(created.provider.as_deref());
    output(format!("server planner: {planner}"));
    if let Some(expected) = &a.expect_provider
        && created.provider.as_ref() != Some(expected)
    {
        return Err("planner mismatch, no screen or task sent. Check --expect-provider or restart the brain with --provider SPEC.".into());
    }
    output(disclosure::line(&created, &disclosure::env_base_url));
    // No request or --stay, no frame: a bare launch (the Linux menu entry, the Windows
    // Start menu check) only checks the connection and sends no frame. The
    // binaries give such a run the fake backends, so no screen backend (on
    // Wayland, the screen-share dialog) is even opened.
    if a.text.is_none() && a.stay.is_none() {
        output(NO_SCREEN_SENT.into());
        return Ok(());
    }
    if let Some(seconds) = a.stay {
        output(format!(
            "external driver requested: share the private app for {seconds}s after consent ({} mode).",
            a.mode.as_str()
        ));
    }
    // Real runs: the user accepts the recipients before the first frame.
    if let Some(gate) = &mut hooks.consent {
        // A brain on another machine receives the screen itself.
        let mut recipients = disclosure::recipients(&created, &disclosure::env_base_url);
        recipients.extend(disclosure::brain_recipient(&a.brain));
        if a.share_app_with_mcp {
            gate.share_app_with_mcp();
        }
        if a.local_ocr {
            if !recipients.is_empty() {
                return Err("local_ocr: a remote or unverified recipient was reported. No task or image sent.".into());
            }
            output("Windows OCR may read visible text from one private window when it has no accessible controls. Keep sensitive content out of the selected app.".into());
            c.local_ocr = Some(crate::local_ocr::Policy {
                label: a.ocr_press.clone(),
                view: None,
            });
        }
        c.before_capture(gate, &recipients, &mut output)?;
    }
    if let Some(seconds) = a.stay {
        c.stay_for(Duration::from_secs(seconds));
    }
    let sent = c.capture_once()?;
    for line in log_lines("capture", c.log.drain(..)) {
        output(line);
    }
    if !sent {
        // A refused first capture (Private-mode plan or guard) used to leave
        // no trace: the run exited 0 with nothing on screen (#793).
        output("first capture sent no frame".into());
    }
    if let Some(text) = &a.text {
        c.send_text(text)?;
    }
    if a.tts && !a.fake {
        c.speech = open.and_then(Playback::new);
        if c.speech.is_none() {
            output("Local speech unavailable or no stop monitor. Replies will appear as text.".into());
        } else {
            output("Local speech requested for say replies. No microphone.".into());
        }
    }
    if a.stay.is_some() {
        output("external driver ready: waiting for local requests".into());
    } else {
        output(format!(
            "task submitted (client limit {}s, change with --seconds N)",
            a.seconds
        ));
    }
    let start = Instant::now();
    let budget = c.stay_left().unwrap_or(Duration::from_secs(a.seconds));
    let outcome = wait_for_task(&mut c, budget, || start.elapsed(), &mut output);
    // Exit: let go of anything the agent still holds (the Drop does it too,
    // for error paths; this one reports what was released).
    let released = c.release_input();
    if c.speech.is_some() {
        // Do not keep input held or send any more frames while the final
        // sentence finishes. The user's stop monitor stays active throughout.
        if outcome.is_ok() && !c.stopped() {
            let left = budget.saturating_sub(start.elapsed());
            drain_speech(&mut c, left.min(Duration::from_secs(30)));
        }
        c.stop_speech();
        if c.speech.as_ref().is_some_and(Playback::failed) {
            output("Local speech unavailable. Check the installed voice or reply length. Text is still shown.".into());
        }
    }
    for r in &c.results {
        output(command_summary(a.mode, r));
    }
    if let Some(answer) = &c.data_result {
        output(data_line(answer, a.show_data));
    }
    if c.stopped() && outcome.is_ok() {
        output("stopped: Esc pressed twice".into());
    }
    if !released.is_empty() {
        output(format!("released: {}", terminal_text(&released.join(", "))));
    }
    // Windows Background input refusals, one hint per command (public #900).
    for hint in c.refusal_hints() {
        output(terminal_text(&hint));
    }
    // The rest of the session log: capture refusals, brain errors,
    // confirmations and release failures (public #907, #806).
    for line in log_lines("log", c.log.drain(..)) {
        output(line);
    }
    outcome
}

/// One physical terminal line, even for an untrusted reply containing a
/// carriage return, escape sequence or directional override.
fn terminal_control(ch: char) -> bool {
    ch.is_control()
        || matches!(ch,
        '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
}

pub(crate) fn terminal_text(text: &str) -> String {
    text.chars()
        .map(|ch| if terminal_control(ch) { ' ' } else { ch })
        .collect()
}

/// One cumulative result, never inserted into another application. JSON
/// escapes C0 controls. Also escape C1, directional and line controls so
/// terminal output stays on one line and decodes back to the exact text.
fn data_line(answer: &crate::protocol::DataResult, show: bool) -> String {
    use std::fmt::Write;
    let mut payload = serde_json::json!({"format": answer.format, "rows": answer.rows});
    if show {
        payload["text"] = serde_json::Value::String(answer.text.clone());
    }
    let mut line = "data.result ".to_owned();
    for ch in payload.to_string().chars() {
        if terminal_control(ch) {
            let _ = write!(line, "\\u{:04x}", ch as u32);
        } else {
            line.push(ch);
        }
    }
    line
}

fn identifier(s: &str) -> String {
    if !s.is_empty() && s.len() <= 96 && s.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_.+/".contains(&b)) {
        s.to_owned()
    } else {
        "(unknown)".into()
    }
}

/// Only display the client's generated event grammar. Never dump a command,
/// an element's readback, the brain's payload or the contents of a field.
fn dry_event(value: &str) -> Option<String> {
    let parts: Vec<_> = value.split_ascii_whitespace().collect();
    let number = |s: &str| s.parse::<f64>().is_ok_and(f64::is_finite);
    match parts.as_slice() {
        ["unicode", n, "chars"] => Some(format!("type [{} chars]", n.parse::<usize>().ok()?)),
        ["mouse_move" | "scroll", x, y] if number(x) && number(y) => Some(parts.join(" ")),
        ["mouse_down" | "mouse_up", "left" | "right" | "middle"] | ["open"] | ["release", "all"] => {
            Some(parts.join(" "))
        }
        ["sleep", ms] => Some(format!("wait {} ms", ms.parse::<u64>().ok()?)),
        ["ax", "press" | "focus" | "insert", id] if id.strip_prefix('#')?.parse::<u64>().is_ok() => {
            Some(parts.join(" "))
        }
        ["key_down" | "key_up", key]
            if key.len() <= 20 && key.bytes().all(|b| b.is_ascii_alphanumeric() || b"+-_.,".contains(&b)) =>
        {
            Some(parts.join(" "))
        }
        _ => None,
    }
}

fn command_summary(mode: Mode, result: &CommandResult) -> String {
    let id = identifier(&result.cmd_id);
    let status = format!("{id} ok={}", result.ok);
    if !result.ok {
        let detail = crate::typed::without_typed_text(result.error.as_deref().unwrap_or_default());
        return format!("{status} {}", terminal_text(&detail));
    }
    let Some(observed) = result.observed.as_ref() else {
        return status;
    };
    match (mode, observed.get("via").and_then(|v| v.as_str())) {
        (Mode::DryRun, Some("dry-run")) => {
            let Some(events) = observed.get("planned").and_then(|v| v.as_array()) else {
                return status;
            };
            let mut steps = events
                .iter()
                .take(24)
                .map(|v| v.as_str().and_then(dry_event).unwrap_or_else(|| "[event]".into()))
                .collect::<Vec<_>>();
            if events.len() > steps.len() {
                steps.push(format!("+{} events", events.len() - steps.len()));
            }
            format!("{status} dry-run: {}", steps.join(", "))
        }
        (Mode::Background, Some("pid-events"))
            if observed.get("effect").and_then(|v| v.as_str()) == Some("edit-position") =>
        {
            format!("{status} posted, editor length and caret match the planned insertion")
        }
        (Mode::Background, Some("pid-events")) => format!("{status} posted, effect unverified"),
        _ => status,
    }
}

/// Session log lines for the terminal, each with `prefix`. A run whose
/// target stays hidden logs the same refusal on every capture, so repeats
/// in a row print once with a count.
pub fn log_lines(prefix: &str, log: impl IntoIterator<Item = String>) -> Vec<String> {
    let mut runs: Vec<(String, usize)> = Vec::new();
    for line in log {
        let line = terminal_text(&line);
        match runs.last_mut() {
            Some((last, n)) if *last == line => *n += 1,
            _ => runs.push((line, 1)),
        }
    }
    runs.into_iter()
        .map(|(line, n)| match n {
            1 => format!("{prefix}: {line}"),
            n => format!("{prefix}: {line} (x{n})"),
        })
        .collect()
}

/// Wait only for this client's pending sentence and watch for user takeover.
fn drain_speech<T: Transport>(c: &mut Client<T>, budget: Duration) {
    let start = Instant::now();
    while start.elapsed() < budget && c.speech.as_ref().is_some_and(Playback::busy) {
        if c.poll_user().is_err() || c.stopped() {
            break;
        }
        std::thread::sleep(Duration::from_millis(12));
    }
}

/// Preserve the reason for an interrupted task (#1654), never the provider's
/// raw exception. That string may contain credentials, typed text or a URL.
fn stopped_reason(code: &str, message: &str) -> Option<&'static str> {
    if !matches!(code, "error" | "task" | "timeout") {
        return None;
    }
    let detail = message.to_ascii_lowercase();
    Some(
        if code == "timeout" || detail.contains("timeout") || detail.contains("timed out") {
            "task stopped: the brain reported a timeout. Check the planner and the visible result before retrying."
        } else if detail.contains("api key") || detail.contains("api_key") || detail.contains("no key for") {
            "task stopped: check the credentials of the selected provider in the process running the brain."
        } else {
            "task stopped: the brain reported an error. Check the selected model and the brain's local diagnostics."
        },
    )
}

/// Wait until completion, double Esc, a reported failure or the deadline.
/// Polls take the remaining budget to avoid overflowing an Instant.
fn wait_for_task<T: Transport>(
    c: &mut Client<T>,
    budget: Duration,
    mut elapsed: impl FnMut() -> Duration,
    mut output: impl FnMut(String),
) -> Result<(), String> {
    let mut last_frame = Duration::ZERO;
    let mut last_update = Duration::ZERO;
    let mut status = "Waiting for the server".to_owned();
    let external = c.stay_left().is_some();
    let mut reason = None;
    loop {
        let before = elapsed();
        let remaining = budget.saturating_sub(before);
        if remaining.is_zero() {
            break;
        }
        c.poll_user()?;
        if c.stopped() {
            return Ok(());
        }
        let tick = if external || c.speech.is_some() { 20 } else { 100 };
        let event = c.pump(remaining.min(Duration::from_millis(tick)))?;
        if c.stopped() {
            return Ok(()); // Esc twice while a batch ran
        }
        match event {
            Some(BrainEvent::Say(s)) => {
                output(format!(
                    "say: {}",
                    terminal_text(&crate::typed::without_typed_text(&s.text))
                ));
            }
            Some(BrainEvent::TaskUpdated(t)) if matches!(t.state.as_str(), "done" | "stopped") => {
                if let Some(spend) = t.spend {
                    let cost = spend
                        .task_usd
                        .map_or_else(|| "unknown".into(), |usd| format!("USD {usd:.6}"));
                    output(format!(
                        "estimated task cost {cost}, day total USD {:.6} ({} unpriced)",
                        spend.day_usd, spend.day_unknown
                    ));
                }
                if t.state == "stopped" {
                    return Err(reason.unwrap_or("task stopped").into());
                }
                reason = None;
                if !external {
                    return Ok(());
                }
                output("local request completed".into());
            }
            // Only fixed status words go to the terminal. Details and task
            // titles can contain the user's request or read-back app text.
            Some(BrainEvent::Label(l))
                if l.label != status
                    && matches!(l.label.as_str(), "Thinking" | "Working" | "Waiting for you" | "Paused") =>
            {
                status = l.label;
                output(format!("status: {status}"));
                last_update = before;
            }
            // The brain refused the request before any task existed: no task
            // will ever end, so stop now with its words instead of waiting
            // out --seconds and saying "timed out".
            Some(BrainEvent::Error(e)) if REFUSED_REQUEST.contains(&e.code.as_str()) => {
                return Err(terminal_text(&crate::typed::without_typed_text(&e.message)));
            }
            Some(BrainEvent::Error(e)) => reason = stopped_reason(&e.code, &e.message),
            Some(BrainEvent::TaskUpdated(_)) => reason = None,
            _ => {}
        }
        // A read can cross both the refresh interval and the task timeout.
        let now = elapsed();
        if now >= budget {
            break;
        }
        let refresh = external && !c.results.is_empty();
        if external {
            // The one-shot path reports these at exit. Keep long-lived sessions
            // bounded and show each result while its request is still in view.
            for result in c.results.drain(..) {
                output(command_summary(c.cfg.mode, &result));
            }
            for hint in c.refusal_hints() {
                output(terminal_text(&hint));
            }
            for line in log_lines("log", c.log.drain(..)) {
                output(line);
            }
            c.clear_history();
        }
        if now.saturating_sub(last_update) >= Duration::from_secs(10) {
            output(format!(
                "status: {status} ({}s of {}s)",
                now.as_secs(),
                budget.as_secs()
            ));
            last_update = now;
        }
        // A delayed repaint, an owned dialog closing or a direct value edit can
        // arrive without a second command. Drain only the newest pending frame.
        // Leave time for the matching controls and keep polling the stop guard.
        let since_frame = now.saturating_sub(last_frame);
        let pending = external && since_frame >= Duration::from_millis(32) && c.pending_update();
        if refresh || pending || since_frame >= Duration::from_secs(1) {
            c.capture_once()?;
            last_frame = elapsed();
        }
    }
    if external {
        output("external driver stopped: sharing time ended".into());
        return Ok(());
    }
    Err(format!(
        "timed out before the task ended (client limit {}s, last status: {status}). \
         Increase --seconds on the client to wait longer.",
        budget.as_secs()
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn structured_answer_stdout_is_opt_in_single_line_json_and_preserves_every_character() {
        let answer = crate::protocol::DataResult {
            format: crate::protocol::DataFormat::Csv,
            text: "symbol,value\r\nΓ,=42\nnext,\u{001b}\u{009b}2J\u{202e}\u{2028}🍐".into(),
            rows: 2,
        };
        let default = parse_args(&s(&["--yes", "--fake"])).unwrap();
        assert_eq!(
            data_line(&answer, default.show_data),
            r#"data.result {"format":"csv","rows":2}"#
        );
        let explicit = parse_args(&s(&["--show-data"])).unwrap();
        let line = data_line(&answer, explicit.show_data);
        assert!(!line.chars().any(terminal_control));
        let exact =
            serde_json::from_str::<crate::protocol::DataResult>(line.strip_prefix("data.result ").unwrap()).unwrap();
        assert_eq!(answer, exact);
    }

    #[test]
    fn terminal_preview_lists_the_actual_plan_without_echoing_typed_text() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;
        let (transport, mut brain) = mem_pair();
        let (backends, h) = fakes::backends(None);
        let mut c = Client::new(ClientConfig::new("test"), transport, backends);
        let hello = json!({"session":"s", "brain":"test"});
        brain
            .send_text(encode(ev::SESSION_CREATED, Some("s"), 0.0, 1, &hello))
            .unwrap();
        c.start(Duration::from_secs(1)).unwrap();
        let commands = json!({"cmds":[{"cmd_id":"c1", "line":r#"type "hello world""#},
                                      {"cmd_id":"c2", "line":"press enter"}]});
        brain
            .send_text(encode(ev::COMMANDS, Some("s"), 0.0, 2, &commands))
            .unwrap();
        c.pump(Duration::from_secs(1)).unwrap();
        assert_eq!(
            command_summary(Mode::DryRun, &c.results[0]),
            "c1 ok=true dry-run: type [11 chars]"
        );
        assert!(command_summary(Mode::DryRun, &c.results[1]).contains("key_down"));
        assert!(h.posted.borrow().is_empty());
    }

    #[test]
    fn terminal_rejects_raw_readbacks_and_distinguishes_posting_from_verification() {
        let mut result = CommandResult {
            cmd_id: "bad\rname".into(),
            at: 1.0,
            ok: true,
            error: None,
            observed: Some(serde_json::json!({"via":"dry-run", "planned":["mouse_move -5 72",
                "type private", "ax insert #17", "scroll 1 -3"], "element":{"title":"private"}})),
        };
        assert_eq!(
            command_summary(Mode::DryRun, &result),
            "(unknown) ok=true dry-run: mouse_move -5 72, [event], ax insert #17, scroll 1 -3"
        );
        result.observed = Some(serde_json::json!({"via":"pid-events", "element":{"value":"private"}}));
        assert!(command_summary(Mode::Background, &result).contains("effect unverified"));
        result.observed = Some(serde_json::json!({"via":"pid-events", "effect":"edit-position"}));
        assert!(command_summary(Mode::Background, &result).contains("length and caret"));
        result.observed = Some(serde_json::json!({"via":"pid-events", "effect":"unknown"}));
        assert_eq!(
            command_summary(Mode::Background, &result),
            "(unknown) ok=true posted, effect unverified"
        );
    }

    #[test]
    fn terminal_replies_arrive_before_the_next_status_and_cannot_rewrite_the_terminal() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;
        let (transport, mut brain) = mem_pair();
        let mut c = Client::new(ClientConfig::new("test"), transport, fakes::backends(None).0);
        for (i, (kind, body)) in [
            (ev::SESSION_CREATED, json!({"session":"s", "brain":"test"})),
            (ev::SAY, json!({"text":"Hello\r\u{1b}[2J\u{202e}!"})),
            (ev::LABEL_UPDATED, json!({"label":"Working"})),
            (
                ev::TASK_UPDATED,
                json!({"task_id":1, "state":"done", "title":"private"}),
            ),
        ]
        .into_iter()
        .enumerate()
        {
            brain
                .send_text(encode(kind, Some("s"), 0.0, (i + 1) as _, &body))
                .unwrap();
        }
        c.start(Duration::from_secs(1)).unwrap();
        let mut out = vec![];
        let start = std::time::Instant::now();
        wait_for_task(
            &mut c,
            Duration::from_secs(1),
            || start.elapsed(),
            |line| out.push(line),
        )
        .unwrap();
        assert_eq!(out, ["say: Hello  [2J !", "status: Working"]);
    }

    #[test]
    fn terminal_audio_flags_point_to_the_opt_in_gui_without_opening_a_device() {
        for flag in ["--mic", "--voice", "--speak"] {
            let err = parse_args(&s(&[flag])).unwrap_err();
            assert!(err.contains("Studio") && err.contains("--text"));
        }
        assert!(!parse_args(&[]).unwrap().tts);
        assert!(!parse_args(&s(&["--tts", "off"])).unwrap().tts);
        assert!(parse_args(&s(&["--tts", "system"])).unwrap().tts);
        for bad in [&["--tts"][..], &["--tts", "remote"], &["--fake", "--tts", "system"]] {
            assert!(parse_args(&s(bad)).is_err());
        }
    }

    #[test]
    fn speech_redacts_typed_values_and_new_request_stops_old_output() {
        use crate::protocol::{encode, ev};
        use crate::speech::Probe;
        use serde_json::json;
        let (transport, mut brain) = crate::transport::mem_pair();
        let (events, output) = std::sync::mpsc::channel();
        let mut c = Client::new(ClientConfig::new("test"), transport, fakes::backends(None).0);
        c.speech = Playback::new(move || Some(Box::new(Probe { events, hold: true })));
        let mut say = |c: &mut Client<_>, text: &str| {
            brain
                .send_text(encode(ev::SAY, Some("s"), 0.0, 1, &json!({"text": text})))
                .unwrap();
            c.pump(Duration::from_secs(1)).unwrap();
        };
        say(&mut c, "Ready\0. type \"Secret\"");
        let next = || output.recv_timeout(Duration::from_secs(2)).unwrap();
        assert_eq!(next(), "Ready . type [typed 6 chars]");
        say(&mut c, "not part of next request");
        c.send_text("another request").unwrap();
        assert_eq!(next(), "[cancel]");
        say(&mut c, "new reply");
        assert_eq!(next(), "new reply");
        drop(c);
        assert_eq!(next(), "[cancel]");
        assert!(output.try_recv().is_err());
    }

    #[test]
    fn speech_double_escape_stops_during_the_final_reply_in_guide_mode() {
        use crate::safety::{UserEvent, UserEventKind};
        use crate::speech::Probe;
        let (transport, _brain) = crate::transport::mem_pair();
        let (events, output) = std::sync::mpsc::channel();
        let mut cfg = ClientConfig::new("test");
        cfg.mode = Mode::Guide;
        let mut c = Client::new(cfg, transport, fakes::backends(None).0);
        c.speech = Playback::new(move || Some(Box::new(Probe { events, hold: true })));
        c.speech.as_mut().unwrap().queue("playing".into());
        assert_eq!(output.recv_timeout(Duration::from_secs(2)).unwrap(), "playing");
        c.set_user_monitor(Box::new(|| {
            [0.0, 0.4]
                .into_iter()
                .map(|t| UserEvent {
                    t,
                    tag: 0,
                    kind: UserEventKind::KeyDown { escape: true },
                })
                .collect()
        }));
        drain_speech(&mut c, Duration::from_secs(2));
        assert!(c.stopped());
        assert_eq!(output.recv_timeout(Duration::from_secs(1)).unwrap(), "[cancel]");
        assert!(!c.speech.as_ref().unwrap().busy());
    }

    #[test]
    fn log_lines_prefix_each_line_and_count_repeats() {
        // public #907: a hidden Private-mode target logs one refusal per
        // capture; the exit print says it once with a count.
        let log = [
            "no frame: NoTargetWindow",
            "no frame: NoTargetWindow",
            "brain error x: y",
            "no frame: NoTargetWindow",
        ];
        assert_eq!(
            log_lines("log", log.map(String::from)),
            [
                "log: no frame: NoTargetWindow (x2)",
                "log: brain error x: y",
                "log: no frame: NoTargetWindow",
            ]
        );
        assert!(log_lines("capture", Vec::new()).is_empty());
    }

    #[test]
    fn a_session_with_an_owner_token_needs_the_brains_matching_proof() {
        use crate::protocol::{encode, ev};
        use crate::transport::{Incoming, mem_pair};
        use serde_json::{Value, json};

        let token = "k".repeat(64);
        // `answer`: what the brain puts in owner_proof for the nonce it got.
        let start = |answer: fn(&str, &str) -> Option<String>| {
            let (transport, mut brain) = mem_pair();
            let brain_token = token.clone();
            let brain_side = std::thread::spawn(move || {
                let Ok(Some(Incoming::Text(create))) = brain.recv(Duration::from_secs(5)) else {
                    panic!("no session.create");
                };
                let create: Value = serde_json::from_str(&create).unwrap();
                let data = &create["data"];
                let nonce = data["owner_nonce"].as_str().unwrap().to_string();
                assert_eq!(nonce.len(), 64);
                assert_eq!(
                    data["owner_proof"].as_str().unwrap(),
                    owner::proof(&brain_token, owner::Role::App, &nonce),
                    "the client proves the token, never sends it"
                );
                assert!(!create.to_string().contains(&brain_token));
                let mut created = json!({"session": "s_1", "brain": "test"});
                if let Some(p) = answer(&brain_token, &nonce) {
                    created["owner_proof"] = p.into();
                }
                brain
                    .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                    .unwrap();
            });
            let mut cfg = ClientConfig::new("test");
            cfg.owner_token = Some(token.clone());
            let mut c = Client::new(cfg, transport, fakes::backends(None).0);
            let result = c.start(Duration::from_secs(5)).map(|_| ());
            brain_side.join().unwrap();
            result
        };
        assert_eq!(start(|t, n| Some(owner::proof(t, owner::Role::Brain, n))), Ok(()));
        let not_ours = Err(crate::session::NOT_OURS.to_string());
        assert_eq!(start(|_, _| None), not_ours, "a brain without the token");
        // The app's proof sent back (a replay) is not the brain's.
        assert_eq!(start(|t, n| Some(owner::proof(t, owner::Role::App, n))), not_ours);
    }

    #[test]
    fn nothing_the_brain_sends_before_its_proof_is_acted_on() {
        use crate::protocol::{encode, ev};
        use crate::transport::{Incoming, mem_pair};
        use serde_json::{Value, json};

        let token = "k".repeat(64);
        let (transport, mut brain) = mem_pair();
        let brain_token = token.clone();
        let brain_side = std::thread::spawn(move || {
            let Ok(Some(Incoming::Text(create))) = brain.recv(Duration::from_secs(5)) else {
                panic!("no session.create");
            };
            let create: Value = serde_json::from_str(&create).unwrap();
            let nonce = create["data"]["owner_nonce"].as_str().unwrap().to_string();
            // Before session.created: a click, an element query and a
            // confirmation. A brain that is not ours must not get any of them run.
            let click = json!({"cmds": [{"cmd_id": "c_1", "line": "click 10 10", "mode": "background"}]});
            brain
                .send_text(encode(ev::COMMANDS, Some("s_1"), 0.0, 1, &click))
                .unwrap();
            let query = json!({"query_id": "q_1"});
            brain
                .send_text(encode(ev::AX_QUERY, Some("s_1"), 0.0, 2, &query))
                .unwrap();
            let confirm = json!({"confirm_id": "k_1", "summary": "send it", "countdown_s": 5.0});
            brain
                .send_text(encode(ev::CONFIRM_REQUEST, Some("s_1"), 0.0, 3, &confirm))
                .unwrap();
            let proof = owner::proof(&brain_token, owner::Role::Brain, &nonce);
            let created = json!({"session": "s_1", "brain": "test", "owner_proof": proof});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 4, &created))
                .unwrap();
            // Everything the client sent after its session.create.
            let mut sent = Vec::new();
            while let Ok(Some(Incoming::Text(t))) = brain.recv(Duration::from_millis(300)) {
                sent.push(t);
            }
            sent
        });
        let (backends, h) = fakes::backends(Some(FAKE_TARGET));
        let mut cfg = ClientConfig::new("test");
        cfg.owner_token = Some(token);
        cfg.mode = Mode::Background;
        cfg.confirm = crate::safety::ConfirmPolicy::Approve;
        let mut c = Client::new(cfg, transport, backends);
        let created = c.start(Duration::from_secs(5)).unwrap();
        assert_eq!(created.session, "s_1");
        drop(c);
        let sent = brain_side.join().unwrap();
        assert!(sent.is_empty(), "nothing went back to the brain: {sent:?}");
        assert!(h.posted.borrow().is_empty(), "no input was posted");
        assert!(h.ax_reads.borrow().is_empty(), "no element table was read");
    }

    #[test]
    fn a_brain_that_serves_another_freefall_is_named_plainly() {
        use crate::session::ANOTHER_FREEFALL;
        assert_eq!(exit_code(Err(ANOTHER_FREEFALL.into())), ANOTHER_FREEFALL_EXIT);
        assert_eq!(exit_code(Err("cannot reach the brain: refused".into())), 1);
    }

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    /// What a stub brain received: frames, and the kinds of text messages.
    struct Received {
        frames: usize,
        kinds: Vec<String>,
    }

    /// A WebSocket brain on a free loopback port that answers
    /// `session.created` with `created` and ends any task at once.
    fn stub_brain(created: serde_json::Value) -> (String, std::thread::JoinHandle<Received>) {
        stub_brain_with_answers(created, vec![])
    }

    fn stub_brain_with_answers(
        created: serde_json::Value,
        answers: Vec<serde_json::Value>,
    ) -> (String, std::thread::JoinHandle<Received>) {
        use crate::protocol::{encode, ev};
        use tungstenite::Message;

        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("ws://{}/v1/session", listener.local_addr().unwrap());
        let handle = std::thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let mut ws = tungstenite::accept(stream).unwrap();
            let mut got = Received {
                frames: 0,
                kinds: Vec::new(),
            };
            while let Ok(msg) = ws.read() {
                match msg {
                    Message::Binary(_) => got.frames += 1,
                    Message::Text(text) => {
                        let v: serde_json::Value = serde_json::from_str(&text).unwrap();
                        let kind = v["type"].as_str().unwrap_or_default().to_string();
                        let reply = match kind.as_str() {
                            ev::SESSION_CREATE => Some(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created)),
                            ev::INPUT_TEXT_APPEND => {
                                for (i, answer) in answers.iter().enumerate() {
                                    let line = encode(ev::DATA_RESULT, Some("s_1"), 0.5, 2 + i as u64, answer);
                                    ws.send(Message::Text(line.into())).unwrap();
                                }
                                let task = serde_json::json!({"task_id": 1, "state": "done", "title": "t"});
                                Some(encode(
                                    ev::TASK_UPDATED,
                                    Some("s_1"),
                                    1.0,
                                    2 + answers.len() as u64,
                                    &task,
                                ))
                            }
                            _ => None,
                        };
                        got.kinds.push(kind);
                        if let Some(reply) = reply {
                            ws.send(Message::text(reply)).unwrap();
                        }
                    }
                    Message::Close(_) => break,
                    _ => {}
                }
            }
            got
        });
        (url, handle)
    }

    fn anthropic_brain() -> serde_json::Value {
        serde_json::json!({
            "session": "s_1", "brain": "freefall/0.2",
            "provider": "anthropic:claude-sonnet-5", "decider": "local", "stt": "off", "voice_local": false
        })
    }

    /// The hooks of a real run, with a consent gate that answers `answers`
    /// in order and records each question.
    fn real_hooks(
        path: &std::path::Path,
        answers: &[Option<&str>],
    ) -> (RunHooks, std::rc::Rc<std::cell::RefCell<Vec<String>>>) {
        let asked = std::rc::Rc::new(std::cell::RefCell::new(Vec::new()));
        let log = asked.clone();
        let mut answers: Vec<Option<String>> = answers.iter().rev().map(|a| a.map(String::from)).collect();
        let gate = consent::Gate::new(
            Some(path.to_path_buf()),
            false,
            Box::new(move |q: &str| {
                log.borrow_mut().push(q.to_string());
                answers.pop().flatten()
            }),
        );
        let hooks = RunHooks {
            consent: Some(gate),
            ..RunHooks::fake()
        };
        (hooks, asked)
    }

    fn consent_file(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("freefall-runner-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        dir.join(consent::FILE)
    }

    #[test]
    fn terminal_only_emits_the_last_structured_result_over_a_fixture_socket() {
        for (client, show) in [("freefall-linux/0.1", false), ("freefall-windows/0.1", true)] {
            let (url, brain) = stub_brain_with_answers(
                serde_json::json!({"session":"s_1","brain":"fixture","provider":"local","decider":"local"}),
                vec![
                    serde_json::json!({"format":"markdown","rows":1,"text":"- Earlier"}),
                    serde_json::json!({"format":"markdown","rows":2,"text":"- First\n- Second"}),
                ],
            );
            let mut args = s(&["--brain", &url, "--fake", "--text", "Fixture", "--mode", "guide"]);
            if show {
                args.push("--show-data".into());
            }
            let (backends, h) = fakes::backends(None);
            let out = run_with(client, &parse_args(&args).unwrap(), backends, RunHooks::fake()).unwrap();
            let results = out
                .iter()
                .filter_map(|line| line.strip_prefix("data.result "))
                .collect::<Vec<_>>();
            assert_eq!(results.len(), 1);
            let payload: serde_json::Value = serde_json::from_str(results[0]).unwrap();
            assert_eq!(payload["rows"], 2);
            assert_eq!(payload["text"].as_str(), show.then_some("- First\n- Second"));
            assert!(!out.iter().any(|line| line.contains("Earlier")));
            assert!(h.posted.borrow().is_empty() && h.acted.borrow().is_empty());
            assert!(
                !brain
                    .join()
                    .unwrap()
                    .kinds
                    .iter()
                    .any(|k| k == crate::protocol::ev::COMMAND_RESULTS)
            );
        }
    }

    #[test]
    fn a_bare_launch_connects_and_sends_no_frame() {
        // The Linux menu entry runs `freefall` with no arguments: it used to
        // send one full-screen frame before looking at --text.
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args(&s(&["--brain", &url])).unwrap();
        let path = consent_file("bare");
        let (hooks, asked) = real_hooks(&path, &[]);
        let mut out = Vec::new();
        run_with_output("test", &a, fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert_eq!(got.frames, 0, "{out:?}");
        assert_eq!(got.kinds, [crate::protocol::ev::SESSION_CREATE]);
        assert!(
            out.iter().any(|l| l.starts_with("connected, no screen sent")),
            "{out:?}"
        );
        assert!(asked.borrow().is_empty(), "nothing to consent to");
    }

    #[test]
    fn a_real_run_names_the_recipients_and_waits_for_a_yes_before_the_first_frame() {
        let path = consent_file("ask");
        let args = |url: &str| parse_args(&s(&["--brain", url, "--text", "hi", "--seconds", "5"])).unwrap();

        // No one answers (no terminal): no frame, no request.
        let (url, brain) = stub_brain(anthropic_brain());
        let (hooks, asked) = real_hooks(&path, &[None]);
        let err = run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        let got = brain.join().unwrap();
        assert!(err.starts_with("no screen sent"), "{err}");
        assert_eq!(got.frames, 0);
        assert_eq!(got.kinds, [crate::protocol::ev::SESSION_CREATE]);
        assert!(asked.borrow()[0].contains("to Anthropic"), "{:?}", asked.borrow());
        assert!(!path.exists());

        // Enter: the frame and the request go out, and the yes is kept.
        let (url, brain) = stub_brain(anthropic_brain());
        let (hooks, _) = real_hooks(&path, &[Some("\n")]);
        let mut out = Vec::new();
        run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert!(got.frames >= 1, "{out:?}");
        assert!(out.contains(&"consent: accepted for Anthropic".to_string()), "{out:?}");

        // The same recipients on the next run: no question.
        let (url, brain) = stub_brain(anthropic_brain());
        let (hooks, asked) = real_hooks(&path, &[]);
        run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap();
        assert!(brain.join().unwrap().frames >= 1);
        assert!(asked.borrow().is_empty());

        // A hosted safety check adds OpenAI: ask again before any frame.
        let mut more = anthropic_brain();
        more["decider"] = "openai:gpt-6-luna".into();
        let (url, brain) = stub_brain(more);
        let (hooks, asked) = real_hooks(&path, &[Some("n\n")]);
        let err = run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        assert_eq!(err, "no screen sent: you did not accept");
        assert_eq!(brain.join().unwrap().frames, 0);
        assert!(asked.borrow()[0].contains("OpenAI is new"), "{:?}", asked.borrow());
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn linux_background_explains_the_first_filtered_empty_table_only() {
        for (client, mode, x, warn) in [
            ("freefall-linux/0.3", "background", -47, true),
            ("freefall-linux/0.3", "background", 10, false),
            ("freefall-linux/0.3", "dry-run", -47, false),
            ("freefall-windows/0.3", "background", -47, false),
        ] {
            let (url, brain) = stub_brain(anthropic_brain());
            let args = parse_args(&s(&[
                "--brain",
                &url,
                "--mode",
                mode,
                "--private",
                "Fixture",
                "--text",
                "fixture",
            ]))
            .unwrap();
            let (b, h) = fakes::backends(Some(FAKE_TARGET));
            h.tree.borrow_mut().push(crate::privacy::AxNode {
                owner: Some(FAKE_TARGET),
                role: "button".into(),
                enabled: true,
                rect: [x, 10, 65, 44],
                ..Default::default()
            });
            let log = run(client, &args, b).unwrap();
            assert!(brain.join().unwrap().frames > 0);
            assert_eq!(log.iter().any(|l| l.contains("no usable accessibility elements")), warn);
        }
    }

    #[test]
    fn model_selection_belongs_to_the_server() {
        for arg in [
            "--provider",
            "--model",
            "--model=private-value",
            "--provider=private-value",
        ] {
            let err = parse_args(&s(&[arg, "private-value"])).unwrap_err();
            assert!(err.contains("--provider PROVIDER:MODEL"));
            assert!(err.contains("--expect-provider SPEC"));
            assert!(!err.contains("private-value"));
        }
        assert!(parse_args(&s(&["--expect-provider", "fake:demo"])).is_err());
        assert!(parse_args(&s(&["--brain", "x", "--expect-provider", "foo\nbar"])).is_err());
        let a = parse_args(&s(&["--brain", DEFAULT_BRAIN_URL, "--expect-provider", "fake:demo"])).unwrap();
        assert!(a.brain_explicit);
        assert!(!parse_args(&[]).unwrap().brain_explicit);
        let mut a = a;
        a.seconds = 0;
        a.text = Some("fixture".into());
        assert!(
            run("test", &a, fakes::backends(None).0)
                .unwrap_err()
                .contains("--seconds")
        );
    }

    #[test]
    fn planner_check_precedes_consent_capture_and_task_text() {
        for reported in [Some("fake:demo"), Some("fake:other"), None] {
            let mut hello = anthropic_brain();
            hello["provider"] = serde_json::json!(reported);
            let (url, brain) = stub_brain(hello);
            let a = parse_args(&s(&[
                "--brain",
                &url,
                "--expect-provider",
                "fake:demo",
                "--text",
                "fixture",
            ]))
            .unwrap();
            let (backends, h) = fakes::backends(None);
            let mut out = vec![];
            let (hooks, asked) = real_hooks(&consent_file("pin"), &[Some("y\n")]);
            let result = run_with_output("test", &a, backends, hooks, |line| out.push(line));
            let got = brain.join().unwrap();
            let shown = reported.unwrap_or("(not reported)");
            assert!(out.contains(&format!("server planner: {shown}")), "{out:?}");
            if reported == Some("fake:demo") {
                assert!(result.is_ok(), "{result:?}");
                assert!(got.frames > 0);
                assert!(got.kinds.contains(&crate::protocol::ev::INPUT_TEXT_APPEND.into()));
                assert!(out.iter().any(|line| line.contains("client limit 30s")));
            } else {
                assert!(result.unwrap_err().contains("planner mismatch"));
                assert!(asked.borrow().is_empty());
                assert_eq!(got.frames, 0);
                assert_eq!(*h.grabs.borrow(), 0);
                assert!(h.ax_reads.borrow().is_empty());
                assert_eq!(got.kinds, [crate::protocol::ev::SESSION_CREATE]);
            }
        }
    }

    #[test]
    fn unverified_sessions_drop_early_commands_and_cannot_rebind() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;
        let (transport, mut brain) = mem_pair();
        let (backends, h) = fakes::backends(Some(FAKE_TARGET));
        let mut c = Client::new(ClientConfig::new("test"), transport, backends);
        let early = json!({"cmds": [{"cmd_id": "c1", "line": "click 10 10", "mode": "dry-run"}]});
        brain
            .send_text(encode(ev::COMMANDS, Some("s1"), 0.0, 1, &early))
            .unwrap();
        for session in ["s1", "s2"] {
            let created = json!({"session":session, "brain":"test", "provider":"fake:demo"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some(session), 0.0, 2, &created))
                .unwrap();
        }
        assert_eq!(c.start(Duration::from_secs(1)).unwrap().session, "s1");
        assert!(c.results.is_empty());
        assert!(h.posted.borrow().is_empty());
        assert!(c.pump(Duration::from_secs(1)).unwrap_err().contains("replace"));
        assert_eq!(c.session.as_deref(), Some("s1"));
    }

    #[test]
    fn progress_uses_known_labels_only_and_reports_unknown_pricing() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;
        let (transport, mut brain) = mem_pair();
        let mut c = Client::new(ClientConfig::new("test"), transport, fakes::backends(None).0);
        let hello = json!({"session":"s", "brain":"test"});
        brain
            .send_text(encode(ev::SESSION_CREATED, Some("s"), 0.0, 1, &hello))
            .unwrap();
        c.start(Duration::from_secs(1)).unwrap();
        for label in ["Thinking", "Thinking", "private"] {
            let event = json!({"label":label, "detail":"private"});
            brain
                .send_text(encode(ev::LABEL_UPDATED, Some("s"), 0.0, 2, &event))
                .unwrap();
        }
        let task = json!({"task_id":1, "state":"done", "title":"private",
                          "spend":{"task_usd":null, "day_usd":1.25, "day_unknown":3}});
        brain
            .send_text(encode(ev::TASK_UPDATED, Some("s"), 1.0, 3, &task))
            .unwrap();
        let mut out = vec![];
        let budget = Duration::from_secs(20);
        let mut clock = [0, 0, 0, 0, 1, 11, 11, 11].into_iter().map(Duration::from_secs);
        wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget), |line| out.push(line)).unwrap();
        assert_eq!(
            out,
            [
                "status: Thinking",
                "status: Thinking (11s of 20s)",
                "estimated task cost unknown, day total USD 1.250000 (3 unpriced)"
            ]
        );
    }

    #[test]
    fn yes_is_a_flag() {
        assert!(parse_args(&s(&["--yes"])).unwrap().yes);
        assert!(!parse_args(&s(&[])).unwrap().yes);
    }

    #[test]
    fn a_refused_request_ends_at_once_with_the_brains_words() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;

        let cases = [
            (
                "freefall-windows/0.2",
                "missing_key",
                "No key for OpenRouter. Run setx OPENROUTER_API_KEY <your key> in a terminal, then start Freefall again.",
            ),
            (
                "freefall-linux/0.2",
                "missing_key",
                "No key for OpenRouter. Run export OPENROUTER_API_KEY=<your key>, then start Freefall from that terminal.",
            ),
            (
                "freefall-linux/0.2",
                "dry_run_only",
                "The demo model only runs in dry run.",
            ),
            (
                "freefall-windows/0.2",
                "bad_config",
                "provider spec 'gemini' needs a model, e.g. gemini:<model>",
            ),
            (
                "freefall-windows/0.2",
                "missing_model",
                "Select a model for the requested planner.",
            ),
        ];
        for (client, code, message) in cases {
            let (transport, mut brain) = mem_pair();
            let mut c = Client::new(ClientConfig::new(client), transport, fakes::backends(None).0);
            let created = json!({"session": "s_1", "brain": "test"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                .unwrap();
            c.start(Duration::from_secs(1)).unwrap();
            let error = json!({"code": code, "message": message});
            brain.send_text(encode(ev::ERROR, Some("s_1"), 1.0, 2, &error)).unwrap();
            // The clock stands still for a few reads: without the fix the
            // loop waits out the whole budget and says "timed out".
            let budget = Duration::from_secs(30);
            let mut clock = [0, 0, 0, 0].into_iter().map(Duration::from_secs);
            let outcome = wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget), |_| {});
            assert_eq!(outcome, Err(message.to_string()), "{client} {code}");
        }
    }

    #[test]
    fn stopped_request_keeps_a_safe_reason_but_no_raw_provider_error() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;

        for (code, message, hint) in [
            ("error", "no API key: private fixture", "credentials"),
            ("task", "ReadTimeout: private fixture", "timeout"),
            ("timeout", "private fixture", "timeout"),
            ("task", "provider failed for private fixture", "local diagnostics"),
            ("other", "private fixture", "task stopped"),
        ] {
            let (transport, mut brain) = mem_pair();
            let mut c = Client::new(ClientConfig::new("test"), transport, fakes::backends(None).0);
            let created = json!({"session": "s_1", "brain": "test"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                .unwrap();
            c.start(Duration::from_secs(1)).unwrap();
            let error = json!({"code": code, "message": message});
            brain.send_text(encode(ev::ERROR, Some("s_1"), 1.0, 2, &error)).unwrap();
            let end = json!({"task_id": 1, "state": "stopped", "title": "private fixture"});
            brain
                .send_text(encode(ev::TASK_UPDATED, Some("s_1"), 2.0, 3, &end))
                .unwrap();
            let budget = Duration::from_secs(10);
            let mut clock = [Duration::ZERO; 6].into_iter();
            let err = wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget), |_| {}).unwrap_err();
            assert!(err.contains(hint), "{err}");
            assert!(!err.contains("private fixture"));
        }
    }

    #[test]
    fn refresh_only_while_the_task_is_pending() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;

        let check = |states: &[&str], seconds, expected, frames| {
            let (transport, mut brain) = mem_pair();
            let (backends, h) = fakes::backends(Some(FAKE_TARGET));
            let mut cfg = ClientConfig::new("test");
            cfg.scope = CaptureScope::Private {
                display: 1,
                binding: FAKE_TARGET,
                name: "Fixture".into(),
            };
            let mut c = Client::new(cfg, transport, backends);
            let created = json!({"session": "s_1", "brain": "test"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                .unwrap();
            c.start(Duration::from_secs(1)).unwrap();
            c.capture_once().unwrap();
            for (i, state) in states.iter().enumerate() {
                let task = json!({"task_id": 1, "state": state, "title": "test"});
                brain
                    .send_text(encode(ev::TASK_UPDATED, Some("s_1"), 1.0, i as u64 + 2, &task))
                    .unwrap();
            }
            // The first read reaches the one-second refresh boundary.
            let budget = Duration::from_secs(seconds);
            let mut clock = [0, 1, 1, 1].into_iter().map(Duration::from_secs);
            let outcome = wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget), |_| {});
            assert_eq!(outcome, expected);
            assert_eq!(*h.grabs.borrow(), frames);
            assert_eq!(h.ax_reads.borrow().len(), frames as usize);
        };
        check(&["done"], u64::MAX, Ok(()), 1);
        check(&["stopped"], 2, Err("task stopped".into()), 1);
        check(
            &["active"],
            1,
            Err(
                "timed out before the task ended (client limit 1s, last status: Waiting for the server). \
                 Increase --seconds on the client to wait longer."
                    .into(),
            ),
            1,
        );
        check(&["active", "done"], 2, Ok(()), 2);
    }

    #[test]
    fn mcp_sharing_requires_private_stay_and_a_real_consent_gate() {
        let scope = [
            "--brain",
            "ws://127.0.0.1:8765/v1/session",
            "--private",
            "Example",
            "--share-app-with-mcp",
        ];
        let parse = |extra: &[&str]| parse_args(&s(&[&scope[..], extra].concat()));
        for invalid in [
            &[][..],
            &["--stay", "20", "--yes"],
            &["--stay", "20", "--fake"],
            &["--stay", "20", "--mode", "guide"],
            &["--stay", "20", "--show-password-managers"],
        ] {
            assert!(parse(invalid).is_err());
        }
        let args = parse(&["--stay", "3600", "--mode", "background"]).unwrap();
        let hooks = RunHooks {
            owner_token: Some("a".repeat(64)),
            ..RunHooks::fake()
        };
        let error = run_with_output(
            "freefall-windows/test",
            &args,
            crate::fakes::backends(Some(FAKE_TARGET)).0,
            hooks,
            |_| panic!("sent something"),
        )
        .unwrap_err();
        assert!(error.contains("verified private launch"));
    }

    #[test]
    fn stay_only_accepts_a_timed_private_external_driver() {
        let scope = ["--brain", "ws://127.0.0.1:8765/v1/session", "--private", "Sample"];
        let parse = |extra: &[&str]| parse_args(&s(&[&scope[..], extra].concat()));
        for mode in ["dry-run", "guide", "background"] {
            let args = parse(&["--mode", mode, "--stay", "180"]).unwrap();
            assert_eq!(args.stay, Some(180));
            assert_eq!(args.text, None);
        }
        for extra in [
            &["--stay"][..],
            &["--stay", "0"],
            &["--stay", "10", "--text", "No"],
            &["--stay", "10", "--stay", "12"],
            &["--stay", "12", "--seconds", "9"],
            &["--stay", "12", "--show-password-managers"],
            &["--stay", "12", "--mode", "drive"],
            &["--stay", "12", "--brain", "ws://192.0.2.1:8765/v1/session"],
        ] {
            assert!(parse(extra).is_err(), "{extra:?}");
        }
        for args in [
            &["--stay", "10", "--private", "Sample"][..],
            &["--stay", "10", "--brain", "ws://127.0.0.1:8765/v1/session"],
        ] {
            assert!(parse_args(&s(args)).is_err());
        }
    }

    #[test]
    fn stay_defers_to_the_monitor_and_does_not_send_a_task() {
        use crate::protocol::{encode, ev};
        use crate::safety::{UserEvent, UserEventKind};
        use crate::transport::mem_pair;
        use serde_json::json;
        let (transport, mut brain) = mem_pair();
        let (backends, h) = fakes::backends(None);
        let mut c = Client::new(ClientConfig::new("test"), transport, backends);
        let hello = json!({"session":"s", "brain":"test"});
        brain
            .send_text(encode(ev::SESSION_CREATED, Some("s"), 0.0, 1, &hello))
            .unwrap();
        c.start(Duration::from_secs(1)).unwrap();
        brain.recv(Duration::ZERO).unwrap().unwrap();
        c.stay_for(Duration::from_secs(60));
        c.set_user_monitor(Box::new(|| {
            vec![
                UserEvent {
                    kind: UserEventKind::KeyDown { escape: true },
                    tag: 0,
                    t: 1.0,
                };
                2
            ]
        }));
        wait_for_task(&mut c, Duration::from_secs(60), || Duration::ZERO, |_| {}).unwrap();
        assert!(c.stopped());
        assert_eq!(*h.grabs.borrow(), 0);
        assert!(h.posted.borrow().is_empty());
        while let Some(message) = brain.recv(Duration::ZERO).unwrap() {
            if let crate::transport::Incoming::Text(line) = message {
                assert!(!line.contains(ev::INPUT_TEXT_APPEND));
            }
        }
    }

    #[test]
    fn private_target_must_fit_the_session_create_limit() {
        for mode in ["background", "dry-run", "guide"] {
            let parse = |s| parse_args(&["--mode".into(), mode.into(), "--private".into(), s]);
            assert!(parse("界".repeat(256)).is_ok());
            assert!(parse("界".repeat(257)).unwrap_err().contains("256"));
            assert!(parse("   ".into()).unwrap_err().contains("nonempty"));
        }
    }

    #[test]
    fn linux_and_windows_start_private_mode_on_the_apps_display() {
        let platform = |name: &str| ClientConfig::new(name).platform;
        assert!(picks_private_display(platform("freefall-linux/0.2.0").as_deref()));
        assert!(picks_private_display(platform("freefall-windows/0.2.0").as_deref()));
        assert!(!picks_private_display(platform("freefall-macos/0.2.0").as_deref()));
        assert!(!picks_private_display(None));
    }

    #[test]
    fn linux_private_mode_starts_on_display_one_while_no_window_is_painted() {
        let app = TargetBinding {
            pid: 4242,
            start_time: 7,
        };
        let display = |id, x| DisplayInfo {
            id,
            width_pt: 1280.0,
            height_pt: 800.0,
            scale: 1.0,
            origin: [x, 0.0],
        };
        let displays = [display(1, 0.0), display(2, 1280.0)];
        let on_second = [1400.0, 50.0, 400.0, 300.0];
        // X11 at startup: the window is tracked but not painted yet.
        let unpainted = [WindowInfo {
            owner: app,
            rect: on_second,
            on_screen: false,
        }];
        assert_eq!(
            startup_private_display(Some("linux"), app, &displays, &unpainted),
            Some(1)
        );
        assert_eq!(startup_private_display(Some("linux"), app, &displays, &[]), Some(1));
        // Windows still refuses a target with no visible window.
        assert_eq!(
            startup_private_display(Some("windows"), app, &displays, &unpainted),
            None
        );
        // A window that is on screen picks its display, as before.
        let painted = [WindowInfo {
            owner: app,
            rect: on_second,
            on_screen: true,
        }];
        assert_eq!(
            startup_private_display(Some("linux"), app, &displays, &painted),
            Some(2)
        );
        assert_eq!(
            startup_private_display(Some("windows"), app, &displays, &painted),
            Some(2)
        );
    }

    #[test]
    fn dry_run_is_the_default_and_drive_is_refused() {
        let a = parse_args(&s(&["--fake", "--text", "hi"])).unwrap();
        assert_eq!(
            (a.mode, a.fake, a.brain.as_str()),
            (Mode::DryRun, true, DEFAULT_BRAIN_URL)
        );
        assert!(parse_args(&s(&["--text", "  "])).is_err());
        assert!(parse_args(&s(&["--mode", "drive"])).is_err());
        assert!(
            parse_args(&s(&["--mode", "background"]))
                .unwrap_err()
                .contains("--private"),
            "full screen binds no app, so background could never act"
        );
        for mode in ["dry-run", "guide"] {
            assert!(parse_args(&s(&["--mode", mode])).is_ok(), "{mode} needs no --private");
        }
        assert!(parse_args(&s(&["--mode"])).is_err());
        assert!(parse_args(&s(&["--bogus"])).is_err());
        assert_eq!(
            parse_args(&s(&["--mode", "background", "--private", "FixtureApp"]))
                .unwrap()
                .private
                .as_deref(),
            Some("FixtureApp")
        );
    }
}
