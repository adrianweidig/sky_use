import Foundation
import Testing
@testable import FreefallApp

@MainActor @Test func historyTimingSegmentsFitNarrowAndWideTracks() {
    let values = [1.0, 0, 1, 10000, 1, 1]
    for width in [10.0, 80, 120, 420] {
        let widths = HistoryView.timingSegmentWidths(values: values, scale: values.reduce(0, +), trackWidth: width)
        #expect(widths[1] == 0)
        #expect(widths.filter { $0 > 0 }.count == 5)
        #expect(widths.reduce(0, +) + 4 * HistoryView.timingSegmentSpacing <= width + 0.001)
        let split = HistoryView.actSegmentSplit(segmentWidth: widths[3], actMs: 10000, waitedMs: 9999)
        #expect(abs(split.active + split.waited - widths[3]) < 0.001)
        #expect(split.active >= 0 && split.waited >= 0)
    }
}

@Test func historyDetailIgnoresASelectionHiddenBySearch() {
    let date = Date(timeIntervalSince1970: 0)
    let unrelated = TaskRecord(id: "1", title: "Shopping", state: "done", started: date, mode: "dryRun")
    let matching = TaskRecord(id: "2", title: "Draft notes", state: "done", started: date, mode: "dryRun")

    #expect(HistoryView.detailTask(from: [unrelated, matching], matching: "NOTES", selection: unrelated.id)?.id == matching.id)
    #expect(HistoryView.detailTask(from: [unrelated], matching: "notes", selection: unrelated.id) == nil)
    #expect(HistoryView.detailTask(from: [unrelated, matching], matching: "", selection: unrelated.id)?.id == unrelated.id)
}

@Test func historySearchIgnoresLeadingAndTrailingWhitespace() {
    let date = Date(timeIntervalSince1970: 0)
    let unrelated = TaskRecord(id: "1", title: "Shopping", state: "done", started: date, mode: "dryRun")
    let matching = TaskRecord(id: "2", title: "Draft notes", state: "done", started: date, mode: "dryRun")
    let tasks = [unrelated, matching]

    #expect(HistoryView.filter(tasks, matching: "  draft notes\n") == [matching])
    #expect(HistoryView.detailTask(from: tasks, matching: "\t \n", selection: unrelated.id)?.id == unrelated.id)
    #expect(HistoryView.filter(tasks, matching: "draft  notes").isEmpty)
}
