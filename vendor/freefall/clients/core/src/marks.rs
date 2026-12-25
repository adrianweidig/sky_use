//! Optional Set-of-Mark grounding for one private frame at a time.
//!
//! The backend calls `paint` on its masked, resized buffer immediately before
//! JPEG encoding. The exact numbered table is returned to the session. No
//! screen overlay, clipboard read, font download or second AX scan is involved.

use crate::backend::Accessibility;
use crate::local_ocr;
use crate::privacy::{self, CapturePlan, ProcessProbe, TargetBinding};
use crate::protocol::AxElement;

#[derive(Clone, Copy)]
pub enum Layout {
    Rgb,
    Bgra,
}

pub(crate) struct Snapshot {
    pub ocr: Option<local_ocr::Observation>,
    pub elements: Vec<AxElement>,
    pub truncated: bool,
    pub size: [u32; 2],
    pub painted: bool,
}

pub struct FrameMarks<'a> {
    read_text: bool,
    draw_marks: bool,
    target: TargetBinding,
    plan: &'a CapturePlan,
    ax: &'a mut dyn Accessibility,
    probe: &'a dyn ProcessProbe,
    pub(crate) snapshot: Option<Snapshot>,
}

impl<'a> FrameMarks<'a> {
    pub(crate) fn new(
        target: TargetBinding,
        plan: &'a CapturePlan,
        ax: &'a mut dyn Accessibility,
        probe: &'a dyn ProcessProbe,
    ) -> Self {
        Self {
            read_text: false,
            draw_marks: true,
            target,
            plan,
            ax,
            probe,
            snapshot: None,
        }
    }

    pub(crate) fn enable_text(&mut self, draw_marks: bool) {
        self.read_text = true;
        self.draw_marks = draw_marks;
    }

    pub fn wants_text(&self) -> bool {
        self.read_text
    }

    /// The backend passes all hidden regions, including ones discovered
    /// after capture. A changed target never triggers an accessibility scan.
    pub fn paint(
        &mut self,
        pixels: &mut [u8],
        size: [u32; 2],
        layout: Layout,
        owner: Option<TargetBinding>,
        hidden: &[[f64; 4]],
    ) -> Result<(), String> {
        self.paint_with_reader(pixels, size, layout, owner, hidden, None)
    }

    /// OCR sees the same post-mask buffer *before* any numbers are drawn.
    pub fn paint_with_reader(
        &mut self,
        pixels: &mut [u8],
        size: [u32; 2],
        layout: Layout,
        owner: Option<TargetBinding>,
        hidden: &[[f64; 4]],
        reader: Option<local_ocr::Reader<'_>>,
    ) -> Result<(), String> {
        if self.snapshot.is_some() {
            return Err("marks already prepared for this frame".into());
        }
        if self.plan.keep.is_none()
            || owner != Some(self.target)
            || self.probe.start_time(self.target.pid) != Some(self.target.start_time)
        {
            // The session's frame guard checks again after the grab.
            return Ok(());
        }
        let tree = self.ax.tree(self.target, self.plan.region, size)?;
        let (mut elements, mut truncated) = privacy::element_table(&tree, self.target, size);
        let mut ocr = None;
        if self.read_text
            && matches!(layout, Layout::Bgra)
            && elements.is_empty()
            && !truncated
            && !self.ax.cut_short()
            && local_ocr::eligible(self.plan, &tree, self.target, hidden)
            && let Some(reader) = reader
        {
            let (rows, cut, observation) = local_ocr::observe(reader, pixels, size, self.plan.region)?;
            elements = rows;
            truncated = cut;
            ocr = Some(observation);
        }
        let painted = self.draw_marks && draw(pixels, size, layout, &elements, self.plan, hidden) != 0;
        self.snapshot = Some(Snapshot {
            ocr,
            elements,
            truncated,
            size,
            painted,
        });
        Ok(())
    }
}

