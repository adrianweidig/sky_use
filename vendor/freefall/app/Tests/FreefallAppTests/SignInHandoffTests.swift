import Foundation
import Testing
@testable import FreefallApp

@Suite struct SignInHandoffTests {
    @Test func restartRequiresExplicitConfirmationEveryTimeUntilAccepted() throws {
        let suite = "ai.freefall.handoff-tests." + UUID().uuidString
        let store = try #require(UserDefaults(suiteName: suite))
        defer { store.removePersistentDomain(forName: suite) }
        var prompts = 0
        let first = SignInHandoff.mayLaunch(in: store) { prompts += 1; return false }
        #expect(first && prompts == 0)
        SignInHandoff.begin(in: store)
        for _ in 0..<2 {
            let refused = SignInHandoff.mayLaunch(in: store) { prompts += 1; return false }
            #expect(!refused)
        }
        let accepted = SignInHandoff.mayLaunch(in: store) { prompts += 1; return true }
        #expect(accepted && prompts == 3)
        let normal = SignInHandoff.mayLaunch(in: store) { prompts += 1; return false }
        #expect(normal && prompts == 3)
    }

    @MainActor @Test func queuedWorkAndLateHotkeysStayStoppedDuringExit() {
        let state = onboardingState()
        var connections = 0
        state.ensureBrain = { _, _ in connections += 1 }
        state.draft = "synthetic task"
        state.pendingText = [.init(text: "synthetic queued task", replay: false)]
        state.endForManualSignIn()
        state.endForManualSignIn()
        state.ask("synthetic stale task")
        state.setLive(true)
        state.startListening()
        state.connect()
        #expect(connections == 0 && state.endingForSignIn)
        #expect(state.status == .off && state.session == nil && state.pendingText.isEmpty)
        #expect(state.draft.isEmpty && !state.listening && !state.live && !state.awaitingConfirmation)
    }
}
