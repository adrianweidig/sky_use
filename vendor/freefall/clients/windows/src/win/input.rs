//! Input. Background mode: window messages posted to the bound target only
//! (the window under the point, or the target's focused window), checked
//! against the target's pid and start time; the pointer never moves.
//! Drive mode: SendInput records tagged with EVENT_TAG in dwExtraInfo,
//! refused while the user holds a modifier (keys the agent holds aside), kept
//! on the target's window in Private mode; what the agent holds is tracked
//! and released (`keys::drive`, `Input::release_all`).

use std::time::Duration;

use freefall_client_core::backend::{INPUT_INTERRUPTED, Input};
use freefall_client_core::plan::{Held, PlannedEvent};
use freefall_client_core::privacy::TargetBinding;
use freefall_client_core::protocol::Mode;
use windows::Win32::Foundation::{HWND, LPARAM, POINT, WPARAM};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, GetKeyboardLayout, HKL, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, IsWindowEnabled,
    KEYBD_EVENT_FLAGS, KEYBDINPUT, MAPVK_VK_TO_VSC, MOUSE_EVENT_FLAGS, MOUSEINPUT, MapVirtualKeyW, SendInput,
    VIRTUAL_KEY, VkKeyScanExW,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GUITHREADINFO, GWL_STYLE, GetCursorPos, GetForegroundWindow, GetGUIThreadInfo, GetSystemMetrics, GetWindowLongW,
    GetWindowThreadProcessId, IsChild, IsWindowVisible, PostMessageW, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, WindowFromPoint,
};

use super::{dpi, edit, monitor, probe};
use crate::background::{
    self, Msg,
    guard::{self, Post},
    recipient,
};
use crate::hooks::BackgroundWatch;
use crate::keys::{self, EXTRA_INFO, Record};
use crate::winlist;

/// Holds what the agent holds down in drive mode, so the modifier guard
/// skips it and `release_all` lets go of it.
#[derive(Default)]
pub struct WinInput {
    pub(super) elements_only: bool,
    held: Held,
    /// The layout the keys in `held` went down with (public #1561).
    held_layout: keys::HeldLayout<HKL>,
    /// A background click is evidence against typing into a different
    /// control when Windows cannot report a focused one.
    clicked: Option<(TargetBinding, isize)>,
    edit_changed: bool,
}

fn err(what: &'static str) -> impl Fn(windows::core::Error) -> String {
    move |e| format!("input: {what}: {e}")
}

/// The window is the bound instance's (same pid, same start time).
fn owned_by(h: HWND, target: TargetBinding) -> bool {
    !h.0.is_null() && probe::pid_of(h) == target.pid && probe::start_time(target.pid) == Some(target.start_time)
}

fn thread_windows(top: HWND) -> Result<[isize; 3], String> {
    // SAFETY: only query this particular thread. A zero id would query
    // the foreground thread, which need not be the target's.
    unsafe {
        let thread = GetWindowThreadProcessId(top, None);
        let mut gui = GUITHREADINFO {
            cbSize: size_of::<GUITHREADINFO>() as u32,
            ..Default::default()
        };
        if thread == 0 || GetGUIThreadInfo(thread, &mut gui).is_err() {
            return Err("off_target_window".into());
        }
        Ok([gui.hwndFocus, gui.hwndCaret, gui.hwndActive].map(|h| h.0 as isize))
    }
}

/// Pin a command to one control. Window enumeration is done once per
/// command, not once per UTF-16 unit. Never read a field to test delivery.
struct KeyWindow {
    top: HWND,
    window: HWND,
    state: [isize; 3],
    edit_control: bool,
    fallback_scope: Option<isize>,
}

