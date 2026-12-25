//! Frames of a portal ScreenCast stream from PipeWire (Linux, `pipewire`
//! feature). The PipeWire loop runs on its own thread and keeps the newest
//! frame in a [`FrameSlot`]; capture takes a copy when it needs one.
//!
//! Two formats are offered, both 32-bit RGB: first the plain one, which
//! compositors answer with shared-memory buffers, then the same with the
//! linear DMA-BUF modifier, for compositors such as niri that only share
//! DMA-BUFs and require a modifier (public #1495). A linear DMA-BUF is mapped
//! read-only and copied; tiled layouts are never offered, since the CPU
//! cannot read them as rows of pixels. If no format matches, the stream's
//! error stops capture at once.
//!
//! Once a format is negotiated, `SPA_PARAM_Buffers` explicitly advertises
//! `MemFd | MemPtr` (and `DmaBuf` under the linear format) so compositors and
//! WirePlumber activate the link with buffers the CPU can read.
//!
//! PipeWire is connected without `MAP_BUFFERS`: wlroots-based portals can send
//! `MemFd` buffers without `SPA_DATA_FLAG_READABLE`, which causes PipeWire's
//! automatic mapping to fault on read. [`copy_from_fd`] reads each `MemFd`
//! chunk via `pread` after validating the file bounds, avoiding both read-flag
//! faults and `SIGBUS` on truncation.
//!
//! Building this feature requires libpipewire-0.3 and clang.

use std::cell::RefCell;
use std::os::fd::{BorrowedFd, RawFd};
use std::os::unix::fs::FileExt;
use std::rc::Rc;
use std::sync::Arc;
use std::time::Duration;

use pipewire as pw;
use pw::properties::properties;
use pw::spa;
use pw::spa::param::video::VideoFormat;
use pw::spa::pod::Pod;
use pw::stream::StreamState;

use crate::frames::{FrameSlot, RawFrame, Skip};
use crate::pixels::{self, PixelFormat};
use crate::portal::{Link, RemoteNode, Stream, link_target, stream_failed};
use crate::portal_dbus::FrameSource;

// Some compositors offer one fixed frame rate instead of a range (COSMIC
// offers 60/1), so the range asked for must reach past it, or negotiation
// fails with "no more output formats" and no frame ever arrives. 5/1 stays
// the preferred rate where the compositor offers a range.
const MAX_FRAMERATE: u32 = 360;

// Spelled out: the `pw::keys` constants for these sit behind newer
// pipewire-rs version features than this crate enables.
const OBJECT_SERIAL: &str = "object.serial";
const TARGET_OBJECT: &str = "target.object";
/// WirePlumber links a stream whose target is missing to the default
/// source (a camera, for video) unless told not to.
const DONT_FALLBACK: &str = "node.dont-fallback";
const DONT_RECONNECT: &str = "node.dont-reconnect";
/// `DRM_FORMAT_MOD_LINEAR`: rows of pixels, the only DMA-BUF layout read here.
const MOD_LINEAR: i64 = 0;
/// `SPA_VIDEO_FLAG_MODIFIER`: the negotiated format carries a modifier.
/// Spelled out: libspa's constant sits behind a version feature.
const VIDEO_FLAG_MODIFIER: u32 = 1 << 2;

pub struct PipeWireFrames {
    slot: Arc<FrameSlot>,
    stop: pw::channel::Sender<()>,
}

impl FrameSource for PipeWireFrames {
    fn latest_size(&self) -> Result<Option<[u32; 2]>, String> {
        self.slot.latest_size()
    }

    fn wait_frame(&self, timeout: Duration) -> Result<RawFrame, String> {
        self.slot.wait_frame(timeout)
    }
}

impl Drop for PipeWireFrames {
    fn drop(&mut self) {
        let _ = self.stop.send(());
    }
}

fn layout(f: VideoFormat) -> Option<PixelFormat> {
    // Little-endian 32-bit words: BGRx bytes are B, G, R, x.
    match f {
        VideoFormat::BGRx | VideoFormat::BGRA => Some(PixelFormat::BGRX),
        VideoFormat::RGBx | VideoFormat::RGBA => Some(PixelFormat::RGBX),
        _ => None,
    }
}

/// Copies `len` bytes at `start` from a borrowed `memfd` using `pread`.
/// Duplicates the descriptor via `F_DUPFD_CLOEXEC` before constructing a `File`
/// so the caller's descriptor ownership is respected and never closed here.
/// Refuses zero lengths or ranges past the end of the file without mapping
/// memory that could `SIGBUS`.
pub fn copy_from_fd(fd: BorrowedFd<'_>, start: usize, len: usize) -> Option<Vec<u8>> {
    if len == 0 {
        return None;
    }
    let offset = u64::try_from(start).ok()?;
    let file = std::fs::File::from(fd.try_clone_to_owned().ok()?);
    let file_len = file.metadata().ok()?.len();
    pixels::span_in(start, len, file_len)?;
    let mut out = vec![0u8; len];
    file.read_exact_at(&mut out, offset).ok()?;
    Some(out)
}

