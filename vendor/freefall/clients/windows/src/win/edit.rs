//! Evidence for one raw insertion into a known, writable Unicode edit.
//! Only the length and selection are sampled. No title, text, clipboard
//! or screen content is read by this check.

use std::time::{Duration, Instant};

use freefall_client_core::backend::EDIT_UNCHANGED;
use windows::Win32::Foundation::{HWND, LPARAM, RECT, WPARAM};
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance};
use windows::Win32::System::Variant::VARIANT;
use windows::Win32::UI::Accessibility::{CUIAutomation8, IUIAutomation2, TreeScope_Subtree, UIA_IsPasswordPropertyId};
use windows::Win32::UI::WindowsAndMessaging::{
    GWL_STYLE, GetWindowLongW, GetWindowRect, IsHungAppWindow, IsWindowUnicode, RealGetWindowClassW, SMTO_ABORTIFHUNG,
    SMTO_BLOCK, SMTO_ERRORONEXIT, SendMessageTimeoutW, WM_GETTEXTLENGTH,
};

use super::probe;
use crate::background::recipient;

// EM_GETSEL from WinUser.h. Both pointer parameters stay null. Only the
// packed range is used, which is unavailable for indices above 65535.
const EM_GETSEL: u32 = 0x00b0;

/// Subclassed WinForms and VCL editors can have an application-specific
/// class name. Only accept the known underlying Win32 classes (#1155).
pub(super) fn is_edit(h: HWND) -> bool {
    if recipient::edit_class(&probe::class_name(h)) {
        return true;
    }
    let mut name = [0u16; 256];
    // SAFETY: the OS writes at most the length of the supplied buffer.
    let n = unsafe { RealGetWindowClassW(h, &mut name) } as usize;
    recipient::edit_class(&String::from_utf16_lossy(&name[..n.min(name.len())]))
}

pub(super) fn has_area(h: HWND) -> bool {
    let mut r = RECT::default();
    // SAFETY: a read-only query into stack-owned storage.
    unsafe { GetWindowRect(h, &mut r).is_ok() && r.right > r.left && r.bottom > r.top }
}

/// Require an explicit non-password result for the chosen editor and, when
/// different, the clicked container. Missing answers always stop selection.
fn unprotected<T: Copy + Eq>(editor: T, clicked: Option<T>, mut probe: impl FnMut(T) -> Option<bool>) -> bool {
    std::iter::once(editor)
        .chain(clicked.filter(|c| *c != editor))
        .all(|window| probe(window) == Some(false))
}

