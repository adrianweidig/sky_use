//! UI Automation on the bound target only: ElementFromHandleBuildCache on each
//! of the target's top-level windows with one cache request (control view,
//! subtree), then `uia::to_ax`. Field values are read afterwards for plain
//! text fields only; a password field, and anything under one, is never read.
//!
//! A Store app is read from its CoreWindow (winlist::owner), never from the
//! frame host that draws every Store app.
//!
//! Acting never touches the pointer: InvokePattern, TogglePattern,
//! SelectionItemPattern, ExpandCollapsePattern, ValuePattern.SetValue and
//! SetFocus on the element the session picked from the table, and as the last
//! press choice LegacyIAccessible DoDefaultAction (classic Win32 controls with
//! none of those patterns). One action is chosen in `uia::plan_act`; never a
//! password field.

use freefall_client_core::backend::{Accessibility, AxAction};
use freefall_client_core::privacy::{AxNode, TargetBinding};
use freefall_client_core::protocol::AxElement;
use windows::Win32::Foundation::RECT;
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, CUIAutomation8, IUIAutomation, IUIAutomation2, IUIAutomationCacheRequest, IUIAutomationElement,
    IUIAutomationExpandCollapsePattern, IUIAutomationInvokePattern, IUIAutomationLegacyIAccessiblePattern,
    IUIAutomationSelectionItemPattern, IUIAutomationTogglePattern, IUIAutomationValuePattern, TreeScope_Element,
    TreeScope_Subtree, UIA_AutomationIdPropertyId, UIA_BoundingRectanglePropertyId, UIA_ClassNamePropertyId,
    UIA_ControlTypePropertyId, UIA_ExpandCollapsePatternId, UIA_HasKeyboardFocusPropertyId, UIA_HelpTextPropertyId,
    UIA_InvokePatternId, UIA_IsDialogPropertyId, UIA_IsEnabledPropertyId, UIA_IsPasswordPropertyId,
    UIA_LabeledByPropertyId, UIA_LegacyIAccessiblePatternId, UIA_NamePropertyId, UIA_NativeWindowHandlePropertyId,
    UIA_PROPERTY_ID, UIA_ProcessIdPropertyId, UIA_SelectionItemPatternId, UIA_TogglePatternId, UIA_ValuePatternId,
    UIA_WindowIsModalPropertyId,
};
use windows::core::{BSTR, Interface};

use super::probe;
use crate::uia::{self, Patterns, UiaAct, UiaElement, property};
use crate::winlist;

// The pure module's ids are the SDK's: checked when this compiles for Windows.
const _: () = {
    assert!(UIA_BoundingRectanglePropertyId.0 == property::BOUNDING_RECTANGLE);
    assert!(UIA_ProcessIdPropertyId.0 == property::PROCESS_ID);
    assert!(UIA_ControlTypePropertyId.0 == property::CONTROL_TYPE);
    assert!(UIA_NamePropertyId.0 == property::NAME);
    assert!(UIA_IsEnabledPropertyId.0 == property::IS_ENABLED);
    assert!(UIA_AutomationIdPropertyId.0 == property::AUTOMATION_ID);
    assert!(UIA_HelpTextPropertyId.0 == property::HELP_TEXT);
    assert!(UIA_LabeledByPropertyId.0 == property::LABELED_BY);
    assert!(UIA_IsPasswordPropertyId.0 == property::IS_PASSWORD);
    assert!(UIA_ClassNamePropertyId.0 == property::CLASS_NAME);
    assert!(UIA_WindowIsModalPropertyId.0 == property::WINDOW_IS_MODAL);
    assert!(UIA_IsDialogPropertyId.0 == property::IS_DIALOG);
    assert!(UIA_HasKeyboardFocusPropertyId.0 == property::HAS_KEYBOARD_FOCUS);
    assert!(UIA_NativeWindowHandlePropertyId.0 == property::NATIVE_WINDOW_HANDLE);
};

/// Bounds of one read, so a huge app cannot stall the session.
const MAX_NODES: usize = 3000;
const MAX_DEPTH: usize = 40;

fn err(what: &'static str) -> impl Fn(windows::core::Error) -> String {
    move |e| format!("uia: {what}: {e}")
}