/// The Niri exporter in #2005 advertises a full linear DMA-BUF as a
/// one-byte chunk in a one-byte block (#2371). Only that pair may defer
/// the size check to the descriptor. A short SHM chunk is never a marker.
fn chunk_layout(
    [width, height]: [u32; 2],
    stride: i32,
    size: usize,
    flags: spa::buffer::ChunkFlags,
    linear_marker: bool,
) -> Result<(usize, usize), Skip> {
    // SPA_CHUNK_FLAG_EMPTY (spa/buffer/buffer.h), absent from libspa 0.9.
    const EMPTY: i32 = 1 << 1;
    if flags.contains(spa::buffer::ChunkFlags::CORRUPTED) {
        return Err(Skip::Corrupted);
    }
    if flags.bits() & EMPTY != 0 || size == 0 {
        return Err(Skip::Empty);
    }
    let stride = if stride == 0 {
        (width as usize).checked_mul(4).ok_or(Skip::ShortBuffer)?
    } else {
        usize::try_from(stride).map_err(|_| Skip::ShortBuffer)?
    };
    let need = pixels::frame_bytes(width as usize, height as usize, stride).ok_or(Skip::ShortBuffer)?;
    if size < need && !(size == 1 && linear_marker) {
        return Err(Skip::ShortBuffer);
    }
    Ok((stride, need))
}

/// Read `len` bytes starting at `offset` from a PipeWire buffer data block.
/// `linear`: the negotiated format carries the linear modifier, so a DMA-BUF
/// is rows of pixels; a DMA-BUF under any other format is not read.
fn read_buffer(d: &mut spa::buffer::Data, offset: usize, len: usize, linear: bool) -> Result<Vec<u8>, Skip> {
    match d.type_() {
        spa::buffer::DataType::MemPtr => {
            let bytes = d.data().ok_or(Skip::NotMapped)?;
            let end = offset.checked_add(len).ok_or(Skip::ShortBuffer)?;
            bytes.get(offset..end).map(<[u8]>::to_vec).ok_or(Skip::ShortBuffer)
        }
        spa::buffer::DataType::MemFd => {
            let raw = d.as_raw();
            let fd = RawFd::try_from(raw.fd)
                .ok()
                .filter(|&fd| fd >= 0)
                .ok_or(Skip::ShortBuffer)?;
            let start = pixels::buffer_start(raw.mapoffset, raw.maxsize, offset, len).ok_or(Skip::ShortBuffer)?;
            // SAFETY: PipeWire keeps `raw.fd` open for the duration of this dequeued buffer.
            let borrowed = unsafe { BorrowedFd::borrow_raw(fd) };
            copy_from_fd(borrowed, start, len).ok_or(Skip::ShortBuffer)
        }
        spa::buffer::DataType::DmaBuf if linear => {
            let raw = d.as_raw();
            let fd = RawFd::try_from(raw.fd).map_err(|_| Skip::ShortBuffer)?;
            read_dmabuf(fd, raw.mapoffset as usize, offset, len).ok_or(Skip::ShortBuffer)
        }
        _ => Err(Skip::NotMapped),
    }
}

/// Copies `len` bytes at `offset` out of a DMA-BUF, mapped read-only and
/// bracketed by `DMA_BUF_IOCTL_SYNC` so the GPU's writes are visible.
/// `PW_STREAM_FLAG_MAP_BUFFERS` maps no DMA-BUF, so `Data::data` is `None`
/// for them. PipeWire's `maxsize` is not a bound for a DMA-BUF (niri sets
/// it to 1), so it is ignored: the bound is the size the buffer itself
/// reports through `lseek(SEEK_END)`. Refuse an unknown extent as even a
/// successful mapping can still fault during readback.
/// https://docs.pipewire.org/page_dma_buf.html
/// From public #1496 by pdl-clay; maxsize ignored from public #1857 by sx4im.
fn read_dmabuf(fd: i32, map_offset: usize, offset: usize, len: usize) -> Option<Vec<u8>> {
    const PROT_READ: i32 = 1;
    const MAP_SHARED: i32 = 1;
    const MAP_FAILED: *mut std::ffi::c_void = !0usize as *mut std::ffi::c_void;
    const DMA_BUF_IOCTL_SYNC: std::ffi::c_ulong = 0x4008_6200;
    const DMA_BUF_SYNC_READ: u64 = 1 << 0;
    const DMA_BUF_SYNC_END: u64 = 1 << 2;

    #[repr(C)]
    struct DmaBufSync {
        flags: u64,
    }

    unsafe extern "C" {
        fn mmap(
            addr: *mut std::ffi::c_void,
            length: usize,
            prot: i32,
            flags: i32,
            fd: i32,
            offset: std::ffi::c_long,
        ) -> *mut std::ffi::c_void;
        fn lseek(fd: i32, offset: std::ffi::c_long, whence: i32) -> std::ffi::c_long;
        fn munmap(addr: *mut std::ffi::c_void, length: usize) -> i32;
        fn ioctl(fd: i32, request: std::ffi::c_ulong, ...) -> i32;
    }

    let relative_end = offset.checked_add(len)?;
    let start = map_offset.checked_add(offset)?;
    let end = start.checked_add(len)?;
    if fd < 0 || len == 0 || end > isize::MAX as usize {
        return None;
    }
    // SAFETY: fd is the buffer's descriptor, valid while process() runs.
    // DMA-BUF supports SEEK_END and SEEK_SET with zero displacement.
    // The read-only mapping is released after copying the requested bytes.
    unsafe {
        const SEEK_END: i32 = 2;
        const SEEK_SET: i32 = 0;
        let size = lseek(fd, 0, SEEK_END);
        if size >= 0 {
            let _ = lseek(fd, 0, SEEK_SET);
            if end > size as usize {
                return None;
            }
        } else {
            return None;
        }

        // Prefer the short mapping even for very large offsets. Some GPU
        // exporters reject nonzero mmap offsets with EINVAL. Only retry
        // with the prefix when the entire range fits the descriptor.
        let mut map_len = relative_end;
        let mut skip = offset;
        let mut ptr = mmap(
            std::ptr::null_mut(),
            map_len,
            PROT_READ,
            MAP_SHARED,
            fd,
            std::ffi::c_long::try_from(map_offset).ok()?,
        );
        if ptr == MAP_FAILED
            && map_offset != 0
            && std::io::Error::last_os_error().kind() == std::io::ErrorKind::InvalidInput
        {
            map_len = end;
            skip = start;
            ptr = mmap(std::ptr::null_mut(), map_len, PROT_READ, MAP_SHARED, fd, 0);
        }
        if ptr == MAP_FAILED {
            return None;
        }
        let mut sync = DmaBufSync {
            flags: DMA_BUF_SYNC_READ,
        };
        let _ = ioctl(fd, DMA_BUF_IOCTL_SYNC, &mut sync);
        let bytes = std::slice::from_raw_parts((ptr as *const u8).add(skip), len).to_vec();
        sync.flags = DMA_BUF_SYNC_READ | DMA_BUF_SYNC_END;
        let _ = ioctl(fd, DMA_BUF_IOCTL_SYNC, &mut sync);
        munmap(ptr, map_len);
        Some(bytes)
    }
}

