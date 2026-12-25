//! Windows OCR reads an already-masked private BGRA frame. No desktop API
//! is used to get another image. There is no network or language download.
use std::time::{Duration, Instant};

use freefall_client_core::backend::ESCAPE_STOP;
use freefall_client_core::local_ocr::{BUDGET, Label, MAX_LINES, TIMEOUT, UNAVAILABLE};
use freefall_client_core::privacy::TargetBinding;
use windows::Graphics::Imaging::{BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap};
use windows::Media::Ocr::OcrEngine;
use windows::Storage::Streams::DataWriter;
use windows::Win32::UI::WindowsAndMessaging::{GWL_STYLE, GetWindowLongW};

use super::{monitor, probe};
use crate::background::recipient;

/// Exclude native password controls even if a UIA provider omits a control.
pub(super) fn eligible(window: isize, target: TargetBinding) -> bool {
    let h = probe::hwnd(window);
    if !probe::on_monitor(h)
        || probe::owner_of(h).0 != target.pid
        || probe::start_time(target.pid) != Some(target.start_time)
    {
        return false;
    }
    std::iter::once(h).chain(probe::children_of(h)).all(|w| {
        let class = probe::class_name(w);
        if class.is_empty() {
            return false;
        }
        if !recipient::edit_class(&class) {
            return true;
        }
        // SAFETY: style flags only, no edit text or window titles.
        let style = unsafe { GetWindowLongW(w, GWL_STYLE) } as u32;
        style != 0 && style & 0x0020 == 0 // ES_PASSWORD
    })
}

#[derive(Default)]
pub(super) struct WindowsReader {
    engine: Option<OcrEngine>,
}

fn unavailable(_: windows::core::Error) -> String {
    UNAVAILABLE.to_owned()
}

fn time_left(started: Instant) -> Result<(), String> {
    if monitor::escape_stopped() {
        return Err(ESCAPE_STOP.into());
    }
    if started.elapsed() >= BUDGET {
        return Err(TIMEOUT.into());
    }
    Ok(())
}

impl WindowsReader {
    pub fn read(&mut self, pixels: &[u8], [width, height]: [u32; 2]) -> Result<Vec<Label>, String> {
        let started = Instant::now();
        time_left(started)?;
        if self.engine.is_none() {
            self.engine = Some(OcrEngine::TryCreateFromUserProfileLanguages().map_err(unavailable)?);
        }
        let engine = self.engine.as_ref().ok_or(UNAVAILABLE)?;
        let limit = OcrEngine::MaxImageDimension().map_err(unavailable)?;
        if width.max(height) > limit || pixels.len() != width as usize * height as usize * 4 {
            return Err(UNAVAILABLE.into());
        }
        let data = DataWriter::new().map_err(unavailable)?;
        data.WriteBytes(pixels).map_err(unavailable)?;
        let bitmap = SoftwareBitmap::CreateCopyWithAlphaFromBuffer(
            &data.DetachBuffer().map_err(unavailable)?,
            BitmapPixelFormat::Bgra8,
            width as i32,
            height as i32,
            BitmapAlphaMode::Ignore,
        )
        .map_err(unavailable)?;
        time_left(started)?;
        let task = engine.RecognizeAsync(&bitmap).map_err(unavailable)?;
        while task.Status().map_err(unavailable)?.0 == 0 {
            if let Err(reason) = time_left(started) {
                let _ = task.Cancel();
                return Err(reason);
            }
            std::thread::sleep(Duration::from_millis(3));
        }
        time_left(started)?;
        let lines = task.GetResults().map_err(unavailable)?.Lines().map_err(unavailable)?;
        let mut rows = Vec::new();
        // One surplus row lets the caller mark a truncated list non-actionable.
        for i in 0..lines.Size().map_err(unavailable)?.min(MAX_LINES as u32 + 1) {
            time_left(started)?;
            let line = lines.GetAt(i).map_err(unavailable)?;
            let words = line.Words().map_err(unavailable)?;
            let count = words.Size().map_err(unavailable)?;
            if !(1..=96).contains(&count) {
                return Err("local_ocr: invalid line length".into());
            }
            let mut bounds = None;
            for j in 0..count {
                let b = words
                    .GetAt(j)
                    .map_err(unavailable)?
                    .BoundingRect()
                    .map_err(unavailable)?;
                bounds = Some(union(bounds, [b.X, b.Y, b.Width, b.Height])?);
            }
            let [l, t, r, b] = bounds.ok_or(UNAVAILABLE)?;
            rows.push(Label {
                title: line.Text().map_err(unavailable)?.to_string(),
                rect: [l, t, r - l, b - t],
            });
        }
        time_left(started)?;
        Ok(rows)
    }
}

