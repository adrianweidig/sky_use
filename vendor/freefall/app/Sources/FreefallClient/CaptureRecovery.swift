import Foundation
import FreefallCore

/// A watchdog failure uses the same restart scheduling as a reported stop.
enum CaptureInterruption: Error { case display, silent }

struct CaptureRecovery {
    enum Phase { case ready, retiring, waitingForWake, failed }
    var phase = Phase.ready
    var blocked: Bool { phase != .ready }
    var waitingSince: Double?
    var invalidThrough: UInt32?
    var requiredProcess: ProcessIdentity?
    var previousDisplay: UInt32?

    func rejects(_ seq: UInt32?) -> Bool {
        if blocked || waitingSince != nil { return true }
        // An omitted sequence can use the current screen again. Explicit
        // references to the previous screen must never use that fallback.
        guard let seq, let invalidThrough else { return false }
        return seq <= invalidThrough
    }

    /// Keep a live source even if the pointer has moved since capture
    /// started. Only an unpinned screen session may choose a new display.
    func selectDisplay(_ displays: [DisplayGeometry], pointer: CGPoint) -> UInt32? {
        displays.first { $0.id == previousDisplay }?.id ??
            displays.first { $0.contains(pointer.x, pointer.y) }?.id ?? displays.first?.id
    }
}

extension ClientSession {
    /// Discard work and element references anchored in the old coordinate space.
    func invalidateCapture() {
        recovery.invalidThrough = lastFrameSeq
        halt(nack: .permission)
        frames.removeAll()
        history = FrameHistory(staleMs: history.staleMs, capacity: history.capacity)
        latest = nil
        tables.removeAll()
        lastTable = nil
        pendingElements = nil
    }

    /// Bound only the replacement's start. A healthy stream can withhold
    /// frames indefinitely while a password field cannot be masked.
    func watchCaptureStart(_ source: ScreenCapturer, task: Task<Void, Never>) {
        let deadline = DispatchWorkItem { [weak self, weak source] in
            guard let self, let source, self.restartsCapture(source),
                  self.captureStartTimeout != nil else { return }
            self.captureStartTimeout = nil
            source.stop()
            task.cancel()
            self.capturing = false
            if self.screensAsleep {
                self.recovery.phase = .waitingForWake
                return
            }
            self.recovery.phase = .failed
            self.recovery.waitingSince = nil
            let message = "Screen capture restart timed out. Reconnect to share again."
            self.events.error(ErrorEvent(code: "capture_start", message: message))
            self.overlay?.model.showError(message)
            if self.connection.isOpen { self.publishState(force: true) }
        }
        captureStartTimeout = deadline
        DispatchQueue.main.asyncAfter(deadline: .now() + 10, execute: deadline)
    }

    func cancelCaptureStartTimeout() {
        captureStartTimeout?.cancel()
        captureStartTimeout = nil
    }

    func retireStalledCapture(_ source: ScreenCapturer, reason: CaptureInterruption) {
        recovery.phase = .retiring
        source.retire { [weak self, weak source] stopped in
            guard let self, let source else { return }
            self.finishRetirement(of: source, reason: reason, stopped: stopped)
        }
        guard recovery.phase == .retiring else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self, weak source] in
            guard let self, let source else { return }
            self.finishRetirement(of: source, reason: reason, stopped: false)
        }
    }

    /// The timeout and the completion race on the main queue. A late
    /// completion after timeout cannot restart sharing.
    func finishRetirement(of source: ScreenCapturer, reason: CaptureInterruption, stopped: Bool) {
        guard restartsCapture(source), recovery.phase == .retiring else { return }
        guard stopped else {
            recovery.phase = .failed
            let message = "Screen capture stopped. Reconnect to share again."
            events.error(ErrorEvent(code: "capture_stopped", message: message))
            overlay?.model.showError(message)
            return
        }
        recovery.phase = .ready
        let why = reason == .display ? "capture: display changed" : "capture: no usable frames"
        scheduleCaptureRestart(of: source, why: why)
    }
}
