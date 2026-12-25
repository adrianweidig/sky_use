import Foundation
import FreefallCore

extension SessionConfig {
    // The persistent queue ID is a namespace for one installation. It is
    // never a substitute for the per-process mutual owner proof.
    public var localQueueKey: String? {
        guard let queueKey, Self.validQueueKey(queueKey), ownerToken?.isEmpty == false,
              captureEnabled, !blankFrames, !capture.includeOwnWindows, requestedDisplays == nil,
              brainURL.scheme == "ws", brainURL.user == nil, brainURL.password == nil,
              brainURL.path == "/v1/session", brainURL.query == nil, brainURL.fragment == nil,
              BrainLaunch.localEndpoint(brainURL.absoluteString) != nil else { return nil }
        if captureMode == .app {
            guard isPrivate, let targetApp, !targetApp.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                  !NeverTouchApps.blocksTarget(targetApp: targetApp, bundleID: nil, ids: neverTouchBundleIDs)
            else { return nil }
        } else if targetApp != nil { return nil }
        return queueKey
    }

    public static func validQueueKey(_ key: String) -> Bool {
        key.utf8.count == 32 && key.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
}

/// A snapshot identifies a queue revision. Discard actions tied to stale
/// rows, including a late Resume click from an older session.
struct PendingRequests {
    private(set) var snapshot: QueueUpdated?
    private(set) var pausing = false
    private(set) var resuming = false
    private(set) var ticket: UUID?
    private var timestamp: Double?

    mutating func record(at time: Double) -> Bool {
        guard time.isFinite, time >= (timestamp ?? 0) else { return false }
        timestamp = time
        return true
    }

    mutating func begin(resume: Bool = false) {
        ticket = UUID()
        resuming = resume
    }

    mutating func cancelChange() {
        ticket = nil
        pausing = false
        resuming = false
    }

    mutating func pause() -> Bool {
        guard !pausing, resuming || snapshot?.paused == false else { return false }
        begin()
        pausing = true
        return true
    }

    mutating func receive(_ next: QueueUpdated, mode: InputMode, contextValid: Bool) -> Bool {
        let first = snapshot == nil
        snapshot = next
        if next.paused || !pausing { cancelChange() }
        let unsafe = !next.items.isEmpty && (first || !contextValid || !next.canStart(in: mode))
        return unsafe && pause()
    }

    func accepts(_ expected: QueueUpdated) -> Bool {
        ticket == nil && snapshot == expected && expected.valid
    }
}

extension ClientSession {
    public var queueVerified: Bool {
        config.localQueueKey != nil && expectedBrainProof != nil && brainVerified
            && sessionID != nil && !closed && connection.isOpen
    }

    public var queueReady: Bool {
        queueVerified && canUseSharedFrame && !microphoneCapturing && live == nil
            && activeWatchID == nil && tutorialID == nil && !recovery.rejects(nil)
            && history.latest != nil && lastFrameSeq > 0 && capturer?.canSendFrames == true
    }

    func receiveRequests(_ env: Envelope) {
        guard queueVerified, env.session == sessionID, pendingRequests.record(at: env.ts) else { return }
        guard let next = try? env.payload(QueueUpdated.self), next.valid else {
            // Unreadable state cannot justify another task.
            userStop()
            events.error(ErrorEvent(code: "queue", message: "Invalid queue. Reconnect and review the waiting tasks."))
            return
        }
        let resume = pendingRequests.resuming && !next.paused && queueReady
        let pause = pendingRequests.receive(next, mode: config.mode, contextValid: queueReady && (!stopped || resume))
        if resume { resumeInput() }
        if pause { requestPause() }
        events.queueUpdated(next)
    }

    private func awaitQueueUpdate() {
        guard let ticket = pendingRequests.ticket else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in
            guard let self, self.pendingRequests.ticket == ticket, self.queueVerified else { return }
            // Never resend an uncertain change. Interrupt and wait for a fresh snapshot.
            self.pendingRequests = PendingRequests()
            self.userStop()
            self.events.error(ErrorEvent(code: "queue", message: "Queue did not respond. Review the list or reconnect."))
        }
    }

    public func enqueue(_ text: String, in expected: QueueUpdated) -> Bool {
        guard queueReady, pendingRequests.accepts(expected), expected.items.count < QueueUpdated.maxItems,
              QueueUpdated.accepts(text) else { return false }
        pendingRequests.begin()
        send(EventType.queueAdd, ["text": text])
        awaitQueueUpdate()
        return true
    }

    public func cancelQueued(_ id: Int, in expected: QueueUpdated) -> Bool {
        guard queueVerified, pendingRequests.accepts(expected), expected.items.contains(where: { $0.id == id })
        else { return false }
        pendingRequests.begin()
        send(EventType.queueCancel, ["id": id])
        awaitQueueUpdate()
        return true
    }

    public func reorderQueue(_ ids: [Int], in expected: QueueUpdated) -> Bool {
        let old = expected.items.map(\.id)
        guard queueVerified, pendingRequests.accepts(expected), ids != old,
              ids.count == old.count, Set(ids) == Set(old) else { return false }
        pendingRequests.begin()
        send(EventType.queueReorder, ["ids": ids])
        awaitQueueUpdate()
        return true
    }

    public func pauseQueue() {
        guard queueVerified, pendingRequests.pause() else { return }
        requestPause()
    }

    private func requestPause() {
        send(EventType.queuePause, [String: String]())
        awaitQueueUpdate()
    }

    public func resumeQueue(_ expected: QueueUpdated) -> Bool {
        guard queueReady, pendingRequests.accepts(expected), expected.paused,
              expected.canStart(in: config.mode) else { return false }
        pendingRequests.begin(resume: true)
        send(EventType.queueResume, [String: String]())
        awaitQueueUpdate()
        return true
    }
}
