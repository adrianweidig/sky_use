//! Background mode for raw lines (click X Y, type, press): window messages
//! posted to the bound target only, pure. The user's pointer never moves and
//! nothing goes to the foreground app: each message is posted to a window
//! the real backend has checked belongs to the target instance (the window
//! under the point for mouse messages, the target's focused window for keys).
//!
//! Element lines (press #N, type #N, focus #N) do not come here: they go
//! through UI Automation patterns ([`crate::uia`]), which is the preferred
//! path. Posted messages do not change the keyboard state, so shortcuts with
//! modifiers (ctrl+s) are refused here: they need drive mode.

use freefall_client_core::lines::Button;
use freefall_client_core::plan::PlannedEvent;

use crate::keys::{self, Vk};

#[cfg(any(windows, test))]
pub(crate) mod guard;

pub const WM_KEYDOWN: u32 = 0x0100;
pub const WM_KEYUP: u32 = 0x0101;
pub const WM_CHAR: u32 = 0x0102;

/// Keep the decision independent of any window text or a running desktop.
/// A blind fallback to the main HWND often loses WM_CHAR (#1966, #2404).
#[cfg(any(windows, test))]
pub(crate) mod recipient {
    use super::PlannedEvent;
    use freefall_client_core::privacy::TargetBinding;

    const ES_PASSWORD: u32 = 0x0020;
    const ES_READONLY: u32 = 0x0800;
    const ES_MULTILINE: u32 = 0x0004;
    pub const MISSING: &str = "background_no_text_target: choose a visible editable field in the private window first";
    pub const AMBIGUOUS: &str = "background_ambiguous_target: choose one editable field before typing";
    #[cfg(windows)]
    pub const PROTECTED: &str = "background_protected_target: cannot verify a non-password editor";

    /// Only a complete click line (or a double click) selects an editor.
    /// In particular, never infer keyboard intent from the start of a drag.
    pub fn click_batch(events: &[PlannedEvent]) -> bool {
        use PlannedEvent::{MouseDown, MouseMove, MouseUp};
        let [MouseMove { .. }, pairs @ ..] = events else {
            return false;
        };
        let Some(MouseDown { button }) = pairs.first() else {
            return false;
        };
        pairs
            .chunks(2)
            .all(|pair| matches!(pair, [MouseDown { button: d }, MouseUp { button: u }] if d == button && u == button))
    }

    pub fn bound_click(clicked: Option<(TargetBinding, isize)>, target: TargetBinding) -> Option<isize> {
        clicked.filter(|(owner, _)| *owner == target).map(|(_, h)| h)
    }

    /// Count only literal text, including split Unicode chunks. A tab or
    /// return can change the recipient, so that batch cannot prove insertion.
    pub fn insertion_units(events: &[PlannedEvent]) -> Option<usize> {
        let mut units = 0usize;
        for event in events {
            match event {
                PlannedEvent::Unicode { text } if !text.chars().any(char::is_control) => {
                    units = units.checked_add(text.encode_utf16().count())?;
                }
                PlannedEvent::Sleep { .. } => {}
                _ => return None,
            }
        }
        (units > 0).then_some(units)
    }

    pub fn edit_class(name: &str) -> bool {
        [
            "Edit",
            "RichEdit",
            "RichEdit20A",
            "RichEdit20W",
            "RichEdit50A",
            "RichEdit50W",
            "RichEditD2D",
            "RichEditD2DPT",
        ]
        .iter()
        .any(|class| name.eq_ignore_ascii_case(class))
    }

    /// Only known Win32 edit classes have these style bits. Zero is also
    /// the result when Windows cannot read the style.
    pub fn writable(style: u32) -> bool {
        style != 0 && style & (ES_PASSWORD | ES_READONLY) == 0
    }

