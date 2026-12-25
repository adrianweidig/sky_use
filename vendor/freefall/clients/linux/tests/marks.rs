//! Exercise the real Rust JPEG encoder and wire contract without a desktop,
//! model, network connection or application. Runs on any Cargo host.

use std::time::Duration;

use freefall_client_core::backend::{Capture, Frame};
use freefall_client_core::fakes;
use freefall_client_core::marks::{FrameMarks, Layout};
use freefall_client_core::media;
use freefall_client_core::privacy::{AxNode, CapturePlan, CaptureScope, TargetBinding, WindowInfo};
use freefall_client_core::protocol::{DisplayInfo, encode, ev};
use freefall_client_core::transport::{Incoming, MemTransport, Transport, mem_pair};
use freefall_client_core::{Client, ClientConfig};
use freefall_linux::pixels::{Canvas, JPEG_QUALITY};
use serde_json::{Value, json};

const APP: TargetBinding = TargetBinding {
    pid: 93,
    start_time: 12,
};
const T: Duration = Duration::from_secs(1);

struct Image(Box<dyn Capture>);

impl Capture for Image {
    fn displays(&self) -> Vec<DisplayInfo> {
        self.0.displays()
    }
    fn display_bounds(&self, display: u32) -> Option<[f64; 4]> {
        self.0.display_bounds(display)
    }
    fn windows(&self) -> Vec<WindowInfo> {
        self.0.windows()
    }
    fn grab(&mut self, display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        self.grab_with_marks(display, plan, None)
    }
    fn grab_with_marks(
        &mut self,
        _display: u32,
        plan: &CapturePlan,
        marks: Option<&mut FrameMarks<'_>>,
    ) -> Result<Frame, String> {
        let owner = plan.keep.is_some().then_some(APP);
        let mut canvas = Canvas::black(128, 80);
        if let Some(draw) = marks {
            draw.paint(&mut canvas.rgb, [128, 80], Layout::Rgb, owner, &[])?;
        }
        Ok(Frame {
            captured_at: None,
            owner,
            width: 128,
            height: 80,
            jpeg: canvas.jpeg(JPEG_QUALITY)?,
        })
    }
}

fn text(brain: &mut MemTransport, kind: &str) -> Value {
    let Some(Incoming::Text(raw)) = brain.recv(T).unwrap() else {
        panic!("missing {kind}")
    };
    let env: Value = serde_json::from_str(&raw).unwrap();
    assert_eq!(env["type"], kind);
    env["data"].clone()
}

fn next(brain: &mut MemTransport) -> (Vec<u8>, Value) {
    let Some(Incoming::Binary(data)) = brain.recv(T).unwrap() else {
        panic!("missing media")
    };
    let (_, _, seq, jpeg) = media::decode(&data).unwrap();
    assert!(jpeg.starts_with(&[255, 216]) && jpeg.ends_with(&[255, 217]));
    let meta = text(brain, ev::FRAME_META);
    assert_eq!(meta["seq"], seq);
    (jpeg.to_vec(), meta)
}

fn begin(enabled: bool, private: bool) -> (Client<MemTransport>, MemTransport, fakes::FakeHandles) {
    let (client, mut brain) = mem_pair();
    let (mut b, h) = fakes::backends(private.then_some(APP));
    b.capture = Box::new(Image(b.capture));
    let mut cfg = ClientConfig::new("freefall-linux/test");
    if private {
        cfg.scope = CaptureScope::Private {
            display: 1,
            binding: APP,
            name: "Fixture".into(),
        };
    }
    let hello = json!({"session":"s","brain":"test","marks":enabled});
    brain
        .send_text(encode(ev::SESSION_CREATED, Some("s"), 0., 1, &hello))
        .unwrap();
    let mut client = Client::new(cfg, client, b);
    client.start(T).unwrap();
    text(&mut brain, ev::SESSION_CREATE);
    (client, brain, h)
}

fn control() -> AxNode {
    AxNode {
        role: "button".into(),
        owner: Some(APP),
        enabled: true,
        rect: [12, 10, 26, 16],
        ..Default::default()
    }
}

#[test]
fn the_numbered_jpeg_and_metadata_match_the_same_table_even_when_only_truncation_changes() {
    let (mut c, mut brain, h) = begin(true, true);
    let plain = Canvas::black(128, 80).jpeg(JPEG_QUALITY).unwrap();
    let mut previous = Vec::new();
    for (i, (rows, expected_id)) in [(0, "t1"), (1, "t2"), (1, "t2"), (150, "t3"), (151, "t4"), (150, "t5")]
        .into_iter()
        .enumerate()
    {
        *h.tree.borrow_mut() = vec![control(); rows];
        assert!(c.capture_once().unwrap());
        let (jpeg, meta) = next(&mut brain);
        let ax = text(&mut brain, ev::AX_ELEMENTS);
        assert_eq!(h.ax_reads.borrow().len(), i + 1, "one AX read per frame");
        assert_eq!(ax["frame_seq"], meta["seq"]);
        assert_eq!(ax["table"], expected_id);
        if rows == 0 {
            assert_eq!(jpeg, plain);
            assert!(meta.get("marks").is_none() && meta.get("marks_table").is_none());
        } else {
            assert_ne!(jpeg, plain);
            assert_eq!(meta["marks"], true);
            assert_eq!(meta["marks_table"], ax["table"]);
            if i == 2 {
                assert_eq!(jpeg, previous);
                assert_eq!(ax["unchanged"], true);
                assert!(ax.get("elements").is_none());
            } else {
                assert_eq!(ax["elements"][0]["n"], 1);
                assert_eq!(ax["truncated"] == true, rows == 151);
            }
        }
        previous = jpeg;
    }
}

#[test]
fn default_private_frames_and_all_full_screen_frames_remain_unmarked() {
    for (enable, private) in [(false, true), (true, false)] {
        let (mut c, mut brain, h) = begin(enable, private);
        h.tree.borrow_mut().push(control());
        assert!(c.capture_once().unwrap());
        let (jpeg, meta) = next(&mut brain);
        assert_eq!(jpeg, Canvas::black(128, 80).jpeg(JPEG_QUALITY).unwrap());
        assert!(meta.get("marks").is_none() && meta.get("marks_table").is_none());
        if private {
            assert_eq!(text(&mut brain, ev::AX_ELEMENTS)["elements"][0]["n"], 1);
        } else {
            assert!(h.ax_reads.borrow().is_empty());
        }
    }
}
