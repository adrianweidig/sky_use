//! The real Windows backends. Compiled on Windows only; every decision they
//! make lives in the OS-neutral modules next to this one, tested on any OS.

pub mod ax;
pub mod capture;
mod dpi;
mod edit;
pub mod input;
pub mod jpeg;
pub mod monitor;
mod ocr;
pub mod probe;
pub mod speech;

use freefall_client_core::backend::Backends;
use freefall_client_core::privacy::TargetBinding;
use windows::Win32::System::Com::{COINIT_MULTITHREADED, CoIncrementMTAUsage, CoInitializeEx};

use crate::winlist;

/// Once per process, on the thread that runs the session: per-monitor DPI
/// awareness (every coordinate is a physical pixel) and a COM apartment.
pub fn init() -> Result<(), String> {
    dpi::init()?;
    // SAFETY: process-wide settings, called before any window or COM object.
    unsafe {
        let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
        if hr.is_err() {
            return Err(format!("COM: {}", windows::core::Error::from(hr)));
        }
        // The apartment must outlive this thread. windows-rs keeps the WinRT
        // factories it has used for the whole process, and the apartment
        // ends with the last thread that initialized it: the next thread to
        // call through one of them then crashes (an access violation in the
        // second end-to-end test, each on a thread of its own). A usage count
        // that is never given back keeps the apartment for the process.
        let _ = CoIncrementMTAUsage();
    }
    Ok(())
}

/// The app instance for `--private NAME`: the process of the topmost visible
/// window whose executable is NAME.exe (a Store app's through its frame).
/// When none matches, the error lists the windows that were considered.
pub fn find_target(name: &str) -> Result<TargetBinding, String> {
    winlist::find_target_in(
        &probe::raw_windows(),
        name,
        &probe::memo_start_time(),
        &probe::image_path,
        &probe::title,
    )
}

/// Capture, UI Automation, input and the process probe. `target` is the
/// bound instance in Private mode; None for full screen.
pub fn backends(target: Option<TargetBinding>, background: bool) -> Result<Backends, String> {
    scoped_backends(target, background, None)
}

pub(super) fn scoped_backends(
    target: Option<TargetBinding>,
    background: bool,
    pin: Option<winlist::WindowPin>,
) -> Result<Backends, String> {
    if pin.is_some_and(|pin| Some(pin.owner) != target) {
        return Err("off_target_window".into());
    }
    let mut capture = capture::WinCapture::new(target)?;
    let mut ax = ax::WinAx::new(background)?;
    let mut input = input::WinInput::default();
    capture.pin = pin;
    ax.pin = pin;
    input.elements_only = pin.is_some();
    Ok(Backends {
        capture: Box::new(capture),
        ax: Box::new(ax),
        input: Box::new(input),
        probe: Box::new(probe::WinProbe),
    })
}