    /// Return or Space can activate a default button. An active top-level
    /// window alone does not establish which control would receive them.
    pub fn check_key(vk: u16, [focus, caret, _]: [isize; 3]) -> Result<(), &'static str> {
        if matches!(vk, 0x0d | 0x20) && focus == 0 && caret == 0 {
            return Err("background_no_key_target: identify the focused control before pressing Return or Space");
        }
        Ok(())
    }

    /// A focused control or actual caret wins. A frame with neither gives
    /// no evidence for typing into it. Reject conflicting recipients.
    pub fn directed(top: isize, focus: isize, caret: isize) -> Result<Option<isize>, &'static str> {
        match (focus, caret) {
            (f, c) if c == top && (f == 0 || f == top) => Ok(None),
            (f, c) if c != 0 && (f == 0 || f == c || f == top) => Ok(Some(c)),
            (_, c) if c != 0 => Err(AMBIGUOUS),
            (f, _) if f == 0 || f == top => Ok(None),
            (f, _) => Ok(Some(f)),
        }
    }

    /// Validate the same scope again after UIA returns. If the editor was
    /// reparented, the original click cannot authorize this field anymore.
    pub fn in_scope(clicked: Option<isize>, field: isize, under: impl Fn(isize, isize) -> bool) -> bool {
        clicked.is_none_or(|last| last == field || under(last, field))
    }

    /// Only for a single visible target window without a caret or focused
    /// control. Each candidate is a visible Win32 edit (HWND, style). Never
    /// jump from an earlier click to another field, or assume a search or
    /// address bar is a document. The caller checks ownership and enabled
    /// status again before posting any character.
    pub fn single_edit(
        visible: impl Iterator<Item = (isize, u32)>,
        clicked: Option<isize>,
        simple_text: bool,
        under: impl Fn(isize, isize) -> bool,
    ) -> Result<isize, &'static str> {
        let mut scoped = visible.filter(|(h, style)| {
            // A read-only status display is not a second destination.
            // Keep protected or unknown fields ambiguous, and never skip
            // past the field a user explicitly clicked.
            let display_only = style & ES_READONLY != 0 && style & ES_PASSWORD == 0;
            (clicked.is_some() || !display_only) && in_scope(clicked, *h, &under)
        });
        let (window, style) = scoped
            .next()
            .ok_or(if clicked.is_some() { AMBIGUOUS } else { MISSING })?;
        if scoped.next().is_some() {
            return Err(AMBIGUOUS);
        }
        if !simple_text || !writable(style) || (style & ES_MULTILINE == 0 && clicked.is_none()) {
            return Err(MISSING);
        }
        Ok(window)
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use freefall_client_core::lines::Button;

        #[test]
        fn a_drag_or_another_process_instance_cannot_select_an_editor() {
            use PlannedEvent::{MouseDown, MouseMove, MouseUp};
            let point = MouseMove { x: 8.0, y: 1.0 };
            let down = MouseDown { button: Button::Left };
            let up = MouseUp { button: Button::Left };
            assert!(click_batch(&[point.clone(), down.clone(), up.clone()]));
            assert!(click_batch(&[
                point.clone(),
                down.clone(),
                up.clone(),
                down.clone(),
                up.clone()
            ]));
            assert!(!click_batch(&[point.clone(), down.clone()]));
            assert!(!click_batch(&[
                point.clone(),
                down.clone(),
                MouseUp { button: Button::Right }
            ]));
            assert!(!click_batch(&[point.clone(), down, point, up]));
            let target = TargetBinding { pid: 3, start_time: 42 };
            let last = Some((target, 7));
            assert_eq!(bound_click(last, target), Some(7));
            assert_eq!(
                bound_click(
                    last,
                    TargetBinding {
                        start_time: 43,
                        ..target
                    }
                ),
                None
            );
            assert_eq!(bound_click(last, TargetBinding { pid: 4, ..target }), None);
        }

        #[test]
        fn only_literal_batches_have_an_expected_utf16_insertion_length() {
            let chunk = |s: &str| PlannedEvent::Unicode { text: s.into() };
            let split = [chunk("A"), PlannedEvent::Sleep { ms: 1 }, chunk("🥝")];
            assert_eq!(insertion_units(&split), Some(3));
            assert_eq!(insertion_units(&[chunk("x"), chunk("\t")]), None);
            assert_eq!(
                insertion_units(&[chunk("x"), PlannedEvent::MouseMove { x: 0.0, y: 0.0 }]),
                None
            );
            assert_eq!(insertion_units(&[chunk("")]), None);
        }

        #[test]
        fn one_clicked_editor_or_wrapper_never_selects_an_unrelated_field() {
            let fields = [(4, 1), (6, ES_MULTILINE), (8, ES_PASSWORD)];
            let choose = |last| {
                single_edit(fields.into_iter(), last, true, |parent, h| {
                    matches!((parent, h), (5, 6) | (9, 4) | (9, 6) | (10, 8))
                })
            };
            assert_eq!(choose(None), Err(AMBIGUOUS));
            assert_eq!(choose(Some(4)), Ok(4));
            assert_eq!(choose(Some(5)), Ok(6));
            assert_eq!(choose(Some(8)), Err(MISSING));
            assert_eq!(choose(Some(9)), Err(AMBIGUOUS));
            assert_eq!(choose(Some(10)), Err(MISSING));
            assert_eq!(choose(Some(999)), Err(AMBIGUOUS));
        }

        #[test]
        fn directed_recipient_rejects_conflicting_caret_and_focus() {
            assert_eq!(directed(1, 0, 0), Ok(None));
            assert_eq!(directed(1, 1, 0), Ok(None));
            assert_eq!(directed(1, 0, 1), Ok(None));
            assert_eq!(directed(1, 1, 1), Ok(None));
            assert_eq!(directed(1, 1, 2), Ok(Some(2)));
            assert_eq!(directed(1, 2, 0), Ok(Some(2)));
            assert_eq!(directed(1, 2, 3), Err(AMBIGUOUS));
        }

        #[test]
        fn a_reparented_field_is_no_longer_inside_the_clicked_wrapper() {
            let scope = Some(5);
            assert!(in_scope(scope, 6, |a, b| (a, b) == (5, 6)));
            assert!(!in_scope(scope, 6, |a, b| (a, b) == (7, 6)));
            assert!(in_scope(Some(6), 6, |_, _| unreachable!()));
        }

        #[test]
        fn a_key_that_can_submit_a_form_requires_a_known_control() {
            for key in [0x0d, 0x20] {
                assert!(check_key(key, [0, 0, 1]).is_err());
                assert!(check_key(key, [2, 0, 1]).is_ok());
                assert!(check_key(key, [0, 2, 1]).is_ok());
            }
            assert!(check_key(0x1b, [0, 0, 1]).is_ok());
        }

        #[test]
        fn only_a_single_writable_document_or_clicked_field_is_eligible() {
            let single_edit = |items: &[(isize, u32)], clicked, simple| {
                super::single_edit(items.iter().copied(), clicked, simple, |_, _| false)
            };
            assert!(edit_class("RICHEDIT50W") && edit_class("RichEditD2DPT"));
            assert!(!edit_class("NotepadTextBox") && !edit_class("EditContainer"));
            let doc = (4, ES_MULTILINE);
            assert_eq!(single_edit(&[doc], None, true), Ok(4));
            assert_eq!(single_edit(&[doc, (7, ES_READONLY)], None, true), Ok(4));
            assert_eq!(single_edit(&[doc, (7, ES_READONLY)], Some(7), true), Err(MISSING));
            assert_eq!(
                single_edit(&[doc, (7, ES_READONLY | ES_PASSWORD)], None, true),
                Err(AMBIGUOUS)
            );
            assert_eq!(single_edit(&[(4, 1)], None, true), Err(MISSING));
            assert_eq!(single_edit(&[(4, 1)], Some(4), true), Ok(4));
            assert_eq!(single_edit(&[doc], Some(5), true), Err(AMBIGUOUS));
            assert_eq!(single_edit(&[doc], Some(4), false), Err(MISSING));
            assert_eq!(single_edit(&[doc, (5, ES_PASSWORD)], None, true), Err(AMBIGUOUS));
            for style in [0, ES_MULTILINE | ES_PASSWORD, ES_MULTILINE | ES_READONLY] {
                assert_eq!(single_edit(&[(4, style)], Some(4), true), Err(MISSING));
            }
        }
    }
}

