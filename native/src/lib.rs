//! Connected contours and directed image moments. No OS, runtime or network APIs.
//! A calling thread retains only reusable numeric workspace. No pixel references
//! survive a call. The byte order is BGRA on every supported architecture.
#![deny(unsafe_op_in_unsafe_fn)]
use std::{cell::RefCell, panic::catch_unwind, slice};

// Windows provides this entry point in the stream library. macOS and Linux
// already build this dependency-free image library for the local architecture.
#[cfg(any(not(windows), test))]
mod edges;

pub type Row = [f32; 14];
type Pixel = [u8; 4];

#[derive(Default)]
struct Workspace {
    response: Vec<u8>,
    seeds: Vec<u32>,
    component: Vec<u32>,
}

thread_local! { static LOCAL: RefCell<Workspace> = RefCell::new(Workspace::default()); }

#[inline(always)]
fn difference(a: Pixel, b: Pixel) -> u8 {
    a[0].abs_diff(b[0])
        .max(a[1].abs_diff(b[1]))
        .max(a[2].abs_diff(b[2]))
}

fn background(data: &[Pixel], w: usize, h: usize) -> Pixel {
    let mut hist = [[0u32; 256]; 3];
    let mut n = 0;
    for y in (3..h).step_by(9) {
        for p in data[y * w + 3..(y + 1) * w].iter().step_by(9) {
            for c in 0..3 {
                hist[c][p[c] as usize] += 1;
            }
            n += 1;
        }
    }
    let mut bg = [0; 4];
    for c in 0..3 {
        let mut count = 0;
        for (i, k) in hist[c].iter().enumerate() {
            count += k;
            if count > n / 2 {
                bg[c] = i as u8;
                break;
            }
        }
    }
    bg
}

impl Workspace {
    fn measure(
        &mut self,
        data: &[Pixel],
        w: usize,
        h: usize,
        contrast: u8,
        out: &mut [Row],
    ) -> usize {
        let bg = background(data, w, h);
        let Self {
            response: mask,
            seeds,
            component: pts,
        } = self;
        mask.clear();
        mask.resize(w * h, 0);
        seeds.clear();
        // Leave a two-pixel perimeter. Every seed and every flood-fill
        // neighbor is then inside the same allocation, including diagonals.
        for y in 2..h - 2 {
            for j in y * w + 2..(y + 1) * w - 2 {
                let p = data[j];
                if difference(p, bg) < contrast / 2 {
                    continue;
                }
                if difference(p, data[j - 2]) < contrast
                    && difference(p, data[j + 2]) < contrast
                    && difference(p, data[j - w * 2]) < contrast
                    && difference(p, data[j + w * 2]) < contrast
                {
                    continue;
                }
                mask[j] = 1;
                seeds.push(j as u32);
            }
        }
        let mut count = 0;
        for &seed in seeds.iter() {
            let start = seed as usize;
            if mask[start] == 0 {
                continue;
            }
            mask[start] = 0;
            pts.clear();
            pts.push(seed);
            let (mut x0, mut x1, mut y0, mut y1) = (w, 0, h, 0);
            let (mut sx, mut sy, mut xx, mut xy, mut yy) = (0., 0., 0., 0., 0.);
            let mut colors = [0u64; 3];
            let (mut weight, mut intensity) = (0u64, 0u64);
            let mut i = 0;
            while i < pts.len() {
                let j = pts[i] as usize;
                i += 1;
                let (x, y) = (j % w, j / w);
                x0 = x0.min(x);
                x1 = x1.max(x);
                y0 = y0.min(y);
                y1 = y1.max(y);
                let px = data[j];
                let d = difference(px, bg) as u64;
                let k = d * d;
                for c in 0..3 {
                    colors[c] += k * px[c] as u64;
                }
                weight += k;
                intensity += d;
                let (u, v) = (x as f64, y as f64);
                sx += u;
                sy += v;
                xx += u * u;
                xy += u * v;
                yy += v * v;
                for q in [
                    j - w - 1,
                    j - w,
                    j - w + 1,
                    j - 1,
                    j + 1,
                    j + w - 1,
                    j + w,
                    j + w + 1,
                ] {
                    if mask[q] != 0 {
                        mask[q] = 0;
                        pts.push(q as u32);
                    }
                }
            }
            let (width, height) = (x1 + 1 - x0, y1 + 1 - y0);
            if pts.len() < 6 || width.max(height) < 4 || weight == 0 {
                continue;
            }
            let n = pts.len() as f64;
            sx /= n;
            sy /= n;
            xx = xx / n - sx * sx;
            xy = xy / n - sx * sy;
            yy = yy / n - sy * sy;
            let mut angle = 0.5 * (2. * xy).atan2(xx - yy);
            let anisotropy = (xx - yy).hypot(2. * xy) / (xx + yy).max(1e-8);
            let (uy, ux) = angle.sin_cos();
            let (mut sum, mut var) = (0., 0.);
            for &index in pts.iter() {
                let j = index as usize;
                let u = ((j % w) as f64 - sx) * ux + ((j / w) as f64 - sy) * uy;
                sum += u * u * u;
                var += u * u;
            }
            let skew = sum / n / (var / n).max(0.001).powf(1.5);
            if skew < 0. {
                angle = (-uy).atan2(-ux);
            }
            let rgb = |c: usize| colors[c] as f64 / weight as f64;
            let edge = x0 <= 2 || y0 <= 2 || x1 >= w - 3 || y1 >= h - 3;
            out[count] = [
                0.35 * (x0 + x1) as f64 + 0.3 * sx + 0.5,
                0.35 * (y0 + y1) as f64 + 0.3 * sy + 0.5,
                width as f64,
                height as f64,
                rgb(2),
                rgb(1),
                rgb(0),
                n,
                angle,
                anisotropy,
                skew.abs(),
                intensity as f64 / n,
                n / (width * height) as f64,
                u8::from(edge) as f64,
            ]
            .map(|x| x as f32);
            count += 1;
            if count == out.len() {
                break;
            }
        }
        count
    }
}