// Pixel bounds are half-open. Masks round outwards like privacy::black_out.
// Allowed areas round inwards so a badge can never cross a window boundary.
#[derive(Clone, Copy)]
struct Rect(i64, i64, i64, i64);

impl Rect {
    fn overlaps(self, r: Self) -> bool {
        self.0 < r.2 && self.1 < r.3 && r.0 < self.2 && r.1 < self.3
    }

    fn contains(self, r: Self) -> bool {
        self.0 <= r.0 && self.1 <= r.1 && r.2 <= self.2 && r.3 <= self.3
    }

    fn element(e: &AxElement) -> Self {
        Self(e.x, e.y, e.x.saturating_add(e.w), e.y.saturating_add(e.h))
    }
}

fn draw(
    pixels: &mut [u8],
    [w, h]: [u32; 2],
    layout: Layout,
    elements: &[AxElement],
    plan: &CapturePlan,
    hidden: &[[f64; 4]],
) -> usize {
    let Some(keep) = &plan.keep else { return 0 };
    let channels = match layout {
        Layout::Rgb => 3,
        Layout::Bgra => 4,
    };
    let len = (w as usize)
        .checked_mul(h as usize)
        .and_then(|n| n.checked_mul(channels));
    if len != Some(pixels.len()) || w == 0 || h == 0 {
        return 0;
    }
    let valid = |r: &[f64; 4]| r.iter().all(|n| n.is_finite()) && r[2] > 0.0 && r[3] > 0.0;
    if !valid(&plan.region) || !keep.iter().chain(&plan.hide).chain(hidden).all(valid) {
        return 0;
    }
    let [x, y, width, height] = plan.region;
    let (sx, sy) = (w as f64 / width, h as f64 / height);
    if !sx.is_finite() || !sy.is_finite() {
        return 0;
    }
    let project = |r: &[f64; 4], outside| {
        let start = if outside { f64::floor } else { f64::ceil };
        let end = if outside { f64::ceil } else { f64::floor };
        Rect(
            start((r[0] - x) * sx) as i64,
            start((r[1] - y) * sy) as i64,
            end((r[0] + r[2] - x) * sx) as i64,
            end((r[1] + r[3] - y) * sy) as i64,
        )
    };
    let allowed: Vec<_> = keep.iter().map(|r| project(r, false)).collect();
    let mut blocked: Vec<_> = hidden.iter().chain(&plan.hide).map(|r| project(r, true)).collect();
    blocked.extend(
        elements
            .iter()
            .filter(|e| e.role == privacy::SECURE_ROLE)
            .map(Rect::element),
    );
    let bounds = Rect(0, 0, w.into(), h.into());
    let mut count = 0;
    for element in elements.iter().take(privacy::MAX_ELEMENTS) {
        let Some(n) = element.n else { continue };
        if !(1..=privacy::MAX_ELEMENTS as u32).contains(&n)
            || element.enabled == Some(false)
            || (element.role == "text" && element.source.as_deref() != Some("text"))
            || matches!(
                element.role.as_str(),
                "image" | "document" | "terminal" | privacy::SECURE_ROLE
            )
        {
            continue;
        }
        let control = Rect::element(element);
        let digits = n.to_string();
        let badge_width = 8 * digits.len() as i64 + 2;
        // Put the badge inside the control. Never move a hidden control's
        // number onto an adjacent visible control or a blank area.
        let left = element.x.max(0);
        let top = element.y.max(0);
        let tag = Rect(left, top, left.saturating_add(badge_width), top.saturating_add(14));
        if !bounds.contains(tag)
            || !control.contains(tag)
            || !allowed.iter().any(|r| r.contains(tag))
            || blocked.iter().any(|r| r.overlaps(tag))
        {
            continue;
        }
        badge(pixels, w as usize, channels, tag, digits.as_bytes());
        blocked.push(tag);
        count += 1;
    }
    count
}

