//! Local output for explicit `say` events. A private worker owns the OS voice
//! so opening a device cannot delay frame delivery or the stop monitor.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, Sender, SyncSender, TryRecvError};
use std::thread;
use std::time::Duration;

/// Created, used and dropped on the same thread, including COM initialization.
pub trait Speech {
    fn speak(&mut self, text: &str) -> Result<(), Unavailable>;
    fn playing(&mut self) -> Result<bool, Unavailable>;
    fn stop(&mut self);
}

/// The UI reports one fixed error message and never echoes backend diagnostics.
#[derive(Debug)]
pub struct Unavailable;

pub type OpenSpeech = fn() -> Option<Box<dyn Speech>>;

struct Line {
    generation: u64,
    text: String,
    _pending: Sender<()>,
}

pub(crate) struct Playback {
    queue: Option<SyncSender<Line>>,
    generation: Arc<AtomicU64>,
    unavailable: Arc<AtomicBool>,
    last: Option<Receiver<()>>,
    thread: thread::Thread,
    exited: Receiver<()>,
}

impl Playback {
    pub(crate) fn new(open: impl FnOnce() -> Option<Box<dyn Speech>> + Send + 'static) -> Option<Self> {
        let (queue, lines) = mpsc::sync_channel::<Line>(8);
        let (exit, exited) = mpsc::channel();
        let generation = Arc::new(AtomicU64::new(0));
        let id = generation.clone();
        let unavailable = Arc::new(AtomicBool::new(false));
        let failed = unavailable.clone();
        let worker = thread::Builder::new()
            .name("skyuse-speech".into())
            .spawn(move || {
                let _exit = exit;
                let Some(mut voice) = open() else {
                    failed.store(true, Ordering::Release);
                    return;
                };
                while let Ok(line) = lines.recv() {
                    let current = || id.load(Ordering::Acquire) == line.generation;
                    if !current() {
                        continue;
                    }
                    if voice.speak(&line.text).is_err() {
                        voice.stop();
                        failed.store(true, Ordering::Release);
                        return;
                    }
                    loop {
                        if !current() {
                            voice.stop();
                            break;
                        }
                        match voice.playing() {
                            Ok(false) => break,
                            Ok(true) => thread::park_timeout(Duration::from_millis(12)),
                            Err(_) => {
                                voice.stop();
                                failed.store(true, Ordering::Release);
                                return;
                            }
                        }
                    }
                    // Dropping the line signals completion, including every
                    // earlier sentence in the same FIFO.
                }
            })
            .ok()?;
        Some(Self {
            queue: Some(queue),
            generation,
            unavailable,
            last: None,
            thread: worker.thread().clone(),
            exited,
        })
    }

    pub(crate) fn queue(&mut self, text: String) {
        if self.failed() || text.trim().is_empty() {
            return;
        }
        let (pending, finished) = mpsc::channel();
        // Bound both the queued text and a Linux stdin write to one short
        // pipe packet. Never speak a prefix while dropping its qualification.
        if text.len() > 4096
            || self.queue.as_ref().is_none_or(|tx| {
                tx.try_send(Line {
                    generation: self.generation.load(Ordering::Acquire),
                    text,
                    _pending: pending,
                })
                .is_err()
            })
        {
            self.stop();
            self.unavailable.store(true, Ordering::Release);
        } else {
            self.last = Some(finished);
        }
    }

    pub(crate) fn busy(&self) -> bool {
        self.last
            .as_ref()
            .is_some_and(|rx| matches!(rx.try_recv(), Err(TryRecvError::Empty)))
    }

    pub(crate) fn failed(&self) -> bool {
        self.unavailable.load(Ordering::Acquire)
    }

    pub(crate) fn stop(&mut self) {
        self.generation.fetch_add(1, Ordering::AcqRel);
        self.last = None;
        self.thread.unpark();
    }
}

impl Drop for Playback {
    fn drop(&mut self) {
        self.stop();
        self.queue.take();
        // Allow the owned child/COM instance to stop. A hung audio driver
        // must never hold the whole client open.
        let _ = self.exited.recv_timeout(Duration::from_millis(250));
    }
}

#[cfg(test)]
pub(crate) use tests::Probe;

#[cfg(test)]
mod tests {
    use super::*;

    pub(crate) struct Probe {
        pub events: Sender<String>,
        pub hold: bool,
    }

    impl Speech for Probe {
        fn speak(&mut self, text: &str) -> Result<(), Unavailable> {
            self.events.send(text.into()).unwrap();
            Ok(())
        }

        fn playing(&mut self) -> Result<bool, Unavailable> {
            Ok(self.hold)
        }

        fn stop(&mut self) {
            let _ = self.events.send("[cancel]".into());
        }
    }

    #[test]
    fn speech_cancellation_during_slow_device_open_discards_the_old_request() {
        let (ready, wait) = mpsc::channel();
        let (events, rx) = mpsc::channel();
        let mut player = Playback::new(move || {
            wait.recv().unwrap();
            Some(Box::new(Probe { events, hold: false }))
        })
        .unwrap();
        player.queue("first".into());
        player.queue("second".into());
        assert!(player.busy());
        player.stop();
        player.queue("third".into());
        player.queue("fourth".into());
        ready.send(()).unwrap();
        assert_eq!(rx.recv_timeout(Duration::from_secs(2)).unwrap(), "third");
        assert_eq!(rx.recv_timeout(Duration::from_secs(2)).unwrap(), "fourth");
    }

    #[test]
    fn speech_missing_device_or_oversize_keeps_the_client_usable() {
        let player = Playback::new(|| None).unwrap();
        let _ = player.exited.recv_timeout(Duration::from_secs(2));
        assert!(player.failed());
        let (events, rx) = mpsc::channel();
        let mut player = Playback::new(move || Some(Box::new(Probe { events, hold: false }))).unwrap();
        player.queue("x".repeat(4097));
        assert!(player.failed() && !player.busy());
        drop(player);
        assert!(rx.try_recv().is_err());
    }
}
