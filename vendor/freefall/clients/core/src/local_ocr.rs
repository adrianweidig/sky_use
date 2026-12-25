//! Explicit local OCR for one private Windows surface (#123). The reader is
//! platform-specific. Eligibility, label validation and click checks are pure.
use std::hash::{DefaultHasher, Hasher};
use std::time::{Duration, Instant};

use crate::lines::{Button, Line};
use crate::privacy::{AxNode, CapturePlan, TargetBinding};
use crate::protocol::AxElement;

pub const MAX_LINES: usize = 60;
pub const BUDGET: Duration = Duration::from_millis(300);
pub const UNAVAILABLE: &str = "local_ocr_unavailable: check the installed Windows OCR language pack";
pub const TIMEOUT: &str = "local_ocr_timeout: local recognition exceeded the frame budget";
pub(crate) const REFUSED: &str = "local_ocr: only one explicitly authorized, unique text label can be pressed";

pub struct Label {
    pub title: String,
    /// Frame pixels in half-open x, y, width, height form.
    pub rect: [i64; 4],
}

type Read<'a> = dyn FnMut(&[u8], [u32; 2]) -> Result<Vec<Label>, String> + 'a;

pub struct Reader<'a> {
    pub window: isize,
    pub read: &'a mut Read<'a>,
}

/// Identity of a prior observation, not a second copy of the user's image.
/// This fast change detector is in addition to the fresh OCR, PID binding,
/// window, geometry and complete table comparison. Never a trust credential.
#[derive(Clone, Copy, PartialEq, Debug)]
pub(crate) struct View {
    window: isize,
    pixels: u64,
    region: [f64; 4],
    size: [u32; 2],
}

pub(crate) struct Observation {
    pub view: Option<View>,
    pub elapsed: Duration,
}

#[derive(Default)]
pub(crate) struct Policy {
    pub label: Option<String>,
    pub view: Option<View>,
}

pub(crate) fn valid_label(s: &str) -> bool {
    !s.is_empty()
        && s.trim() == s
        && s.chars().count() <= 96
        && !s.chars().any(|c| {
            c.is_control()
                || matches!(c,
            '\u{ad}' | '\u{61c}' | '\u{200b}'..='\u{200f}' | '\u{2028}'..='\u{202e}'
            | '\u{2060}'..='\u{206f}' | '\u{feff}' | '\u{fffd}')
        })
}

/// The ordinary display plan adds black padding. For recognition, keep
/// just the one authorized rectangle, after clipping it to the monitor.
pub(crate) fn crop(plan: &mut CapturePlan) -> Result<(), String> {
    let Some([only]) = plan.keep.as_deref() else {
        return Err("local_ocr: share one visible private window".into());
    };
    let [x, y, w, h] = *only;
    let [left, top, width, height] = plan.region;
    if plan.windows != Some(1)
        || !only.iter().chain(&plan.region).all(|n| n.is_finite())
        || w <= 0.
        || h <= 0.
        || x < left
        || y < top
        || x + w > left + width
        || y + h > top + height
    {
        return Err("local_ocr: invalid private window bounds".into());
    }
    plan.region = *only;
    Ok(())
}

/// Never read a second app, even as a child of the target. An unknown
/// password rectangle blocks the whole pass, including off-frame children.
pub(crate) fn eligible(plan: &CapturePlan, tree: &[AxNode], target: TargetBinding, hidden: &[[f64; 4]]) -> bool {
    fn safe(n: &AxNode, target: TargetBinding) -> bool {
        n.owner == Some(target) && !n.secure && !n.dialog && n.children.iter().all(|c| safe(c, target))
    }
    plan.windows == Some(1)
        && plan.keep.as_deref() == Some(&[plan.region][..])
        && plan.hide_password_managers
        && plan.hide.is_empty()
        && hidden.is_empty()
        && tree.iter().all(|n| safe(n, target))
}

