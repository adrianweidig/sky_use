//! Freefall client for Windows.
//!
//! The session, protocol, safety and privacy rules come from
//! `freefall-client-core`. This crate adds the Windows backends:
//!
//! - capture: Windows.Graphics.Capture. Full screen (the default): one
//!   monitor item. Private mode (opt-in): one item per top-level window of
//!   the bound process (pid plus creation time), composited on black; no
//!   window, no frame ([`frame`], [`winlist`], `win::capture`).
//! - accessibility: UI Automation, one cache request on the target's own
//!   windows; password fields are never read, only listed by role and frame
//!   and focused by element ([`uia`], `win::ax`).
//! - input: UIA patterns (Invoke, Toggle, Select, Value, SetFocus) for
//!   element lines and posted window messages for raw lines in background
//!   mode, never moving the pointer ([`background`]); SendInput tagged with
//!   EVENT_TAG only in drive mode, refused while a modifier is held ([`keys`]).
//! - user monitor: low-level keyboard and mouse hooks; Esc twice stops
//!   everything, user input takes over ([`hooks`], `win::monitor`).
//!
//! Everything that decides something is OS-neutral and tested on any OS.
//! The `win` module only calls the Windows APIs and is compiled on Windows
//! (checked from a Mac with `make check-windows`).

pub mod background;
pub mod brain;
pub mod frame;
pub mod hooks;
pub mod keys;
pub mod uia;
pub mod winlist;

#[cfg(windows)]
pub mod win;

use freefall_client_core::consent::Gate;
use freefall_client_core::fakes;
use freefall_client_core::privacy::TargetBinding;
use freefall_client_core::runner::{self, Args, FAKE_TARGET, RunHooks};

pub const CLIENT_NAME: &str = concat!(
    "freefall-windows/",
    env!("CARGO_PKG_VERSION_MAJOR"),
    ".",
    env!("CARGO_PKG_VERSION_MINOR")
);

/// Shown before the first frame: what is shared, with whom, and how to stop.
pub fn disclosure(a: &Args) -> String {
    let what = match &a.private {
        Some(name) => format!("only the windows of {name} (Private mode)"),
        None => "your full screen (display 1)".into(),
    };
    format!(
        "Freefall is sharing {what} with the brain at {} until this run ends. \
         Windows draws a yellow border around what is shared. Press Esc twice to stop everything. \
         Esc twice may not reach Freefall while a window running as administrator has focus; \
         click another window first, or close this terminal to stop.",
        a.brain
    )
}

/// The binary: `--fake` runs the fake backends on any OS; otherwise the real
/// Windows backends (Windows only).
pub fn main() -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    // A separate flag makes old binaries refuse a scoped request rather
    // than silently sharing the topmost process with the same executable.
    let (pin, rest) = if args.first().is_some_and(|s| s == "--skyuse-window") {
        match args.get(1).and_then(|v| winlist::WindowPin::parse(v).ok()) {
            Some(pin) => (Some(pin), &args[2..]),
            None => {
                eprintln!("invalid private window");
                return 2;
            }
        }
    } else {
        (None, &args[..])
    };
    let a = match runner::parse_args(rest) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return 2;
        }
    };
    if pin.is_some()
        && (!cfg!(windows)
            || !a.share_app_with_mcp
            || a.private.is_none()
            || !a.brain_explicit
            || a.show_password_managers
            || a.local_ocr)
    {
        eprintln!("a private window requires a verified private Windows background session");
        return 2;
    }
    let print = |line: String| println!("{line}");
    let result = if a.fake {
        // --fake never starts a brain: it is the Start menu entry's check
        // for one that already answers.
        let backends = fakes::backends(a.private.as_ref().map(|_| FAKE_TARGET)).0;
        runner::run_with_output(CLIENT_NAME, &a, backends, RunHooks::fake(), print).map_err(explain)
    } else {
        run_real(&a, pin, print)
    };
    runner::exit_code(result)
}

/// A connection check must not inspect user windows. For an actual request,
/// resolve the process instance once, before a bundled brain can start.
#[cfg(any(windows, test))]
fn preflight(
    a: &Args,
    init: impl FnOnce() -> Result<(), String>,
    find: impl FnOnce(&str) -> Result<TargetBinding, String>,
) -> Result<Option<TargetBinding>, String> {
    if a.fake || (a.text.is_none() && a.stay.is_none()) {
        return Ok(None);
    }
    init()?;
    a.private.as_deref().map(find).transpose()
}

