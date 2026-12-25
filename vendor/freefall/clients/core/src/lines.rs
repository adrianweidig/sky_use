//! The command lines the brain sends in `computer.commands`, the same grammar
//! as the Python and Swift parsers:
//!
//! ```text
//! move X Y            click X Y [left|right|middle] [xN]    double X Y
//! drag X1 Y1 X2 Y2    scroll X Y DX DY                       type "text"
//! press KEY[+KEY]     hold KEY | release KEY                 wait MS
//! press #N            type #N "text"                         focus #N
//! open "App or folder"
//! inspect/say/done/note/task/point ...   (no input: acknowledged as noop)
//! ```
//!
//! The brain strips bullets, backticks and `click(...)` brackets, then sends
//! most lines as the model wrote them: `hotkey ctrl+t`, `click 10, 20` and
//! `type hello` arrive like that and must mean here what the brain checked.
//! That holds for key names too: `press pgdn` is `press pagedown`
//! (the shared key aliases). Element lines always arrive in the form above.
//!
//! TODO(draw): drawing on screen (box, circle, arrow, step, label, card, pen,
//! marker, erase, clear, answer; `x-draw` in protocol/freefall-protocol.v1.json
//! and docs/draw.md) is not implemented on Windows and Linux yet. These clients
//! do not send the `draw` capability, so the brain sends them only `point` and
//! the v1 ink lines; an overlay per display, the checks and `draw.event` come later.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Button {
    Left,
    Right,
    Middle,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Line {
    Move {
        x: i64,
        y: i64,
    },
    Click {
        x: i64,
        y: i64,
        button: Button,
        count: u32,
    },
    Double {
        x: i64,
        y: i64,
    },
    Drag {
        x1: i64,
        y1: i64,
        x2: i64,
        y2: i64,
    },
    Scroll {
        x: i64,
        y: i64,
        dx: i64,
        dy: i64,
    },
    Type {
        text: String,
    },
    Press {
        keys: Vec<String>,
    },
    Hold {
        key: String,
    },
    Release {
        key: String,
    },
    Wait {
        ms: u64,
    },
    PressElement {
        n: u32,
    },
    TypeElement {
        n: u32,
        text: String,
    },
    FocusElement {
        n: u32,
    },
    /// Open or bring forward an app, or open a folder, by name. Posts no input
    /// events, but it acts.
    Open {
        target: String,
    },
    /// say, done, note, task, inspect, point: nothing is posted.
    NoInput {
        verb: String,
    },
}

pub use freefall_lines::commands::{MAX_OPEN_CHARS, MAX_TYPE_CHARS};
pub const MAX_WAIT_MS: u64 = freefall_lines::commands::MAX_WAIT_MS as u64;

impl Line {
    pub fn is_element(&self) -> bool {
        matches!(
            self,
            Line::PressElement { .. } | Line::TypeElement { .. } | Line::FocusElement { .. }
        )
    }
    /// The frame-pixel point a pointer line acts on (first point for drag).
    pub fn point(&self) -> Option<(i64, i64)> {
        match *self {
            Line::Move { x, y } | Line::Click { x, y, .. } | Line::Double { x, y } | Line::Scroll { x, y, .. } => {
                Some((x, y))
            }
            Line::Drag { x1, y1, .. } => Some((x1, y1)),
            _ => None,
        }
    }
    pub fn posts_input(&self) -> bool {
        !matches!(self, Line::NoInput { .. } | Line::Wait { .. })
    }
}

