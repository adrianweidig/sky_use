import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore
@testable import FreefallApp

/// After a lost connection the companion recovers by itself: it says so in a
/// few words (40 characters at most), the card has the whole reason, it
/// retries on its own and says when it is back or when it gave up. No socket
/// opens here: sessions are never started and the brain never runs.
@MainActor
struct CompanionRecoveryTests {
    /// An app whose brain "fails to start" on every retry, with retries run
    /// at once instead of after their delay.
    func app() -> (AppState, () -> Int, () -> [Double]) {
        let state = onboardingState()
        state.autoStartBrain = true
        state.brainURL = "ws://127.0.0.1:8765/v1/session"
        var starts = 0
        var delays: [Double] = []
        state.ensureBrain = { _, done in
            starts += 1
            done(.failed("The brain could not start."))
        }
        state.scheduleReconnect = { delay, work in
            delays.append(delay)
            work.perform()
        }
        return (state, { starts }, { delays })
    }

    /// A session that is wired like a real one but never started.
    func session(_ state: AppState) -> ClientSession {
        let s = ClientSession(config: SessionConfig())
        state.session = s
        state.wire(s)
        return s
    }

    @Test func aLostConnectionRetriesByItselfThenSaysItGaveUp() {
        let (state, starts, delays) = app()
        let s = session(state)
        state.status = .connected
        state.overlay.model.set(state: .working, text: "Working")

        s.events.disconnected("The network connection was lost.")

        // Every try ran on its own, backing off, and then it stopped.
        #expect(starts() == 5)
        #expect(delays() == [0.5, 1, 2, 4, 8])
        #expect(state.reconnectAttempt == 0)
        // The companion says it plainly and within its limit; the card has the reason.
        #expect(state.overlay.model.state == .error)
        #expect(state.overlay.model.labelText == "Can't reach the brain")
        #expect(state.answerIsProblem)
        #expect(state.answer?.contains("after 5 tries") == true)
        #expect(state.answer?.contains("The brain could not start.") == true)
    }

    @Test func comingBackSaysSo() {
        let (state, _, _) = app()
        state.ensureBrain = { _, _ in }  // the retry is still connecting
        let s = session(state)
        state.status = .connected
        s.events.disconnected("The network connection was lost.")
        #expect(state.reconnectAttempt == 1)
        #expect(state.overlay.model.labelText == "Lost the brain. Reconnecting")
        #expect(state.answer?.contains("The network connection was lost.") == true)

        let back = session(state)  // the retry's session opens
        back.events.connected(SessionCreated(session: "s2"))
        #expect(state.status == .connected && state.reconnectAttempt == 0)
        #expect(state.overlay.model.state == .done && state.overlay.model.labelText == "Back online")
        #expect(state.answerIsProblem && state.answer?.contains("connected to the brain again") == true)
    }

    @Test func losingTheConnectionEndsTheWalkthroughAndKeepsTheRecoveryNotice() throws {
        let (state, _, _) = app()
        state.scheduleReconnect = { _, _ in }  // inspect the notice before the retry
        var config = SessionConfig()
        config.mode = .guide
        let s = ClientSession(config: config, overlay: state.overlay)
        state.session = s
        state.wire(s)
        state.status = .connected
        s.tutorialID = "lesson"
        s.events.tutorial(TutorialState(id: "lesson", state: "planning", text: "Planning"))
        state.overlay.model.say("Planning")
        #expect(state.tutorial != nil)

        s.connectionClosed("The network connection was lost.")

        #expect(s.tutorialID == nil && state.tutorial == nil)
        #expect(state.reconnectAttempt == 1)
        let notice = try #require(state.overlay.model.bubble)
        #expect(notice.text.contains("The network connection was lost."))
        #expect(notice.text == state.answer)
    }

