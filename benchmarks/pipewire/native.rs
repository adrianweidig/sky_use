// Include only in a private test copy of linux/src/pw.rs. No portal or desktop.
use super::{FrameSource, PipeWireFrames, RawFrame, Stream, pixels};
use std::io::Write;
use std::os::fd::OwnedFd;
use std::os::unix::{fs::FileTypeExt, net::UnixStream};
use std::path::Path;
use std::time::{Duration, Instant};
use std::{env, fs, thread};

const TEST: &str = "pw::synthetic_raw_video::blue_serial_stops_without_fallback";
const RUNTIME: &str = "/tmp/skyuse-runtime";
const SIZE: [u32; 2] = [320, 180];

fn private_fixture() -> Stream {
    for arg in ["--ignored", "--exact", TEST] {
        assert!(env::args().any(|a| a == arg), "missing {arg}");
    }
    assert_eq!(env::var("SKYUSE_PRIVATE_SOURCE_FIXTURE").as_deref(), Ok("1"));
    assert!(Path::new("/.dockerenv").is_file());
    for key in ["DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY", "MIR_SOCKET"] {
        assert!(env::var_os(key).is_none(), "unexpected display variable {key}");
    }
    assert!(!Path::new("/tmp/.X11-unix").exists());
    let mut net = fs::read_dir("/sys/class/net").unwrap();
    assert_eq!(net.next().unwrap().unwrap().file_name(), "lo");
    assert!(net.next().is_none(), "unexpected interface");
    for entry in fs::read_dir("/dev").unwrap() {
        let name = entry.unwrap().file_name();
        assert!(matches!(name.to_str().unwrap(), "core" | "fd" | "full" | "mqueue" | "null" |
            "ptmx" | "pts" | "random" | "shm" | "stderr" | "stdin" | "stdout" | "tty" |
            "urandom" | "zero"), "unexpected device in synthetic guest");
    }
    assert_eq!(env::var("XDG_RUNTIME_DIR").as_deref(), Ok(RUNTIME));
    assert_eq!(fs::canonicalize(RUNTIME).unwrap(), Path::new(RUNTIME));
    let socket = Path::new(RUNTIME).join("pipewire-0");
    assert!(fs::symlink_metadata(socket).unwrap().file_type().is_socket());
    let number = |name| env::var(name).unwrap().parse::<u64>().unwrap();
    let red = u32::try_from(number("SKYUSE_PW_RED_ID")).unwrap();
    let blue = u32::try_from(number("SKYUSE_PW_BLUE_ID")).unwrap();
    let red_serial = number("SKYUSE_PW_RED_SERIAL");
    let blue_serial = number("SKYUSE_PW_BLUE_SERIAL");
    assert!(red != blue && red > 0 && blue > 0 && red != u32::MAX && blue != u32::MAX);
    assert!(red_serial != blue_serial && red_serial > 0 && blue_serial > 0);
    println!("synthetic only: red={red}/{red_serial} selected_blue={blue}/{blue_serial}");
    Stream { node: blue, serial: Some(blue_serial), ..Stream::default() }
}

fn check_blue(frame: &RawFrame) -> Instant {
    assert_eq!([frame.width, frame.height], SIZE);
    let rgb = pixels::to_rgb(&frame.data, frame.width, frame.height, frame.stride, frame.format).unwrap();
    assert_eq!(rgb.len(), 320 * 180 * 3);
    assert!(rgb.chunks_exact(3).all(|p| p[0] <= 16 && p[1] <= 16 && p[2] >= 239),
            "non-blue pixels delivered by private stream");
    frame.captured_at.expect("missing PipeWire capture timestamp")
}

#[test]
#[ignore = "only the isolated two-publisher PipeWire guest"]
fn blue_serial_stops_without_fallback() {
    let binding = private_fixture();
    let fd = OwnedFd::from(UnixStream::connect(Path::new(RUNTIME).join("pipewire-0")).unwrap());
    let source = PipeWireFrames::start(fd.into(), &binding, true).expect("start private source");
    let start = Instant::now();
    let mut last = None;
    let mut distinct = 0;
    while distinct < 3 {
        let remaining = Duration::from_secs(10).saturating_sub(start.elapsed());
        assert!(!remaining.is_zero(), "timed out waiting for three fresh blue frames");
        let stamp = check_blue(&source.wait_frame(remaining).expect("initial blue frame"));
        assert!(Some(stamp) >= last, "capture timestamp regressed");
        if Some(stamp) != last {
            last = Some(stamp);
            distinct += 1;
        }
        thread::sleep(Duration::from_millis(10));
    }
    source.validate_pending(SIZE).expect("blue frame still available");
    println!("fresh_blue={distinct} size=320x180 elapsed_ms={}", start.elapsed().as_millis());
    // The parent stops only the blue publisher. Keep red and the daemon running.
    let ready = Instant::now();
    println!("READY_BLUE");
    std::io::stdout().flush().unwrap();

    let mut absent_since = None;
    loop {
        assert!(ready.elapsed() < Duration::from_secs(10),
                "blue stream failed to release its frame, last age_ms={}", last.unwrap().elapsed().as_millis());
        match source.wait_frame(Duration::ZERO) {
            Ok(frame) => {
                let stamp = check_blue(&frame);
                assert!(Some(stamp) >= last, "capture timestamp regressed");
                if Some(stamp) != last {
                    last = Some(stamp);
                    distinct += 1;
                }
                absent_since = None;
            }
            Err(reason) => {
                let since = absent_since.get_or_insert_with(Instant::now);
                assert!(source.validate_pending(SIZE).is_err(), "pending frame still accepted");
                if since.elapsed() >= Duration::from_secs(2) {
                    let state = match source.latest_size() {
                        Err(_) => "terminal_error",
                        Ok(None) => "cleared_slot",
                        Ok(Some(_)) => panic!("a source reappeared"),
                    };
                    assert!(!matches!(source.slot.latest(), Ok(Some(_))), "cached frame remains");
                    println!("END_BLUE state={state} fresh_blue={distinct} nonblue=0 \
                              absent_after_ready_ms={} absent_ms={} reason={reason:?}",
                              since.duration_since(ready).as_millis(), since.elapsed().as_millis());
                    break;
                }
            }
        }
        thread::sleep(Duration::from_millis(10));
    }
}
