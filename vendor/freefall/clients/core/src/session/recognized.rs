//! OCR is a separate, least-privilege run. A label grant is for a single
//! press, never for a coordinate, typed text, a fallback or another table.
use super::*;
use crate::local_ocr::{self, REFUSED};

impl<T: Transport> Client<T> {
    pub(super) fn run_recognized(&mut self, cmd: &WireCommand, line: &Line) -> Result<Value, String> {
        let target = self.binding().ok_or("no_target_app")?;
        let policy = self.local_ocr.as_mut().ok_or(REFUSED)?;
        let dry = self.cfg.mode == Mode::DryRun;
        let allowed = if dry { None } else { policy.label.take() };
        let Line::PressElement { n } = line else {
            return Err(REFUSED.into());
        };
        let reference = cmd.element.as_ref().filter(|r| r.n == *n).ok_or(REFUSED)?;
        let (_, rows) = self
            .tables
            .back()
            .filter(|(id, _)| id == &reference.table)
            .ok_or("stale_target")?;
        let row = rows.iter().find(|r| r.n == Some(*n)).ok_or("stale_target")?;
        let old_view = policy.view.ok_or("stale_target")?;
        let click = local_ocr::click(row, if dry { row.title.as_deref() } else { allowed.as_deref() })?;
        let mapping = self.frames.back().map(|(_, m)| *m).ok_or("no_frame_mapping")?;
        let events = plan::plan(&click, &mapping)?;
        if dry {
            return Ok(json!({"via":"dry-run", "source":"text", "planned":[format!("ax press #{n}")]}));
        }
        if !self.windows_background() || !self.cfg.hide_password_managers || self.guard.tripped().is_some() {
            return Err(REFUSED.into());
        }

        // Re-observe privately without sending another frame, retaining a
        // previous JPEG or asking a model to judge its own click.
        self.b.capture.refresh();
        let display = self.cfg.scope.display();
        let bounds = self.b.capture.display_bounds(display).ok_or("stale_target")?;
        let windows = self.b.capture.windows();
        let mut plan = privacy::plan_capture(&self.cfg.scope, bounds, &windows).map_err(|_| "stale_target")?;
        local_ocr::crop(&mut plan).map_err(|_| "stale_target")?;
        if plan.region != mapping.region {
            return Err("stale_target".into());
        }
        plan.hide_password_managers = true;
        plan.hide = privacy::hidden_rects(&self.b.capture.password_manager_windows(), plan.region);
        let mut marks = FrameMarks::new(target, &plan, self.b.ax.as_mut(), self.b.probe.as_ref());
        marks.enable_text(false);
        let frame = self.b.capture.grab_with_marks(display, &plan, Some(&mut marks))?;
        let fresh = marks.snapshot.ok_or("stale_target")?;
        let observation = fresh.ocr.ok_or("stale_target")?;
        self.log
            .push(format!("Windows OCR recheck: {} ms", observation.elapsed.as_millis()));
        if !self.guard.allow(frame.owner, self.b.probe.as_ref())
            || observation.view != Some(old_view)
            || fresh.truncated
            || fresh.elements != *rows
            || fresh.size != mapping.frame
            || [frame.width, frame.height] != mapping.frame
        {
            return Err("stale_target".into());
        }
        if self.stopped || self.poll_user()? != Decision::Ignore {
            return Err(crate::backend::INPUT_INTERRUPTED.into());
        }
        let via = self.post(&cmd.cmd_id, &events, Some(target))?;
        Ok(json!({"via":via,"source":"text","effect":"unverified"}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::backend::{Capture, Frame};
    use crate::fakes::{self, FakeCapture, FakeHandles};
    use crate::local_ocr::{Label, Policy, Reader};
    use crate::marks::Layout;
    use crate::plan::PlannedEvent;
    use crate::privacy::{AxNode, CapturePlan, WindowInfo};
    use crate::transport::{MemTransport, mem_pair};
    use std::{cell::Cell, rc::Rc};

    const APP: TargetBinding = TargetBinding {
        pid: 8,
        start_time: 833,
    };
    #[derive(Default, Clone, Copy)]
    enum Change {
        #[default]
        None,
        Label,
        Window,
        Image,
        Region,
        Overlay,
    }
    #[derive(Default)]
    struct State {
        next: Cell<Change>,
        reads: Cell<u32>,
    }
    struct Surface(Rc<State>);
    impl Capture for Surface {
        fn displays(&self) -> Vec<DisplayInfo> {
            FakeCapture::new().displays()
        }
        fn display_bounds(&self, _: u32) -> Option<[f64; 4]> {
            Some([-500., 0., 500., 240.])
        }
        fn windows(&self) -> Vec<WindowInfo> {
            let left = if matches!(self.0.next.get(), Change::Region) {
                -460.
            } else {
                -480.
            };
            vec![WindowInfo {
                owner: APP,
                rect: [left, 20., 400., 200.],
                on_screen: true,
            }]
        }
        fn grab(&mut self, _: u32, _: &CapturePlan) -> Result<Frame, String> {
            panic!("must use private pre-JPEG hook")
        }
        fn grab_with_marks(
            &mut self,
            _: u32,
            _: &CapturePlan,
            marks: Option<&mut FrameMarks<'_>>,
        ) -> Result<Frame, String> {
            let mut px = vec![0; 200 * 100 * 4];
            let change = self.0.next.get();
            if matches!(change, Change::Image) {
                px[0] = 255;
            }
            let hidden = if matches!(change, Change::Overlay) {
                vec![[-470., 20., 10., 20.]]
            } else {
                vec![]
            };
            let mut recognize = |input: &[u8], size| {
                assert_eq!(size, [200, 100]);
                assert!(input[1..].iter().all(|v| *v == 0), "marks must follow recognition");
                self.0.reads.set(self.0.reads.get() + 1);
                let label = if matches!(change, Change::Label) {
                    "Other"
                } else {
                    "Export"
                };
                Ok(vec![Label {
                    title: label.into(),
                    rect: [20, 20, 60, 30],
                }])
            };
            let window = if matches!(change, Change::Window) { 7 } else { 9 };
            if let Some(mark) = marks {
                mark.paint_with_reader(
                    &mut px,
                    [200, 100],
                    Layout::Bgra,
                    Some(APP),
                    &hidden,
                    Some(Reader {
                        window,
                        read: &mut recognize,
                    }),
                )?;
            }
            Ok(Frame {
                jpeg: vec![0; 20],
                owner: Some(APP),
                width: 200,
                height: 100,
                captured_at: None,
            })
        }
    }

    struct Test {
        c: Client<MemTransport>,
        h: FakeHandles,
        state: Rc<State>,
        _peer: MemTransport,
    }
    fn fixture(mode: Mode) -> Test {
        let (transport, peer) = mem_pair();
        let mut cfg = ClientConfig::new("freefall-windows/test");
        cfg.mode = mode;
        cfg.scope = CaptureScope::Private {
            display: 1,
            binding: APP,
            name: "Fixture".into(),
        };
        let (mut backends, h) = fakes::backends(Some(APP));
        let state = Rc::new(State::default());
        backends.capture = Box::new(Surface(state.clone()));
        let mut c = Client::new(cfg, transport, backends);
        c.local_ocr = Some(Policy {
            label: Some("Export".into()),
            view: None,
        });
        Test {
            c,
            h,
            state,
            _peer: peer,
        }
    }
    fn request(c: &Client<MemTransport>, line: &str) -> WireCommand {
        serde_json::from_value(json!({"cmd_id":"c_1","line":line,"confirmed":true,
            "element":{"table":c.tables.back().unwrap().0,"n":1}
        }))
        .unwrap()
    }

    #[test]
    fn one_label_one_click_after_an_independent_read_of_the_same_private_pixels() {
        let mut t = fixture(Mode::Background);
        t.c.marks = true;
        assert!(t.c.capture_once().unwrap());
        let cmd = request(&t.c, "press #1");
        assert_eq!(t.state.reads.get(), 1);
        let result = t.c.run(&cmd).unwrap();
        assert_eq!(result["effect"], "unverified");
        assert_eq!(result["source"], "text");
        assert_eq!(t.state.reads.get(), 2);
        let posted = t.h.posted.borrow();
        assert_eq!(posted.len(), 3);
        assert_eq!(
            posted[0],
            (Mode::Background, PlannedEvent::MouseMove { x: -379., y: 91. })
        );
        assert!(matches!(posted[1].1, PlannedEvent::MouseDown { .. }));
        assert!(matches!(posted[2].1, PlannedEvent::MouseUp { .. }));
        assert!(t.h.acted.borrow().is_empty());
        drop(posted);
        assert!(t.c.run(&cmd).is_err());
        assert_eq!(t.h.posted.borrow().len(), 3);
        assert!(t.c.log.iter().all(|line| !line.contains("Export")));
    }

    #[test]
    fn dry_run_plans_guide_refuses_and_a_named_grant_never_allows_raw_input() {
        for mode in [Mode::DryRun, Mode::Guide] {
            let mut t = fixture(mode);
            t.c.capture_once().unwrap();
            let cmd = request(&t.c, "press #1");
            assert_eq!(t.c.run(&cmd).is_ok(), mode == Mode::DryRun);
            assert!(t.h.posted.borrow().is_empty());
        }
        for line in [
            "click 50 35",
            "type \"hello\"",
            "type #1 \"hi\"",
            "focus #1",
            "press Return",
        ] {
            let mut t = fixture(Mode::Background);
            t.c.capture_once().unwrap();
            let cmd = request(&t.c, line);
            assert!(t.c.run(&cmd).is_err());
            assert!(t.h.posted.borrow().is_empty());
            assert!(t.h.acted.borrow().is_empty());
        }
    }

    #[test]
    fn reject_changed_image_labels_mask_region_handle_and_stale_table() {
        for variant in [
            Change::Region,
            Change::Image,
            Change::Window,
            Change::Label,
            Change::Overlay,
        ] {
            let mut t = fixture(Mode::Background);
            t.c.capture_once().unwrap();
            let cmd = request(&t.c, "press #1");
            t.state.next.set(variant);
            assert_eq!(t.c.run(&cmd).unwrap_err(), "stale_target");
            assert!(t.h.posted.borrow().is_empty());
        }
        let mut t = fixture(Mode::Background);
        t.c.capture_once().unwrap();
        let cmd = request(&t.c, "press #1");
        t.state.next.set(Change::Image);
        t.c.capture_once().unwrap();
        assert_eq!(t.c.run(&cmd).unwrap_err(), "stale_target");
        assert!(t.h.posted.borrow().is_empty());
    }
    #[test]
    fn no_ocr_by_default_or_with_existing_controls_truncation_or_a_secure_field() {
        for i in 0..5 {
            let mut t = fixture(Mode::DryRun);
            t.c.marks = true;
            match i {
                0 => t.c.local_ocr = None,
                1 => t.h.cut_short.set(true),
                2 => t.state.next.set(Change::Overlay),
                _ => t.h.tree.borrow_mut().push(AxNode {
                    role: "button".into(),
                    rect: [20, 10, 40, 25],
                    owner: Some(APP),
                    title: Some("Visible".into()),
                    enabled: true,
                    secure: i == 4,
                    ..AxNode::default()
                }),
            }
            t.c.capture_once().unwrap();
            assert_eq!(t.state.reads.get(), 0, "unexpected OCR, case {i}");
        }
    }
}
