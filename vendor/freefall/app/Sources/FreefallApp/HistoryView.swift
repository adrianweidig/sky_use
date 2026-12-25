import FreefallClient
import SwiftUI
import UniformTypeIdentifiers

/// History: tasks by day, each action with its six clocks
/// (See, Send, Think, Act, App, Check).
struct HistoryView: View {
    static let defaultSize = NSSize(width: 780, height: 520)
    static let minimumSize = NSSize(width: 680, height: 420)
    @ObservedObject var state: AppState
    @ViewState var selection: String?
    @ViewState var query = ""

    static let dryRunNotice = "Dry run. No input was sent to apps."

    /// Unknown state/mode values can be server text. A task without steps
    /// contributes only a fixed label and its elapsed time (#2091).
    static func copyText(_ task: TaskRecord, dryRunLabel: String? = nil) -> String {
        guard task.steps.isEmpty else {
            let entries = task.steps.map { step -> String in
                let safe = step.historyStep(dryRun: task.isDryRun).persisted
                return "\(safe.line)\t\(String(format: "%.2f s", safe.totalMs / 1000))"
            }
            let heading = task.isDryRun ? [dryRunLabel ?? dryRunNotice] : []
            return (heading + entries).joined(separator: "\n")
        }
        let state = ["active", "queued", "stopped", "done"].contains(task.state) ? "Task " + task.state : "Task"
        let mode = ["drive", "dry-run", "guide", "background"].contains(task.mode) ? task.mode + " mode" : "mode unknown"
        let elapsed = task.duration
        let time = elapsed.isFinite && elapsed >= 0 ? String(format: "%.1f s", locale: Locale(identifier: "en_US_POSIX"), elapsed) : "time unknown"
        return "\(state) · \(mode) · 0 actions · \(time)"
    }

    var filtered: [TaskRecord] {
        Self.filter(state.tasks, matching: query)
    }

