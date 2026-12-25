import AppKit
import CoreGraphics
import Foundation
import Testing

@testable import FreefallClient
import FreefallCore

/// The confirmation pill never says yes on its own: Now has no Return shortcut,
/// ignores the first 0.5 s, ignores input Freefall posted (tagged, or while
/// the executor acts), and every approval is logged with its source. No
/// event is posted: CGEvents are built only to read their fields.
@Suite struct ConfirmPillTests {
    final class Box: @unchecked Sendable {
        var t = 100.0
        var injected: String?
        var answers: [(String, Bool)] = []
        var log: [String] = []
    }

    func model() -> (BuddyModel, Box) {
        let m = BuddyModel()
        let b = Box()
        m.clock = { b.t }
        m.injectedReason = { b.injected }
        m.onConfirm = { id, ok in b.answers.append((id, ok)) }
        m.onLog = { b.log.append($0) }
        m.requestConfirm(id: "c1", summary: "Press Send", countdown: 10)
        return (m, b)
    }

    @Test func voiceOverNamesTheActionAndSaysTheTimeoutCancels() {
        let prompt = BuddyModel.Confirm.voiceOverPrompt
        #expect(prompt("Press Send", 2.1, false) == "Press Send? Freefall cancels in 3 seconds.")
        #expect(prompt("Delete Mix A?", 0.4, false) == "Delete Mix A? Freefall cancels in 1 second.")
        #expect(prompt("保存 MIDI？", 1.2, true) == "保存 MIDI？ Freefall's timer is paused. 2 seconds until cancellation.")
        #expect(prompt("Press Send? \n", 0.1, false) == "Press Send? Freefall cancels in 1 second.")
        #expect(prompt("保存 MIDI？\t", 2, false) == "保存 MIDI？ Freefall cancels in 2 seconds.")
        #expect(prompt("Press Send", 0, false) == "Freefall confirmation timed out.")
        #expect(prompt("Press Send", -0.1, true) == "Freefall confirmation timed out.")
    }

    @MainActor @Test func aHoverPausesTheLocalTimerButCannotOutliveTheRequest() throws {
        let m = BuddyModel()
        let box = Box()
        m.clock = { box.t }
        m.onConfirm = { id, ok in box.answers.append((id, ok)) }
        var cfg = SessionConfig()
        cfg.confirmCountdown = 10
        let session = ClientSession(config: cfg, overlay: OverlayController(model: m))
        session.confirm(ConfirmRequest(confirmID: "limit", cmdID: nil, summary: "Open?", countdown: 60))
        m.hoverConfirm(true)
        let c = try #require(m.confirm)
        #expect(c.remaining(at: 120) == 10)
        #expect(c.countdown(at: 120).paused)
        #expect(!c.countdown(at: 150).paused)
        #expect(c.remaining(at: 155) == 5)
        #expect(!c.countdown(at: 155).paused)
        #expect(c.remaining(at: 160) == 0)
        #expect(box.answers.isEmpty)
        box.t = 160
        m.advance(pointer: .zero, now: box.t)
        m.advance(pointer: .zero, now: box.t + 1)
        #expect(m.confirm == nil)
        #expect(box.answers.count == 1 && box.answers.first?.0 == "limit" && box.answers.first?.1 == false)
    }

    @Test func leavingAQuickHoverPreservesTheRestOfTheCountdown() throws {
        let (m, box) = model()
        box.t = 102
        m.hoverConfirm(true)
        box.t = 105
        m.hoverConfirm(false)
        let c = try #require(m.confirm)
        #expect(c.remaining(at: 105) == 8)
        #expect(c.remaining(at: 112) == 1)
        m.advance(pointer: .zero, now: 113)
        #expect(box.answers.count == 1 && box.answers.first?.1 == false)
    }

    @Test func aLateAnswerBeforeTheNextFrameDeclinesOnce() {
        let (m, box) = model()
        box.t = 110
        m.answerConfirm(true, source: .click)
        m.answerConfirm(false)
        #expect(box.answers.count == 1 && box.answers.first?.1 == false)
        #expect(m.confirm == nil && box.log.isEmpty)
    }