impl KeyWindow {
    fn resolve(target: TargetBinding, text: Option<bool>, clicked: Option<isize>) -> Result<Self, String> {
        let windows = winlist::paint_order(&probe::windows(), target);
        let &(frame, _) = windows.last().ok_or("off_target_window")?;
        // A Store app's input thread belongs to its CoreWindow, not its frame host.
        let top = probe::hwnd(probe::owner_of(probe::hwnd(frame)).1);
        if !owned_by(top, target) {
            return Err("off_target_window".into());
        }
        let state = thread_windows(top)?;
        // An embedded browser, a different process or another dialog may
        // own a thread handle. Never redirect from it to a guessed editor.
        if state
            .into_iter()
            .any(|id| id != 0 && !owned_by(probe::hwnd(id), target))
        {
            return Err("off_target_window".into());
        }
        let [focus, caret, active] = state;
        let root = top.0 as isize;
        let mut fallback = false;
        let handle = if let Some(simple) = text {
            match recipient::directed(root, focus, caret)? {
                Some(control) => control,
                None if (active == 0 || active == root) && windows.iter().all(|(hwnd, _)| *hwnd == frame) => {
                    if !simple {
                        return Err(recipient::MISSING.into());
                    }
                    let scope = clicked.map(probe::hwnd);
                    if let Some(h) = scope {
                        // SAFETY: check the exact clicked child before walking
                        // its subtree. A click on a frame is never a field.
                        unsafe {
                            if !owned_by(h, target)
                                || !IsChild(top, h).as_bool()
                                || !IsWindowVisible(h).as_bool()
                                || !IsWindowEnabled(h).as_bool()
                                || !edit::has_area(h)
                                || (edit::is_edit(h) && !recipient::writable(GetWindowLongW(h, GWL_STYLE) as u32))
                            {
                                return Err(recipient::AMBIGUOUS.into());
                            }
                        }
                    }
                    let visible = probe::children_of(top).into_iter().filter_map(|h| {
                        // SAFETY: read-only geometry, ownership and style queries.
                        unsafe {
                            (IsWindowVisible(h).as_bool()
                                && IsWindowEnabled(h).as_bool()
                                && edit::has_area(h)
                                && edit::is_edit(h)
                                && owned_by(h, target))
                            .then(|| (h.0 as isize, GetWindowLongW(h, GWL_STYLE) as u32))
                        }
                    });
                    let selected = recipient::single_edit(visible, clicked, simple, |parent, child| {
                        // SAFETY: only test the ancestry of windows of this target.
                        unsafe { IsChild(probe::hwnd(parent), probe::hwnd(child)).as_bool() }
                    })?;
                    if !edit::public_editor(probe::hwnd(selected), scope, target.pid) {
                        return Err(recipient::PROTECTED.into());
                    }
                    fallback = true;
                    selected
                }
                None => return Err(recipient::AMBIGUOUS.into()),
            }
        } else {
            winlist::first_window(&state, root)
        };
        let to = Self {
            top,
            window: probe::hwnd(handle),
            state,
            edit_control: fallback || (text.is_some() && edit::is_edit(probe::hwnd(handle))),
            fallback_scope: clicked.filter(|_| fallback),
        };
        to.validate(target)?;
        Ok(to)
    }

    fn validate(&self, target: TargetBinding) -> Result<(), String> {
        let h = self.window;
        // SAFETY: read-only HWND checks. A sibling top-level window of
        // the same process, e.g. a new dialog, is not this recipient.
        unsafe {
            if !owned_by(h, target)
                || (h != self.top && !IsChild(self.top, h).as_bool())
                || !IsWindowVisible(h).as_bool()
                || !IsWindowEnabled(h).as_bool()
                || !recipient::in_scope(self.fallback_scope, h.0 as isize, |outer, _| {
                    let wrapper = probe::hwnd(outer);
                    IsChild(wrapper, h).as_bool()
                        && IsWindowEnabled(wrapper).as_bool()
                        && IsWindowVisible(wrapper).as_bool()
                        && owned_by(wrapper, target)
                })
            {
                return Err("off_target_window".into());
            }
            if self.edit_control
                && (!edit::is_edit(h)
                    || !edit::has_area(h)
                    || !recipient::writable(GetWindowLongW(h, GWL_STYLE) as u32))
            {
                return Err(recipient::MISSING.into());
            }
        }
        if thread_windows(self.top)? != self.state {
            return Err(INPUT_INTERRUPTED.into());
        }
        Ok(())
    }
}

/// Mark only Windows' reported focus for the accessibility tree.
pub(super) fn focus_window(target: TargetBinding) -> Result<HWND, String> {
    let dest = KeyWindow::resolve(target, None, None)?;
    if dest.state[0] == 0 && dest.state[1] == 0 {
        return Err("no_focused_window".into());
    }
    Ok(dest.window)
}

fn post(h: HWND, msg: u32, wparam: usize, lparam: isize) -> Result<(), String> {
    // SAFETY: PostMessageW copies the values; the window was checked to be the target's.
    unsafe { PostMessageW(Some(h), msg, WPARAM(wparam), LPARAM(lparam)) }.map_err(err("post"))
}