    private static func searchTerm(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func filter(_ tasks: [TaskRecord], matching query: String) -> [TaskRecord] {
        let term = searchTerm(query)
        return term.isEmpty ? tasks : tasks.filter { $0.title.localizedCaseInsensitiveContains(term) }
    }

    var groups: [(String, [TaskRecord])] {
        let cal = Calendar.current
        var today: [TaskRecord] = [], yesterday: [TaskRecord] = [], earlier: [TaskRecord] = []
        for t in filtered {
            if cal.isDateInToday(t.started) { today.append(t) } else if cal.isDateInYesterday(t.started) { yesterday.append(t) } else { earlier.append(t) }
        }
        return [("Today", today), ("Yesterday", yesterday), ("Earlier", earlier)].filter { !$0.1.isEmpty }
    }

    static func detailTask(from tasks: [TaskRecord], matching query: String, selection: String?) -> TaskRecord? {
        let visible = filter(tasks, matching: query)
        return visible.first { $0.id == selection } ?? visible.first { $0.state != "active" } ?? visible.first
    }

    #if DEBUG
    var sidebarFrame: ((String, CGRect) -> Void)?
    #endif

    /// A real inset leaves room for the selection background on macOS 15.
    /// Keep search inside the column even when no toolbar items fit.
    private var sidebar: some View {
        VStack(spacing: 8) {
            TextField(state.uiLabel("Search tasks"), text: $query)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel(state.uiLabel("Search tasks"))
                .padding(.horizontal, 4)
                #if DEBUG
                .onGeometryChange(for: CGRect.self, of: { $0.frame(in: .named("history-content")) }) {
                    sidebarFrame?("search", $0)
                }
                #endif
            List(selection: $selection) {
                ForEach(groups, id: \.0) { g in
                    Section(state.uiLabel(g.0)) {
                        ForEach(g.1) { t in row(t).tag(t.id) }
                    }
                }
            }
            .listStyle(.sidebar)
            #if DEBUG
            .onGeometryChange(for: CGRect.self, of: { $0.frame(in: .named("history-content")) }) {
                sidebarFrame?("list", $0)
            }
            #endif
        }
        .padding(8)
        .frame(minWidth: 200, idealWidth: 230, maxWidth: 280)
    }

    var body: some View {
        HSplitView {
            sidebar
            Group {
                if let t = Self.detailTask(from: state.tasks, matching: query, selection: selection) {
                    detail(t)
                } else {
                    Text(Self.searchTerm(query).isEmpty ? state.uiLabel("No tasks yet") : state.uiLabel("No tasks match your search")).font(T.body).foregroundStyle(P.ink2)
                }
            }
            .frame(minWidth: 360, maxWidth: .infinity, maxHeight: .infinity)
        }
        .tint(P.canopy)
        .toolbar { RoutineMenu(state: state) }
        .frame(minWidth: Self.minimumSize.width, minHeight: Self.minimumSize.height)
        #if DEBUG
        // Measure the split columns relative to the content, excluding the title bar.
        .coordinateSpace(name: "history-content")
        #endif
        .onAppear {
            if selection == nil { selection = Self.detailTask(from: state.tasks, matching: query, selection: nil)?.id }
        }
    }

    func row(_ t: TaskRecord) -> some View {
        HStack(spacing: 8) {
            StepGlyph(status: t.state == "active" ? .active : t.landed ? .done : .failed)
            VStack(alignment: .leading, spacing: 1) {
                Text(t.title).font(T.body).lineLimit(1)
                Text(t.started.formatted(date: .omitted, time: .shortened)).font(T.caption).foregroundStyle(P.ink3)
            }
            Spacer()
            Text(formatDuration(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
        }
        .frame(height: 34)
        .accessibilityElement(children: .combine)
    }

    func detail(_ t: TaskRecord) -> some View {
        let scale = max(1, t.steps.map(\.totalMs).max() ?? 1)
        let waited = t.steps.compactMap(\.waitedMs).reduce(0, +)
        return ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(t.title).font(T.title).foregroundStyle(P.ink)
                    Text(meta(t, waited: waited)).font(T.caption).foregroundStyle(P.ink2)
                    if t.isDryRun {
                        Text(state.uiLabel(Self.dryRunNotice)).font(T.body).foregroundStyle(P.ink)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if !t.notes.isEmpty {
                    Text(t.notes.joined(separator: " ")).font(T.body).foregroundStyle(P.ink2)
                        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
                }
                if let receipt = t.receipt {
                    Text("Configured model · \(receipt.model)").font(T.caption).foregroundStyle(P.ink2)
                    if receipt.before != nil || receipt.after != nil {
                        HStack {
                            preview(receipt.before, "First frame")
                            preview(receipt.after, "Last frame")
                        }
                    }
                    ForEach(receipt.decisions, id: \.command) { decision in
                        if let index = t.steps.firstIndex(where: { $0.id == decision.command }) {
                            if decision.verdict != "allow" || decision.approved != nil {
                                Text("Action \(index + 1) · \(decision.label)").font(T.caption)
                            }
                        } else {
                            Text("\(decision.label) · No recorded result").font(T.caption)
                        }
                    }
                }
                legend
                VStack(spacing: 0) {
                    ForEach(Array(t.steps.enumerated()), id: \.1.id) { i, s in
                        actionRow(i + 1, s.historyStep(dryRun: t.isDryRun), scale: scale)
                        if i < t.steps.count - 1 { Divider().overlay(P.hairline) }
                    }
                }
                if t.landed, let plan = t.routine {
                    SaveRoutineButton(state: state, plan: plan)
                }
                HStack(spacing: 8) {
                    Button("Export receipt…") { exportReceipt(t) }.buttonStyle(SecondaryButton())
                    Button(state.uiLabel("Replay in Dry-run")) {
                        state.mode = .dryRun
                        state.ask(t.title, replay: true)  // never remembered: the title may be model text
                    }.buttonStyle(SecondaryButton())
                        // A typing request saved as its length: nothing to replay.
                        .disabled(t.titleIsRedacted)
                    Button(state.uiLabel(t.steps.isEmpty ? "Copy summary" : "Copy log")) {
                        let log = Self.copyText(t, dryRunLabel: state.uiLabel(Self.dryRunNotice))
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(log, forType: .string)
                    }.buttonStyle(SecondaryButton())
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(P.surface)
    }

    @ViewBuilder
    private func preview(_ data: Data?, _ label: String) -> some View {
        if let data, let image = NSImage(data: data) {
            VStack(alignment: .leading) {
                Text(label).font(T.caption)
                Image(nsImage: image).resizable().scaledToFit().frame(maxHeight: 140)
            }
        }
    }

    private func exportReceipt(_ task: TaskRecord) {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.html]
        panel.nameFieldStringValue = "Freefall receipt.html"
        panel.message = "Exports actions, decisions and timings. Private text and images are excluded unless selected below."
        let text = NSButton(checkboxWithTitle: "Include request, model, notes and command text", target: nil, action: nil)
        let images = NSButton(checkboxWithTitle: "Include images (may show private text)", target: nil, action: nil)
        text.state = .off
        images.state = .off
        images.isEnabled = task.receipt?.before != nil || task.receipt?.after != nil
        let choices = NSStackView(views: [text, images])
        choices.orientation = .vertical
        choices.alignment = .leading
        choices.setFrameSize(choices.fittingSize)
        panel.accessoryView = choices
        guard panel.runModal() == .OK, let url = panel.url else { return }
        let html = RunReceipt.html(task, includeText: text.state == .on, includeImages: images.state == .on)
        do {
            try HistoryStore.writePrivate(Data(html.utf8), to: url)
        } catch {
            NSAlert(error: error).runModal()
        }
    }

    func meta(_ t: TaskRecord, waited: Double) -> String {
        let cal = Calendar.current
        let day = cal.isDateInToday(t.started) ? "Today" : cal.isDateInYesterday(t.started) ? "Yesterday"
            : t.started.formatted(.dateTime.day().month(.abbreviated))
        var s = "\(day) \(t.started.formatted(date: .omitted, time: .shortened)) · \(t.mode.capitalized) · \(t.steps.count) actions · \(String(format: "%.1f s", t.duration))"
        if waited > 0 { s += String(format: ", %.1f s of it waiting for you", waited / 1000) }
        return s
    }

    static let clockNames = ["See", "Send", "Think", "Act", "App", "Check"]
    static let clockColors: [Color] = [P.ink3, P.ink3.opacity(0.5), P.canopy, P.canopyHi.opacity(0.6), P.sky, P.sky.opacity(0.45)]

    var legend: some View {
        HStack(spacing: 12) {
            ForEach(0..<6) { i in
                HStack(spacing: 4) {
                    RoundedRectangle(cornerRadius: 2).fill(Self.clockColors[i]).frame(width: 8, height: 8)
                    Text(Self.clockNames[i]).font(T.caption).foregroundStyle(P.ink2)
                }
            }
            HStack(spacing: 4) {
                Hatch().frame(width: 8, height: 8).clipShape(RoundedRectangle(cornerRadius: 2))
                Text(state.uiLabel("Waited for you")).font(T.caption).foregroundStyle(P.ink2)
            }
        }
        .accessibilityHidden(true)
    }

    static let timingSegmentSpacing: Double = 1
    static let timingSegmentMinWidth: Double = 1.5

    /// Budget segment widths so every non-zero clock (plus inter-segment gaps
    /// and minimum widths) fits inside `trackWidth` without clipping the tail.
    static func timingSegmentWidths(
        values: [Double],
        scale: Double,
        trackWidth: Double,
        spacing: Double = timingSegmentSpacing,
        minSegmentWidth: Double = timingSegmentMinWidth
    ) -> [Double] {
        var widths = Array(repeating: 0.0, count: values.count)
        guard scale > 0, trackWidth > 0 else { return widths }
        let active = values.indices.filter { values[$0] > 0 }
        guard !active.isEmpty else { return widths }

        let gaps = Double(active.count - 1) * spacing
        let usable = max(0, trackWidth - gaps)
        guard usable > 0 else { return widths }

        let floorWidth = min(minSegmentWidth, usable / Double(active.count))
        for i in active {
            widths[i] = max(floorWidth, values[i] / scale * usable)
        }

        let total = active.reduce(0.0) { $0 + widths[$1] }
        let excess = total - usable
        if excess > 0 {
            let slack = active.reduce(0.0) { $0 + max(0, widths[$1] - floorWidth) }
            if slack > 0 {
                for i in active {
                    let s = max(0, widths[i] - floorWidth)
                    widths[i] -= excess * (s / slack)
                }
            }
        }
        return widths
    }

    /// Split the Act segment into active + waited sub-widths whose sum equals `segmentWidth`.
    static func actSegmentSplit(segmentWidth: Double, actMs: Double, waitedMs: Double) -> (active: Double, waited: Double) {
        guard segmentWidth > 0 else { return (0, 0) }
        guard actMs > 0, waitedMs > 0 else { return (segmentWidth, 0) }
        let waitRatio = min(1, waitedMs / actMs)
        if waitRatio >= 1 { return (0, segmentWidth) }
        let rawActive = segmentWidth * (1 - waitRatio)
        let active = min(segmentWidth, max(1, rawActive))
        return (active, max(0, segmentWidth - active))
    }

    func actionRow(_ n: Int, _ s: Step, scale: Double) -> some View {
        let values = [s.see, s.send, s.think, s.act, s.app, s.check].map { $0 ?? 0 }
        return HStack(spacing: 10) {
            Text("\(n)").font(T.mono).foregroundStyle(P.ink3).frame(width: 16, alignment: .leading)
            VStack(alignment: .leading, spacing: 2) {
                Text(s.line).font(T.mono).foregroundStyle(P.ink).lineLimit(1)
                HStack(spacing: 6) {
                    Text(s.text).font(T.caption).foregroundStyle(P.ink3).lineLimit(1)
                    if let confidence = s.confidenceLabel {
                        Text(confidence).font(T.caption).foregroundStyle(P.hold).lineLimit(1)
                    }
                }
            }
            .frame(width: 170, alignment: .leading)
            Image(systemName: s.ok ? "checkmark" : "xmark").font(.system(size: 9, weight: .bold)).foregroundStyle(s.ok ? P.canopy : P.cutaway)
            VStack(alignment: .leading, spacing: 2) {
                GeometryReader { geo in
                    let width = max(0, geo.size.width)
                    let widths = Self.timingSegmentWidths(values: values, scale: scale, trackWidth: width)
                    HStack(spacing: Self.timingSegmentSpacing) {
                        ForEach(0..<6) { i in
                            let w = widths[i]
                            if w > 0 {
                                if i == 3, let waited = s.waitedMs, waited > 0 {
                                    let split = Self.actSegmentSplit(segmentWidth: w, actMs: values[3], waitedMs: waited)
                                    HStack(spacing: 0) {
                                        if split.active > 0 {
                                            RoundedRectangle(cornerRadius: 2).fill(Self.clockColors[3]).frame(width: split.active)
                                        }
                                        if split.waited > 0 {
                                            Hatch().frame(width: split.waited).clipShape(RoundedRectangle(cornerRadius: 2))
                                        }
                                    }
                                } else {
                                    RoundedRectangle(cornerRadius: 2).fill(Self.clockColors[i]).frame(width: w)
                                }
                            }
                        }
                    }
                    .frame(width: width, height: 10, alignment: .leading)
                    .clipped()
                }
                .frame(minWidth: 80, maxWidth: .infinity)
                .frame(height: 10)
                if let waited = s.waitedMs, waited > 0 {
                    Text(String(format: "waited %.1f s for you", waited / 1000)).font(.system(size: 9.5)).foregroundStyle(P.hold)
                        .lineLimit(1)
                }
            }
            .help(zip(Self.clockNames, values).map { "\($0) \(Int($1)) ms" }.joined(separator: "  "))
            Text(String(format: "%.2f s", s.totalMs / 1000)).font(T.monoStrong.monospacedDigit()).foregroundStyle(P.ink)
                .fixedSize().frame(width: 58, alignment: .trailing)
        }
        .padding(.vertical, 9)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Action \(n), \(s.text), \(String(format: "%.1f", s.totalMs / 1000)) seconds: think \(Int(s.think ?? 0)) milliseconds, act \(Int(s.act ?? 0))")
    }
}

/// Amber diagonal stripes for time spent waiting on a confirmation.
struct Hatch: View {
    var body: some View {
        Canvas { ctx, size in
            ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .color(P.hold.opacity(0.25)))
            var x: CGFloat = -size.height
            while x < size.width {
                var p = Path()
                p.move(to: CGPoint(x: x, y: size.height))
                p.addLine(to: CGPoint(x: x + size.height, y: 0))
                ctx.stroke(p, with: .color(P.hold), lineWidth: 1.6)
                x += 4
            }
        }
    }
}
