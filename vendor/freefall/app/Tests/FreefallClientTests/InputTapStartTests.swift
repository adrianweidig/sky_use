import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Regression: without Input Monitoring macOS can return an input tap that is
/// disabled. It hears no Esc and no takeover, so it must count as no tap.
@Suite struct InputTapStartTests {
    /// A plain port in place of a real tap: needs no permission, hears nothing.
    static func tap(_ clock: SessionClock, enabled: Bool) -> UserInputTap {
        let t = UserInputTap(clock: clock)
        t.createTap = { _, _ in CFMachPortCreate(nil, { _, _, _, _ in }, nil, nil) }
        t.isEnabled = { _ in enabled }
        return t
    }

    @MainActor @Test func aDisabledTapFailsToStartAndIsRemoved() {
        let t = Self.tap(SessionClock(), enabled: false)
        #expect(!t.start())
        #expect(t.error != nil)
        #expect(t.tap == nil && t.source == nil)
    }

    @MainActor @Test func anEnabledTapStarts() {
        let t = Self.tap(SessionClock(), enabled: true)
        #expect(t.start())
        #expect(t.error == nil && t.tap != nil)
        t.stop()
    }

    @MainActor @Test func driveNeverConnectsWithADisabledTap() {
        var cfg = SessionConfig()
        cfg.brainURL = URL(string: "ws://127.0.0.1:9/v1/session")!  // nothing listens here
        cfg.mode = .drive
        cfg.driveConsent = true
        cfg.captureEnabled = false
        let session = ClientSession(config: cfg)
        session.makeTap = { Self.tap($0, enabled: false) }
        var why: String?
        session.events.disconnected = { why = $0 }
        session.start()
        #expect(why == ClientSession.driveNeedsInputTap)
        #expect(session.connection.task == nil)
        session.close()
    }

    @MainActor @Test func driveCannotPostWithOnlyTheTakeoverTap() {
        var cfg = SessionConfig()
        cfg.brainURL = URL(string: "ws://127.0.0.1:9/v1/session")!
        cfg.mode = .drive
        cfg.driveConsent = true
        cfg.captureEnabled = false
        let session = ClientSession(config: cfg)
        let fake = Self.tap(SessionClock(), enabled: true)
        session.makeTap = { _ in fake }
        session.mayPostInput = { false }
        var why: String?
        session.events.disconnected = { why = $0 }
        session.start()
        #expect(why == ClientSession.driveNeedsPostAccess)
        #expect(fake.tap == nil && fake.source == nil && session.tap == nil)
        #expect(session.connection.task == nil)
        session.close()
    }

    @Test func explicitDriveChecksFreshPermissionAfterARequest() {
        var requests = 0
        var checks = 0
        func currentPermission() -> Bool { checks += 1; return requests == 1 }
        func requestOnce() -> Bool { requests += 1; return true }
        let first = CGEventPoster.enableDrive(true, preflight: currentPermission, request: requestOnce)
        #expect(first && checks == 2 && requests == 1)
        let again = CGEventPoster.enableDrive(true, preflight: currentPermission, request: requestOnce)
        #expect(again && checks == 3 && requests == 1)
    }

    @Test func requestAloneCannotEnableDrive() {
        var checks = 0, requests = 0
        func checkDenied() -> Bool { checks += 1; return false }
        func requestOnly() -> Bool { requests += 1; return true }
        #expect(!CGEventPoster.enableDrive(false, preflight: checkDenied, request: requestOnly))
        #expect(checks == 0 && requests == 0)
        #expect(!CGEventPoster.enableDrive(true, preflight: checkDenied, request: requestOnly))
        #expect(checks == 2 && requests == 1)
    }
}