/// One `EnumFormat` pod: 32-bit RGB at any size, and with `linear` the
/// linear DMA-BUF modifier, marked mandatory so only a compositor that
/// shares DMA-BUFs matches it.
fn format_pod(linear: bool) -> Result<Vec<u8>, String> {
    use spa::param::format::{FormatProperties, MediaSubtype, MediaType};
    let mut properties = vec![
        spa::pod::property!(FormatProperties::MediaType, Id, MediaType::Video),
        spa::pod::property!(FormatProperties::MediaSubtype, Id, MediaSubtype::Raw),
        spa::pod::property!(
            FormatProperties::VideoFormat,
            Choice,
            Enum,
            Id,
            VideoFormat::BGRx,
            VideoFormat::BGRx,
            VideoFormat::BGRA,
            VideoFormat::RGBx,
            VideoFormat::RGBA
        ),
        spa::pod::property!(
            FormatProperties::VideoSize,
            Choice,
            Range,
            Rectangle,
            spa::utils::Rectangle {
                width: 1920,
                height: 1080
            },
            spa::utils::Rectangle { width: 1, height: 1 },
            spa::utils::Rectangle {
                width: 8192,
                height: 8192
            }
        ),
        spa::pod::property!(
            FormatProperties::VideoFramerate,
            Choice,
            Range,
            Fraction,
            spa::utils::Fraction { num: 5, denom: 1 },
            spa::utils::Fraction { num: 0, denom: 1 },
            spa::utils::Fraction {
                num: MAX_FRAMERATE,
                denom: 1
            }
        ),
    ];
    if linear {
        properties.push(spa::pod::Property {
            key: FormatProperties::VideoModifier.as_raw(),
            flags: spa::pod::PropertyFlags::MANDATORY,
            value: spa::pod::Value::Long(MOD_LINEAR),
        });
    }
    let obj = spa::pod::Object {
        type_: spa::utils::SpaTypes::ObjectParamFormat.as_raw(),
        id: spa::param::ParamType::EnumFormat.as_raw(),
        properties,
    };
    spa::pod::serialize::PodSerializer::serialize(std::io::Cursor::new(Vec::new()), &spa::pod::Value::Object(obj))
        .map(|v| v.0.into_inner())
        .map_err(|_| "pipewire: format pod".to_string())
}

/// The formats offered, in order of preference: shared memory first, as
/// before #1495, so compositors that offer both keep giving it; then linear
/// DMA-BUF for those that require a modifier.
fn format_pods() -> Result<[Vec<u8>; 2], String> {
    Ok([format_pod(false)?, format_pod(true)?])
}

/// Whether a negotiated format names the linear modifier. A format with no
/// modifier reads as modifier 0 too, so the flag is checked first.
fn is_linear(info: spa::param::video::VideoInfoRaw) -> bool {
    info.flags().bits() & VIDEO_FLAG_MODIFIER != 0 && info.modifier() == MOD_LINEAR as u64
}