pub(super) struct BackgroundGuard {
    watch: BackgroundWatch,
    require_front: Option<TargetBinding>,
}

pub(super) fn watch_background(target: TargetBinding) -> BackgroundGuard {
    let count = monitor::user_input_count();
    // SAFETY: this reads the current foreground HWND without activating it.
    let front = unsafe { GetForegroundWindow() };
    let active = !front.0.is_null() && probe::owner_of(front).0 == target.pid;
    let protected = guard::applies(
        std::env::var("FREEFALL_BG_GUARD_TERMINALS").ok().as_deref(),
        std::env::var("FREEFALL_BG_GUARD_APPS").ok().as_deref(),
        || probe::image_path(target.pid),
    );
    BackgroundGuard {
        watch: BackgroundWatch::new(front.0 as isize, active, count),
        require_front: protected.then_some(target),
    }
}

pub(super) fn check_background(guard: &BackgroundGuard) -> Result<(), String> {
    check_recipient(guard, None)
}

pub(super) fn check_recipient(guard: &BackgroundGuard, recipient: Option<HWND>) -> Result<(), String> {
    if monitor::escape_stopped() {
        return Err(freefall_client_core::backend::ESCAPE_STOP.into());
    }
    if let Some(target) = guard.require_front {
        // SAFETY: only read the current foreground, never activate a window.
        let front = unsafe { GetForegroundWindow() };
        guard.watch.check(front.0 as isize, monitor::user_input_count())?;
        let owner = if front.0.is_null() {
            None
        } else {
            let pid = probe::owner_of(front).0;
            (pid == target.pid)
                .then(|| probe::start_time(pid))
                .flatten()
                .map(|start_time| TargetBinding { pid, start_time })
        };
        // SAFETY: IsChild only checks the relationship between two handles.
        let inside = recipient.is_none_or(|h| h == front || unsafe { IsChild(front, h) }.as_bool());
        guard::require_front(target, owner, probe::on_monitor(front), inside)?;
    }
    // SAFETY: recheck the original foreground after the queries above.
    guard
        .watch
        .check(unsafe { GetForegroundWindow() }.0 as isize, monitor::user_input_count())
}