pub const WM_LBUTTONDOWN: u32 = 0x0201;
pub const WM_LBUTTONUP: u32 = 0x0202;
pub const WM_RBUTTONDOWN: u32 = 0x0204;
pub const WM_RBUTTONUP: u32 = 0x0205;
pub const WM_MBUTTONDOWN: u32 = 0x0207;
pub const WM_MBUTTONUP: u32 = 0x0208;
pub const WM_MOUSEWHEEL: u32 = 0x020A;
pub const WM_MOUSEHWHEEL: u32 = 0x020E;
pub const MK_LBUTTON: usize = 0x0001;
pub const MK_RBUTTON: usize = 0x0002;
pub const MK_MBUTTON: usize = 0x0010;

/// One message to post. Mouse messages carry the global point; the backend
/// finds the window under it, checks its owner and converts to client
/// coordinates (wheel messages keep screen coordinates, as Windows does).
#[derive(Debug, Clone, PartialEq)]
pub enum Msg {
    Mouse { msg: u32, x: f64, y: f64, wparam: usize },
    Wheel { msg: u32, x: f64, y: f64, delta: i16 },
    Key { msg: u32, vk: u16 },
    Char { unit: u16 },
    Sleep { ms: u64 },
}

fn button_msgs(b: Button) -> (u32, u32, usize) {
    match b {
        Button::Left => (WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON),
        Button::Right => (WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON),
        Button::Middle => (WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON),
    }
}

