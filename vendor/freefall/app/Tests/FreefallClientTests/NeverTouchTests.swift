import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Never touch: input execution and `open` refuse never-touch targets in every
/// acting mode, using synthetic window stacks and stubs (no real app needed).
@Suite struct NeverTouchTests {
    let m = Mapping(shotW: 1000, shotH: 1000,
                    display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 1000, scale: 1))
    let secret = " COM.APPLE.PASSWORDS "

    @Test func aProtectedHandlerOrUnknownAppNeverOpens() {
        let ex = Executor(mode: .dryRun, neverTouchBundleIDs: [secret])
        ex.defaultHandler = { _ in URL(fileURLWithPath: "/Fixture.app") }
        ex.bundleIDAtPath = { _ in "com.apple.passwords.helper" }
        #expect(ex.execute(.open(target: "https://example.com"), mapping: m).error == "never_touch_app")
        ex.resolveOpen = { _ in .app(path: "/Fixture.app") }
        ex.bundleIDAtPath = { _ in nil }
        #expect(ex.execute(.open(target: "Fixture"), mapping: m).error == "never_touch_app")
        #expect(ex.postedCount == 0)
    }

    @Test func protectedKeyReceiverIsRejectedBeforeReadingItsFocus() {
        for mode in InputMode.allCases {
            let ex = Executor(mode: mode, poster: RecordingPoster(), neverTouchBundleIDs: [secret])
            ex.frontmostPID = { 777 }
            ex.bundleIDForPID = { _ in "com.apple.Passwords.helper" }
            ex.typesIntoSecureField = { Issue.record("read protected focus"); return false }
            #expect(ex.execute(.type(text: "x"), mapping: m).error == "never_touch_app")
            #expect(ex.execute(.press(keys: ["return"]), mapping: m).error == "never_touch_app")
            #expect(ex.postedCount == 0)
        }
    }

    @Test func unreadableListsAndAmbiguousFloatingWindowsAreMasked() {
        let display = m.display
        let ids: Set<String> = [secret]
        let missing = ScreenCapturer.protectedRects(nil, ids: ids, display: display, windowServer: nil, bundle: { _ in nil })
        #expect(missing == [display.bounds])
        func row(_ pid: Int, x: Int) -> [String: Any] {
            [kCGWindowOwnerPID as String: pid, kCGWindowOwnerName as String: "Window Server",
             kCGWindowLayer as String: 24,
             kCGWindowBounds as String: CGRect(x: x, y: 20, width: 60, height: 50).dictionaryRepresentation]
        }
        let rows = [row(100, x: 10), row(200, x: 90), row(300, x: 180), row(400, x: 270)]
        let rects = ScreenCapturer.protectedRects(rows, ids: ids, display: display, windowServer: 100) {
            switch $0 {
            case 300: return "com.apple.Passwords-helper"
            case 400: return "com.example.allowed"
            default: return nil
            }
        }
        #expect(rects == [CGRect(x: 90, y: 20, width: 60, height: 50), CGRect(x: 180, y: 20, width: 60, height: 50)])
    }

    @Test func protectedHelpersAreTrackedAcrossRelaunch() {
        var tracker = NeverTouchFilterTracker(neverTouch: [secret], apps: [(pid: 1, bundleID: "com.apple.passwords")])
        let changed: [(pid: pid_t, bundleID: String?)] = [(2, "com.apple.passwords.helper"), (3, "com.example.allowed")]
        #expect(tracker.needsRefresh(apps: changed))
        tracker.markApplied(apps: changed)
        #expect(!tracker.needsRefresh(apps: changed))
    }

    @Test func protectedRefreshRetriesFailureAndCommitsOnlyTheAppliedSnapshot() {
        let updates = ProtectedFilterUpdates(NeverTouchFilterTracker(neverTouch: [secret], apps: []))
        let first: ProtectedFilterUpdates.Apps = [(41, "com.apple.passwords")]
        let relaunched: ProtectedFilterUpdates.Apps = [(42, "com.apple.passwords")]
        #expect(!updates.begin([]))
        #expect(updates.begin(first))
        #expect(!updates.begin(relaunched))
        updates.finish(applied: nil)
        #expect(updates.begin(first))
        updates.finish(applied: first)
        #expect(!updates.begin(first))
        #expect(updates.begin(relaunched))
        updates.finish(applied: relaunched)
        #expect(!updates.begin(relaunched))
    }

    @Test func clicksOnNeverTouchWindowsAreRefusedInEveryMode() {
        let stack = [StackedWindow(x: 100, y: 100, w: 200, h: 100, isTarget: false,
                                   owner: "Passwords", bundleID: "com.apple.Passwords")]
        for mode in InputMode.allCases {
            let poster = RecordingPoster()
            let ex = Executor(mode: mode, poster: poster)
            ex.neverTouchBundleIDs = [secret]
            ex.windowStack = { stack }
            let out = ex.execute(.click(x: 150, y: 150, button: .left, count: 1), mapping: m)
            #expect(!out.ok && out.error == "never_touch_app", "mode \(mode)")
            #expect(poster.log.isEmpty && ex.postedCount == 0 && ex.held.isEmpty)
        }
    }

    @Test func captureFilterExcludesFreefallAndNeverTouchAppsByApplication() {
        let me: pid_t = 4242
        let apps: [(pid: pid_t, bundleID: String?)] = [
            (pid: me, bundleID: "ai.freefall.app"),
            (pid: 10, bundleID: "com.apple.Safari"),
            (pid: 20, bundleID: "com.1password.1password"),
            (pid: 21, bundleID: "com.1password.1password.browser-helper"),
            (pid: 22, bundleID: "com.agilebits.onepassword7-helper"),
            (pid: 23, bundleID: "com.agilebits.onepassword70"),
        ]
        let neverTouch: Set<String> = ["com.1password.1password", "com.agilebits.onepassword7"]
        // Freefall's own app is excluded by pid (not by a snapshot of its
        // windows), together with every running never-touch app/helper.
        let hidden = ScreenCapturer.filterComposition(includeOwn: false, drawVisible: false, drawWindows: [77], me: me,
                                                      apps: apps, neverTouch: neverTouch)
        guard case .excludeApplications(let pids, let excepting) = hidden else {
            Issue.record("expected application exclusion")
            return
        }
        #expect(pids == Set([me, 20, 21, 22]))
        #expect(excepting.isEmpty)
        // With drawings visible, the own app is still excluded by application
        // and only the drawing windows are excepted.
        let withDrawings = ScreenCapturer.filterComposition(includeOwn: false, drawVisible: true, drawWindows: [77], me: me,
                                                            apps: apps, neverTouch: neverTouch)
        guard case .excludeApplications(let pids2, let excepting2) = withDrawings else {
            Issue.record("expected application exclusion with drawings")
            return
        }
        #expect(pids2 == Set([me, 20, 21, 22]))
        #expect(excepting2 == [77])
        // When the model may see Freefall, its own app is kept; only
        // never-touch apps are excluded by application.
        let modelSees = ScreenCapturer.filterComposition(includeOwn: true, drawVisible: true, drawWindows: [], me: me,
                                                         apps: apps, neverTouch: neverTouch)
        #expect(modelSees.excludedApplicationPIDs == Set([20, 21, 22]))
    }
}