    @MainActor @Test func theShorterRequestedDeadlineStillWinsOnHover() {
        let m = BuddyModel()
        let box = Box()
        m.clock = { box.t }
        m.injectedReason = { nil }
        m.onConfirm = { id, ok in box.answers.append((id, ok)) }
        var cfg = SessionConfig()
        cfg.confirmCountdown = 10
        let session = ClientSession(config: cfg, overlay: OverlayController(model: m))
        session.confirm(ConfirmRequest(confirmID: "short", cmdID: nil, summary: "Open?", countdown: 4))
        m.hoverConfirm(true)
        box.t = 104
        m.answerConfirm(true, source: .accessibility)
        #expect(box.answers.count == 1 && box.answers.first?.1 == false)
    }

    @Test func anAnswerJustBeforeTheDeadlineStillCounts() {
        let (m, box) = model()
        box.t = 109.99
        m.answerConfirm(true, source: .click)
        m.advance(pointer: .zero, now: 110)
        #expect(box.answers.count == 1 && box.answers.first?.1 == true)
    }

    @Test func replacementNeverReusesAnEarlierAnswer() throws {
        let (m, b) = model()
        let first = try #require(m.confirm)
        b.t = 101
        m.requestConfirm(id: "c1", summary: "Duplicate", countdown: 10)
        #expect(m.confirm == first)
        m.requestConfirm(id: "c2", summary: "Press Return", countdown: 10)
        #expect(b.answers.count == 1 && b.answers[0] == ("c1", false))
        b.t = 102
        m.answerVisible(first, approved: true, source: .click)
        #expect(m.confirm?.id == "c2" && b.answers.count == 1)
        let current = try #require(m.confirm)
        m.answerVisible(current, approved: true, source: .click)
        m.answerVisible(current, approved: true, source: .click)
        #expect(m.confirm == nil && b.answers.count == 2 && b.answers[1] == ("c2", true))
    }

    @Test func confirmationFitsOneScreenEvenWithTheBuddyOff() {
        #expect(PillPlacement.visible(buddy: false, requesting: true, selected: true))
        #expect(!PillPlacement.visible(buddy: false, requesting: false, selected: true))
        #expect(!PillPlacement.visible(buddy: true, requesting: true, selected: false))
        for size in [CGSize(width: 320, height: 200), CGSize(width: 1280, height: 720)] {
            let visible = CGRect(origin: .zero, size: size)
            let screen = visible.insetBy(dx: 8, dy: 8)
            let measured = CGSize(width: PillPlacement.width(in: visible), height: 84)
            for tip in [CGPoint.zero, CGPoint(x: size.width, y: size.height), CGPoint(x: -100, y: 1200)] {
                let center = PillPlacement.center(body: tip, size: measured, visible: visible)
                let slot = CGRect(x: center.x - measured.width / 2, y: center.y - measured.height / 2,
                                  width: measured.width, height: measured.height)
                #expect(screen.contains(slot) && slot.width <= 560)
            }
        }
        let (m, _) = model()
        let bounds = CGRect(x: 10, y: 12, width: 140, height: 44)
        m.setPillDisplay(10)
        m.setPillRect(bounds, on: 10)
        m.setPillRect(.null, on: 11)
        #expect(m.pillRect == bounds)
        m.setPillDisplay(11)
        #expect(m.pillRect == nil)
    }

    @Test func nowIgnoresTheFirstHalfSecond() {
        let (m, b) = model()
        b.t = 100.4
        m.answerConfirm(true, source: .click)
        #expect(m.confirm != nil && b.answers.isEmpty)  // still waiting for the user
        #expect(b.log == ["confirmation c1: approval by click ignored: it came less than 0.5 s after the pill appeared"])
        b.t = 100.6
        m.answerConfirm(true, source: .click)
        #expect(m.confirm == nil && b.answers.count == 1 && b.answers[0] == ("c1", true))
    }