/// Check only the chosen fallback and its clicked container. UIA password
/// state can differ from Win32 style bits. Never ask for a field's value.
/// A separate short-lived client keeps these timeouts local to this lookup.
pub(super) fn public_editor(h: HWND, clicked: Option<HWND>, pid: u32) -> bool {
    let check = || -> windows::core::Result<bool> {
        // SAFETY: win::init set up COM on the session thread. The caller
        // checked the owner and will validate it again before the first post.
        unsafe {
            let ui: IUIAutomation2 = CoCreateInstance(&CUIAutomation8, None, CLSCTX_INPROC_SERVER)?;
            ui.SetAutoSetFocus(false)?;
            ui.SetConnectionTimeout(400)?;
            ui.SetTransactionTimeout(400)?;
            let password = ui.CreatePropertyCondition(UIA_IsPasswordPropertyId, &VARIANT::from(true))?;
            Ok(unprotected(h, clicked, |window| {
                if IsHungAppWindow(window).as_bool() || probe::pid_of(window) != pid {
                    return None;
                }
                let el = ui.ElementFromHandle(window).ok()?;
                if el.CurrentProcessId().ok()? as u32 != pid {
                    return None;
                }
                Some(
                    el.CurrentIsPassword().ok()?.as_bool()
                        || el.FindAll(TreeScope_Subtree, &password).ok()?.Length().ok()? != 0,
                )
            }))
        }
    };
    check().unwrap_or(false)
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(super) struct Snapshot {
    len: usize,
    start: usize,
    end: usize,
}

fn sample(mut query: impl FnMut(u32) -> Option<usize>) -> Option<Snapshot> {
    let len = query(WM_GETTEXTLENGTH)?;
    let selection = u32::try_from(query(EM_GETSEL)?).ok()?;
    let start = (selection & 0xffff) as usize;
    let end = (selection >> 16) as usize;
    (selection != u32::MAX && start <= end && end <= len && len <= i32::MAX as usize).then_some(Snapshot {
        len,
        start,
        end,
    })
}

pub(super) fn read(h: HWND) -> Option<Snapshot> {
    // SAFETY: the caller checked the destination and this rechecks its
    // class and protection. These two messages carry only zero parameters.
    unsafe {
        if !is_edit(h) || !recipient::writable(GetWindowLongW(h, GWL_STYLE) as u32) || !IsWindowUnicode(h).as_bool() {
            return None;
        }
        sample(|msg| {
            let mut result = 0;
            let status = SendMessageTimeoutW(
                h,
                msg,
                WPARAM(0),
                LPARAM(0),
                SMTO_BLOCK | SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT,
                15,
                Some(&mut result),
            );
            (status.0 != 0).then_some(result)
        })
    }
}

/// A queued WM_CHAR can be delivered after a synchronous query, so allow a
/// bounded settling interval. An unsupported read or a different change
/// is inconclusive. An unchanged field at the deadline stops the batch,
/// without claiming that the message could never arrive later.
fn observe(
    before: Snapshot,
    units: usize,
    mut read: impl FnMut() -> Result<Option<Snapshot>, String>,
    mut retry: impl FnMut() -> bool,
) -> Result<bool, String> {
    let Some(caret) = before.start.checked_add(units).filter(|n| *n < u16::MAX as usize) else {
        return Ok(false);
    };
    let expected = Snapshot {
        len: before.len - (before.end - before.start) + units,
        start: caret,
        end: caret,
    };
    let mut changed = false;
    loop {
        let Some(after) = read()? else {
            return Ok(false);
        };
        changed |= after != before;
        if after == expected && after != before {
            return Ok(true);
        }
        if !retry() {
            // An autocorrection, partial insertion or revert does not establish
            // delivery. It is also not evidence that the field stayed still.
            return if changed { Ok(false) } else { Err(EDIT_UNCHANGED.into()) };
        }
    }
}

/// A synchronous numeric read can overtake a queued WM_CHAR. Keep the
/// initial fast cadence, then back off for a busy UI thread (#2069).
fn next_pause(elapsed: Duration) -> Option<Duration> {
    let left = Duration::from_secs(1).checked_sub(elapsed)?;
    let step = if elapsed < Duration::from_millis(100) { 8 } else { 25 };
    (!left.is_zero()).then(|| left.min(Duration::from_millis(step)))
}

pub(super) fn verify(
    before: Snapshot,
    units: usize,
    read: impl FnMut() -> Result<Option<Snapshot>, String>,
) -> Result<bool, String> {
    let start = Instant::now();
    observe(before, units, read, || {
        next_pause(start.elapsed()).map(std::thread::sleep).is_some()
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn state(len: usize, start: usize, end: usize) -> Snapshot {
        Snapshot { len, start, end }
    }

    #[test]
    fn an_unknown_or_password_editor_or_container_never_receives_fallback_input() {
        let mut queries = vec![];
        assert!(unprotected(2, Some(2), |h| {
            queries.push(h);
            Some(false)
        }));
        assert_eq!(queries, [2]);
        for answer in [Some(true), None] {
            assert!(!unprotected(2, None, |_| answer));
            assert!(!unprotected(2, Some(3), |h| if h == 3 { answer } else { Some(false) }));
        }
        assert!(unprotected(2, Some(3), |_| Some(false)));
    }

    #[test]
    fn only_numeric_messages_are_used_and_invalid_selection_is_not_evidence() {
        let mut queries = vec![];
        let found = sample(|kind| {
            queries.push(kind);
            Some(if kind == WM_GETTEXTLENGTH { 6 } else { 4 << 16 | 2 })
        });
        assert_eq!(found, Some(state(6, 2, 4)));
        assert_eq!(queries, [WM_GETTEXTLENGTH, EM_GETSEL]);
        for invalid in [usize::MAX, u32::MAX as usize, 2 << 16 | 4, 7 << 16] {
            assert_eq!(
                sample(|kind| Some(if kind == WM_GETTEXTLENGTH { 6 } else { invalid })),
                None
            );
        }
        assert_eq!(sample(|_| None), None);
    }

    #[test]
    fn queued_message_can_land_after_first_read_and_replace_a_selection() {
        let before = state(6, 2, 4);
        let mut steps = [before, state(5, 3, 3), state(7, 5, 5)].into_iter();
        let units = "x🍐".encode_utf16().count();
        assert_eq!(observe(before, units, || Ok(steps.next()), || true), Ok(true));
        assert_eq!(steps.len(), 0);
    }

    #[test]
    fn a_busy_editor_can_settle_after_the_initial_fast_polls_without_any_replay() {
        use std::cell::Cell;
        let before = state(4, 4, 4);
        let elapsed = Cell::new(Duration::ZERO);
        let found = observe(
            before,
            1,
            || {
                Ok(Some(if elapsed.get().as_millis() >= 350 {
                    state(5, 5, 5)
                } else {
                    before
                }))
            },
            || {
                let Some(step) = next_pause(elapsed.get()) else {
                    return false;
                };
                elapsed.set(elapsed.get() + step);
                true
            },
        );
        assert_eq!(found, Ok(true));
        assert!(elapsed.get().as_millis() < 375);
        assert_eq!(next_pause(Duration::from_millis(999)), Some(Duration::from_millis(1)));
        assert_eq!(next_pause(Duration::from_secs(1)), None);
        assert_eq!(next_pause(Duration::from_secs(2)), None);
    }

    #[test]
    fn a_changed_and_reverted_value_is_inconclusive() {
        let before = state(3, 3, 3);
        let mut steps = [state(4, 4, 4), before].into_iter();
        let mut pauses = [true, false].into_iter();
        assert_eq!(
            observe(before, 2, || Ok(steps.next()), || pauses.next().unwrap()),
            Ok(false)
        );
    }

    #[test]
    fn unchanged_field_stops_but_no_readback_never_proves_non_delivery() {
        let before = state(1, 0, 0);
        assert_eq!(
            observe(before, 2, || Ok(Some(before)), || false).unwrap_err(),
            EDIT_UNCHANGED
        );
        assert_eq!(observe(before, 2, || Ok(None), || false), Ok(false));
        assert_eq!(observe(before, 2, || Ok(Some(state(2, 1, 1))), || false), Ok(false));
        assert_eq!(
            observe(before, 2, || Err("stopped".into()), || true).unwrap_err(),
            "stopped"
        );
        assert_eq!(
            observe(state(65535, 65534, 65534), 2, || unreachable!(), || false),
            Ok(false)
        );
    }
}