/// Advertise `SPA_PARAM_Buffers` (`MemFd | MemPtr`, 1 block, 1..=8 buffers)
/// after format negotiation so compositors allocate CPU-readable buffers.
/// Under the linear format (`linear`) `DmaBuf` is allowed too: a compositor
/// that requires a modifier only shares DMA-BUFs.
fn negotiate_buffers(stream: &pw::stream::Stream, linear: bool) {
    let data_types: i32 = buffer_types(linear);
    let buf_obj = spa::pod::Object {
        type_: spa::utils::SpaTypes::ObjectParamBuffers.as_raw(),
        id: spa::param::ParamType::Buffers.as_raw(),
        properties: vec![
            spa::pod::Property {
                key: spa::sys::SPA_PARAM_BUFFERS_buffers,
                flags: spa::pod::PropertyFlags::empty(),
                value: spa::pod::Value::Choice(spa::pod::ChoiceValue::Int(spa::utils::Choice(
                    spa::utils::ChoiceFlags::empty(),
                    spa::utils::ChoiceEnum::Range {
                        default: 2,
                        min: 1,
                        max: 8,
                    },
                ))),
            },
            spa::pod::Property {
                key: spa::sys::SPA_PARAM_BUFFERS_blocks,
                flags: spa::pod::PropertyFlags::empty(),
                value: spa::pod::Value::Int(1),
            },
            spa::pod::Property {
                key: spa::sys::SPA_PARAM_BUFFERS_dataType,
                flags: spa::pod::PropertyFlags::empty(),
                value: spa::pod::Value::Choice(spa::pod::ChoiceValue::Int(spa::utils::Choice(
                    spa::utils::ChoiceFlags::empty(),
                    spa::utils::ChoiceEnum::Flags {
                        default: data_types,
                        flags: vec![data_types],
                    },
                ))),
            },
        ],
    };
    if let Ok((cursor, _)) = spa::pod::serialize::PodSerializer::serialize(
        std::io::Cursor::new(Vec::new()),
        &spa::pod::Value::Object(buf_obj),
    ) {
        let bytes = cursor.into_inner();
        if let Some(pod) = Pod::from_bytes(&bytes) {
            let _ = stream.update_params(&mut [pod]);
        }
    }
}

/// The `SPA_PARAM_BUFFERS_dataType` flags: memory the CPU reads directly,
/// plus DMA-BUF under the linear format.
fn buffer_types(linear: bool) -> i32 {
    let mut types: i32 = (1 << spa::buffer::DataType::MemFd.as_raw()) | (1 << spa::buffer::DataType::MemPtr.as_raw());
    if linear {
        types |= 1 << spa::buffer::DataType::DmaBuf.as_raw();
    }
    types
}

struct Negotiated {
    format: Option<PixelFormat>,
    size: [u32; 2],
    active: bool,
    /// The format carries the linear modifier, so a DMA-BUF buffer is rows
    /// of pixels. A DMA-BUF under any other format is not read.
    linear: bool,
}