fn table(lines: Vec<Label>, [width, height]: [u32; 2]) -> (Vec<AxElement>, bool) {
    let mut incomplete = lines.len() > MAX_LINES;
    let mut out: Vec<AxElement> = Vec::new();
    for Label {
        title,
        rect: [x, y, w, h],
    } in lines.into_iter().take(MAX_LINES)
    {
        if !valid_label(&title)
            || x < 0
            || y < 0
            || w < 2
            || h < 2
            || x.saturating_add(w) > width as i64
            || y.saturating_add(h) > height as i64
        {
            incomplete = true;
            continue;
        }
        let folded = title.to_lowercase();
        let mut row = AxElement {
            n: Some(out.len() as u32 + 1),
            role: "text".into(),
            source: Some("text".into()),
            title: Some(title),
            can_type: Some(false),
            x,
            y,
            w,
            h,
            ..Default::default()
        };
        for other in &mut out {
            let duplicate = other.title.as_deref().is_some_and(|s| s.to_lowercase() == folded);
            if duplicate || (other.x < x + w && x < other.x + other.w && other.y < y + h && y < other.y + other.h) {
                other.enabled = Some(false);
                row.enabled = Some(false);
            }
        }
        out.push(row);
    }
    if incomplete {
        for row in &mut out {
            row.enabled = Some(false)
        }
    }
    (out, incomplete)
}

pub(crate) fn observe(
    reader: Reader<'_>,
    pixels: &[u8],
    size: [u32; 2],
    region: [f64; 4],
) -> Result<(Vec<AxElement>, bool, Observation), String> {
    if reader.window == 0
        || size.contains(&0)
        || size.iter().any(|v| *v > 4096)
        || pixels.len() != size[0] as usize * size[1] as usize * 4
    {
        return Err("local_ocr: invalid private image".into());
    }
    let start = Instant::now();
    let (rows, truncated) = table((reader.read)(pixels, size)?, size);
    let elapsed = start.elapsed();
    if elapsed > BUDGET {
        return Err(TIMEOUT.into());
    }
    let view = (!rows.is_empty() && !truncated).then(|| {
        let mut stamp = DefaultHasher::new();
        stamp.write(pixels);
        View {
            window: reader.window,
            pixels: stamp.finish(),
            region,
            size,
        }
    });
    Ok((rows, truncated, Observation { view, elapsed }))
}

