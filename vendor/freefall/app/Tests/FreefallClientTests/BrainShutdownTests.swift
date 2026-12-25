import Darwin
import Testing
@testable import FreefallClient
import FreefallCore

/// Fake callbacks only. No process, pipes, OS signals, clocks or sleeps.
@Suite struct BrainShutdownTests {
    let owned = ProcessIdentity(pid: 340, startSec: 10, startUsec: 7)

    @Test func cooperativeExitPrecedesPipeClosure() {
        var running = true
        var events: [String] = []
        BrainProcess.stopChild(identity: owned, running: { running }, current: { owned },
                               signal: { events.append($0 == SIGINT ? "interrupt" : "unexpected") },
                               closeInput: { events.append("close") },
                               wait: { events.append("cleanup"); running = false })
        #expect(events == ["interrupt", "cleanup", "close"])
    }

    @Test func unresponsiveOwnedChildGetsBoundedGrace() {
        var signals: [Int32] = []
        var ticks = 0
        var closed: Int?
        BrainProcess.stopChild(identity: owned, running: { true }, current: { owned },
                               signal: { signals.append($0) }, closeInput: { closed = ticks }, wait: { ticks += 1 })
        #expect(closed == 40)
        #expect(ticks == 60)
        #expect(signals == [SIGINT, SIGTERM, SIGKILL])
    }

    @Test func noSignalsForReusedPIDOrUnknownOwners() {
        let other = ProcessIdentity(pid: owned.pid, startSec: 11, startUsec: 0)
        var signals: [Int32] = []
        var closes = 0
        var current = owned
        for expected in [owned, nil] {
            BrainProcess.stopChild(identity: expected, running: { true }, current: { current },
                                   signal: { signals.append($0) }, closeInput: { closes += 1 }, wait: { current = other })
        }
        #expect(signals == [SIGINT])
        #expect(closes == 2)
    }
}