/// A cached boolean property; false when it is not cached, not supported or
/// not a boolean.
unsafe fn cached_bool(e: &IUIAutomationElement, id: i32) -> bool {
    // SAFETY: a cached read on an element from this thread's UIA client.
    unsafe { e.GetCachedPropertyValue(UIA_PROPERTY_ID(id)) }
        .ok()
        .and_then(|v| bool::try_from(&v).ok())
        .unwrap_or(false)
}

pub struct WinAx {
    pub(super) pin: Option<winlist::WindowPin>,
    /// Background mode (#747): focus-stealing UIA actions are refused.
    background: bool,
    uia: IUIAutomation,
    cache: IUIAutomationCacheRequest,
    /// Pin each live element to the top-level HWND it was read from.
    store: Vec<(IUIAutomationElement, isize, RECT)>,
    last: Vec<UiaElement>,
    cut: bool,
}

#[cfg(test)]
#[test]
fn background_automation_has_no_implicit_focus() {
    use windows::Win32::System::Com::{COINIT_MULTITHREADED, CoInitializeEx, CoUninitialize};
    // SAFETY: this test initializes its own thread and configures a COM
    // client. It never requests a desktop element, a tree or a pattern.
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok().unwrap();
        {
            let client = WinAx::new(true).unwrap();
            let options: IUIAutomation2 = client.uia.cast().unwrap();
            assert!(!options.AutoSetFocus().unwrap().as_bool());
        }
        CoUninitialize();
    }
}