const MODIFIER_NAMES: [&str; 12] = [
    "cmd",
    "win",
    "rightcmd",
    "shift",
    "rightshift",
    "control",
    "ctrl",
    "rightcontrol",
    "option",
    "alt",
    "rightoption",
    "fn",
];

/// The messages for planned events. Mouse events need a point first (every
/// planned click starts with a move); modifier keys are refused.
pub fn messages(events: &[PlannedEvent]) -> Result<Vec<Msg>, String> {
    let mut out = Vec::new();
    let mut at: Option<(f64, f64)> = None;
    let mut buttons = 0usize;
    for e in events {
        match e {
            PlannedEvent::MouseMove { x, y } => at = Some((*x, *y)),
            PlannedEvent::MouseDown { button } | PlannedEvent::MouseUp { button } => {
                let (x, y) = at.ok_or("bad_command: no point for the click")?;
                let (down, up, mk) = button_msgs(*button);
                let msg = if matches!(e, PlannedEvent::MouseDown { .. }) {
                    buttons |= mk;
                    down
                } else {
                    buttons &= !mk;
                    up
                };
                out.push(Msg::Mouse {
                    msg,
                    x,
                    y,
                    wparam: buttons,
                });
            }
            PlannedEvent::Scroll { dx, dy } => {
                let (x, y) = at.ok_or("bad_command: no point for the scroll")?;
                // Same units and signs as drive mode's SendInput records (keys::records).
                let (Some(up), Some(left)) = (keys::wheel_units(*dy), keys::wheel_units(*dx)) else {
                    return Err("scroll distance exceeds the Windows wheel range".into());
                };
                // i16::MIN has no positive twin: refused like any distance out of range.
                let right = left
                    .checked_neg()
                    .ok_or("scroll distance exceeds the Windows wheel range")?;
                for (msg, delta) in [(WM_MOUSEWHEEL, up), (WM_MOUSEHWHEEL, right)] {
                    if delta != 0 {
                        out.push(Msg::Wheel { msg, x, y, delta });
                    }
                }
            }
            PlannedEvent::KeyDown { key } | PlannedEvent::KeyUp { key } => {
                if MODIFIER_NAMES.contains(&key.to_ascii_lowercase().as_str()) {
                    return Err("bad_command: shortcuts with modifiers need drive mode on Windows".into());
                }
                let vk = match keys::virtual_key(key)? {
                    Vk::Code(vk) => vk,
                    Vk::NeedsLayout(c) => {
                        // A punctuation key in background: its character, typed.
                        if matches!(e, PlannedEvent::KeyDown { .. }) {
                            out.extend(
                                keys::utf16_units(&c.to_string())
                                    .into_iter()
                                    .map(|unit| Msg::Char { unit }),
                            );
                        }
                        continue;
                    }
                };
                let msg = if matches!(e, PlannedEvent::KeyDown { .. }) {
                    WM_KEYDOWN
                } else {
                    WM_KEYUP
                };
                out.push(Msg::Key { msg, vk });
            }
            PlannedEvent::Unicode { text } => {
                for piece in keys::typed(text) {
                    match piece {
                        keys::Typed::Key(vk) => {
                            out.push(Msg::Key { msg: WM_KEYDOWN, vk });
                            out.push(Msg::Key { msg: WM_KEYUP, vk });
                        }
                        keys::Typed::Unit(unit) => out.push(Msg::Char { unit }),
                    }
                }
            }
            PlannedEvent::Sleep { ms } => out.push(Msg::Sleep { ms: *ms }),
        }
    }
    Ok(out)
}