#[no_mangle]
pub extern "system" fn skyuse_vision_abi() -> u32 {
    1
}

/// C-compatible entry point for one tightly packed image. Returns the number of
/// complete records, -1 for bad arguments or -2 on internal failure.
///
/// # Safety
/// Caller provides a readable, immutable region of 'bytes' bytes and an exclusive
/// writable buffer of 'capacity' contiguous rows of 14 naturally aligned f32s.
/// They may not overlap. Both allocations must live until the call returns.
#[no_mangle]
pub unsafe extern "system" fn features(
    pixels: *const u8,
    bytes: u32,
    width: i32,
    height: i32,
    dest: *mut Row,
    capacity: i32,
    contrast: i32,
) -> i32 {
    if pixels.is_null()
        || dest.is_null()
        || dest.align_offset(std::mem::align_of::<Row>()) != 0
        || !(8..=16384).contains(&width)
        || !(8..=16384).contains(&height)
        || !(1..=32768).contains(&capacity)
        || !(5..=255).contains(&contrast)
    {
        return -1;
    }
    let (w, h) = (width as usize, height as usize);
    let len = w * h;
    if len > 36_000_000 || len * 4 != bytes as usize {
        return -1;
    }
    catch_unwind(|| {
        // SAFETY: ABI buffer contract, bounds and alignment checked above.
        let image = unsafe { slice::from_raw_parts(pixels.cast::<Pixel>(), len) };
        let output = unsafe { slice::from_raw_parts_mut(dest, capacity as usize) };
        LOCAL.with(|s| s.borrow_mut().measure(image, w, h, contrast as u8, output)) as i32
    })
    .unwrap_or(-2)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn empty_frame_and_edge_component() {
        let mut data = vec![[1, 2, 3, 255]; 48 * 30];
        let mut workspace = Workspace::default();
        let mut rows = [[0.; 14]; 4];
        assert_eq!(workspace.measure(&data, 48, 30, 30, &mut rows), 0);
        for y in 5..10 {
            for x in 2..15 {
                data[y * 48 + x] = [120, 90, 190, 255]
            }
        }
        assert_eq!(workspace.measure(&data, 48, 30, 30, &mut rows), 1);
        assert_eq!(rows[0][2..7], [13., 5., 190., 90., 120.]);
        assert_eq!(rows[0][13], 1.);
    }

    #[test]
    fn malformed_frame_lengths_and_pointers() {
        let src = [0; 256];
        let mut out = [[0.; 14]; 1];
        // SAFETY: invalid sizes are rejected before creating any slice.
        for (n, w, h, c, th) in [
            (255, 8, 8, 1, 16),
            (256, 8, 8, 0, 45),
            (256, -1, 8, 1, 50),
            (256, 8, 8, 1, 256),
            (256, 16384, 16384, 1, 50),
        ] {
            assert_eq!(
                unsafe { features(src.as_ptr(), n, w, h, out.as_mut_ptr(), c, th) },
                -1
            );
        }
        assert_eq!(
            unsafe { features(std::ptr::null(), 256, 8, 8, out.as_mut_ptr(), 1, 50) },
            -1
        );
        assert_eq!(
            unsafe { features(src.as_ptr(), 256, 8, 8, std::ptr::null_mut(), 1, 50) },
            -1
        );
    }

    #[test]
    fn capacity_and_thread_isolation() {
        let jobs: Vec<_> = (0..4)
            .map(|p| {
                std::thread::spawn(move || {
                    let mut data = vec![[0u8, 0, 0, 0]; 32 * 40];
                    for x in [5, 17] {
                        for i in 0..8 {
                            data[8 * 32 + x + i] = [180, 220, p + 120, 255];
                        }
                    }
                    for n in 1..=3 {
                        let mut out = vec![[0.; 14]; n];
                        let count = unsafe {
                            features(
                                data.as_ptr().cast(),
                                32 * 40 * 4,
                                32,
                                40,
                                out.as_mut_ptr(),
                                n as i32,
                                60,
                            )
                        };
                        assert_eq!(count, (n as i32).min(2));
                        assert_eq!(out[0][4], (p + 120) as f32);
                    }
                })
            })
            .collect();
        for job in jobs {
            job.join().unwrap()
        }
    }
}
