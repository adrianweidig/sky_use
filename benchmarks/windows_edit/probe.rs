// Included only inside the private copy of win::input's test module.
// No real app, UI Automation, desktop inventory, focus request or SendInput.
use std::time::{Duration, Instant};

use freefall_client_core::backend::EDIT_UNCHANGED;
use windows::Win32::Foundation::{HWND, LPARAM, WPARAM};
use windows::Win32::UI::Input::KeyboardAndMouse::{GetActiveWindow, GetFocus};
use windows::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DestroyWindow, DispatchMessageW, ES_MULTILINE, GetWindowTextW, GetWindowThreadProcessId,
    IsWindowVisible, MSG, PM_REMOVE, PeekMessageW, SendMessageW, WINDOW_EX_STYLE, WINDOW_STYLE, WM_CHAR,
    WM_GETTEXTLENGTH, WS_CHILD, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_POPUP,
};
use windows::core::w;

use super::{edit, post};

const EM_GETSEL: u32 = 0xb0;
const EM_SETSEL: u32 = 0xb1;
const TEXT: &str = "XYZ";

struct Parent(HWND);

impl Drop for Parent {
    fn drop(&mut self) {
        // SAFETY: this test thread created the parent and its only child.
        // DestroyWindow also releases that child, including on panic.
        let _ = unsafe { DestroyWindow(self.0) };
    }
}

struct Fixture {
    parent: Parent,
    field: HWND,
}

impl Fixture {
    fn new() -> Self {
        // SAFETY: built-in Unicode classes. Neither HWND has WS_VISIBLE.
        // No ShowWindow, SetFocus, SendInput, clipboard or desktop query.
        let pair = unsafe {
            let parent = Parent(
                CreateWindowExW(
                    WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
                    w!("STATIC"),
                    w!(""),
                    WS_POPUP,
                    0,
                    0,
                    240,
                    90,
                    None,
                    None,
                    None,
                    None,
                )
                .expect("hidden parent"),
            );
            let field = CreateWindowExW(
                WINDOW_EX_STYLE(0),
                w!("EDIT"),
                w!("abcd"),
                WS_CHILD | WINDOW_STYLE(ES_MULTILINE as u32),
                0,
                0,
                200,
                60,
                Some(parent.0),
                None,
                None,
                None,
            )
            .expect("hidden multiline Unicode EDIT");
            Self { parent, field }
        };
        pair.assert_private();
        // SAFETY: select the middle two characters in our own test field.
        unsafe {
            SendMessageW(pair.field, EM_SETSEL, Some(WPARAM(1)), Some(LPARAM(3)));
        }
        pair.assert_fixture((4, 1, 3), "abcd");
        pair
    }

    fn assert_private(&self) {
        // SAFETY: GetActiveWindow and GetFocus refer only to this calling
        // thread's input queue. No query of the global foreground window.
        unsafe {
            assert!(GetActiveWindow().0.is_null(), "test thread unexpectedly active");
            assert!(GetFocus().0.is_null(), "test thread unexpectedly focused");
            for h in [self.parent.0, self.field] {
                let mut pid = 0;
                assert_ne!(GetWindowThreadProcessId(h, Some(&mut pid)), 0);
                assert_eq!(pid, std::process::id());
                assert!(!IsWindowVisible(h).as_bool());
            }
        }
    }

    fn assert_fixture(&self, expected: (usize, usize, usize), expected_fixture: &str) {
        self.assert_private();
        // SAFETY: all queries address only the child created above. Checking
        // the known fixture string is an independent test oracle. Production
        // edit::read takes numeric samples only. No value is logged.
        unsafe {
            let len = SendMessageW(self.field, WM_GETTEXTLENGTH, None, None).0 as usize;
            let sel = SendMessageW(self.field, EM_GETSEL, None, None).0 as usize;
            assert_eq!((len, sel & 0xffff, sel >> 16), expected);
            let mut buf = [0u16; 16];
            let used = GetWindowTextW(self.field, &mut buf) as usize;
            assert!(buf[..used].iter().copied().eq(expected_fixture.encode_utf16()));
        }
    }

    fn enqueue_once(&self) {
        self.assert_private();
        for unit in TEXT.encode_utf16() {
            post(self.field, WM_CHAR, unit as usize, 1).expect("post to this hidden EDIT");
        }
    }

    fn drain(&self, dispatch: bool) -> usize {
        self.assert_private();
        let mut msg = MSG::default();
        let mut units = TEXT.encode_utf16();
        let mut count = 0;
        // SAFETY: only remove WM_CHAR for our own field. Check the exact
        // destination, type and payload again before dispatching anything.
        while unsafe { PeekMessageW(&mut msg, Some(self.field), WM_CHAR, WM_CHAR, PM_REMOVE) }.as_bool() {
            assert_eq!(msg.hwnd, self.field);
            assert_eq!(msg.message, WM_CHAR);
            assert_eq!(units.next().map(usize::from), Some(msg.wParam.0));
            assert_eq!(msg.lParam.0, 1);
            if dispatch {
                // SAFETY: checked, locally posted character for our own HWND.
                unsafe { DispatchMessageW(&msg) };
            }
            count += 1;
        }
        assert!(units.next().is_none(), "a queued character was lost");
        count
    }
}

#[test]
fn delayed_edit_replaces_a_selection_once() {
    let f = Fixture::new();
    let before = edit::read(f.field).expect("native baseline");
    f.enqueue_once();
    let started = Instant::now();
    let mut dispatched = 0;
    let mut polls = 0;
    let result = edit::verify(before, TEXT.encode_utf16().count(), || {
        polls += 1;
        if polls > 1 && dispatched == 0 && started.elapsed() >= Duration::from_millis(350) {
            dispatched = f.drain(true);
        }
        let sample = edit::read(f.field);
        if dispatched == 0 {
            assert_eq!(sample, Some(before));
        }
        Ok(sample)
    });
    let elapsed = started.elapsed();
    assert_eq!(result, Ok(true));
    assert_eq!(dispatched, 3);
    f.assert_fixture((5, 4, 4), "aXYZd");
    println!(
        "confirmed after {} ms, {polls} reads, {dispatched} dispatched, (4,1,3) -> (5,4,4), exact fixture matched, hidden and inactive",
        elapsed.as_millis()
    );
}

#[test]
fn queued_without_dispatch_reports_unchanged() {
    let f = Fixture::new();
    let before = edit::read(f.field).expect("native baseline");
    f.enqueue_once();
    let started = Instant::now();
    let mut polls = 0;
    let result = edit::verify(before, TEXT.encode_utf16().count(), || {
        polls += 1;
        Ok(edit::read(f.field))
    });
    let elapsed = started.elapsed();
    assert_eq!(result, Err(EDIT_UNCHANGED.into()));
    assert!(elapsed >= Duration::from_secs(1));
    assert_eq!(f.drain(false), 3);
    f.assert_fixture((4, 1, 3), "abcd");
    println!(
        "input_unverified after {} ms, {polls} reads, 0 dispatched, 3 discarded, (4,1,3) unchanged, exact fixture matched, hidden and inactive",
        elapsed.as_millis()
    );
}