// 3 x 5 glyphs expanded 2x for legibility in compressed frames.
const DIGITS: [[u8; 5]; 10] = [
    [7, 5, 5, 5, 7],
    [2, 6, 2, 2, 7],
    [7, 1, 7, 4, 7],
    [7, 1, 7, 1, 7],
    [5, 5, 7, 1, 1],
    [7, 4, 7, 1, 7],
    [7, 4, 7, 5, 7],
    [7, 1, 2, 2, 2],
    [7, 5, 7, 5, 7],
    [7, 5, 7, 1, 7],
];

fn badge(pixels: &mut [u8], width: usize, channels: usize, tag: Rect, digits: &[u8]) {
    for y in tag.1..tag.3 {
        for x in tag.0..tag.2 {
            let (dx, dy) = (x - tag.0, y - tag.1);
            let ink = if dx == 0 || dy == 0 || x + 1 == tag.2 || y + 1 == tag.3 {
                [255, 113, 189]
            } else if (2..12).contains(&dy) && dx >= 2 && (dx - 2) % 8 < 6 {
                let digit = digits[((dx - 2) / 8) as usize] - b'0';
                let row = DIGITS[digit as usize][((dy - 2) / 2) as usize];
                let bit = 2 - (dx - 2) % 8 / 2;
                if row & (1 << bit) != 0 { [255; 3] } else { [16, 16, 40] }
            } else {
                [16, 16, 40]
            };
            let off = (y as usize * width + x as usize) * channels;
            let [r, g, b] = ink;
            if channels == 4 {
                pixels[off..off + 3].copy_from_slice(&[b, g, r]);
            } else {
                pixels[off..off + 3].copy_from_slice(&ink);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fakes::{FakeAccessibility, FakeProbe};
    use crate::privacy::AxNode;

    fn button(n: u32, x: i64, y: i64) -> AxElement {
        AxElement {
            role: "button".into(),
            n: Some(n),
            x,
            y,
            w: 30,
            h: 16,
            ..Default::default()
        }
    }

    fn area(region: [f64; 4]) -> CapturePlan {
        CapturePlan {
            region,
            keep: Some(vec![region]),
            windows: Some(1),
            hide: Vec::new(),
            hide_password_managers: true,
        }
    }

    #[test]
    fn exact_mask_in_crop_pixels_including_windows_opened_while_grabbing() {
        let mut plan = area([-80., 50., 200., 100.]);
        plan.hide = vec![[-60.5, 50., 2., 4.]];
        // With a 0.5x scale the pre-grab mask clips the last pixel of #1.
        // The post-grab mask covers the first two columns of #2.
        let post = [[-20., 60., 4., 8.]];
        let elements = [button(1, 0, 0), button(2, 30, 2), button(3, 70, 5)];
        let mut rgb = vec![0; 100 * 50 * 3];
        assert_eq!(draw(&mut rgb, [100, 50], Layout::Rgb, &elements, &plan, &post), 1);
        for (i, pixel) in rgb.chunks_exact(3).enumerate() {
            let inside = (70..80).contains(&(i % 100)) && (5..19).contains(&(i / 100));
            assert_eq!(pixel != [0; 3], inside, "pixel {i}");
        }
    }

    #[test]
    fn same_glyphs_on_rgb_and_bgra_including_number_150_and_no_alpha_writes() {
        let plan = area([0., 0., 480., 160.]);
        let elements: Vec<_> = (1..=150)
            .map(|n| button(n, i64::from((n - 1) % 15) * 32, i64::from((n - 1) / 15) * 16))
            .collect();
        let mut rgb = vec![0; 480 * 160 * 3];
        let mut bgra = vec![0; 480 * 160 * 4];
        for p in bgra.chunks_exact_mut(4) {
            p[3] = 217
        }
        assert_eq!(draw(&mut rgb, [480, 160], Layout::Rgb, &elements, &plan, &[]), 150);
        assert_eq!(draw(&mut bgra, [480, 160], Layout::Bgra, &elements, &plan, &[]), 150);
        for (a, b) in rgb.chunks_exact(3).zip(bgra.chunks_exact(4)) {
            assert_eq!(a, [b[2], b[1], b[0]]);
            assert_eq!(b[3], 217);
        }
        let p = |x: usize, y: usize| &rgb[(y * 480 + x) * 3..(y * 480 + x + 1) * 3];
        // Last badge spells 150. Its first row is 010 111 111.
        let rows: Vec<_> = [2, 4, 6, 10, 12, 14, 18, 20, 22]
            .map(|x| p(448 + x, 146) == [255; 3])
            .into();
        assert_eq!(rows, [false, true, false, true, true, true, true, true, true]);
        assert_eq!(p(0, 0), [255, 113, 189]);
        assert_eq!(p(474, 144), [0; 3]);
    }

    #[test]
    fn no_text_secure_disabled_duplicate_tiny_or_out_of_scope_badges() {
        let mut plan = area([0., 0., 120., 50.]);
        plan.keep = Some(vec![[10., 0., 90., 50.]]);
        let mut elements = vec![
            button(1, 0, 0),
            AxElement {
                role: "text".into(),
                ..button(2, 10, 0)
            },
            AxElement {
                enabled: Some(false),
                ..button(3, 20, 0)
            },
            AxElement {
                role: privacy::SECURE_ROLE.into(),
                ..button(4, 30, 0)
            },
            button(5, 34, 2),
            AxElement {
                h: 13,
                ..button(6, 70, 0)
            },
            button(7, 94, 0),
            button(8, i64::MAX, i64::MAX),
            button(9, i64::MIN, i64::MIN),
        ];
        let mut pixels = vec![0; 120 * 50 * 3];
        assert_eq!(draw(&mut pixels, [120, 50], Layout::Rgb, &elements, &plan, &[]), 0);
        assert!(pixels.iter().all(|&b| b == 0));
        elements.extend([button(10, 25, 20), button(11, 28, 21)]);
        assert_eq!(draw(&mut pixels, [120, 50], Layout::Rgb, &elements, &plan, &[]), 1);
        let mut short = [0; 4];
        assert_eq!(draw(&mut short, [u32::MAX; 2], Layout::Bgra, &elements, &plan, &[]), 0);
        assert_eq!(short, [0; 4]);
        plan.keep = None;
        assert_eq!(draw(&mut pixels, [120, 50], Layout::Rgb, &elements, &plan, &[]), 0);
    }

    #[test]
    fn never_read_a_reused_process_or_an_unrelated_window() {
        let app = TargetBinding { pid: 7, start_time: 13 };
        let other = TargetBinding { pid: 7, start_time: 19 };
        let mut ax = FakeAccessibility::default();
        let probe = FakeProbe::default();
        let reads = ax.reads.clone();
        let row = AxNode {
            role: "button".into(),
            rect: [0, 0, 20, 15],
            enabled: true,
            owner: Some(app),
            ..Default::default()
        };
        ax.tree.borrow_mut().push(row);
        let plan = area([0., 0., 30., 18.]);
        let mut marks = FrameMarks::new(app, &plan, &mut ax, &probe);
        let mut pixels = [0; 30 * 18 * 3];
        probe.alive.borrow_mut().insert(app.pid, other.start_time);
        marks.paint(&mut pixels, [30, 18], Layout::Rgb, Some(app), &[]).unwrap();
        probe.alive.borrow_mut().insert(app.pid, app.start_time);
        marks
            .paint(&mut pixels, [30, 18], Layout::Rgb, Some(other), &[])
            .unwrap();
        assert!(reads.borrow().is_empty() && marks.snapshot.is_none());
        assert_eq!(pixels, [0; 30 * 18 * 3]);
        marks.paint(&mut pixels, [30, 18], Layout::Rgb, Some(app), &[]).unwrap();
        assert!(marks.snapshot.as_ref().unwrap().painted);
        assert!(marks.paint(&mut pixels, [30, 18], Layout::Rgb, Some(app), &[]).is_err());
        assert_eq!(*reads.borrow(), [app]);
    }
}