impl PipeWireFrames {
    /// `private`: the stream is a Private-mode window, so frames that are not
    /// drawn yet are dropped ([`FrameSlot::private`]).
    pub fn start(fd: zbus::OwnedFd, portal_stream: &Stream, private: bool) -> Result<PipeWireFrames, String> {
        let portal_stream = portal_stream.clone();
        let fd: std::os::fd::OwnedFd = fd.into();
        let slot = Arc::new(if private {
            FrameSlot::private()
        } else {
            FrameSlot::new()
        });
        let (stop, stop_rx) = pw::channel::channel::<()>();
        let (ready_tx, ready_rx) = std::sync::mpsc::channel::<Result<(), String>>();
        let state_slot = slot.clone();
        let param_slot = slot.clone();
        let proc_slot = slot.clone();
        let exit_slot = slot.clone();
        std::thread::Builder::new()
            .name("freefall-pipewire".into())
            .spawn(move || {
                let fail = |tx: &std::sync::mpsc::Sender<Result<(), String>>, e: pw::Error| {
                    let _ = tx.send(Err(format!("pipewire: {e}")));
                };
                pw::init();
                let mainloop = match pw::main_loop::MainLoopRc::new(None) {
                    Ok(m) => m,
                    Err(e) => return fail(&ready_tx, e),
                };
                let context = match pw::context::ContextRc::new(&mainloop, None) {
                    Ok(c) => c,
                    Err(e) => return fail(&ready_tx, e),
                };
                let core = match context.connect_fd_rc(fd, None) {
                    Ok(c) => c,
                    Err(e) => return fail(&ready_tx, e),
                };
                // Stop works from here on, the registry roundtrip included.
                let quit = mainloop.clone();
                let _stop = stop_rx.attach(mainloop.loop_(), move |_| quit.quit());
                let link = match remote_nodes(&mainloop, &core) {
                    Ok(Some(remote)) => link_target(&portal_stream, &remote),
                    Ok(None) => return,
                    Err(e) => Err(format!("pipewire: {e}")),
                };
                let link = match link {
                    Ok(l) => l,
                    Err(e) => {
                        let _ = ready_tx.send(Err(e));
                        return;
                    }
                };
                let mut props = properties! {
                    *pw::keys::MEDIA_TYPE => "Video",
                    *pw::keys::MEDIA_CATEGORY => "Capture",
                    *pw::keys::MEDIA_ROLE => "Screen",
                    DONT_FALLBACK => "true",
                    DONT_RECONNECT => "true",
                };
                let target = match link {
                    Link::Serial(serial) => {
                        props.insert(TARGET_OBJECT, serial.to_string());
                        None
                    }
                    Link::Node(node) => Some(node),
                };
                let stream = match pw::stream::StreamBox::new(&core, "freefall-capture", props) {
                    Ok(s) => s,
                    Err(e) => return fail(&ready_tx, e),
                };
                let state_quit = mainloop.clone();
                let listener = stream
                    .add_local_listener_with_user_data(Negotiated {
                        format: None,
                        size: [0, 0],
                        active: false,
                        linear: false,
                    })
                    .state_changed(move |_, n, _, new| match new {
                        StreamState::Error(msg) => {
                            // Format negotiation failing ("no more input formats",
                            // public #1495) ends here; no frame would ever come.
                            state_slot.fail(stream_failed(&msg));
                            state_quit.quit();
                        }
                        StreamState::Unconnected if n.active => {
                            state_slot
                                .fail("the compositor ended the screen-capture stream; run again to pick a new source");
                            state_quit.quit();
                        }
                        StreamState::Connecting | StreamState::Paused => {
                            state_slot.clear_frame();
                            n.active = true;
                        }
                        StreamState::Streaming => {
                            n.active = true;
                        }
                        StreamState::Unconnected => {}
                    })
                    .param_changed(move |stream, n, id, param| {
                        if id != spa::param::ParamType::Format.as_raw() {
                            return;
                        }
                        let Some(param) = param else {
                            n.format = None;
                            n.size = [0, 0];
                            n.linear = false;
                            param_slot.clear_frame();
                            return;
                        };
                        let mut info = spa::param::video::VideoInfoRaw::default();
                        if info.parse(param).is_err() {
                            n.format = None;
                            n.size = [0, 0];
                            n.linear = false;
                            param_slot.clear_frame();
                            param_slot.skip(Skip::NoFormat);
                            return;
                        }
                        let next_format = layout(info.format());
                        let next_size = [info.size().width, info.size().height];
                        if next_format.is_none() {
                            n.format = None;
                            n.size = [0, 0];
                            n.linear = false;
                            param_slot.clear_frame();
                            param_slot.skip(Skip::NoFormat);
                            return;
                        }
                        if n.format != next_format || n.size != next_size {
                            param_slot.clear_frame();
                        }
                        n.format = next_format;
                        n.size = next_size;
                        n.linear = is_linear(info);
                        negotiate_buffers(stream, n.linear);
                    })
                    .process(move |stream, n| {
                        let captured_at = std::time::Instant::now();
                        // Always dequeue first: leaving a buffer queued can stall the stream.
                        let Some(mut buffer) = stream.dequeue_buffer() else {
                            return;
                        };
                        let Some(format) = n.format else {
                            proc_slot.skip(Skip::NoFormat);
                            return;
                        };
                        let datas = buffer.datas_mut();
                        let Some(d) = datas.first_mut() else {
                            proc_slot.skip(Skip::ShortBuffer);
                            return;
                        };
                        let (offset, size, stride, flags) = {
                            let c = d.chunk();
                            (c.offset() as usize, c.size() as usize, c.stride(), c.flags())
                        };
                        let marker = n.linear && d.type_() == spa::buffer::DataType::DmaBuf && d.as_raw().maxsize == 1;
                        let (stride, need) = match chunk_layout(n.size, stride, size, flags, marker) {
                            Ok(pair) => pair,
                            Err(why) => {
                                proc_slot.clear_frame();
                                proc_slot.skip(why);
                                return;
                            }
                        };
                        let [w, h] = n.size;
                        match read_buffer(d, offset, need, n.linear) {
                            Ok(data) => proc_slot.put(RawFrame {
                                captured_at: Some(captured_at),
                                width: w,
                                height: h,
                                stride,
                                format,
                                data,
                            }),
                            Err(why) => {
                                proc_slot.clear_frame();
                                proc_slot.skip(why);
                            }
                        }
                    })
                    .register();
                let _listener = match listener {
                    Ok(l) => l,
                    Err(e) => return fail(&ready_tx, e),
                };
                let pods = match format_pods() {
                    Ok(p) => p,
                    Err(e) => {
                        let _ = ready_tx.send(Err(e));
                        return;
                    }
                };
                let (Some(plain), Some(linear)) = (Pod::from_bytes(&pods[0]), Pod::from_bytes(&pods[1])) else {
                    let _ = ready_tx.send(Err("pipewire: format pod".into()));
                    return;
                };
                let mut params = [plain, linear];
                if let Err(e) = stream.connect(
                    spa::utils::Direction::Input,
                    target,
                    pw::stream::StreamFlags::AUTOCONNECT,
                    &mut params,
                ) {
                    return fail(&ready_tx, e);
                }
                if ready_tx.send(Ok(())).is_err() {
                    return;
                }
                mainloop.run();
                exit_slot.fail("the screen-capture stream stopped");
            })
            .map_err(|e| format!("pipewire thread: {e}"))?;
        let frames = PipeWireFrames { slot, stop };
        // The portal's remote registry may never finish its first roundtrip.
        // Dropping frames also tells a waiting main loop to exit.
        wait_ready(&ready_rx, crate::portal::FIRST_FRAME_TIMEOUT)?;
        Ok(frames)
    }
}

