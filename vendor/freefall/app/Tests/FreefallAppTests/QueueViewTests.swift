import Foundation
import Testing
@testable import FreefallCore
@testable import FreefallApp

@Suite struct QueueViewTests {
    @Test func queueKeyIsLocalStableAndReplacedIfMalformed() throws {
        let suite = "queue-tests." + UUID().uuidString
        let values = try #require(UserDefaults(suiteName: suite))
        defer { values.removePersistentDomain(forName: suite) }
        #expect(!values.bool(forKey: "taskQueueEnabled"))
        let original = QueueViewState.key(in: values)
        #expect(QueueViewState.key(in: values) == original)
        #expect(original.count == 32)
        values.set("bad", forKey: "taskQueueKey")
        #expect(QueueViewState.key(in: values) != original)
        #expect(!values.bool(forKey: "taskQueueEnabled"))
    }

    @Test func acknowledgementsNeedANewIDAndLeaveUnrelatedEditsAlone() {
        var ui = QueueViewState()
        let row = QueueUpdated.Item(id: 1, text: "Preview", mode: "dry-run", compatible: true)
        var queue = QueueUpdated(paused: true, items: [row])
        _ = ui.receive(queue, field: "")
        let ticket = ui.begin(text: "Preview")
        #expect(ticket != nil)
        let duplicate = ui.receive(queue, field: "Preview")
        #expect(!duplicate && ui.adding?.id == ticket)
        queue.items.append(QueueUpdated.Item(id: 2, text: "Preview", mode: "dry-run", compatible: true))
        let changedDraft = ui.receive(queue, field: "Edited")
        #expect(!changedDraft && ui.adding == nil)
        _ = ui.begin(text: "Preview")
        queue.items.append(QueueUpdated.Item(id: 3, text: "Preview", mode: "dry-run", compatible: true))
        let clear = ui.receive(queue, field: "Preview")
        #expect(clear && ui.adding == nil)
        let next = QueueViewState()
        #expect(next.generation != ui.generation)
        #expect(!next.running && next.snapshot == nil)
    }
}