/// Extra native guard before keyboard input.
fn typed(text: String) -> Result<String, String> {
    // A quoted drive path with unescaped separators may have decoded a
    // folder beginning in n or t as Return or Tab (#1765). Never silently
    // change the text the brain evaluated, or submit the partial path.
    if text.contains(['\n', '\r', '\t']) {
        let bytes = text.as_bytes();
        let drive = bytes.windows(3).enumerate().any(|(i, w)| {
            w[0].is_ascii_alphabetic()
                && w[1] == b':'
                && matches!(w[2], b'\\' | b'\n' | b'\r' | b'\t')
                && (i == 0 || !bytes[i - 1].is_ascii_alphanumeric())
        });
        if drive || text.trim_start().starts_with('\\') {
            return Err("ambiguous Windows path: double the backslashes or use forward slashes".into());
        }
    }
    match text.chars().count() {
        0 => Err("type needs text".into()),
        n if n > MAX_TYPE_CHARS => Err("text too long".into()),
        _ => Ok(text),
    }
}

/// Keep unverified command details out of diagnostics sent to the terminal.
/// Element-bound commands may run only after session::Client::run_element
/// checks their id, table, app and current control.
pub fn parse_for_platform(line: &str, platform: Option<&str>) -> Result<Line, String> {
    use freefall_lines::Parsed;
    use serde_json::Value;

    let cmd = match freefall_lines::parse_line_syntax(line, platform == Some("windows")) {
        Some(Parsed::Command(cmd)) => cmd,
        Some(Parsed::Rejected(rejection)) if rejection.reason == "expected one command per line" => {
            return Err(rejection.reason);
        }
        _ => {
            // These events need a separate capability or channel, never a
            // fallback to input, even if a caller marks them as confirmed.
            let line = line.trim();
            let (word, args) = line.split_once(char::is_whitespace).unwrap_or((line, ""));
            return Err(match word.to_ascii_lowercase().as_str() {
                "data" => "data belongs in a data.result event, never an input command",
                "menu" | "menu_list" => "this client lacks the menu capability",
                "inspect" if args.trim().eq_ignore_ascii_case("menu") => "this client lacks the menu capability",
                _ => "invalid or unsupported command syntax",
            }
            .into());
        }
    };
    let number = |name| {
        cmd.args
            .get(name)
            .and_then(Value::as_i64)
            .ok_or("missing command argument")
    };
    let text = |name| {
        cmd.args
            .get(name)
            .and_then(Value::as_str)
            .ok_or("missing command argument")
    };
    let element = || u32::try_from(number("el")?).map_err(|_| "invalid element id");
    Ok(match cmd.verb.as_str() {
        "move" => Line::Move {
            x: number("x")?,
            y: number("y")?,
        },
        "click" => Line::Click {
            x: number("x")?,
            y: number("y")?,
            button: match text("button")? {
                "left" => Button::Left,
                "right" => Button::Right,
                "middle" => Button::Middle,
                _ => return Err("invalid button".into()),
            },
            count: u32::try_from(number("count")?).map_err(|_| "invalid click count")?,
        },
        "double" => Line::Double {
            x: number("x")?,
            y: number("y")?,
        },
        "drag" => Line::Drag {
            x1: number("x1")?,
            y1: number("y1")?,
            x2: number("x2")?,
            y2: number("y2")?,
        },
        "scroll" => Line::Scroll {
            x: number("x")?,
            y: number("y")?,
            dx: number("dx")?,
            dy: number("dy")?,
        },
        "type" => Line::Type {
            text: typed(text("text")?.into())?,
        },
        "press" => Line::Press {
            keys: cmd
                .args
                .get("keys")
                .and_then(Value::as_array)
                .ok_or("missing key combination")?
                .iter()
                .map(|v| v.as_str().map(String::from).ok_or("invalid key"))
                .collect::<Result<_, _>>()?,
        },
        "hold" | "release" => {
            let key = match text("key")? {
                "mouse" => format!("mouse_{}", text("button")?),
                key => key.to_string(),
            };
            if cmd.verb == "hold" {
                Line::Hold { key }
            } else {
                Line::Release { key }
            }
        }
        "wait" => Line::Wait {
            ms: u64::try_from(number("ms")?).map_err(|_| "invalid wait duration")?,
        },
        "el_press" => Line::PressElement { n: element()? },
        "el_focus" => Line::FocusElement { n: element()? },
        "el_type" => Line::TypeElement {
            n: element()?,
            text: typed(text("text")?.into())?,
        },
        "open" => Line::Open {
            target: text("text")?.into(),
        },
        "point_at" | "el_point" => Line::NoInput { verb: "point".into() },
        "inspect" | "say" | "done" | "note" | "task" | "point" => Line::NoInput { verb: cmd.verb },
        _ => return Err("unsupported client command".into()),
    })
}

