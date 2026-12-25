import AppKit
import Foundation
import SwiftUI
import Testing
@testable import FreefallApp

#if DEBUG
/// HSplitView can put its children in a different SwiftUI hosting hierarchy.
/// AppKit can convert a real layout view into content coordinates across it.
private struct HistoryProbe: NSViewRepresentable {
    let report: (NSView) -> Void

    func makeNSView(context: Context) -> NSView { NSView(frame: .zero) }
    func updateNSView(_ view: NSView, context: Context) { report(view) }
}

@MainActor @Test func historyKeepsSearchAndListInsideTheWindow() async throws {
    _ = NSApplication.shared
    let state = onboardingState()
    let now = Date()
    state.tasks = [0, 1, 7].map { days in
        TaskRecord(id: String(days), title: "Test", state: "done",
                   started: now.addingTimeInterval(-Double(days) * 86400), mode: "dry-run")
    }
    let window = AppWindows.make("history", state: state)
    #expect(!window.styleMask.contains(.fullSizeContentView))
    #expect(window.styleMask.contains(.resizable))
    for size in [HistoryView.defaultSize, HistoryView.minimumSize] {
        var probes: [String: NSView] = [:]
        var history = HistoryView(state: state)
        history.sidebarProbe = { name in
            AnyView(HistoryProbe { probes[name] = $0 })
        }
        let host = NSHostingView(rootView: history)
        window.contentView = host
        window.setContentSize(size)
        host.layoutSubtreeIfNeeded()
        await Task.yield()
        host.layoutSubtreeIfNeeded()
        let field = try #require(probes["search"])
        let tasks = try #require(probes["list"])
        try #require(field.isDescendant(of: host) && tasks.isDescendant(of: host))
        let search = field.convert(field.bounds, to: host)
        let list = tasks.convert(tasks.bounds, to: host)
        #expect(search.minX >= 7 && list.minX >= 7)
        #expect(search.width > 100 && search.height > 0 && list.height > 100)
        if host.isFlipped {
            #expect(search.maxY <= list.minY)
        } else {
            #expect(list.maxY <= search.minY)
        }
        let content = host.bounds
        #expect(content.size == size)
        #expect(content.contains(search), "Search \(search) must be inside \(content)")
        #expect(content.contains(list), "List \(list) must be inside \(content)")
    }
}
#endif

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
