import Foundation
import Testing
@testable import FreefallApp
@testable import FreefallClient
@testable import FreefallCore

struct MultiDisplaySettingsTests {
    @Test func aReviewBindsItsRecipientsAndSessionWithoutPrintingDeviceIdentifiers() throws {
        let d = try #require(DisplayShare([
            .init(geometry: .init(id: 1, x: 0, y: 0, widthPt: 800, heightPt: 600, scale: 2), uuid: "fixture-A"),
            .init(geometry: .init(id: 2, x: 800, y: 0, widthPt: 640, heightPt: 480, scale: 1), uuid: "fixture-B")
        ]))
        func review(_ id: String, _ recipients: [String], _ mode: InputMode = .guide) -> DisplayOffer {
            DisplayOffer(displays: d, sessionID: id, recipients: recipients, mode: mode,
                         voiceLocal: true, memoryOn: false)
        }
        let current = review("session-A", [])
        #expect(current != review("session-B", []))
        #expect(current != review("session-A", ["Example"]))
        #expect(current != review("session-A", [], .drive))
        #expect(current.description.contains("2 screens"))
        #expect(current.description.contains("d1") && current.description.contains("d2"))
        #expect(!current.description.contains("fixture-") && !current.description.contains("session-A"))
    }

    @MainActor @Test func aShortConnectionSummaryContainsOnlyFixedStates() throws {
        let suite = "connection-status-" + UUID().uuidString
        let store = try #require(UserDefaults(suiteName: suite))
        defer { store.removePersistentDomain(forName: suite) }
        let state = AppState(store: store)
        state.status = .unreachable("synthetic transport error 123")
        state.draft = "synthetic draft"
        state.answer = "synthetic response"
        #expect(state.connectionSummary() == "App offline · Local helper inactive · No session")
        #expect(!state.canOfferDisplays)
    }
}