impl WinAx {
    pub fn new(background: bool) -> Result<WinAx, String> {
        // SAFETY: COM is initialized (MTA) by win::init.
        unsafe {
            // SetFocus is not the only focus-changing pattern. Windows may
            // also focus a control automatically before Invoke or SetValue.
            let uia: IUIAutomation = if background {
                let options: IUIAutomation2 =
                    CoCreateInstance(&CUIAutomation8, None, CLSCTX_INPROC_SERVER).map_err(err("CUIAutomation8"))?;
                options.SetAutoSetFocus(false).map_err(err("disable automatic focus"))?;
                if options.AutoSetFocus().map_err(err("verify automatic focus"))?.as_bool() {
                    return Err("background_focus: automatic UIA focus could not be disabled".into());
                }
                options.cast().map_err(err("IUIAutomation"))?
            } else {
                CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER).map_err(err("CUIAutomation"))?
            };
            let cache = uia.CreateCacheRequest().map_err(err("cache request"))?;
            for id in property::CACHED {
                cache.AddProperty(UIA_PROPERTY_ID(id)).map_err(err("cache property"))?;
            }
            // Some providers have no LabeledBy relationship. Keep HelpText as a fallback.
            let _ = cache.AddProperty(UIA_LabeledByPropertyId);
            for id in property::DIALOG {
                // An older system refuses IsDialog: the others still tell a dialog.
                let _ = cache.AddProperty(UIA_PROPERTY_ID(id));
            }
            cache.SetTreeScope(TreeScope_Subtree).map_err(err("tree scope"))?;
            cache
                .SetTreeFilter(&uia.ControlViewCondition().map_err(err("control view"))?)
                .map_err(err("tree filter"))?;
            Ok(WinAx {
                pin: None,
                background,
                uia,
                cache,
                store: Vec::new(),
                last: Vec::new(),
                cut: false,
            })
        }
    }

    fn cached_label(e: &IUIAutomationElement, process_id: i32) -> String {
        // SAFETY: only follow cached, non-secret labels in the same process.
        unsafe {
            e.CachedLabeledBy()
                .ok()
                .filter(|label| {
                    label.CachedProcessId().ok() == Some(process_id)
                        && label.CachedIsPassword().is_ok_and(|pw| !pw.as_bool())
                })
                .and_then(|label| label.CachedName().ok())
                .map(|name| uia::clip_value(&name.to_string()))
                .unwrap_or_default()
        }
    }

    /// One cached element to the pure struct; its value read only when allowed.
    fn read(
        &mut self,
        e: &IUIAutomationElement,
        under_password: bool,
        depth: usize,
        top: isize,
    ) -> Result<UiaElement, String> {
        // SAFETY: cached reads on an element from this thread's UIA client.
        unsafe {
            let control_type = e.CachedControlType().map(|c| c.0).unwrap_or(0); // unknown: "group", never listed as a control
            let is_password = e.CachedIsPassword().map(|b| b.as_bool()).unwrap_or(true); // unknown: treat as secret
            let process_id = e.CachedProcessId().unwrap_or(0);
            // Follow only a cached relationship in the same process, never
            // a live query into another app or a protected field.
            let labeled_by = if is_password || under_password || process_id <= 0 {
                String::new()
            } else {
                Self::cached_label(e, process_id)
            };
            let r = e.CachedBoundingRectangle().unwrap_or_default();
            let mut out = UiaElement {
                handle: self.store.len(),
                control_type,
                name: e.CachedName().map(|s| s.to_string()).unwrap_or_default(),
                automation_id: e.CachedAutomationId().map(|s| s.to_string()).unwrap_or_default(),
                help_text: e.CachedHelpText().map(|s| s.to_string()).unwrap_or_default(),
                labeled_by,
                is_enabled: e.CachedIsEnabled().map(|b| b.as_bool()).unwrap_or(false),
                is_password,
                has_keyboard_focus: e.CachedHasKeyboardFocus().map(|b| b.as_bool()).unwrap_or(false),
                native_window: e.CachedNativeWindowHandle().map(|h| h.0 as isize).unwrap_or(0),
                process_id: process_id as u32,
                class_name: e.CachedClassName().map(|s| s.to_string()).unwrap_or_default(),
                is_dialog: cached_bool(e, property::IS_DIALOG),
                is_modal: cached_bool(e, property::WINDOW_IS_MODAL),
                // Screen rect for now; mapped to frame pixels by `tree`.
                rect: [
                    r.left as i64,
                    r.top as i64,
                    (r.right - r.left) as i64,
                    (r.bottom - r.top) as i64,
                ],
                ..Default::default()
            };
            self.store.push((e.clone(), top, r));
            if uia::reads_value(control_type, is_password, under_password)
                && let Ok(p) = e.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                && let Ok(v) = p.CurrentValue()
            {
                out.value = Some(uia::clip_value(&v.to_string()));
            }
            if let Ok(children) = e.GetCachedChildren() {
                let n = children.Length().unwrap_or(0);
                for i in 0..n {
                    if depth >= MAX_DEPTH || self.store.len() >= MAX_NODES {
                        self.cut = true;
                        break;
                    }
                    if let Ok(c) = children.GetElement(i) {
                        let child = self.read(&c, under_password || is_password, depth + 1, top)?;
                        out.children.push(child);
                    }
                }
            }
            Ok(out)
        }
    }

    fn press_patterns(e: &IUIAutomationElement) -> Patterns {
        // Follow plan_act's precedence. A normal Invoke button needs
        // no Toggle, Selection, Expand, Value or legacy COM queries.
        // SAFETY: read-only pattern queries on the same live element.
        let mut p = Patterns::default();
        unsafe {
            if e.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId)
                .is_ok()
            {
                p.invoke = true;
            } else if e
                .GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId)
                .is_ok()
            {
                p.toggle = true;
            } else if e
                .GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(UIA_SelectionItemPatternId)
                .is_ok()
            {
                p.selection_item = true;
            } else if e
                .GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(UIA_ExpandCollapsePatternId)
                .is_ok()
            {
                p.expand_collapse = true;
            } else {
                p.default_action = e
                    .GetCurrentPatternAs::<IUIAutomationLegacyIAccessiblePattern>(UIA_LegacyIAccessiblePatternId)
                    .and_then(|p| p.CurrentDefaultAction())
                    .is_ok_and(|a| !a.is_empty());
            }
        }
        p
    }
}