/// Check the requested private target first, then ensure the brain (#1213).
fn run_real(a: &Args, pin: Option<winlist::WindowPin>, print: impl FnMut(String)) -> Result<(), String> {
    #[cfg(windows)]
    let target = preflight(a, win::init, |name| match pin {
        Some(restriction) => winlist::find_target(
            &win::probe::scoped_windows(Some(restriction)),
            name,
            &win::probe::image_path,
        ),
        None => win::find_target(name),
    })?;
    #[cfg(not(windows))]
    let target = None;
    let exe = std::env::current_exe().unwrap_or_default();
    let ensured = if a.brain_explicit {
        // An explicitly selected server owns its model settings. Never move
        // to another port or start the MSI brain in its place (#2760).
        brain::Ensured {
            started: None,
            url: a.brain.clone(),
            owner_token: None,
        }
    } else {
        brain::ensure(&a.brain, &exe, brain::START_WAIT)?
    };
    let mut started = ensured.started;
    if let Some(b) = &started {
        for note in b.notes() {
            eprintln!("brain: {note}");
        }
    }
    // The brain may listen on the next free port (another program held the asked one).
    let a = &Args {
        brain: ensured.url,
        ..a.clone()
    };
    let owner_token = ensured.owner_token;
    // A run without --text or --stay only checks the connection: no capture backend,
    // no input hooks; the fake ones stand in and no frame is sent. It still
    // proves the token of the brain this run started.
    let result = if a.text.is_none() && a.stay.is_none() {
        let backends = fakes::backends(None).0;
        let hooks = RunHooks {
            owner_token,
            ..RunHooks::fake()
        };
        runner::run_with_output(CLIENT_NAME, a, backends, hooks, print)
    } else {
        real(a, target, pin, owner_token, print)
    };
    match &mut started {
        // The brain this run started: if it died, its own output says why.
        Some(b) => result.map_err(|e| match b.exited() {
            Some(why) => format!("{e}\n{why}"),
            None => e,
        }),
        None => result.map_err(explain),
    }
}

/// "cannot reach the brain" alone does not say what to do: add how to start
/// one. Only for a brain this run did not start.
pub fn explain(error: String) -> String {
    if error.starts_with("cannot reach the brain:") {
        format!("{error}\n{}", brain::START_HINT)
    } else {
        error
    }
}

#[cfg(windows)]
fn real(
    a: &Args,
    target: Option<TargetBinding>,
    pin: Option<winlist::WindowPin>,
    owner_token: Option<String>,
    output: impl FnMut(String),
) -> Result<(), String> {
    let backends = win::scoped_backends(target, a.mode == freefall_client_core::protocol::Mode::Background, pin)?;
    let monitor = win::monitor::Monitor::start()?;
    let hooks = RunHooks {
        // Unused without --private (full screen binds nothing).
        target: target.unwrap_or(FAKE_TARGET),
        // The session owns the monitor; the hooks come off when it ends.
        user_events: Box::new(move || monitor.drain()),
        // What is shared, printed once the user said yes.
        consent: Some(Gate::terminal(a.yes).sharing(disclosure(a))),
        owner_token,
    };
    runner::run_with_speech(CLIENT_NAME, a, backends, hooks, output, Some(win::speech::open))
}

#[cfg(not(windows))]
fn real(
    a: &Args,
    _: Option<TargetBinding>,
    _: Option<winlist::WindowPin>,
    owner_token: Option<String>,
    _: impl FnMut(String),
) -> Result<(), String> {
    let _ = RunHooks {
        target: FAKE_TARGET,
        user_events: Box::new(Vec::new),
        consent: Some(Gate::terminal(a.yes)),
        owner_token,
    };
    Err("the real Windows backends run on Windows only; use --fake here".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn client_name_reports_the_package_release() {
        let release = CLIENT_NAME.strip_prefix("freefall-windows/").unwrap();
        assert!(release.split('.').eq(env!("CARGO_PKG_VERSION").split('.').take(2)));
    }

    #[test]
    fn the_disclosure_names_what_is_shared() {
        let full = runner::parse_args(&["--fake".to_string()]).unwrap();
        assert!(disclosure(&full).contains("full screen"));
        assert!(disclosure(&full).contains("Esc twice"));
        assert!(
            disclosure(&full).contains("running as administrator has focus"),
            "the hooks' known gap is said"
        );
        let private = runner::parse_args(&["--private".to_string(), "notepad".to_string()]).unwrap();
        assert!(disclosure(&private).contains("only the windows of notepad"));
    }

    #[test]
    fn a_refused_brain_says_how_to_start_one() {
        let refused = "cannot reach the brain: connection refused (os error 10061)".to_string();
        let explained = explain(refused.clone());
        assert!(explained.starts_with(&refused));
        assert!(explained.contains("freefall-brain.cmd"), "{explained}");
        assert!(explained.contains("--port"), "{explained}");
        let other = "handshake failed: bad response".to_string();
        assert_eq!(explain(other.clone()), other);
    }

    #[test]
    fn private_preflight_never_visits_a_window_for_a_connection_check() {
        let mut a = runner::parse_args(&["--private".into(), "Example.exe".into()]).unwrap();
        assert_eq!(preflight(&a, || panic!(), |_| panic!()), Ok(None));
        a.text = Some("fixture".into());
        a.fake = true;
        assert_eq!(preflight(&a, || panic!(), |_| panic!()), Ok(None));
    }

    #[test]
    fn private_preflight_rejects_missing_windows_and_keeps_the_same_binding() {
        let mut a =
            runner::parse_args(&["--private".into(), "Example.exe".into(), "--text".into(), "test".into()]).unwrap();
        assert_eq!(preflight(&a, || Err("DPI".into()), |_| panic!()), Err("DPI".into()));
        assert_eq!(
            preflight(&a, || Ok(()), |_| Err("missing".into())),
            Err("missing".into())
        );
        a.text = None;
        a.stay = Some(600);
        let target = preflight(
            &a,
            || Ok(()),
            |name| {
                assert_eq!(name, "Example.exe");
                Ok(FAKE_TARGET)
            },
        );
        assert_eq!(target, Ok(Some(FAKE_TARGET)));
    }

    #[test]
    fn real_backends_say_where_they_run() {
        #[cfg(not(windows))]
        assert!(
            real(&runner::parse_args(&[]).unwrap(), None, None, |_| {})
                .unwrap_err()
                .contains("Windows only")
        );
    }
}