pub(crate) fn click(row: &AxElement, label: Option<&str>) -> Result<Line, String> {
    if row.role != "text"
        || row.source.as_deref() != Some("text")
        || row.enabled == Some(false)
        || row.can_type != Some(false)
        || row.title.is_none()
        || row.title.as_deref() != label
    {
        return Err(REFUSED.into());
    }
    Ok(Line::Click {
        x: row.x + row.w / 2,
        y: row.y + row.h / 2,
        button: Button::Left,
        count: 1,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn line(title: &str, x: i64, y: i64) -> Label {
        Label {
            title: title.into(),
            rect: [x, y, 30, 12],
        }
    }

    #[test]
    fn text_rows_are_distinct_from_accessibility_and_never_grant_text_input() {
        let (rows, cut) = table(vec![line("Export", 20, 10)], [120, 40]);
        assert!(!cut);
        let row = &rows[0];
        let wire = serde_json::to_value(row).unwrap();
        assert_eq!(wire["source"], "text");
        assert_eq!(wire["can_type"], false);
        assert!(wire.get("value").is_none());
        for name in [None, Some("export"), Some("Other")] {
            assert!(click(row, name).is_err());
        }
        assert_eq!(
            click(row, Some("Export")).unwrap(),
            Line::Click {
                x: 35,
                y: 16,
                button: Button::Left,
                count: 1
            }
        );
    }
    #[test]
    fn duplicates_overlaps_and_incomplete_lists_are_non_actionable() {
        for labels in [
            vec![line("A", 0, 0), line("a", 40, 0)],
            vec![line("A", 0, 0), line("B", 29, 1)],
            vec![line("A", 0, 0), line("B", i64::MAX, 0)],
            vec![line("A", 0, 0), line("B", 0, -1)],
        ] {
            let (rows, _) = table(labels, [90, 20]);
            assert!(!rows.is_empty());
            assert!(rows.iter().all(|e| e.enabled == Some(false)));
        }
        let (rows, cut) = table(
            (0..=MAX_LINES)
                .map(|i| line(&i.to_string(), 0, i as i64 * 15))
                .collect(),
            [60, 1200],
        );
        assert_eq!(rows.len(), MAX_LINES);
        assert!(cut && rows.iter().all(|e| e.enabled == Some(false)));
    }
    #[test]
    fn malformed_or_ambiguous_labels_are_not_click_targets() {
        for label in [
            "",
            " ",
            " visible",
            "visible ",
            "click\nhere",
            "\u{202e}txet",
            "a\u{200b}b",
            "\u{fffd}",
        ] {
            assert!(!valid_label(label));
        }
        assert!(!valid_label(&"x".repeat(97)));
        assert!(valid_label("Übernehmen"));
    }
    #[test]
    fn refuses_hidden_rectangles_multiple_surfaces_and_even_clipped_secure_fields() {
        let target = TargetBinding { pid: 5, start_time: 23 };
        let region = [0., 0., 120., 40.];
        let mut plan = CapturePlan {
            region,
            keep: Some(vec![region]),
            windows: Some(1),
            hide: vec![],
            hide_password_managers: true,
        };
        assert!(eligible(&plan, &[], target, &[]));
        assert!(!eligible(&plan, &[], target, &[region]));
        let child = AxNode {
            owner: Some(target),
            secure: true,
            rect: [-10, -20, 1, 1],
            ..Default::default()
        };
        let root = AxNode {
            owner: Some(target),
            children: vec![child],
            ..Default::default()
        };
        assert!(!eligible(&plan, &[root], target, &[]));
        assert!(!eligible(&plan, &[AxNode::default()], target, &[]));
        plan.windows = Some(2);
        assert!(!eligible(&plan, &[], target, &[]));
        plan.windows = Some(1);
        plan.hide_password_managers = false;
        assert!(!eligible(&plan, &[], target, &[]));
        plan.hide_password_managers = true;
        plan.keep = None;
        assert!(!eligible(&plan, &[], target, &[]));
    }
    #[test]
    fn never_use_incomplete_pixels_or_an_over_budget_observation() {
        let mut fail = |_: &[u8], _| panic!("invalid image accessed");
        let bad = Reader {
            window: 9,
            read: &mut fail,
        };
        assert!(observe(bad, &[0; 7], [2, 1], [0., 0., 2., 1.]).is_err());
        let mut slow = |_: &[u8], _| {
            std::thread::sleep(BUDGET + Duration::from_millis(5));
            Ok(vec![line("Export", 0, 0)])
        };
        let observed = observe(
            Reader {
                window: 1,
                read: &mut slow,
            },
            &[0; 80 * 20 * 4],
            [80, 20],
            [0., 0., 80., 20.],
        );
        assert_eq!(observed.err().as_deref(), Some(TIMEOUT));
    }
    #[cfg(windows)]
    #[test]
    fn cli_requires_privacy_and_a_separate_exact_label_for_any_input() {
        let parse = |extra: &[&str]| {
            let mut args = vec![
                "--brain",
                "ws://127.0.0.1:8123/v1/session",
                "--private",
                "Fixture",
                "--text",
                "Inspect",
                "--local-ocr",
            ];
            args.extend_from_slice(extra);
            crate::runner::parse_args(&args.into_iter().map(str::to_owned).collect::<Vec<_>>())
        };
        assert!(parse(&[]).is_ok());
        assert!(parse(&["--mode", "background", "--ocr-press", "Export"]).is_ok());
        for flags in [
            &["--fake"][..],
            &["--yes"],
            &["--show-password-managers"],
            &["--mode", "background"],
            &["--ocr-press", "Export"],
            &["--mode", "background", "--ocr-press", " "],
            &["--brain", "ws://example.invalid:8000/v1/session"],
        ] {
            assert!(parse(flags).is_err(), "{flags:?}");
        }
    }
}