    @Test func aSessionRefusedBeforeItOpenedDoesNotLoop() {
        let (state, starts, _) = app()
        let s = session(state)
        state.status = .connecting  // never connected
        s.events.disconnected(ClientSession.driveNeedsInputTap)
        #expect(starts() == 0 && state.reconnectAttempt == 0)
        #expect(state.status == .unreachable(ClientSession.driveNeedsInputTap))
        #expect(state.brainNote == ClientSession.driveNeedsInputTap)
        #expect(ClientSession.driveNeedsInputTap.contains(ControlPermission.page()))
        #expect(ClientSession.driveNeedsInputTap.contains("Input Monitoring"))
        #expect(ClientSession.driveNeedsPostAccess.contains(ControlPermission.page()))
        #expect(!ClientSession.driveNeedsPostAccess.contains("Input Monitoring"))
    }

    @Test func reconnectingDoesNotRearmAWatchOrAcceptALateMatch() throws {
        let (state, _, _) = app()
        state.scheduleReconnect = { _, _ in }  // control when the retry connects
        var config = SessionConfig()
        config.watchUI = true
        let old = ClientSession(config: config)
        state.session = old
        state.wire(old)
        old.events.connected(SessionCreated(watch_checks_per_minute: 6, watch_usd_per_hour: 0,
                                            session: "s1", decider: "fake", voice_local: true))
        let pending = state.screenWatch.start(question: "Done?", followUp: "Open it", minutes: 5)
        let watch = try #require(pending)

        old.events.disconnected("The network connection was lost.")
        #expect(state.screenWatch.offer == nil && state.screenWatch.request == nil)
        let back = session(state)
        back.events.connected(SessionCreated(session: "s2"))
        old.events.watchState(WatchState(id: watch.id, state: "matched", message: "Done."))
        #expect(state.status == .connected && state.screenWatch.request == nil)
        #expect(!state.screenWatch.matched && state.screenWatch.result == nil)
        #expect(state.overlay.model.labelText == "Back online")
    }

    @Test func regionShortcutIsOptionalAndDisconnectedSessionsCannotKeepAnEditor() throws {
        let (state, _, _) = app()
        #expect(state.companion.askRegion == nil)
        var registrations = 0
        state.shortcutsChanged = { registrations += 1 }
        let regionShortcut: Shortcut = try #require(Shortcut("option+cmd+a"))
        state.companion.askRegion = regionShortcut
        state.companion.askRegion = nil
        #expect(registrations == 2)
        let old = session(state)
        state.status = .connected
        var cancellations = 0
        state.cancelRegionSelection = { cancellations += 1 }
        #expect(state.regionScope == nil)
        old.events.dismissAttachments()
        #expect(cancellations == 1)
        _ = session(state)
        old.events.dismissAttachments()
        #expect(cancellations == 1)
        state.status = .off
        #expect(cancellations == 2 && state.regionScope == nil && state.pendingText.isEmpty)
    }

    @Test func aSessionClosedOnPurposeDoesNotRecover() {
        let (state, starts, _) = app()
        let old = session(state)
        state.status = .connected
        _ = session(state)  // replaced (a reconnect for a mode change)
        old.events.disconnected("closed (1000)")
        #expect(starts() == 0 && state.reconnectAttempt == 0 && state.status == .connected)
    }

    @Test func aLongErrorFitsTheCompanionAndTheCardHasItAll() throws {
        let (state, _, _) = app()
        let s = session(state)
        state.showAnswer("The invoice total is 120 EUR.")
        #expect(!state.answerIsProblem)
        let message = "Task failed: ProviderError: HTTP 429 from api.example.com: rate limit reached for requests per minute"
        s.handle(try Envelope(type: EventType.error, ts: 0, data: JSONValue.from(ErrorEvent(code: "task", message: message))))
        #expect(state.answer == message + ". Wait a minute or pick another model." && state.answerIsProblem)
        // A short error is all on the companion: the answer stays.
        state.showAnswer("The invoice total is 120 EUR.")
        s.handle(try Envelope(type: EventType.error, ts: 0, data: JSONValue.from(ErrorEvent(code: "audio_empty", message: "No audio: hold the talk keys"))))
        #expect(state.answer == "The invoice total is 120 EUR." && !state.answerIsProblem)
    }
}
