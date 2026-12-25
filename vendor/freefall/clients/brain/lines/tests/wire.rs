use freefall_lines::{Elements, Parsed, parse_line, parse_line_syntax};
use serde_json::json;

#[test]
fn numeric_answers_preserve_text_and_coordinate_checks() {
    let parse = |line: &str| parse_line(line, Some(400), Some(300), 0, None, false);
    for text in [
        "42",
        "3 emails are unread",
        "2 of the 3 files are open",
        "-5 degrees outside",
        "2.5 GB is free",
        r#"3 tabs are open, one is "Mail""#,
    ] {
        for line in [format!("answer {text}"), format!("answer: {text}")] {
            let Some(Parsed::Command(cmd)) = parse(&line) else {
                panic!("expected an answer for {line}")
            };
            assert_eq!(cmd.verb, "answer");
            assert_eq!(json!(cmd.args), json!({"text": text}));
            let Some(Parsed::Command(canonical)) = parse(&cmd.raw) else {
                panic!("invalid canonical answer for {line}")
            };
            assert_eq!(canonical.args, cmd.args);
            assert_eq!(canonical.raw, cmd.raw);
        }
    }

    let Some(Parsed::Command(placed)) = parse(r#"answer 10 20 "Here""#) else {
        panic!("missing positioned answer")
    };
    assert_eq!(json!(placed.args), json!({"x": 10, "y": 20, "text": "Here"}));
    for (line, reason) in [
        ("answer 10 20", "answer needs"),
        (r#"answer 10 "Here""#, "answer needs"),
        (r#"answer 500 20 "Here""#, "outside screenshot"),
        (r#"answer #1 "Here""#, "no element table"),
    ] {
        assert!(
            matches!(parse(line), Some(Parsed::Rejected(r)) if r.reason.contains(reason)),
            "{line}"
        );
    }
    assert_eq!(parse("Answer 3 emails first"), None);
    // The syntax-only client still has no drawing capability.
    assert!(matches!(
        parse_line_syntax("answer 42", false),
        Some(Parsed::Rejected(_))
    ));
    let max = freefall_lines::draw::MAX_ANSWER;
    let longest = format!("answer 1 {}", "x".repeat(max - 2));
    assert!(matches!(parse(&longest), Some(Parsed::Command(_))));
    assert!(matches!(parse(&(longest + "x")), Some(Parsed::Rejected(r)) if r.reason.contains("longer")));
}

#[test]
fn wire_elements_are_unbound_while_planner_elements_keep_every_check() {
    let mut table = Elements::default();
    table.items.insert(7, json!({"role":"field","can_type":false}));
    let line = r#"type #7 "text""#;
    for elements in [None, Some(&table)] {
        assert!(matches!(
            parse_line(line, None, None, 0, elements, false),
            Some(Parsed::Rejected(_))
        ));
    }
    let Some(Parsed::Command(command)) = parse_line_syntax(line, false) else {
        panic!("missing syntax-only command")
    };
    assert_eq!(command.verb, "el_type");
    assert_eq!(json!(command.args), json!({"el":7,"text":"text"}));
    for bad in [
        "click #0",
        "type #7 missing-quotes",
        "press #7 x2",
        "press #7\npress #1",
    ] {
        assert!(matches!(parse_line_syntax(bad, false), Some(Parsed::Rejected(_))));
    }
}
