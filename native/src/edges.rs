//! First differences over RGBX and BGRX. The fourth channel is ignored.
//! Width is measured in pixels and the output has one byte per pixel.
use super::{difference, Pixel};
use std::{panic::catch_unwind, slice};

const LIMIT: usize = 1280 * 900;

#[cfg(all(target_arch = "aarch64", target_feature = "neon"))]
fn groups(row: &[Pixel], above: &[Pixel], out: &mut [u8]) -> usize {
    use std::arch::aarch64::*;
    let mut x = 1;
    while x + 16 <= out.len() {
        // SAFETY: all three rows have the same length, x is at least one,
        // and a complete 16-pixel block fits in each of the three loads.
        unsafe {
            let a = vld4q_u8(row.as_ptr().add(x).cast());
            let l = vld4q_u8(row.as_ptr().add(x - 1).cast());
            let t = vld4q_u8(above.as_ptr().add(x).cast());
            let r = vmaxq_u8(vabdq_u8(a.0, l.0), vabdq_u8(a.0, t.0));
            let g = vmaxq_u8(vabdq_u8(a.1, l.1), vabdq_u8(a.1, t.1));
            let b = vmaxq_u8(vabdq_u8(a.2, l.2), vabdq_u8(a.2, t.2));
            let hit = vcgeq_u8(vmaxq_u8(r, vmaxq_u8(g, b)), vdupq_n_u8(24));
            vst1q_u8(out.as_mut_ptr().add(x), hit);
        }
        x += 16;
    }
    x
}

#[cfg(all(
    any(target_arch = "x86_64", target_arch = "x86"),
    target_feature = "sse2"
))]
fn groups(row: &[Pixel], above: &[Pixel], out: &mut [u8]) -> usize {
    #[cfg(target_arch = "x86")]
    use std::arch::x86::*;
    #[cfg(target_arch = "x86_64")]
    use std::arch::x86_64::*;
    let mut x = 1;
    while x + 4 <= out.len() {
        // SAFETY: each load covers four contiguous pixels of an equal-length
        // row. The load intrinsics explicitly support unaligned addresses.
        let bits = unsafe {
            let a = _mm_loadu_si128(row.as_ptr().add(x).cast());
            let l = _mm_loadu_si128(row.as_ptr().add(x - 1).cast());
            let t = _mm_loadu_si128(above.as_ptr().add(x).cast());
            let left = _mm_max_epu8(_mm_subs_epu8(a, l), _mm_subs_epu8(l, a));
            let top = _mm_max_epu8(_mm_subs_epu8(a, t), _mm_subs_epu8(t, a));
            let limit = _mm_set1_epi32(i32::from_le_bytes([23, 23, 23, 255]));
            let delta = _mm_subs_epu8(_mm_max_epu8(left, top), limit);
            let flat = _mm_cmpeq_epi32(delta, _mm_setzero_si128());
            let pairs = _mm_packs_epi32(flat, flat);
            !_mm_cvtsi128_si32(_mm_packs_epi16(pairs, pairs))
        };
        out[x..x + 4].copy_from_slice(&bits.to_le_bytes());
        x += 4;
    }
    x
}

#[cfg(not(any(
    all(target_arch = "aarch64", target_feature = "neon"),
    all(
        any(target_arch = "x86_64", target_arch = "x86"),
        target_feature = "sse2"
    )
)))]
fn groups(_: &[Pixel], _: &[Pixel], _: &mut [u8]) -> usize {
    1
}

fn edges(data: &[Pixel], width: usize, output: &mut [u8]) {
    output[..width].fill(0);
    for (i, dst) in output.chunks_exact_mut(width).enumerate().skip(1) {
        let start = i * width;
        let row = &data[start..start + width];
        let top = &data[start - width..start];
        dst[0] = 0;
        for x in groups(row, top, dst)..width {
            let delta = difference(row[x], row[x - 1]).max(difference(row[x], top[x]));
            dst[x] = if delta >= 24 { 255 } else { 0 };
        }
    }
}

/// Compute a grayscale edge mask on a caller-owned packed image.
///
/// # Safety
/// Caller provides a readable buffer of `bytes` bytes and an exclusive writable
/// buffer of `capacity` bytes. Neither allocation may change during the call.
#[no_mangle]
pub unsafe extern "system" fn sky_edges_apply(
    backend: u32,
    width: u32,
    height: u32,
    pixels: *const u8,
    bytes: u32,
    dest: *mut u8,
    capacity: u32,
) -> i32 {
    if backend != 0
        || pixels.is_null()
        || dest.is_null()
        || !(1..=16384).contains(&width)
        || !(1..=16384).contains(&height)
    {
        return -1;
    }
    let count = (width * height) as usize;
    if count > LIMIT || bytes as usize != count * 4 || capacity as usize != count {
        return -1;
    }
    let (a, b) = (pixels as usize, dest as usize);
    if a < b.saturating_add(count) && b < a.saturating_add(4 * count) {
        return -1;
    }
    catch_unwind(|| {
        // SAFETY: caller supplies both allocations. Size and non-overlap were
        // checked above, and the pixel type is byte-aligned.
        let data = unsafe { slice::from_raw_parts(pixels.cast::<Pixel>(), count) };
        let output = unsafe { slice::from_raw_parts_mut(dest, count) };
        edges(data, width as usize, output);
        0
    })
    .unwrap_or(-2)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_boundaries_tails_color_and_alpha() {
        let mut seed = 32u32;
        for w in [1, 2, 3, 4, 5, 15, 16, 17, 18, 31, 33, 161, 639, 1280] {
            let h = if w == 1280 { 900 } else { 35 };
            let n = w * h;
            let mut input = vec![[0u8; 4]; n];
            for px in &mut input {
                for (idx, c) in px.iter_mut().enumerate() {
                    seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                    *c = if idx == 3 {
                        (seed >> 24) as u8
                    } else {
                        (seed % 37) as u8
                    };
                }
            }
            let mut output = vec![44u8; n + 2];
            let code = unsafe {
                sky_edges_apply(
                    0,
                    w as u32,
                    h as u32,
                    input.as_ptr().cast(),
                    (n * 4) as u32,
                    output[1..].as_mut_ptr(),
                    n as u32,
                )
            };
            assert_eq!(code, 0);
            assert_eq!((output[0], output[n + 1]), (44, 44));
            for j in 0..n {
                let marked = j >= w
                    && j % w != 0
                    && (0..3).any(|k| {
                        input[j][k].abs_diff(input[j - 1][k]) >= 24
                            || input[j][k].abs_diff(input[j - w][k]) >= 24
                    });
                assert_eq!(output[j + 1], if marked { 255 } else { 0 });
            }
        }
    }

    #[test]
    fn invalid_length_or_alias() {
        let mut a = [0u8; 16];
        let mut b = [0u8; 4];
        let (src, dst) = (a.as_ptr(), b.as_mut_ptr());
        unsafe {
            assert!(sky_edges_apply(0, 2, 2, src, 16, a.as_mut_ptr(), 4) < 0);
            assert!(sky_edges_apply(0, 2, 2, src, 15, dst, 4) < 0);
            assert!(sky_edges_apply(0, 2, 2, src, 16, dst, 3) < 0);
            assert!(sky_edges_apply(1, 2, 2, src, 16, dst, 4) < 0);
            assert!(sky_edges_apply(0, u32::MAX, 2, src, 16, dst, 4) < 0);
        }
    }
}
