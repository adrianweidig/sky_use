use freefall_lines::{Elements, Parsed, parse_line, parse_line_syntax};
use serde_json::json;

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
