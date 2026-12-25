import AppKit
import FreefallCore
import SwiftUI
import Testing
@testable import FreefallApp

@MainActor
private final class VisibleFrameBox {
    var frame: CGRect?
    init(_ frame: CGRect?) { self.frame = frame }
}

@MainActor
private func makeCommandPanelState() throws -> (AppState, UserDefaults, String) {
    _ = NSApplication.shared
    let suite = "ai.freefall.command-panel-tests-\(UUID().uuidString)"
    let store = try #require(UserDefaults(suiteName: suite))
    store.removePersistentDomain(forName: suite)
    let state = AppState(store: store)
    state.keyIsSaved = { _ in true }
    state.chatgptSignIn = .missing
    state.status = .connected
    state.tasks = []
    state.answer = nil
    return (state, store, suite)
}

@MainActor
private func waitUntil(timeout: TimeInterval = 5, _ condition: () -> Bool) async -> Bool {
    let deadline = Date().addingTimeInterval(timeout)
    while Date() < deadline {
        if condition() { return true }
        try? await Task.sleep(for: .milliseconds(25))
    }
    return condition()
}

@MainActor
@Suite(.serialized)
struct CommandPanelTests {
    @Test func emptyOrMissingVisibleFrameDoesNotCollapseOrTeleportPanel() async throws {
        let (state, store, suite) = try makeCommandPanelState()
        defer { store.removePersistentDomain(forName: suite) }
        let wide = CGRect(x: 0, y: 40, width: 1920, height: 1018)
        let visible = VisibleFrameBox(wide)
        let floating = FloatingCommandPanel(
            state: state,
            initialVisibleFrame: wide,
            visibleFrameForWindow: { _ in visible.frame }
        )
        defer { floating.close() }
        let initialLimit = floating.limit.maximumHeight
        let initialOrigin = floating.panel.frame.origin

        for missing in [nil, CGRect.zero] {
            visible.frame = missing
            floating.reconcileNow()
            #expect(floating.limit.maximumHeight == initialLimit)
            #expect(floating.panel.frame.origin == initialOrigin)
        }
    }

    @Test func closingPanelStopsItsObserversWithoutDisturbingANewPanel() async throws {
        let (state, store, suite) = try makeCommandPanelState()
        defer { store.removePersistentDomain(forName: suite) }
        let wide = CGRect(x: 0, y: 40, width: 1920, height: 1018)
        let short = CGRect(x: 0, y: 40, width: 1512, height: 650)

        var closedCount = 0
        let oldBox = VisibleFrameBox(wide)
        let old = FloatingCommandPanel(
            state: state,
            initialVisibleFrame: wide,
            visibleFrameForWindow: { _ in oldBox.frame },
            onClose: { closedCount += 1 }
        )
        let oldLimit = old.limit.maximumHeight

        let newBox = VisibleFrameBox(wide)
        let new = FloatingCommandPanel(
            state: state,
            initialVisibleFrame: wide,
            visibleFrameForWindow: { _ in newBox.frame }
        )
        defer { new.close() }

        // User-initiated close (window close button / Esc) fires willCloseNotification
        // and runs onClose + stopWatching.
        old.panel.close()
        #expect(closedCount == 1)
        oldBox.frame = short
        NotificationCenter.default.post(name: NSWindow.didChangeScreenNotification, object: old.panel)
        NotificationCenter.default.post(name: NSApplication.didChangeScreenParametersNotification, object: NSApp)
        try? await Task.sleep(for: .milliseconds(50))
        #expect(old.limit.maximumHeight == oldLimit, "a closed panel ignores screen changes")

        let shortMax = CommandBox.maxHeight(visibleFrame: short)
        newBox.frame = short
        NotificationCenter.default.post(name: NSWindow.didChangeScreenNotification, object: new.panel)
        let responded = await waitUntil { new.limit.maximumHeight == shortMax }
        #expect(responded, "the new panel's observers still work")

        new.stopWatching()
        newBox.frame = wide
        NotificationCenter.default.post(name: NSWindow.didChangeScreenNotification, object: new.panel)
        try? await Task.sleep(for: .milliseconds(50))
        #expect(new.limit.maximumHeight == shortMax, "stopWatching removes the panel's observers")
    }
}