fn background(
    events: &[PlannedEvent],
    target: TargetBinding,
    clicked: &mut Option<(TargetBinding, isize)>,
    edit_changed: &mut bool,
) -> Result<&'static str, String> {
    let guard = watch_background(target);
    let msgs = background::messages(events)?;
    let units = recipient::insertion_units(events);
    let has_text = events.iter().any(|e| matches!(e, PlannedEvent::Unicode { .. }))
        || msgs.iter().any(|m| matches!(m, Msg::Char { .. }));
    let text = has_text.then_some(units.is_some());
    let click_batch = recipient::click_batch(events);
    let mut focus: Option<KeyWindow> = None;
    let mut baseline = None;
    let mut destination = |clicked, key: Option<u16>| -> Result<HWND, String> {
        let dest = match &focus {
            Some(dest) => {
                // Some input has already gone out. No replay or continuation
                // into a different field, even when both belong to the app.
                dest.validate(target).map_err(|_| INPUT_INTERRUPTED)?;
                dest
            }
            None => {
                let dest = focus.insert(KeyWindow::resolve(target, text, clicked)?);
                if units.is_some() {
                    baseline = edit::read(dest.window);
                    dest.validate(target)?;
                }
                dest
            }
        };
        if let Some(key) = key {
            recipient::check_key(key, dest.state)?;
        }
        Ok(dest.window)
    };
    check_background(&guard)?;
    let mut last_click = recipient::bound_click(*clicked, target);
    guard::deliver(
        msgs,
        |m| {
            if monitor::escape_stopped() {
                return Err(freefall_client_core::backend::ESCAPE_STOP.into());
            }
            match m {
                Msg::Mouse { msg, x, y, wparam } => {
                    let screen = POINT {
                        x: x.floor() as i32,
                        y: y.floor() as i32,
                    };
                    // SAFETY: plain queries; the result is checked before use.
                    let h = unsafe { WindowFromPoint(screen) };
                    if !owned_by(h, target) {
                        return Err("off_target_window".into());
                    }
                    let point = dpi::message_point(h, screen, true)?;
                    if click_batch && wparam != 0 {
                        last_click = Some(h.0 as isize);
                    }
                    Ok(Some(Post {
                        window: h.0 as isize,
                        message: msg,
                        wparam,
                        lparam: point,
                    }))
                }
                Msg::Wheel { msg, x, y, delta } => {
                    let screen = POINT {
                        x: x.floor() as i32,
                        y: y.floor() as i32,
                    };
                    // SAFETY: as above.
                    let h = unsafe { WindowFromPoint(screen) };
                    if !owned_by(h, target) {
                        return Err("off_target_window".into());
                    }
                    let point = dpi::message_point(h, screen, false)?;
                    Ok(Some(Post {
                        window: h.0 as isize,
                        message: msg,
                        wparam: ((delta as u16) as usize) << 16,
                        lparam: point,
                    }))
                }
                Msg::Key { msg, vk } => {
                    let h = destination(last_click, Some(vk))?;
                    // SAFETY: a pure mapping call.
                    let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) };
                    let extended = keys::EXTENDED_VKS.contains(&vk);
                    Ok(Some(Post {
                        window: h.0 as isize,
                        message: msg,
                        wparam: vk as usize,
                        lparam: background::key_lparam(msg, scan, extended),
                    }))
                }
                Msg::Char { unit } => {
                    let h = destination(last_click, None)?;
                    Ok(Some(Post {
                        window: h.0 as isize,
                        message: background::WM_CHAR,
                        wparam: unit as usize,
                        lparam: 1,
                    }))
                }
                Msg::Sleep { mut ms } => {
                    while ms != 0 {
                        let slice = ms.min(16);
                        std::thread::sleep(Duration::from_millis(slice));
                        ms -= slice;
                        check_background(&guard)?;
                    }
                    Ok(None)
                }
            }
        },
        |planned, cleanup| {
            let h = probe::hwnd(planned.window);
            if cleanup {
                // Only release at the original HWND if the same process still
                // owns it. Never send an emergency up to the new foreground.
                if !owned_by(h, target) {
                    return Err("off_target_window".into());
                }
            } else {
                check_recipient(&guard, Some(h))?;
            }
            post(h, planned.message, planned.wparam, planned.lparam)
        },
    )?;
    check_background(&guard)?;
    *clicked = last_click.map(|h| (target, h));
    if let (Some(before), Some(dest), Some(units)) = (baseline, focus, units) {
        *edit_changed = edit::verify(before, units, || {
            check_background(&guard)?;
            dest.validate(target).map_err(|_| INPUT_INTERRUPTED)?;
            let current = edit::read(dest.window);
            check_background(&guard)?;
            Ok(current)
        })?;
    }
    Ok("pid-events")
}

fn input(r: &Record) -> Option<INPUT> {
    Some(match *r {
        Record::Mouse { dx, dy, data, flags } => INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx,
                    dy,
                    mouseData: data as u32,
                    dwFlags: MOUSE_EVENT_FLAGS(flags),
                    time: 0,
                    dwExtraInfo: EXTRA_INFO,
                },
            },
        },
        Record::Key { vk, scan, flags } => INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: VIRTUAL_KEY(vk),
                    wScan: scan,
                    dwFlags: KEYBD_EVENT_FLAGS(flags),
                    time: 0,
                    dwExtraInfo: EXTRA_INFO,
                },
            },
        },
        Record::Sleep { .. } => return None,
    })
}

/// One SendInput call; returns how many records Windows accepted.
fn send(records: &[Record]) -> usize {
    let inputs: Vec<INPUT> = records.iter().filter_map(input).collect();
    if inputs.is_empty() {
        return records.len();
    }
    // SAFETY: a slice of fully initialized INPUT records.
    unsafe { SendInput(&inputs, size_of::<INPUT>() as i32) as usize }
}

/// The virtual screen and the foreground thread's keyboard layout.
fn screen_and_layout() -> (keys::VirtualScreen, HKL) {
    // SAFETY: system metrics and the foreground thread's layout are plain reads.
    unsafe {
        let screen = [
            GetSystemMetrics(SM_XVIRTUALSCREEN),
            GetSystemMetrics(SM_YVIRTUALSCREEN),
            GetSystemMetrics(SM_CXVIRTUALSCREEN),
            GetSystemMetrics(SM_CYVIRTUALSCREEN),
        ];
        let thread = GetWindowThreadProcessId(GetForegroundWindow(), None);
        (screen, GetKeyboardLayout(thread))
    }
}

fn layout_fn(layout: HKL) -> impl Fn(char) -> Option<i16> {
    move |c| {
        let mut units = [0u16; 2];
        // SAFETY: VkKeyScanExW is a pure lookup in the layout.
        (c.encode_utf16(&mut units).len() == 1).then(|| unsafe { VkKeyScanExW(units[0], layout) })
    }
}