fn wait_ready(rx: &std::sync::mpsc::Receiver<Result<(), String>>, timeout: Duration) -> Result<(), String> {
    match rx.recv_timeout(timeout) {
        Ok(result) => result,
        Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => Err("pipewire thread ended".into()),
        Err(std::sync::mpsc::RecvTimeoutError::Timeout) => Err("pipewire remote did not become ready in time".into()),
    }
}

/// The nodes the portal's PipeWire remote lists, after one core roundtrip.
/// `None` when the loop was stopped first.
fn remote_nodes(
    mainloop: &pw::main_loop::MainLoopRc,
    core: &pw::core::CoreRc,
) -> Result<Option<Vec<RemoteNode>>, pw::Error> {
    let registry = core.get_registry_rc()?;
    let nodes = Rc::new(RefCell::new(Vec::new()));
    let seen = nodes.clone();
    let _registry_listener = registry
        .add_listener_local()
        .global(move |g| {
            if g.type_ == pw::types::ObjectType::Node {
                let serial = g.props.and_then(|p| p.get(OBJECT_SERIAL)).and_then(|s| s.parse().ok());
                seen.borrow_mut().push(RemoteNode { id: g.id, serial });
            }
        })
        .register();
    let done = Rc::new(RefCell::new(false));
    let pending = core.sync(0)?;
    let (flag, quit) = (done.clone(), mainloop.clone());
    let _core_listener = core
        .add_listener_local()
        .done(move |id, seq| {
            if id == pw::core::PW_ID_CORE && seq == pending {
                *flag.borrow_mut() = true;
                quit.quit();
            }
        })
        .register();
    mainloop.run();
    if !*done.borrow() {
        return Ok(None);
    }
    Ok(Some(nodes.take()))
}

#[cfg(test)]
mod tests {
    #[test]
    fn niri_marker_requires_a_complete_bounded_descriptor() {
        use std::os::fd::AsRawFd;

        let flags = spa::buffer::ChunkFlags::empty();
        let shape = [1920, 1080];
        assert_eq!(chunk_layout(shape, 7680, 1, flags, true), Ok((7680, 8_294_400)));
        assert_eq!(chunk_layout(shape, 7680, 1, flags, false), Err(Skip::ShortBuffer));
        assert_eq!(chunk_layout(shape, 7680, 2, flags, true), Err(Skip::ShortBuffer));

        // A tiny local file models only the fd bounds and mapping offsets.
        // No real DMA-BUF, compositor or recording is involved.
        let path = std::env::temp_dir().join(format!("skyuse-chunk-{}.bin", std::process::id()));
        let mut file = std::fs::OpenOptions::new()
            .create_new(true)
            .read(true)
            .write(true)
            .open(&path)
            .unwrap();
        std::fs::remove_file(path).unwrap();
        file.write_all(&[0, 0, 0, 0, 1, 2, 3, 4]).unwrap();
        let (_, need) = chunk_layout([1, 1], 0, 1, flags, true).unwrap();
        assert_eq!(read_dmabuf(file.as_raw_fd(), 0, 4, need), Some(vec![1, 2, 3, 4]));
        assert_eq!(read_dmabuf(file.as_raw_fd(), 0, 5, need), None);
        assert_eq!(read_dmabuf(file.as_raw_fd(), 4, 1, need), None);
    }

    #[test]
    fn empty_corrupt_reversed_and_short_chunks_are_not_frames() {
        let flags = spa::buffer::ChunkFlags::empty();
        let empty = spa::buffer::ChunkFlags::from_bits_retain(1 << 1);
        let corrupt = spa::buffer::ChunkFlags::CORRUPTED;
        assert_eq!(chunk_layout([2, 2], 8, 16, empty, true), Err(Skip::Empty));
        assert_eq!(chunk_layout([2, 2], 8, 0, flags, true), Err(Skip::Empty));
        assert_eq!(chunk_layout([2, 2], 8, 16, corrupt, true), Err(Skip::Corrupted));
        assert_eq!(chunk_layout([2, 2], -8, 16, flags, false), Err(Skip::ShortBuffer));
        assert_eq!(chunk_layout([2, 2], 7, 16, flags, false), Err(Skip::ShortBuffer));
        assert_eq!(chunk_layout([2, 2], 12, 19, flags, false), Err(Skip::ShortBuffer));
        assert_eq!(chunk_layout([2, 2], 12, 20, flags, false), Ok((12, 20)));
        assert_eq!(chunk_layout([2, 2], 0, 16, flags, false), Ok((8, 16)));
    }

    #[test]
    fn a_missing_remote_roundtrip_cannot_block_client_start() {
        let (tx, rx) = std::sync::mpsc::channel();
        assert!(super::wait_ready(&rx, Duration::ZERO).unwrap_err().contains("in time"));
        tx.send(Err("connection closed".into())).unwrap();
        assert_eq!(super::wait_ready(&rx, Duration::ZERO).unwrap_err(), "connection closed");
        drop(tx);
        assert!(super::wait_ready(&rx, Duration::ZERO).unwrap_err().contains("ended"));
    }