pub fn parse(line: &str) -> Result<Line, String> {
    parse_for_platform(line, None)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_the_demo_script_and_elements() {
        assert_eq!(parse("move 640 360").unwrap(), Line::Move { x: 640, y: 360 });
        assert_eq!(
            parse("click 640 360 right x2").unwrap(),
            Line::Click {
                x: 640,
                y: 360,
                button: Button::Right,
                count: 2
            }
        );
        assert_eq!(
            parse(r#"type "hello \"you\"\n""#).unwrap(),
            Line::Type {
                text: "hello \"you\"\n".into()
            }
        );
        assert_eq!(
            parse("press cmd+Space").unwrap(),
            Line::Press {
                keys: vec!["cmd".into(), "space".into()]
            }
        );
        assert_eq!(parse("press #3").unwrap(), Line::PressElement { n: 3 });
        assert_eq!(parse("click #3").unwrap(), Line::PressElement { n: 3 });
        assert_eq!(
            parse(r#"type #2 "Jev""#).unwrap(),
            Line::TypeElement {
                n: 2,
                text: "Jev".into()
            }
        );
        assert_eq!(parse("focus #9").unwrap(), Line::FocusElement { n: 9 });
        assert_eq!(
            parse(r#"say "This is a dry run.""#).unwrap(),
            Line::NoInput { verb: "say".into() }
        );
        assert_eq!(parse("drag 1 2 3 4").unwrap().point(), Some((1, 2)));
        assert_eq!(parse("hold Control").unwrap(), Line::Hold { key: "control".into() });
        assert_eq!(
            parse("hold mouse").unwrap(),
            Line::Hold {
                key: "mouse_left".into()
            }
        );
        assert_eq!(
            parse("hold mouse right").unwrap(),
            Line::Hold {
                key: "mouse_right".into()
            }
        );
        assert_eq!(
            parse("release mouse").unwrap(),
            Line::Release {
                key: "mouse_left".into()
            }
        );
        assert_eq!(parse("release all").unwrap(), Line::Release { key: "all".into() });
        assert!(parse("hold mouse sideways").is_err());
    }

    /// Lines the Python parser accepts and sends on unchanged.
    #[test]
    fn reads_lines_as_models_write_them() {
        let click = |x, y, button| Line::Click { x, y, button, count: 1 };
        assert_eq!(parse("CLICK 10, 20").unwrap(), click(10, 20, Button::Left));
        assert_eq!(parse("click 10.6 20.5").unwrap(), click(11, 20, Button::Left)); // half to even
        assert_eq!(parse("right_click 3 4").unwrap(), click(3, 4, Button::Right));
        assert_eq!(parse("double_click 3 4").unwrap(), Line::Double { x: 3, y: 4 });
        assert_eq!(parse("hover 3 4").unwrap(), Line::Move { x: 3, y: 4 });
        assert_eq!(parse("sleep 250 ms").unwrap(), Line::Wait { ms: 250 });
        for (line, keys) in [
            ("hotkey ctrl + t", ["control", "t"]),
            ("press cmd++", ["cmd", "+"]),
            ("press cmd+,", ["cmd", ","]),
        ] {
            assert_eq!(
                parse(line).unwrap(),
                Line::Press {
                    keys: keys.map(String::from).into()
                },
                "{line}"
            );
        }
        for (line, text) in [
            ("type hello", "hello"),
            ("write 'hi'", "hi"),
            (r#"type: "a""#, "a"),
            (r#"type "it\'s""#, "it's"),
            (r#"type "C:\dir""#, r"C:\dir"),
            (r#"type "a" b"#, r#""a" b"#),
        ] {
            assert_eq!(parse(line).unwrap(), Line::Type { text: text.into() }, "{line}");
        }
    }

    #[test]
    fn paths_do_not_turn_into_return_or_tab_actions() {
        for line in [
            r#"type "C:\Users\Sample\notes.txt""#,
            r#"type #8 "D:\temp\sample""#,
            r#"write "\\server\share\notes.txt""#,
            r#"type "open C:\new.txt""#,
        ] {
            let error = parse(line).unwrap_err();
            assert!(error.starts_with("ambiguous Windows path"));
            assert!(!error.contains("Sample"));
        }
        for line in [r#"type "C:\\temp\\notes.txt""#, r"type C:\temp\notes.txt"] {
            assert_eq!(
                parse(line).unwrap(),
                Line::Type {
                    text: r"C:\temp\notes.txt".into()
                }
            );
        }
        assert_eq!(
            parse(r#"type "Note:\nTitle\tText""#).unwrap(),
            Line::Type {
                text: "Note:\nTitle\tText".into()
            }
        );
    }

    #[test]
    fn raw_line_separators_never_smuggle_a_second_command() {
        for ch in [
            '\n', '\r', '\u{000b}', '\u{000c}', '\u{001c}', '\u{001d}', '\u{001e}', '\u{0085}', '\u{2028}', '\u{2029}',
        ] {
            assert_eq!(
                parse(&format!("click 1 4{ch}press return")).unwrap_err(),
                "expected one command per line"
            );
        }
    }

    #[test]
    fn parses_open() {
        let open = parse(r#"open "Notepad""#).unwrap();
        assert_eq!(
            open,
            Line::Open {
                target: "Notepad".into()
            }
        );
        assert!(open.posts_input(), "open acts, so the mode gate applies");
    }

    #[test]
    fn rejects_malformed_lines() {
        for bad in [
            "",
            "click",
            "click 1",
            "click 1 2 sideways",
            "click 1 2 x9",
            "click 1e3 2",
            "click1 2",
            r#"type "cut off"#,
            r#"type """#,
            "press",
            "press a++b",
            "press +",
            "focus 3",
            "press #0",
            "press #3 x2",
            "right_click #3",
            "type #2 hello",
            "hold mouse sideways",
            "wait 99999",
            "scroll 0 0 0 2147483648",
            r#"open """#,
            "open \"a\nb\"",
            "rm -rf /",
        ] {
            assert!(parse(bad).is_err(), "{bad}");
        }
        let long = format!("type \"{}\"", "a".repeat(MAX_TYPE_CHARS + 1));
        assert!(parse(&long).is_err());
    }

    /// The brain accepts these names for a key (`ALIASES` in
    /// src/freefall/act/keys.py), checks the line and sends it on as the model
    /// wrote it: each must be the key the brain read.
    #[test]
    fn reads_key_names_as_the_brain_does() {
        for (line, keys) in [
            ("press pgdn", vec!["pagedown"]),
            ("press PgUp", vec!["pageup"]),
            ("press page_down", vec!["pagedown"]),
            ("press page_up", vec!["pageup"]),
            ("press del", vec!["forwarddelete"]),
            ("press bksp", vec!["delete"]),
            ("press ret", vec!["return"]),
            ("press Enter", vec!["return"]),
            ("press esc", vec!["escape"]),
            ("press spacebar", vec!["space"]),
            ("press arrowleft", vec!["left"]),
            ("press arrowright", vec!["right"]),
            ("press arrowup", vec!["up"]),
            ("press arrowdown", vec!["down"]),
            ("press command+c", vec!["cmd", "c"]),
            ("press meta+l", vec!["cmd", "l"]),
            ("press super+r", vec!["cmd", "r"]),
            ("press win+r", vec!["cmd", "r"]),
            ("hotkey ctl + opt + del", vec!["control", "option", "forwarddelete"]),
            ("press ctrl+alt+t", vec!["control", "option", "t"]),
            (
                "press rightctrl+rightalt+rightwin",
                vec!["rightcontrol", "rightoption", "rightcmd"],
            ),
            ("press ctrl+plus", vec!["control", "+"]),
            ("press ctrl+minus", vec!["control", "-"]),
            ("press ctrl+equal", vec!["control", "="]),
            ("press ctrl+equals", vec!["control", "="]),
            ("press ctrl+comma", vec!["control", ","]),
            ("press ctrl+period", vec!["control", "."]),
            ("press ctrl+slash", vec!["control", "/"]),
            ("press ctrl+backslash", vec!["control", "\\"]),
            ("press ctrl+semicolon", vec!["control", ";"]),
            ("press ctrl+quote", vec!["control", "'"]),
            ("press ctrl+backtick", vec!["control", "`"]),
            ("press ctrl+grave", vec!["control", "`"]),
            ("press plus", vec!["+"]),
            // The symbols on a Mac keyboard: the key, never the character typed.
            ("press ⌘+⇧+↩", vec!["cmd", "shift", "return"]),
            ("press ⌃+⌥+a", vec!["control", "option", "a"]),
            // Names that are a key already stay as they are.
            ("press backspace", vec!["delete"]),
            ("press delete", vec!["delete"]),
            ("press shift+f5", vec!["shift", "f5"]),
        ] {
            let keys: Vec<String> = keys.into_iter().map(String::from).collect();
            assert_eq!(parse(line).unwrap(), Line::Press { keys }, "{line}");
        }
        for (line, key) in [("hold ctl", "control"), ("hold opt", "option"), ("hold command", "cmd")] {
            assert_eq!(parse(line).unwrap(), Line::Hold { key: key.into() }, "{line}");
        }
        for (line, key) in [
            ("release ctrl", "control"),
            ("release alt", "option"),
            ("release win", "cmd"),
        ] {
            assert_eq!(parse(line).unwrap(), Line::Release { key: key.into() }, "{line}");
        }
    }

    #[test]
    fn wire_keys_match_the_shared_grammar_on_both_platforms() {
        use freefall_lines::keys::{ALIASES, normalize_key};
        for os in ["linux", "windows"] {
            for &(alias, _) in ALIASES {
                let key = normalize_key(alias, os == "windows").unwrap();
                let parsed = parse_for_platform(&format!("press {alias}"), Some(os)).unwrap();
                assert_eq!(parsed, Line::Press { keys: vec![key] }, "{os}: {alias}");
            }
            let del = if os == "windows" { "forwarddelete" } else { "delete" };
            for (word, expected) in [("delete", del), ("del", "forwarddelete"), ("bksp", "delete")] {
                let parsed = parse_for_platform(&format!("hold {word}"), Some(os)).unwrap();
                assert_eq!(parsed, Line::Hold { key: expected.into() }, "{os}: {word}");
            }
        }
        let win = parse_for_platform("hotkey ctrl + delete", Some("windows")).unwrap();
        assert_eq!(
            win,
            Line::Press {
                keys: vec!["control".into(), "forwarddelete".into()]
            }
        );
    }

    #[test]
    fn unknown_and_unsupported_commands_never_reach_the_backend() {
        for name in ["nope", "pgdown", "ctrl-c", "commandx", "hyper", "✓"] {
            assert!(parse(&format!("press ctrl+{name}")).is_err());
        }
        for line in ["type #0 \"x\"", "press #100001", "copy 0 0 50 50", "call agent.tool {}"] {
            assert!(parse(line).is_err());
        }
        assert_eq!(parse("press \u{212a}").unwrap(), Line::Press { keys: vec!["k".into()] });
    }

    #[test]
    fn the_client_never_rewrites_approved_literal_text() {
        assert_eq!(
            parse("type #3 \"It’s „quoted“\"").unwrap(),
            Line::TypeElement {
                n: 3,
                text: "It’s „quoted“".into()
            }
        );
    }
}