/// Do not merge labels on opposite sides of a toolbar into one target with
/// an unrelated centre. The whole observation is refused on uncertain boxes.
fn union(current: Option<[i64; 4]>, [x, y, w, h]: [f32; 4]) -> Result<[i64; 4], String> {
    let bad = "local_ocr: uncertain text geometry";
    if [x, y, w, h]
        .iter()
        .any(|v| !v.is_finite() || !(0.0..=4096.0).contains(v))
        || w == 0.0
        || h == 0.0
    {
        return Err(bad.into());
    }
    let [l, t, r, b] = [
        x.floor() as i64,
        y.floor() as i64,
        (x + w).ceil() as i64,
        (y + h).ceil() as i64,
    ];
    if let Some([a, c, d, e]) = current {
        if t >= e || c >= b || l - d > 2 * (e - c) || a - r > 2 * (b - t) {
            return Err(bad.into());
        }
        return Ok([a.min(l), c.min(t), d.max(r), e.max(b)]);
    }
    Ok([l, t, r, b])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn word_geometry_must_be_contiguous_finite_and_aligned() {
        let first = union(None, [2.8, 5.1, 10.4, 8.0]).unwrap();
        assert_eq!(first, [2, 5, 14, 14]);
        assert_eq!(union(Some(first), [18., 5., 8., 8.]).unwrap(), [2, 5, 26, 14]);
        for bad in [
            [300., 5., 8., 8.],
            [20., 50., 8., 8.],
            [f32::NAN, 0., 1., 1.],
            [-1., 5., 5., 5.],
        ] {
            assert!(union(Some(first), bad).is_err());
        }
    }

    /// The installed Windows OCR pack is optional. This opt-in test only
    /// feeds a hand-rendered word, never a desktop surface or user file.
    #[test]
    #[ignore = "requires a Windows OCR pack with Latin characters"]
    fn installed_ocr_on_synthetic_bitmap_only() {
        use windows::Win32::System::WinRT::{RO_INIT_MULTITHREADED, RoInitialize, RoUninitialize};
        const WORD: [[u8; 7]; 6] = [
            [31, 16, 16, 30, 16, 16, 31],
            [17, 17, 10, 4, 10, 17, 17],
            [30, 17, 17, 30, 16, 16, 16],
            [14, 17, 17, 17, 17, 17, 14],
            [30, 17, 17, 30, 20, 18, 17],
            [31, 4, 4, 4, 4, 4, 4],
        ];
        let mut pixels = vec![255u8; 1440 * 900 * 4];
        for (i, glyph) in WORD.iter().enumerate() {
            for (row, bits) in glyph.iter().enumerate() {
                for col in 0..5 {
                    if bits & (1 << (4 - col)) == 0 {
                        continue;
                    }
                    for y in 0..8 {
                        for x in 0..8 {
                            let p = 4 * ((400 + 8 * row + y) * 1440 + 505 + 48 * i + col * 8 + x);
                            pixels[p..p + 3].fill(0);
                        }
                    }
                }
            }
        }
        // SAFETY: this test initializes, then uninitializes, its own thread.
        unsafe { RoInitialize(RO_INIT_MULTITHREADED).unwrap() };
        let started = Instant::now();
        let result = WindowsReader::default().read(&pixels, [1440, 900]);
        let elapsed = started.elapsed();
        // SAFETY: the reader and bitmap above are already dropped.
        unsafe { RoUninitialize() };
        let lines = result.unwrap();
        eprintln!("synthetic 1440x900: {} ms, {} lines", elapsed.as_millis(), lines.len());
        assert!(
            lines
                .iter()
                .any(|line| line.title.replace(' ', "").eq_ignore_ascii_case("export")),
            "synthetic labels: {:?}",
            lines.iter().map(|l| &l.title).collect::<Vec<_>>()
        );
    }
}