    use std::io::Write;
    use std::os::fd::AsFd;

    use super::*;
    use spa::param::format::FormatProperties;
    use spa::pod::deserialize::PodDeserializer;
    use spa::pod::{Property, PropertyFlags, Value};

    #[test]
    fn copies_fd_ranges_safely_without_closing_descriptor() {
        let path = std::env::temp_dir().join(format!("freefall-pw-test-{}", std::process::id()));
        std::fs::File::create(&path)
            .unwrap()
            .write_all(&(0u8..100).collect::<Vec<_>>())
            .unwrap();
        let f = std::fs::File::open(&path).unwrap();
        let fd = f.as_fd();
        assert_eq!(copy_from_fd(fd, 10, 5), Some(vec![10, 11, 12, 13, 14]));
        // Reading again proves the borrowed fd was not closed and offset was untouched.
        assert_eq!(copy_from_fd(fd, 95, 5), Some(vec![95, 96, 97, 98, 99]));
        // Past the end of the file or empty length: safely refused.
        assert_eq!(copy_from_fd(fd, 98, 5), None);
        assert_eq!(copy_from_fd(fd, 0, 0), None);
        drop(f);
        let _ = std::fs::remove_file(&path);
    }

    fn properties(bytes: &[u8]) -> (u32, Vec<Property>) {
        let (_, value) = PodDeserializer::deserialize_from::<Value>(bytes).expect("pod parses");
        let Value::Object(obj) = value else {
            panic!("not an object: {value:?}")
        };
        assert_eq!(obj.type_, spa::utils::SpaTypes::ObjectParamFormat.as_raw());
        (obj.id, obj.properties)
    }

    fn find(props: &[Property], key: FormatProperties) -> Option<&Property> {
        props.iter().find(|p| p.key == key.as_raw())
    }

    #[test]
    fn the_plain_format_is_offered_first_and_linear_dma_buf_second() {
        // public #1495: niri marks Video:modifier mandatory, so an offer
        // without one never links. Both offers keep the same RGB layouts.
        let [plain, linear] = format_pods().unwrap();
        for bytes in [&plain, &linear] {
            let (id, props) = properties(bytes);
            assert_eq!(id, spa::param::ParamType::EnumFormat.as_raw());
            let Some(Property {
                value: Value::Choice(spa::pod::ChoiceValue::Id(choice)),
                ..
            }) = find(&props, FormatProperties::VideoFormat)
            else {
                panic!("no VideoFormat choice: {props:?}")
            };
            let spa::utils::ChoiceEnum::Enum { alternatives, .. } = &choice.1 else {
                panic!("VideoFormat is not an enum: {choice:?}")
            };
            let formats: Vec<_> = alternatives.iter().map(|id| VideoFormat::from_raw(id.0)).collect();
            assert_eq!(
                formats,
                [
                    VideoFormat::BGRx,
                    VideoFormat::BGRA,
                    VideoFormat::RGBx,
                    VideoFormat::RGBA
                ]
            );
            for f in formats {
                assert!(layout(f).is_some(), "{f:?} offered but not readable");
            }
        }
        let (_, plain) = properties(&plain);
        assert!(find(&plain, FormatProperties::VideoModifier).is_none());

        let (_, linear) = properties(&linear);
        let modifier = find(&linear, FormatProperties::VideoModifier).expect("modifier offered");
        // Linear only: a tiled or implicit layout would be read as garbage.
        assert_eq!(modifier.value, Value::Long(MOD_LINEAR));
        assert!(modifier.flags.contains(PropertyFlags::MANDATORY));
    }

    fn negotiated(modifier: Option<i64>) -> spa::param::video::VideoInfoRaw {
        use spa::param::format::{MediaSubtype, MediaType};
        let mut properties = vec![
            spa::pod::property!(FormatProperties::MediaType, Id, MediaType::Video),
            spa::pod::property!(FormatProperties::MediaSubtype, Id, MediaSubtype::Raw),
            spa::pod::property!(FormatProperties::VideoFormat, Id, VideoFormat::BGRx),
            spa::pod::property!(
                FormatProperties::VideoSize,
                Rectangle,
                spa::utils::Rectangle {
                    width: 640,
                    height: 480
                }
            ),
        ];
        if let Some(m) = modifier {
            properties.push(Property::new(FormatProperties::VideoModifier.as_raw(), Value::Long(m)));
        }
        let obj = spa::pod::Object {
            type_: spa::utils::SpaTypes::ObjectParamFormat.as_raw(),
            id: spa::param::ParamType::Format.as_raw(),
            properties,
        };
        let bytes =
            spa::pod::serialize::PodSerializer::serialize(std::io::Cursor::new(Vec::new()), &Value::Object(obj))
                .unwrap()
                .0
                .into_inner();
        let mut info = spa::param::video::VideoInfoRaw::default();
        info.parse(Pod::from_bytes(&bytes).unwrap()).unwrap();
        assert_eq!(info.size().width, 640);
        info
    }

