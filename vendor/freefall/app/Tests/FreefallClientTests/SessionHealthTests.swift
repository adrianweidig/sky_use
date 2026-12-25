import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

struct SessionHealthTests {
    @Test func theCaptureReadoutDistinguishesAccessibilityFromWebChecksAndRecovery() {
        let s = ClientSession(config: SessionConfig())
        #expect(s.sessionHealth().link == .connecting)
        #expect(s.sessionHealth().feed == .pending)
        s.framesHeld = (.noAccess, 0)
        #expect(s.sessionHealth().feed == .accessibility)
        s.framesHeld = (.focusedUnknown, 0)
        #expect(s.sessionHealth().feed == .protected)
        s.framesHeld = (.webPageHidden, 0)
        #expect(s.sessionHealth().feed == .web)
        s.recovery.waitingSince = 1
        #expect(s.sessionHealth().feed == .recovering)
        s.recovery.phase = .waitingForWake
        #expect(s.sessionHealth().feed == .suspended)
        s.recovery.phase = .failed
        #expect(s.sessionHealth().feed == .failed)
        s.displayStreams.revoked = true
        #expect(s.sessionHealth().feed == .changed)
    }

    @Test func aBlankFrameNeverCountsAsWorkingScreenCapture() {
        var config = SessionConfig()
        config.captureEnabled = false
        config.blankFrames = true
        let s = ClientSession(config: config)
        s.noteScreenFrame()
        #expect(s.sessionHealth().feed == .off)
    }
}