impl WinInput {
    fn drive(&mut self, events: &[PlannedEvent], target: Option<TargetBinding>) -> Result<&'static str, String> {
        // SAFETY: GetAsyncKeyState only reads key state.
        keys::modifier_guard(
            &|vk| unsafe { GetAsyncKeyState(vk as i32) } < 0,
            &keys::held_vks(&self.held),
        )?;
        if let Some(target) = target {
            // Private mode: the pointer and the keys stay on the bound app,
            // as in background mode. Checked before anything is sent.
            let mut cursor = POINT::default();
            // SAFETY: plain reads; results are checked before use.
            let (cursor, front) = unsafe {
                let _ = GetCursorPos(&mut cursor);
                (cursor, GetForegroundWindow())
            };
            let on_target = |x: f64, y: f64| {
                // SAFETY: a plain query; the window is checked against the target.
                owned_by(
                    unsafe {
                        WindowFromPoint(POINT {
                            x: x.floor() as i32,
                            y: y.floor() as i32,
                        })
                    },
                    target,
                )
            };
            keys::require_on_target(
                events,
                (cursor.x as f64, cursor.y as f64),
                &on_target,
                owned_by(front, target),
            )?;
        }
        let (screen, front_layout) = screen_and_layout();
        let layout = self.held_layout.for_batch(front_layout);
        // Checked again before each typed character after the first (#939
        // review): Esc, a takeover, a held modifier or another window in
        // front stops the line within one pause.
        let user_input = monitor::user_input_count;
        // SAFETY: GetAsyncKeyState only reads key state.
        let modifiers =
            |held: &Held| keys::modifier_guard(&|vk| unsafe { GetAsyncKeyState(vk as i32) } < 0, &keys::held_vks(held));
        // SAFETY: a plain read.
        let front = || unsafe { GetForegroundWindow() }.0 as isize;
        let on_target = |w: isize| target.is_none_or(|t| owned_by(HWND(w as *mut _), t));
        let mut watch = keys::TypingWatch::new(&user_input, &modifiers, &front, &on_target);
        let driven = keys::drive(
            events,
            screen,
            &layout_fn(layout),
            &mut self.held,
            &mut send,
            &mut |ms| std::thread::sleep(Duration::from_millis(ms)),
            &mut |ms, held| {
                std::thread::sleep(Duration::from_millis(ms));
                watch.check(held)
            },
        );
        self.held_layout.after_batch(&self.held, layout);
        driven?;
        Ok("hid-events")
    }
}

impl Input for WinInput {
    fn name(&self) -> &'static str {
        "win32"
    }

    fn post(
        &mut self,
        events: &[PlannedEvent],
        mode: Mode,
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        self.edit_changed = false;
        if self.elements_only {
            return Err("bad_command: pinned windows only accept accessibility actions".into());
        }
        match mode {
            Mode::Background => background(
                events,
                target.ok_or("no_target_app")?,
                &mut self.clicked,
                &mut self.edit_changed,
            ),
            Mode::Drive => self.drive(events, target),
            Mode::DryRun | Mode::Guide => Err("bad_command: nothing is posted in this mode".into()),
        }
    }

    fn edit_change_observed(&self) -> bool {
        self.edit_changed
    }

    fn held(&self) -> Vec<String> {
        self.held.names()
    }

    fn release_all(&mut self) -> Result<Vec<String>, String> {
        self.release_with(keys::release_records)
    }

    fn let_go(&mut self) -> Result<Vec<String>, String> {
        self.release_with(keys::let_go_records)
    }
}

type Records = fn(&Held, keys::VirtualScreen, &dyn Fn(char) -> Option<i16>) -> Vec<keys::Record>;

impl WinInput {
    fn release_with(&mut self, records_for: Records) -> Result<Vec<String>, String> {
        if self.held.is_empty() {
            return Ok(Vec::new());
        }
        let names = self.held.names();
        let (screen, front_layout) = screen_and_layout();
        let layout = self.held_layout.for_release(front_layout);
        let records = records_for(&self.held, screen, &layout_fn(layout));
        // Forget them either way: retrying a blocked release would only repeat.
        self.held.clear();
        if send(&records) < records.len() {
            return Err(format!("input: Windows blocked releasing {}", names.join(", ")));
        }
        Ok(names)
    }
}
