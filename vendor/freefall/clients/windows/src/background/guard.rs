//! Windows Background guards (#2234, PR #2384). No operating system calls.
//! A release is paired with the specific HWND that accepted its down.
use super::*;
use crate::winlist;
use freefall_client_core::privacy::TargetBinding;

const TERMINALS: &[&str] = &[
    "WindowsTerminal",
    "conhost",
    "cmd",
    "powershell",
    "pwsh",
    "OpenConsole",
    "alacritty",
    "wezterm-gui",
    "mintty",
    "kitty",
];

/// Do not even query the image by default. When guard policy is enabled
/// an unidentified target must pass the same checks as a terminal.
pub fn applies(terminals: Option<&str>, apps: Option<&str>, image: impl FnOnce() -> Option<String>) -> bool {
    let terminals =
        terminals.is_some_and(|s| matches!(s.trim().to_ascii_lowercase().as_str(), "1" | "yes" | "true" | "on"));
    let mut extra = apps
        .unwrap_or_default()
        .split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .peekable();
    if !terminals && extra.peek().is_none() {
        return false;
    }
    let Some(path) = image().filter(|s| !s.is_empty()) else {
        return true;
    };
    let path = path.to_ascii_lowercase();
    (terminals && TERMINALS.iter().any(|name| winlist::exe_matches(&path, name)))
        || extra.any(|name| winlist::exe_matches(&path, &name.to_ascii_lowercase()))
}