/// lParam of a WM_KEYDOWN or WM_KEYUP: repeat count 1, the scan code, and
/// for key up the previous-state and transition bits.
pub fn key_lparam(msg: u32, scan: u32, extended: bool) -> isize {
    let mut l = 1u32 | ((scan & 0xFF) << 16);
    if extended {
        l |= 1 << 24;
    }
    if msg == WM_KEYUP {
        l |= (1 << 30) | (1 << 31);
    }
    l as i32 as isize
}

/// lParam with a point: x in the low word, y in the high word, both signed.
pub fn point_lparam(x: i32, y: i32) -> isize {
    (((y as u16 as u32) << 16) | (x as u16 as u32)) as i32 as isize
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_click_is_down_and_up_at_the_planned_point() {
        let ev = [
            PlannedEvent::MouseMove { x: 120.5, y: 40.5 },
            PlannedEvent::MouseDown { button: Button::Left },
            PlannedEvent::MouseUp { button: Button::Left },
        ];
        assert_eq!(
            messages(&ev).unwrap(),
            vec![
                Msg::Mouse {
                    msg: WM_LBUTTONDOWN,
                    x: 120.5,
                    y: 40.5,
                    wparam: MK_LBUTTON
                },
                Msg::Mouse {
                    msg: WM_LBUTTONUP,
                    x: 120.5,
                    y: 40.5,
                    wparam: 0
                },
            ]
        );
        assert!(
            messages(&[PlannedEvent::MouseDown { button: Button::Left }]).is_err(),
            "no point"
        );
    }

    #[test]
    fn text_is_chars_and_named_keys_are_key_messages() {
        let ev = [
            PlannedEvent::Unicode { text: "é😀".into() },
            PlannedEvent::KeyDown { key: "return".into() },
            PlannedEvent::KeyUp { key: "return".into() },
            PlannedEvent::KeyDown { key: ";".into() },
            PlannedEvent::KeyUp { key: ";".into() },
        ];
        let m = messages(&ev).unwrap();
        assert_eq!(m.len(), 3 + 2 + 1);
        assert_eq!(
            m[3],
            Msg::Key {
                msg: WM_KEYDOWN,
                vk: 0x0D
            }
        );
        assert_eq!(m[5], Msg::Char { unit: ';' as u16 });
    }

    #[test]
    fn modifier_shortcuts_are_refused_in_background() {
        let ev = [
            PlannedEvent::KeyDown { key: "control".into() },
            PlannedEvent::KeyDown { key: "s".into() },
        ];
        assert!(messages(&ev).unwrap_err().contains("drive mode"));
    }

    /// A modifier is a modifier under every name the brain accepts for it: a
    /// shortcut is refused in background, never typed as its symbol plus a key.
    #[test]
    fn a_modifier_by_another_name_is_still_refused_in_background() {
        use freefall_client_core::lines::parse;
        use freefall_client_core::plan::{Mapping, plan};

        let map = Mapping {
            region: [0.0, 0.0, 100.0, 100.0],
            frame: [100, 100],
        };
        for line in [
            "press ⌘+a",
            "press ⌃+a",
            "press ⌥+a",
            "press ⇧+a",
            "press command+a",
            "press meta+a",
            "press super+a",
            "press ctl+a",
            "press opt+a",
            "press rightctrl+a",
            "press rightalt+a",
            "press rightwin+a",
        ] {
            let events = plan(&parse(line).unwrap(), &map).unwrap();
            let refused = messages(&events).expect_err(line);
            assert!(refused.contains("modifiers need drive mode"), "{line}: {refused}");
        }
        // A plain key by another name is a key message, as under its own name.
        let events = plan(&parse("press pgdn").unwrap(), &map).unwrap();
        let key = |msg| Msg::Key { msg, vk: 0x22 };
        assert_eq!(messages(&events), Ok(vec![key(WM_KEYDOWN), key(WM_KEYUP)]));
        // A name the brain does not accept is still refused, never typed.
        for line in ["press nope", "press fn", "press pgdown"] {
            let events = plan(&parse(line).unwrap(), &map).unwrap();
            assert!(messages(&events).is_err(), "{line}");
        }
    }

    #[test]
    fn wheel_deltas_match_drive_mode() {
        let ev = [
            PlannedEvent::MouseMove { x: 1.0, y: 2.0 },
            PlannedEvent::Scroll { dx: -1, dy: -2 },
        ];
        // Lines, positive up and left: 2 lines down, 1 line right.
        assert_eq!(
            messages(&ev).unwrap(),
            vec![
                Msg::Wheel {
                    msg: WM_MOUSEWHEEL,
                    x: 1.0,
                    y: 2.0,
                    delta: -80
                },
                Msg::Wheel {
                    msg: WM_MOUSEHWHEEL,
                    x: 1.0,
                    y: 2.0,
                    delta: 40
                },
            ]
        );
        // The same numbers drive mode sends through SendInput.
        let drive = keys::records(&ev, [0, 0, 100, 100]).unwrap();
        assert_eq!(
            drive[1],
            keys::Record::Mouse {
                dx: 0,
                dy: 0,
                data: -80,
                flags: keys::MOUSEEVENTF_WHEEL
            }
        );
        assert_eq!(
            drive[2],
            keys::Record::Mouse {
                dx: 0,
                dy: 0,
                data: 40,
                flags: keys::MOUSEEVENTF_HWHEEL
            }
        );
    }

    #[test]
    fn lparams_pack_like_win32() {
        assert_eq!(point_lparam(10, 20), 0x0014_000A);
        assert_eq!(point_lparam(-1, 0), 0x0000_FFFF);
        assert_eq!(key_lparam(WM_KEYDOWN, 0x1C, false), 0x001C_0001);
        assert_eq!(key_lparam(WM_KEYUP, 0x1C, false) as u32, 0xC01C_0001);
    }

    #[test]
    fn unicode_newlines_and_tabs_emit_key_messages() {
        let got = messages(&[PlannedEvent::Unicode {
            text: "a\r\nb\tc".into(),
        }])
        .unwrap();
        let key = |msg, vk| Msg::Key { msg, vk };
        assert_eq!(
            got,
            vec![
                Msg::Char { unit: b'a' as u16 },
                key(WM_KEYDOWN, keys::VK_RETURN),
                key(WM_KEYUP, keys::VK_RETURN),
                Msg::Char { unit: b'b' as u16 },
                key(WM_KEYDOWN, keys::VK_TAB),
                key(WM_KEYUP, keys::VK_TAB),
                Msg::Char { unit: b'c' as u16 },
            ]
        );
    }
}
