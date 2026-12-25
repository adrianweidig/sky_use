import Foundation
import Testing
@testable import FreefallCore
@testable import FreefallClient

/// Synthetic protocol fixtures. No display, helper, socket or input.
@Suite struct QueueClientTests {
    private func local() -> SessionConfig {
        var c = SessionConfig()
        c.mode = .dryRun
        c.captureMode = .screen
        c.ownerToken = "test-owner"
        c.queueKey = String(repeating: "a1", count: 16)
        return c
    }

    @Test func capabilityRequiresAValidLocalOptIn() {
        let c = local()
        #expect(c.localQueueKey == c.queueKey)
        #expect(SessionConfig().localQueueKey == nil)
        for key in ["", String(repeating: "A", count: 32), String(repeating: "0", count: 33), "bad"] {
            var other = c
            other.queueKey = key
            #expect(other.localQueueKey == nil)
        }
        for endpoint in ["ws://remote.invalid/v1/session", "ws://localhost/v1/session?changed",
                         "ws://name@127.0.0.1/v1/session", "ws://localhost/other"] {
            var other = c
            other.brainURL = URL(string: endpoint)!
            #expect(other.localQueueKey == nil)
        }
        var invalid = c
        invalid.ownerToken = nil
        #expect(invalid.localQueueKey == nil)
        invalid = c
        invalid.capture.includeOwnWindows = true
        #expect(invalid.localQueueKey == nil)
        invalid = c
        invalid.captureMode = .app
        #expect(invalid.localQueueKey == nil)
        invalid.targetApp = "Fixture"
        #expect(invalid.localQueueKey == c.queueKey)
        invalid.neverTouchBundleIDs = ["fixture"]
        #expect(invalid.localQueueKey == nil)
    }

    @Test func restoresAndTargetChangesNeedAPause() {
        let first = QueueUpdated.Item(id: 1, text: "Preview", mode: "dry-run", compatible: true)
        var snapshot = QueueUpdated(paused: false, items: [first])
        var state = PendingRequests()
        let restore = state.receive(snapshot, mode: .dryRun, contextValid: true)
        #expect(restore && state.pausing)
        #expect(!state.accepts(snapshot))
        let duplicate = state.receive(snapshot, mode: .dryRun, contextValid: true)
        #expect(!duplicate)
        snapshot.paused = true
        _ = state.receive(snapshot, mode: .dryRun, contextValid: true)
        #expect(state.accepts(snapshot))
        #expect(!snapshot.canStart(in: .background))
        let stale = snapshot
        snapshot.paused = false
        let accepted = state.receive(snapshot, mode: .dryRun, contextValid: true)
        #expect(!accepted && state.accepts(snapshot) && !state.accepts(stale))
        let changed = state.receive(snapshot, mode: .dryRun, contextValid: false)
        #expect(changed && state.pausing)
        snapshot.items[0].compatible = false
        #expect(!snapshot.canStart(in: .dryRun))
        snapshot.items.append(first)
        #expect(!snapshot.valid && snapshot.moving(1, to: 1) == nil)
    }

    @Test func aStopInvalidatesAResumeAndOlderUpdatesCannotReopenIt() {
        var state = PendingRequests()
        let first = QueueUpdated.Item(id: 1, text: "Preview", mode: "dry-run", compatible: true)
        let snapshot = QueueUpdated(paused: true, items: [first])
        let firstTime = state.record(at: 3)
        _ = state.receive(snapshot, mode: .dryRun, contextValid: true)
        #expect(firstTime && state.accepts(snapshot))
        state.begin(resume: true)
        let started = state.ticket
        #expect(state.resuming && !state.accepts(snapshot))
        let pause = state.pause()
        #expect(pause && !state.resuming && state.ticket != started)
        let old = state.record(at: 2)
        #expect(!old && state.pausing)
        _ = state.receive(snapshot, mode: .dryRun, contextValid: true)
        #expect(state.accepts(snapshot) && state.ticket == nil && !state.resuming)
    }

    @MainActor @Test func noQueueMessagesBeforeProof() throws {
        let session = ClientSession(config: local())
        let row = QueueUpdated.Item(id: 4, text: "Preview", mode: "dry-run", compatible: true)
        let snapshot = QueueUpdated(paused: true, items: [row])
        let event = Envelope(type: EventType.queueUpdated, ts: 1, data: try JSONValue.from(snapshot))
        session.events.queueUpdated = { _ in Issue.record("Queue received before proof") }
        session.handle(event)
        #expect(session.capabilities.contains("task.queue"))
        #expect(!session.queueVerified && !session.queueReady)
        #expect(!session.enqueue("Test", in: snapshot))
        #expect(!session.resumeQueue(snapshot))
        #expect(!session.reorderQueue([4], in: snapshot))
        #expect(!session.cancelQueued(4, in: snapshot))
        session.pauseQueue()
        #expect(session.connection.sentEvents == 0)
    }
}