pub fn require_front(
    target: TargetBinding,
    foreground: Option<TargetBinding>,
    visible: bool,
    recipient_inside: bool,
) -> Result<(), String> {
    if foreground != Some(target) || !visible || !recipient_inside {
        return Err("off_target_window: bring the guarded window to the front and keep it visible".into());
    }
    Ok(())
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Post {
    pub window: isize,
    pub message: u32,
    pub wparam: usize,
    pub lparam: isize,
}

impl Post {
    fn release(self) -> Option<Self> {
        let (message, wparam, lparam) = match self.message {
            WM_KEYDOWN => (
                WM_KEYUP,
                self.wparam,
                (self.lparam as u32 | 0xC000_0000) as i32 as isize,
            ),
            WM_LBUTTONDOWN => (WM_LBUTTONUP, self.wparam & !MK_LBUTTON, self.lparam),
            WM_RBUTTONDOWN => (WM_RBUTTONUP, self.wparam & !MK_RBUTTON, self.lparam),
            WM_MBUTTONDOWN => (WM_MBUTTONUP, self.wparam & !MK_MBUTTON, self.lparam),
            _ => return None,
        };
        Some(Self {
            window: self.window,
            message,
            wparam,
            lparam,
        })
    }

    fn is_up(self) -> bool {
        matches!(self.message, WM_KEYUP | WM_LBUTTONUP | WM_RBUTTONUP | WM_MBUTTONUP)
    }

    fn matches(self, other: Self) -> bool {
        self.message == other.message && (self.message != WM_KEYUP || self.wparam == other.wparam)
    }
}

/// Validate paired events before the first post. Background messages cannot
/// keep a key down between commands. Split holds belong to Drive mode.
fn paired(messages: &[Msg]) -> bool {
    let mut pending = Vec::new();
    for message in messages {
        let (message, wparam) = match *message {
            Msg::Mouse { msg, wparam, .. } => (msg, wparam),
            Msg::Key { msg, vk } => (msg, vk as usize),
            _ => continue,
        };
        let post = Post {
            window: 0,
            message,
            wparam,
            lparam: 0,
        };
        if let Some(up) = post.release() {
            if pending.iter().any(|p| up.matches(*p)) {
                return false;
            }
            pending.push(up);
        } else if post.is_up() {
            let Some(i) = pending.iter().position(|p| post.matches(*p)) else {
                return false;
            };
            pending.remove(i);
        }
    }
    pending.is_empty()
}

/// The callback rechecks ownership even on cleanup. On failure it may only
/// release inputs posted by this line and only at their original recipients.
/// Do not redirect a release to another control or replay a failed down.
pub fn deliver(
    messages: Vec<Msg>,
    mut prepare: impl FnMut(Msg) -> Result<Option<Post>, String>,
    mut send: impl FnMut(Post, bool) -> Result<(), String>,
) -> Result<(), String> {
    if !paired(&messages) {
        return Err("bad_command: background button and key presses must be paired within one command".into());
    }
    let mut pending: Vec<Post> = Vec::new();
    let result = messages.into_iter().try_for_each(|message| {
        let Some(post) = prepare(message)? else { return Ok(()) };
        let index = if post.is_up() {
            Some(
                pending
                    .iter()
                    .position(|p| p.window == post.window && p.matches(post))
                    .ok_or("off_target_window")?,
            )
        } else {
            None
        };
        send(post, false)?;
        if let Some(i) = index {
            pending.remove(i);
        } else if let Some(up) = post.release() {
            pending.push(up);
        }
        Ok(())
    });
    if pending.is_empty() {
        return result;
    }
    let mut error = result.err().unwrap_or_else(|| "input_interrupted".into());
    let mut blocked = false;
    for release in pending.into_iter().rev() {
        blocked |= send(release, true).is_err();
    }
    if blocked {
        error.push_str("; a posted release could not be verified");
    }
    Err(error)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn disabled_policy_skips_the_image_even_on_empty_lists() {
        for off in [None, Some("false"), Some("0"), Some("off")] {
            assert!(!applies(off, Some(" , "), || panic!("unexpected image read")));
        }
    }

    #[test]
    fn guard_targets_terminals_and_explicit_names_even_with_mixed_case_extensions() {
        for on in ["1", "yes", "on", " TrUE "] {
            for terminal in TERMINALS {
                assert!(applies(Some(on), None, || Some(format!(r"C:\app\{terminal}.ExE"))));
            }
            assert!(!applies(Some(on), None, || Some(r"C:\app\mycmd.exe".into())));
        }
        let applies_to = |s: Option<&str>| applies(None, Some(" Other , demo.Exe, "), || s.map(String::from));
        assert!(applies_to(Some(r"C:\app\DEMO.exe")));
        assert!(applies_to(Some("other")));
        assert!(!applies_to(Some("otherdemo.exe")));
        assert!(applies_to(None));
        assert!(applies_to(Some("")));
    }

    #[test]
    fn guarded_window_itself_must_be_visible_current_and_contain_the_recipient() {
        let target = TargetBinding { pid: 7, start_time: 30 };
        let reused = TargetBinding { pid: 7, start_time: 40 };
        let other = TargetBinding { pid: 8, start_time: 30 };
        assert!(require_front(target, Some(target), true, true).is_ok());
        for (window, visible, inside) in [
            (None, true, true),
            (Some(reused), true, true),
            (Some(other), true, true),
            (Some(target), false, true),
            (Some(target), true, false),
        ] {
            assert!(
                require_front(target, window, visible, inside)
                    .unwrap_err()
                    .starts_with("off_target_window")
            );
        }
    }

    fn key(msg: u32) -> Msg {
        Msg::Key { msg, vk: 0x25 }
    }
    fn button(msg: u32) -> Msg {
        Msg::Mouse {
            msg,
            x: 15.0,
            y: 20.0,
            wparam: if msg == WM_LBUTTONDOWN { MK_LBUTTON } else { 0 },
        }
    }
    fn prepare(msg: Msg) -> Result<Option<Post>, String> {
        Ok(Some(match msg {
            Msg::Key { msg, vk } => Post {
                window: 12,
                message: msg,
                wparam: vk as usize,
                lparam: key_lparam(msg, 0x4B, true),
            },
            Msg::Mouse { msg, x, y, wparam } => Post {
                window: 23,
                message: msg,
                wparam,
                lparam: point_lparam(x as i32, y as i32),
            },
            _ => panic!("a later action ran"),
        }))
    }
    fn paired_line() -> Vec<Msg> {
        vec![
            key(WM_KEYDOWN),
            button(WM_LBUTTONDOWN),
            button(WM_LBUTTONUP),
            key(WM_KEYUP),
        ]
    }
    #[test]
    fn transitions_release_only_successful_downs_in_reverse_order_and_end_the_batch() {
        for stop_at in 0..4 {
            let mut attempts = 0;
            let mut posted = Vec::new();
            let mut releases = Vec::new();
            let mut line = paired_line();
            line.push(Msg::Char { unit: 97 });
            let err = deliver(line, prepare, |p, cleanup| {
                if cleanup {
                    releases.push(p);
                } else {
                    attempts += 1;
                    if attempts > stop_at {
                        return Err("interrupted".to_owned());
                    }
                    posted.push(p);
                }
                Ok(())
            })
            .unwrap_err();
            assert_eq!(err, "interrupted");
            assert_eq!(attempts, stop_at + 1);
            let mouse = prepare(button(WM_LBUTTONUP)).unwrap().unwrap();
            let key = prepare(key(WM_KEYUP)).unwrap().unwrap();
            let expected = match stop_at {
                0 => vec![],
                1 | 3 => vec![key],
                2 => vec![mouse, key],
                _ => unreachable!(),
            };
            assert_eq!(releases, expected);
            assert_eq!(posted.len(), stop_at);
        }
    }

    #[test]
    fn a_moved_or_covered_drop_does_not_redirect_a_release() {
        for covered in [true, false] {
            let mut posted = Vec::new();
            let err = deliver(
                vec![button(WM_LBUTTONDOWN), button(WM_LBUTTONUP)],
                |msg| {
                    let mut p = prepare(msg)?.unwrap();
                    if p.message == WM_LBUTTONUP {
                        if covered {
                            return Err("off_target_window".into());
                        }
                        p.window = 88;
                    }
                    Ok(Some(p))
                },
                |p, cleanup| {
                    posted.push((p.window, p.message, cleanup));
                    Ok(())
                },
            )
            .unwrap_err();
            assert_eq!(err, "off_target_window");
            assert_eq!(posted, [(23, WM_LBUTTONDOWN, false), (23, WM_LBUTTONUP, true)]);
        }
    }
    #[test]
    fn a_stale_release_is_reported_without_abandoning_the_other_inputs() {
        let mut released = Vec::new();
        let err = deliver(paired_line(), prepare, |p, cleanup| {
            if cleanup {
                released.push(p.window);
                if p.window == 23 {
                    return Err("stale_target".into());
                }
            } else if p.message == WM_LBUTTONUP {
                return Err("escape_stop".into());
            }
            Ok(())
        })
        .unwrap_err();
        assert!(err.starts_with("escape_stop"));
        assert!(err.contains("release"));
        assert_eq!(released, [23, 12]);
    }

    #[test]
    fn paired_input_needs_no_cleanup_and_split_holds_are_never_posted() {
        let mut count = 0;
        deliver(paired_line(), prepare, |_, cleanup| {
            assert!(!cleanup);
            count += 1;
            Ok(())
        })
        .unwrap();
        assert_eq!(count, 4);
        for line in [
            vec![key(WM_KEYDOWN)],
            vec![key(WM_KEYUP)],
            vec![button(WM_LBUTTONDOWN)],
            vec![key(WM_KEYDOWN), key(WM_KEYDOWN), key(WM_KEYUP)],
        ] {
            let err = deliver(
                line,
                |_| panic!("unexpected preparation"),
                |_, _| panic!("unexpected post"),
            )
            .unwrap_err();
            assert!(err.starts_with("bad_command"));
        }
        for (down, up, mask) in [
            (WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON),
            (WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON),
            (WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON),
        ] {
            let post = Post {
                window: 40,
                message: down,
                wparam: mask,
                lparam: 0x10002,
            };
            assert_eq!(
                post.release(),
                Some(Post {
                    message: up,
                    wparam: 0,
                    ..post
                })
            );
        }
    }
}