/// A classic Win32 button provider can activate the window during Invoke,
/// even with UIA automatic focus disabled. Notify only the verified parent of
/// a standard push button. The caller cannot supply a message, recipient or ID.
fn notify_push_button(
    item: &UiaElement,
    top: isize,
    rect: &RECT,
    check: impl Fn() -> Result<(), String>,
) -> Result<(), String> {
    use windows::Win32::Foundation::{LPARAM, WPARAM};
    use windows::Win32::UI::Input::KeyboardAndMouse::IsWindowEnabled;
    use windows::Win32::UI::WindowsAndMessaging::{
        BN_CLICKED, BS_DEFPUSHBUTTON, BS_PUSHBUTTON, BS_TYPEMASK, GWL_STYLE, GetDlgCtrlID, GetDlgItem, GetParent,
        GetWindowLongW, GetWindowRect, IsChild, IsWindowVisible, SMTO_ABORTIFHUNG, SMTO_BLOCK, SMTO_ERRORONEXIT,
        SendMessageTimeoutW, WM_COMMAND,
    };
    let button = probe::hwnd(item.native_window);
    let window = probe::hwnd(top);
    check()?;
    // SAFETY: all handles are from the live restricted UIA tree. All lookups
    // are read-only and the notification carries the verified child handle.
    unsafe {
        let parent = GetParent(button).map_err(err("button parent"))?;
        let id = GetDlgCtrlID(button);
        let style = GetWindowLongW(button, GWL_STYLE);
        let mut current = RECT::default();
        if item.control_type != uia::control::BUTTON
            || !probe::class_name(button).eq_ignore_ascii_case("Button")
            || !(1..=65535).contains(&id)
            || GetDlgItem(Some(parent), id).ok() != Some(button)
            || !IsChild(window, button).as_bool()
            || (parent != window && !IsChild(window, parent).as_bool())
            || probe::pid_of(parent) != item.process_id
            || probe::pid_of(button) != item.process_id
            || !IsWindowVisible(button).as_bool()
            || !IsWindowEnabled(button).as_bool()
            || !IsWindowEnabled(parent).as_bool()
            || !IsWindowEnabled(window).as_bool()
            || style == 0
            || !matches!(style & BS_TYPEMASK, BS_PUSHBUTTON | BS_DEFPUSHBUTTON)
            || GetWindowRect(button, &mut current).is_err()
            || current != *rect
        {
            return Err("unsupported_background_button".into());
        }
        check()?;
        if GetParent(button).ok() != Some(parent)
            || GetDlgItem(Some(parent), id).ok() != Some(button)
            || GetDlgCtrlID(button) != id
            || !IsWindowEnabled(button).as_bool()
            || probe::pid_of(parent) != item.process_id
            || probe::pid_of(button) != item.process_id
        {
            return Err("stale_target".into());
        }
        let status = SendMessageTimeoutW(
            parent,
            WM_COMMAND,
            WPARAM(id as usize | ((BN_CLICKED as usize) << 16)),
            LPARAM(item.native_window),
            SMTO_ABORTIFHUNG | SMTO_BLOCK | SMTO_ERRORONEXIT,
            500,
            None,
        );
        if status.0 == 0 {
            return Err(freefall_client_core::backend::INPUT_INTERRUPTED.into());
        }
    }
    Ok(())
}

fn map_rects(e: &mut UiaElement, region: [f64; 4], frame: [u32; 2]) {
    let r = e.rect;
    e.rect = uia::frame_rect([r[0] as f64, r[1] as f64, r[2] as f64, r[3] as f64], region, frame);
    for c in &mut e.children {
        map_rects(c, region, frame);
    }
}

impl Accessibility for WinAx {
    fn cut_short(&self) -> bool {
        self.cut
    }

