//! Windows delivers a posted point in the receiving HWND's coordinate
//! space. Captures, UIA rectangles and WindowFromPoint use physical pixels.

use freefall_client_core::backend::INPUT_INTERRUPTED;
use windows::Win32::Foundation::{ERROR_SUCCESS, GetLastError, HWND, POINT, SetLastError};
use windows::Win32::Graphics::Gdi::MapWindowPoints;
use windows::Win32::UI::HiDpi::{
    DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, DPI_AWARENESS_INVALID, DPI_AWARENESS_PER_MONITOR_AWARE,
    GetAwarenessFromDpiAwarenessContext, GetThreadDpiAwarenessContext, GetWindowDpiAwarenessContext,
    PhysicalToLogicalPointForPerMonitorDPI, SetProcessDpiAwarenessContext, SetThreadDpiAwarenessContext,
};

use crate::background;

fn ensure_physical(aware: impl Fn() -> bool, set_thread: impl FnOnce() -> bool) -> Result<(), String> {
    if aware() || (set_thread() && aware()) {
        Ok(())
    } else {
        Err("dpi: cannot align capture and input to physical pixels on this thread".into())
    }
}

pub(super) fn init() -> Result<(), String> {
    // SAFETY: the session thread is initialized before capture or UIA.
    // A manifest may already have set a different process default (#2164).
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        ensure_physical(
            || GetAwarenessFromDpiAwarenessContext(GetThreadDpiAwarenessContext()) == DPI_AWARENESS_PER_MONITOR_AWARE,
            || {
                !SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
                    .0
                    .is_null()
            },
        )
    }
}

fn mapped(
    mut point: POINT,
    client: bool,
    logical: impl FnOnce(&mut POINT) -> bool,
    to_client: impl FnOnce(&mut POINT) -> Result<(), String>,
) -> Result<isize, String> {
    if !logical(&mut point) {
        return Err("off_target_window".into());
    }
    if client {
        to_client(&mut point)?;
    }
    // Win32 packs each coordinate in a signed word. Never wrap on large
    // desktops or unusually wide windows.
    if i16::try_from(point.x).is_err() || i16::try_from(point.y).is_err() {
        return Err("bad_command: point is outside the Windows message range".into());
    }
    Ok(background::point_lparam(point.x, point.y))
}

pub(super) fn message_point(h: HWND, screen: POINT, client: bool) -> Result<isize, String> {
    // SAFETY: bounded queries with a checked HWND and a stack-owned point.
    // No dispatch or application callbacks occur while switching contexts.
    unsafe {
        let context = GetWindowDpiAwarenessContext(h);
        let awareness = GetAwarenessFromDpiAwarenessContext(context);
        if awareness == DPI_AWARENESS_INVALID {
            return Err("off_target_window".into());
        }
        let physical = awareness == DPI_AWARENESS_PER_MONITOR_AWARE;
        mapped(
            screen,
            client,
            |p| physical || PhysicalToLogicalPointForPerMonitorDPI(Some(h), p).as_bool(),
            |point| {
                let previous = if physical {
                    None
                } else {
                    let before = SetThreadDpiAwarenessContext(context);
                    if before.0.is_null() {
                        return Err("off_target_window".into());
                    }
                    Some(before)
                };
                // MapWindowPoints also handles mirrored client areas. A
                // zero offset is legitimate when the last error is zero.
                SetLastError(ERROR_SUCCESS);
                let moved = MapWindowPoints(None, Some(h), std::slice::from_mut(point));
                let success = moved != 0 || GetLastError() == ERROR_SUCCESS;
                if let Some(previous) = previous
                    && SetThreadDpiAwarenessContext(previous).0.is_null()
                {
                    return Err(INPUT_INTERRUPTED.into());
                }
                success.then_some(()).ok_or_else(|| "off_target_window".into())
            },
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inherited_virtualization_needs_a_verified_thread_override() {
        let physical = std::cell::Cell::new(false);
        assert!(ensure_physical(|| true, || unreachable!()).is_ok());
        assert!(ensure_physical(|| false, || true).is_err());
        assert!(ensure_physical(|| false, || false).is_err());
        assert!(
            ensure_physical(
                || physical.get(),
                || {
                    physical.set(true);
                    true
                }
            )
            .is_ok()
        );
    }

    #[test]
    fn physical_hit_test_and_logical_message_agree_at_125_percent_on_a_negative_origin_display() {
        // A 1920 x 1080 private region reduced to 1536 x 864 for the planner.
        let map = freefall_client_core::plan::Mapping {
            region: [-1920.0, 0.0, 1920.0, 1080.0],
            frame: [1536, 864],
        };
        let (x, y) = map.to_global(400, 200).unwrap();
        let screen = POINT {
            x: x.floor() as i32,
            y: y.floor() as i32,
        };
        assert_eq!((screen.x, screen.y), (-1420, 250));
        let logical = |p: &mut POINT| {
            p.x = p.x * 4 / 5;
            p.y = p.y * 4 / 5;
            true
        };
        let local = |p: &mut POINT| {
            p.x -= -1200;
            p.y -= 160;
            Ok(())
        };
        let click = mapped(screen, true, logical, local).unwrap();
        assert_eq!(click, background::point_lparam(64, 40));
        let wheel = mapped(screen, false, logical, |_| unreachable!()).unwrap();
        assert_eq!(wheel, background::point_lparam(-1136, 200));
    }

    #[test]
    fn native_coordinates_are_not_scaled_twice_and_failures_never_wrap() {
        let p = POINT { x: -1, y: 4 };
        assert_eq!(
            mapped(p, true, |_| true, |_| Ok(())).unwrap(),
            background::point_lparam(-1, 4)
        );
        assert!(mapped(p, true, |_| false, |_| unreachable!()).is_err());
        assert!(mapped(p, true, |_| true, |_| Err("invalid".into())).is_err());
        for x in [-32769, 32768] {
            assert!(mapped(POINT { x, y: 0 }, false, |_| true, |_| unreachable!()).is_err());
        }
    }
}