    @Test func inputFreefallPostedNeverApproves() {
        for reason in ["the event was posted by Freefall", "Freefall was posting input"] {
            let (m, b) = model()
            b.t = 105
            b.injected = reason
            for source in [BuddyModel.ConfirmSource.click, .key, .accessibility, .program] {
                m.answerConfirm(true, source: source)
            }
            #expect(m.confirm != nil && b.answers.isEmpty)
            #expect(b.log.count == 4 && b.log.allSatisfy { $0.hasSuffix("ignored: \(reason)") })
            // A "no" always counts, whatever sent it.
            m.answerConfirm(false, source: .key)
            #expect(m.confirm == nil && b.answers.count == 1 && b.answers[0] == ("c1", false))
        }
    }

    @Test func everyApprovalIsLoggedWithItsSource() {
        for (source, words) in [(BuddyModel.ConfirmSource.click, "click"), (.key, "key"),
                                (.accessibility, "accessibility action")] {
            let (m, b) = model()
            b.t = 101
            m.answerConfirm(true, source: source)
            #expect(b.log == ["confirmation c1 approved (\(words))"])
            #expect(b.answers.count == 1 && b.answers[0].1)
        }
        // A cancel is not an approval: nothing to log.
        let (m, b) = model()
        m.answerConfirm(false)
        #expect(b.log.isEmpty)
    }

    /// Return still on its way from the agent's typed line must not press Now:
    /// the pill has Esc for Cancel and no default action. (Read from the
    /// source: SwiftUI does not expose a view's shortcuts.)
    @Test func nowHasNoReturnShortcut() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("Sources/FreefallClient/UI/BuddyViews.swift")
        let source = try String(contentsOf: file, encoding: .utf8)
        let start = try #require(source.range(of: "public struct ConfirmPill: View {"))
        let end = try #require(source.range(of: "struct PillTextButton", range: start.upperBound..<source.endIndex))
        let pill = String(source[start.lowerBound..<end.lowerBound])
        #expect(!pill.contains(".defaultAction"))
        #expect(pill.contains(".keyboardShortcut(.cancelAction)"))
    }

    // MARK: Freefall's own input

    @Test func theExecutorMarksTheTimeItActs() {
        let tracker = InjectedInput()
        var t = 50.0
        tracker.clock = { t }
        #expect(!tracker.posting)
        tracker.begin()
        #expect(tracker.posting)
        tracker.begin()
        tracker.end()
        #expect(tracker.posting)  // the outer one still runs
        tracker.end()
        t += InjectedInput.grace / 2
        #expect(tracker.posting)  // events still in flight
        t += InjectedInput.grace
        #expect(!tracker.posting)
    }

    @Test func anExecutedLineCountsAsPosting() {
        let tracker = InjectedInput()
        var t = 50.0
        tracker.clock = { t }
        let e = Executor(mode: .drive, poster: RecordingPoster())
        e.injected = tracker
        _ = e.execute(.press(keys: ["return"]), mapping: nil)
        #expect(tracker.posting)
        t += 1
        #expect(!tracker.posting)
    }

    @Test func ourTagIsRecognised() throws {
        let tagged = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: true))
        tagged.setIntegerValueField(.eventSourceUserData, value: Freefall.eventTag)
        let plain = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: true))
        #expect(InjectedInput.isOurs(tagged))
        #expect(!InjectedInput.isOurs(plain))
        #expect(!InjectedInput.isOurs(nil))
    }

    @Test func theOverlayDropsKeysAndClicksFreefallPosted() throws {
        let key = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: true))
        let click = try #require(CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown,
                                         mouseCursorPosition: CGPoint(x: 10, y: 10), mouseButton: .left))
        for (type, event) in [(NSEvent.EventType.keyDown, key), (.leftMouseDown, click)] {
            #expect(!OverlayPanel.dropsInjected(type, event), "a user's \(type) goes through")
            event.setIntegerValueField(.eventSourceUserData, value: Freefall.eventTag)
            #expect(OverlayPanel.dropsInjected(type, event), "Freefall's own \(type) is dropped")
        }
        for type in [NSEvent.EventType.keyUp, .leftMouseUp, .rightMouseDown, .otherMouseUp, .flagsChanged] {
            #expect(OverlayPanel.dropsInjected(type, key))
        }
    }
}