    #[test]
    fn only_a_linear_modifier_lets_a_dma_buf_be_read() {
        assert!(is_linear(negotiated(Some(MOD_LINEAR))));
        // No modifier (shared memory, or an implicit DMA-BUF layout).
        assert!(!is_linear(negotiated(None)));
        // DRM_FORMAT_MOD_INVALID and a tiled modifier (I915_FORMAT_MOD_X_TILED).
        assert!(!is_linear(negotiated(Some(0x00ff_ffff_ffff_ffff))));
        assert!(!is_linear(negotiated(Some(0x0100_0000_0000_0001))));
    }

    #[test]
    fn a_mapped_buffer_copies_only_the_asked_bytes() {
        // A plain file maps like a DMA-BUF; the sync ioctl fails on it and
        // is ignored, as on a buffer that needs no sync.
        use std::os::fd::AsRawFd;
        let path = std::env::temp_dir().join(format!("freefall-dmabuf-{}", std::process::id()));
        let mut file = std::fs::File::create_new(&path).unwrap();
        // 64 KiB aligns on Linux systems with 4, 16 or 64 KiB pages. The
        // two regions differ, so accidentally mapping at zero cannot pass.
        let map_offset = 65_536;
        let mut bytes: Vec<u8> = (0..=255).cycle().take(map_offset * 2).collect();
        for b in &mut bytes[map_offset..] {
            *b ^= 0x7d;
        }
        file.write_all(&bytes).unwrap();
        let file = std::fs::File::open(&path).unwrap();
        let fd = file.as_raw_fd();
        // Exercise the stream's dispatch too. The chunk offset alone points
        // into the first region and must not select those bytes.
        let mut raw = spa::sys::spa_data {
            type_: spa::buffer::DataType::DmaBuf.as_raw(),
            flags: 0,
            fd: fd.into(),
            mapoffset: map_offset as u32,
            maxsize: 1, // A placeholder must not truncate the read.
            data: std::ptr::null_mut(),
            chunk: std::ptr::null_mut(),
        };
        // SAFETY: Data is transparent over spa_data. The file lives through
        // the reads, which take the chunk offset and length separately.
        let block = unsafe { &mut *std::ptr::from_mut(&mut raw).cast::<spa::buffer::Data>() };
        assert_eq!(read_buffer(block, 10, 20, false), Err(Skip::NotMapped));
        assert_eq!(
            read_buffer(block, 10, 20, true).unwrap(),
            bytes[map_offset + 10..map_offset + 30]
        );
        let remaining = bytes.len() - map_offset;
        assert_eq!(read_buffer(block, remaining - 1, 2, true), Err(Skip::ShortBuffer));

        assert_eq!(read_dmabuf(fd, 0, 10, 20).unwrap(), bytes[10..30]);
        assert_eq!(read_dmabuf(fd, 0, 4096, 4096).unwrap(), bytes[4096..8192]);
        // spa_data.mapoffset is the mmap base, not extra image bytes.
        assert_eq!(
            read_dmabuf(fd, map_offset, 0, 20).unwrap(),
            bytes[map_offset..map_offset + 20]
        );
        assert_eq!(
            read_dmabuf(fd, map_offset, 10, 20).unwrap(),
            bytes[map_offset + 10..map_offset + 30]
        );
        // An unaligned file offset forces the same EINVAL as a DMA-BUF
        // exporter that only accepts mmap at zero.
        assert_eq!(
            read_dmabuf(fd, map_offset + 1, 7, 20).unwrap(),
            bytes[map_offset + 8..map_offset + 28]
        );
        // An exact descriptor end works even with a nonzero mapping base.
        let tail = bytes.len() - 9;
        assert_eq!(read_dmabuf(fd, map_offset, remaining - 9, 9).unwrap(), bytes[tail..]);
        assert_eq!(read_dmabuf(fd, map_offset, remaining - 9, 10), None);
        assert_eq!(read_dmabuf(fd, map_offset + 1, remaining - 1, 1), None);
        assert_eq!(read_dmabuf(fd, map_offset, usize::MAX, 1), None);
        assert_eq!(read_dmabuf(fd, map_offset, 1, usize::MAX - map_offset), None);
        assert_eq!(read_dmabuf(fd, 0xffff_f000, 4103, 1), None);
        // Past the buffer's size, empty, or no descriptor: nothing is mapped.
        assert_eq!(read_dmabuf(fd, 0, bytes.len() - 1, 2), None);
        assert_eq!(read_dmabuf(fd, 0, 0, 0), None);
        assert_eq!(read_dmabuf(-1, 0, 0, 4), None);
        assert_eq!(read_dmabuf(fd, 0, usize::MAX, 2), None);
        assert_eq!(read_dmabuf(fd, usize::MAX, 0, 2), None);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn dma_buf_buffers_are_allowed_only_under_the_linear_format() {
        let dma = 1 << spa::buffer::DataType::DmaBuf.as_raw();
        let cpu = (1 << spa::buffer::DataType::MemFd.as_raw()) | (1 << spa::buffer::DataType::MemPtr.as_raw());
        assert_eq!(buffer_types(false), cpu);
        assert_eq!(buffer_types(true), cpu | dma);
    }
}
