import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// No sockets, user records, input hooks or permission prompts.
@Suite struct RoutineSessionTests {
    private func config() -> SessionConfig {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        cfg.captureMode = .app
        cfg.targetApp = "Synthetic"
        cfg.routinesEnabled = true
        cfg.ownerToken = "synthetic-local-reference"
        return cfg
    }

    @MainActor @Test func catalogNeedsPrivateSharingAndAChildBrain() {
        let base = config()
        #expect(base.routineTarget == "Synthetic")
        #expect(ClientSession(config: base).capabilities.suffix(2) == ["routines", "routines.teach"])
        var off = base
        off.captureEnabled = false
        #expect(off.routineTarget == nil)
        off = base
        off.ownerToken = nil
        #expect(off.routineTarget == nil)
        off = base
        off.captureMode = .screen
        #expect(off.routineTarget == nil)
        off = base
        off.mode = .guide
        #expect(off.routineTarget == nil)
        off = base
        off.brainURL = URL(string: "wss://remote.invalid/v1/session")!
        #expect(off.routineTarget == nil)
        off = base
        off.neverTouchBundleIDs = ["synthetic"]
        #expect(off.routineTarget == nil)
        #expect(!ClientSession(config: off).capabilities.contains("routines.teach"))
    }

    @MainActor @Test func unsolicitedDraftIsIgnoredAndNoRunCanStartBeforeVerification() {
        let session = ClientSession(config: config())
        let plan = RoutinePlan(request: "Preview", target: "Synthetic",
                               steps: [RoutineStep(action: "press", role: "AXButton", label: "Preview")])
        let row = NamedRoutine(name: "Preview", plan: plan)
        session.events.routineDraft = { _ in Issue.record("unsolicited draft") }
        session.setRoutines([row])
        session.handle(Envelope(type: EventType.routinesDraft, ts: 1, data: [:]))
        #expect(!session.supportsRoutines && !session.supportsTeaching)
        #expect(session.routineScope == nil)
        #expect(!session.runRoutine(row))
        #expect(session.connection.sentEvents == 0)
    }
}