    fn tree(&mut self, target: TargetBinding, region: [f64; 4], frame: [u32; 2]) -> Result<Vec<AxNode>, String> {
        self.store.clear();
        self.last.clear();
        self.cut = false;
        if probe::start_time(target.pid) != Some(target.start_time) {
            return Err("uia: the target app exited".into());
        }
        // Only the target's own top-level windows: no other process is read.
        // File Explorer's desktop and taskbars are left out (winlist::ax_windows).
        let windows = probe::scoped_windows(self.pin);
        let classes: Vec<(isize, String)> = winlist::paint_order(&windows, target)
            .into_iter()
            .rev()
            .map(|(hwnd, _)| (hwnd, probe::class_name(probe::hwnd(hwnd))))
            .collect();
        let classes: Vec<(isize, &str)> = classes.iter().map(|(h, c)| (*h, c.as_str())).collect();
        for hwnd in winlist::ax_windows(&classes) {
            if self.store.len() >= MAX_NODES {
                self.cut = true;
                break;
            }
            // A Store app is read from its CoreWindow: the frame around it
            // belongs to the frame host, and to_ax drops other processes' nodes.
            let (pid, root) = probe::owner_of(probe::hwnd(hwnd));
            if pid != target.pid {
                continue; // changed owner between the list and the read
            }
            // SAFETY: a window of the target, checked just above.
            let root = match unsafe { self.uia.ElementFromHandleBuildCache(probe::hwnd(root), &self.cache) } {
                Ok(r) => r,
                Err(_) => {
                    // This is an incomplete tree, not evidence that the
                    // target has no controls or protected text.
                    self.cut = true;
                    continue;
                }
            };
            let mut e = self.read(&root, false, 0, hwnd)?;
            map_rects(&mut e, region, frame);
            self.last.push(e);
        }
        // Keys in Background go to the target's focus window even while
        // another app is in front (UIA then reports no keyboard focus).
        if let Ok(h) = super::input::focus_window(target) {
            for e in &mut self.last {
                uia::mark_focus_window(e, h.0 as isize);
            }
        }
        let start = probe::memo_start_time();
        Ok(self.last.iter().map(|e| uia::to_ax(e, &start)).collect())
    }

    fn act(&mut self, target: TargetBinding, element: &AxElement, action: &AxAction) -> Result<&'static str, String> {
        let guard = self.background.then(|| super::input::watch_background(target));
        let start = probe::memo_start_time();
        let found = uia::locate(&self.last, element, &start, target).ok_or("stale_target")?;
        let (live, top, rect) = self.store.get(found.handle).ok_or("stale_target")?;
        // One provider round trip per check. Never reuse the result of a
        // previous check, and do not read field values into the cache.
        let recheck = if self.pin.is_some() {
            // SAFETY: Clone creates an independent cache request for this action.
            unsafe {
                let request = self.cache.Clone().map_err(err("element check"))?;
                request.SetTreeScope(TreeScope_Element).map_err(err("element scope"))?;
                Some(request)
            }
        } else {
            None
        };
        let before_action = || {
            if let Some(pin) = self.pin {
                let hwnd = probe::hwnd(*top);
                // SAFETY: only query the already-bound live automation element.
                let current = unsafe {
                    let request = recheck.as_ref().ok_or("stale_target")?;
                    let fresh = live.BuildUpdatedCache(request).map_err(err("live element"))?;
                    fresh.CachedIsEnabled().is_ok_and(|v| v.as_bool())
                        && fresh.CachedIsPassword().is_ok_and(|v| !v.as_bool())
                        && fresh.CachedProcessId().ok() == Some(target.pid as i32)
                        && fresh.CachedControlType().is_ok_and(|v| v.0 == found.control_type)
                        && fresh.CachedBoundingRectangle().is_ok_and(|v| v == *rect)
                        && fresh.CachedName().is_ok_and(|v| v.to_string() == found.name)
                        && fresh
                            .CachedAutomationId()
                            .is_ok_and(|v| v.to_string() == found.automation_id)
                        && fresh.CachedHelpText().is_ok_and(|v| v.to_string() == found.help_text)
                        && Self::cached_label(&fresh, target.pid as i32) == found.labeled_by
                        && (found.native_window == 0
                            || fresh
                                .CachedNativeWindowHandle()
                                .is_ok_and(|v| v.0 as isize == found.native_window))
                };
                if !current
                    || *top != pin.hwnd
                    || pin.owner != target
                    || !probe::on_monitor(hwnd)
                    || probe::owner_of(hwnd).0 != target.pid
                    || probe::start_time(target.pid) != Some(target.start_time)
                {
                    return Err("stale_target".into());
                }
            }
            if let Some(guard) = &guard {
                super::input::check_recipient(guard, Some(probe::hwnd(*top)))?;
            }
            Ok::<(), String>(())
        };
        before_action()?;
        // The action planner only needs three fields, never an owned
        // copy of the subtree or the rest of the window's field values.
        let mut e = UiaElement {
            control_type: found.control_type,
            is_password: found.is_password,
            ..Default::default()
        };
        if matches!(action, AxAction::Press) && !e.is_password {
            e.patterns = Self::press_patterns(live);
        }
        // The current text, to append to (never read for a password field:
        // plan_act refuses those before anything is read or written).
        let value = if matches!(action, AxAction::Insert(_)) && !e.is_password {
            // SAFETY: recheck the password flag on the live element before asking
            // it for its current value. An unavailable provider fails closed.
            unsafe {
                if !live.CurrentIsPassword().is_ok_and(|v| !v.as_bool()) {
                    return Err("stale_target".into());
                }
                let p = live
                    .GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                    .map_err(|_| "bad_command: element takes no text")?;
                if p.CurrentIsReadOnly().map(|b| b.as_bool()).unwrap_or(true) {
                    return Err("bad_command: the field is read-only".into());
                }
                e.patterns.value = true;
                Some(p)
            }
        } else {
            None
        };
        // SAFETY: this is the same checked ValuePattern used for SetValue.
        let current = value
            .as_ref()
            .and_then(|p| unsafe { p.CurrentValue() }.ok())
            .map(|v| v.to_string());
        // An append must never replace a concurrent edit or use a clipped prefix.
        if self.pin.is_some() && value.is_some() && found.value.as_deref() != current.as_deref() {
            return Err("stale_target".into());
        }
        let act = uia::plan_act(&e, action, current.as_deref(), self.background)?;
        before_action()?;
        if self.pin.is_some()
            && self.background
            && matches!(action, AxAction::Press)
            && (found.class_name.eq_ignore_ascii_case("Button") && found.native_window != 0
                || found.native_window != 0
                    && probe::class_name(probe::hwnd(found.native_window)).eq_ignore_ascii_case("Button"))
        {
            if !matches!(act, UiaAct::Invoke | UiaAct::DefaultAction) {
                return Err("unsupported_background_button".into());
            }
            notify_push_button(found, *top, rect, before_action)?;
            if let Some(guard) = &guard {
                super::input::check_background(guard)?;
            }
            return Ok("ax-button-notify");
        }
        // A provider lookup may block. Repeat the check immediately before
        // calling the returned pattern to avoid acting after a focus change.
        macro_rules! invoke {
            ($pattern:ty, $id:expr, $method:ident) => {{
                let pattern = live.GetCurrentPatternAs::<$pattern>($id).map_err(err("act"))?;
                before_action()?;
                pattern.$method()
            }};
        }
        // SAFETY: pattern calls on a live element of the bound target.
        let result = unsafe {
            match &act {
                UiaAct::Invoke => invoke!(IUIAutomationInvokePattern, UIA_InvokePatternId, Invoke),
                UiaAct::Toggle => invoke!(IUIAutomationTogglePattern, UIA_TogglePatternId, Toggle),
                UiaAct::Select => invoke!(IUIAutomationSelectionItemPattern, UIA_SelectionItemPatternId, Select),
                UiaAct::Expand => invoke!(IUIAutomationExpandCollapsePattern, UIA_ExpandCollapsePatternId, Expand),
                UiaAct::DefaultAction => invoke!(
                    IUIAutomationLegacyIAccessiblePattern,
                    UIA_LegacyIAccessiblePatternId,
                    DoDefaultAction
                ),
                UiaAct::Focus => live.SetFocus(),
                UiaAct::SetValue(v) => {
                    let field = value.as_ref().ok_or("stale_target")?;
                    if self.pin.is_some() {
                        if !field.CurrentIsReadOnly().is_ok_and(|b| !b.as_bool())
                            || !live.CurrentIsPassword().is_ok_and(|b| !b.as_bool())
                            || field.CurrentValue().ok().map(|s| s.to_string()) != current
                        {
                            return Err("stale_target".into());
                        }
                        before_action()?;
                    }
                    field.SetValue(&BSTR::from(v.as_str()))
                }
            }
        };
        if let Some(guard) = &guard {
            super::input::check_background(guard)?;
        }
        result.map_err(err("act"))?;
        // A provider can report success when the field did not take focus.
        // Do not let a queued type reach a different control.
        if matches!(act, UiaAct::Focus) && !unsafe { live.CurrentHasKeyboardFocus() }.is_ok_and(|value| value.as_bool())
        {
            return Err(freefall_client_core::backend::INPUT_INTERRUPTED.into());
        }
        Ok(act.via())
    }
}
