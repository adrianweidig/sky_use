import FreefallClient
import FreefallCore
import SwiftUI

/// Menu-bar popover: ask, pick a mode, watch the steps. Width 360.
struct PopoverView: View {
    @ObservedObject var state: AppState
    var openSettings: () -> Void = {}
    var openHistory: () -> Void = {}
    /// The tallest the box may be on the screen it opens on
    /// (`CommandBox.maxHeight`); nil for previews and `--shot` renders.
    var maximumHeight: CGFloat?
    @ViewState private var activityHeight: CGFloat = 0
    @FocusState var askFocused: Bool

    /// The controller for the popover or the floating window. AppKit places
    /// the popover from the view's size when the controller is attached, so
    /// the measured size is set first: a size that changed after placing
    /// pushed the box past the screen edge or under the menu bar (#854, #1007).
    func makeController() -> NSHostingController<PopoverView> {
        let host = NSHostingController(rootView: self)
        host.sizingOptions = [.preferredContentSize]
        host.view.setFrameSize(host.preferredContentSize)
        return host
    }

    var body: some View {
        VStack(spacing: 0) {
            header.padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 10)
            if let note = state.brainNote, state.status != .connected {
                brainProblem(note).padding(.horizontal, 14).padding(.bottom, 10)
            }
            if state.status == .connected {
                sending.padding(.horizontal, 14).padding(.bottom, 10)
            }
            if let offer = state.modelOffer {
                modelOffer(offer).padding(.horizontal, 14).padding(.bottom, 10)
            }
            if state.screenWatch.offer != nil && state.tutorial == nil && state.selection == nil && !state.selecting
                && !state.queueView.running && state.incomingDraft == nil {
                WatchControls(state: state).padding(.horizontal, 14).padding(.bottom, 8)
            }
            if state.screenWatch.request == nil {
                if state.tutorial == nil {
                    if let incoming = state.incomingDraft {
                        IncomingDraftView(state: state, incoming: incoming)
                            .padding(.horizontal, 14)
                    } else {
                        askField.padding(.horizontal, 14)
                        if state.status == .connected && !state.live && !state.firstLook {
                            selectionControl.padding(.horizontal, 14).padding(.top, 6)
                        }
                    }
                }
                if state.incomingDraft == nil && state.effectiveMode == .guide && !state.live && state.selection == nil && !state.selecting
                    && !state.queueView.running {
                    tutorialControls.padding(.horizontal, 14).padding(.top, 6)
                }
            }
            talkHint.padding(.horizontal, 14).padding(.top, 6)
            if let note = state.talkMovedNote ?? state.shortcutNote {
                shortcutNotice(note, dismissable: state.talkMovedNote != nil).padding(.horizontal, 14).padding(.top, 6)
            }
            if let note = state.updateNote {
                updateNotice(note).padding(.horizontal, 14).padding(.top, 6)
            }
            mode.padding(.horizontal, 14).padding(.top, 10).padding(.bottom, 12)
            if let error = state.queueView.error {
                Text(verbatim: error).font(T.callout).foregroundStyle(P.cutaway).lineLimit(3)
                    .padding(.horizontal, 14).padding(.bottom, 6)
            }
            if let queue = state.queueView.snapshot, !queue.items.isEmpty {
                QueueHeader(state: state, queue: queue, generation: state.queueView.generation)
                    .padding(.horizontal, 14).padding(.bottom, 8)
            }
            if maximumHeight != nil {
                // Its natural height until the screen runs out; then only the
                // answer, the steps and Recent scroll, and the controls stay.
                ScrollView {
                    activity.onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { activityHeight = $0 }
                }
                .frame(idealHeight: activityHeight, maxHeight: activityHeight)
                .scrollBounceBehavior(.basedOnSize)
            } else {
                activity
            }
            Divider().overlay(P.hairline)
            footer.padding(.horizontal, 14).padding(.vertical, 9)
        }
        .frame(width: 360)
        .frame(maxHeight: maximumHeight)
        .fixedSize(horizontal: false, vertical: true)
        .background(P.surface.opacity(Theme.Accessibility.reduceTransparency ? 1 : 0))
    }

    private var activity: some View {
        VStack(spacing: 0) {
            if let queue = state.queueView.snapshot, !queue.items.isEmpty {
                Divider().overlay(P.hairline)
                QueueList(state: state, queue: queue, generation: state.queueView.generation)
                    .id(state.queueView.generation).padding(.horizontal, 14).padding(.vertical, 6)
            }
            if let a = state.answer {
                Divider().overlay(P.hairline)
                answerCard(a).padding(14)
            }
            if let d = state.dataResult {
                Divider().overlay(P.hairline)
                dataCard(d).padding(14)
            }
            if let t = state.current {
                Divider().overlay(P.hairline)
                now(t).padding(14)
            }
            Divider().overlay(P.hairline)
            recent.padding(14)
        }
    }

    var statusText: (String, Color) {
        switch state.status {
        case .off: return (state.uiLabel("Not connected"), P.ink3)
        case .connecting: return (state.uiLabel("Connecting"), P.hold)
        case .unreachable: return (state.uiLabel("Not reachable"), P.cutaway)
        case .connected:
            if state.screenWatch.request != nil { return ("Watching", P.canopy) }
            let s = state.menuBarActivity.displayLabel
            return s == .idle ? (state.uiLabel("Ready"), P.landed) : (s.word, s.dot)
        }
    }

    /// Why the brain is not there, in plain words, with a retry.
    func brainProblem(_ note: String) -> some View {
        let failed: Bool = { if case .unreachable = state.status { return true }; return false }()
        return HStack(alignment: .top, spacing: 8) {
            if failed {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(P.cutaway)
            } else {
                ProgressView().controlSize(.mini)
            }
            Text(note).font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Spacer(minLength: 0)
            if failed { Button(state.uiLabel("Retry")) { state.connect() }.buttonStyle(LinkButton()) }
        }
        .accessibilityElement(children: .combine)
    }

    /// The selected model cannot do real work (the Demo model, or no key):
    /// say so plainly and offer one click to a model that can.
    func modelOffer(_ offer: ModelChoice.Offer) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(P.hold)
                Text(offer.note).font(T.callout).foregroundStyle(P.ink).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .combine)
            HStack(spacing: 10) {
                Button(offer.title) { if !state.acceptModelOffer() { openSettings() } }.buttonStyle(PrimaryButton())
                if offer.provider != nil {
                    Button(state.uiLabel("Other models")) { openSettings() }.buttonStyle(LinkButton())
                }
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.card).stroke(P.hold.opacity(0.6), lineWidth: 1))
        .onAppear { if state.chatgptSignIn == .unchecked { state.checkChatGPTPlan() } }
    }

    /// What streams, and to whom, while connected.
    var sending: some View {
        HStack(spacing: 6) {
            Circle().fill(P.canopy).frame(width: 6, height: 6)
            Text(state.sendingText).font(T.callout).foregroundStyle(P.ink2).lineLimit(2)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    var header: some View {
        HStack(spacing: 8) {
            DropMark(size: 16)
            Text("Freefall").font(T.headline).foregroundStyle(P.ink)
            Spacer()
            HStack(spacing: 5) {
                Circle().fill(statusText.1).frame(width: 6, height: 6)
                Text(statusText.0).font(T.caption).foregroundStyle(P.ink2)
            }
            .accessibilityElement(children: .combine)
            Button(action: openSettings) {
                Image(systemName: "gearshape").font(.system(size: 13)).foregroundStyle(P.ink2).frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(state.uiLabel("Settings"))
        }
    }

    var askField: some View {
        HStack(spacing: 8) {
            Button { state.listening ? state.stopListening() : state.startListening() } label: {
                ZStack {
                    Circle().fill(state.listening ? P.canopy : Color.clear)
                    Circle().stroke(state.listening ? Color.clear : P.canopy, lineWidth: 1.2)
                    Image(systemName: "mic.fill").font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(state.listening ? .white : P.canopy)
                }
                .frame(width: 28, height: 28)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(state.listening ? state.uiLabel("Stop listening") : state.uiLabel("Talk"))
            .help("Talk: hold \(state.companion.talk.display)")
            TextField(state.uiLabel("Ask Freefall to do something"), text: $state.draft)
                .textFieldStyle(.plain)
                .font(T.body)
                .foregroundStyle(P.ink)
                .focused($askFocused)
                .accessibilityLabel("Request")
                .onSubmit { if state.queueView.adding == nil { state.ask(state.draft) } }
            if state.queueView.snapshot != nil {
                Button("Queue") { state.enqueueDraft() }
                    .buttonStyle(LinkButton(color: P.canopy))
                    .disabled(!state.canEnqueue)
                    .help("Save locally for later. When idle, press Resume to start.")
            }
        }
        .padding(.leading, 6)
        .padding(.trailing, 8)
        .frame(height: 40)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.field).fill(P.surfaceSunken))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.field).stroke(askFocused ? P.canopy.opacity(0.6) : P.hairline, lineWidth: askFocused ? 1.5 : 0.5))
    }

    @ViewBuilder var selectionControl: some View {
        if let selection = state.selection, let chip = SelectionChipModel(selection) {
            HStack(spacing: 6) {
                Image(systemName: "text.quote").foregroundStyle(P.ink2)
                Text(chip.appLabel).font(T.caption).foregroundStyle(P.ink2).lineLimit(1)
                Text(chip.preview).font(T.callout).lineLimit(1).truncationMode(.tail)
                if chip.trimmed { Text("trimmed").font(T.caption).foregroundStyle(P.ink3) }
                Spacer(minLength: 0)
                Button { state.dropSelection() } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(P.ink2)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Remove selected text")
            }
            .padding(.horizontal, 8)
            .frame(height: 24)
            .background(Capsule().fill(P.surfaceSunken))
            .onDisappear { state.dropSelection() }
        } else if state.selecting {
            Button("Cancel selection read") { state.dropSelection() }.buttonStyle(LinkButton())
                .onDisappear { if state.selecting { state.dropSelection() } }
        } else {
            HStack(spacing: 12) {
                Button { state.attachSelection() } label: { Label("Attach selected text", systemImage: "text.quote") }
                    .help("Preview the selected text from the shared app for this request only.")
                if state.effectiveMode == .guide {
                    Button { state.openRegionSelection() } label: { Label("Ask about area", systemImage: "crop") }
                        .help("Share a crop for this question. Current screen sharing continues.")
                }
            }
            .buttonStyle(LinkButton())
            .font(T.caption)
            .disabled(state.listening || state.current != nil)
        }
    }

    @ViewBuilder var talkHint: some View {
        let shortcut = state.companion.talk
        if let hint = state.screenWatch.cancellationHint(shortcut: shortcut.display) {
            Text(hint).font(T.caption).foregroundStyle(P.ink2)
                .accessibilityLabel(Text(state.screenWatch.cancellationHint(shortcut: shortcut.words) ?? hint))
        } else {
            ordinaryTalkHint
        }
    }

    var ordinaryTalkHint: some View {
        HStack(spacing: 6) {
            Text(state.uiLabel("Hold")).font(T.caption).foregroundStyle(P.ink2)
            Keycap(text: state.companion.talk.display)
            Text(state.uiLabel("to talk from any app")).font(T.caption).foregroundStyle(P.ink2)
            Spacer(minLength: 4)
            Text("Instant: \u{201C}scroll down\u{201D}").font(T.caption).foregroundStyle(P.ink3).lineLimit(1)
                .help("Instant commands need no model: " + Freefall.instantExamples.joined(separator: ", "))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Talk shortcut: hold \(state.companion.talk.words), from any app")
    }

    /// Under the talk hint: the shortcut was changed for this Mac, or the
    /// chosen one is held by macOS or another app (also in Settings > Shortcuts).
    func shortcutNotice(_ note: String, dismissable: Bool) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "keyboard").font(.system(size: 10)).foregroundStyle(P.hold)
            Text(note).font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if dismissable {
                Button(state.uiLabel("OK")) { state.talkMovedNote = nil }.buttonStyle(LinkButton())
            } else {
                Button(state.uiLabel("Change")) { openSettings() }.buttonStyle(LinkButton())
            }
        }
    }

    /// The opt-in daily check found a newer release: it only tells, the user downloads.
    func updateNotice(_ note: String) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "arrow.down.circle").font(.system(size: 10)).foregroundStyle(P.sky)
            Text(note).font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button(state.uiLabel("Download…")) { state.openUpdate() }.buttonStyle(LinkButton())
            Button(state.uiLabel("Later")) { state.updateNote = nil }.buttonStyle(LinkButton())
        }
        .accessibilityElement(children: .contain)
    }

    /// Live: always-on voice + screen session (README: Live mode).
    var liveToggle: some View {
        HStack(spacing: 8) {
            Circle().fill(state.live ? P.canopy : P.ink3).frame(width: 6, height: 6)
            VStack(alignment: .leading, spacing: 1) {
                Text(state.uiLabel("Live")).font(T.label).foregroundStyle(P.ink)
                Text(state.live ? (state.liveDetail ?? state.uiLabel("Listening and watching")) : state.uiLabel("Talk while it watches and acts"))
                    .font(T.caption).foregroundStyle(P.ink2).lineLimit(1)
            }
            Spacer()
            Toggle("", isOn: Binding(get: { state.live }, set: { state.setLive($0) }))
                .disabled(state.screenWatch.request != nil || state.tutorial != nil || state.selecting || state.selection != nil)
                .toggleStyle(.switch).controlSize(.small).labelsHidden()
                .accessibilityLabel(state.uiLabel("Live mode"))
        }
    }

    var mode: some View {
        VStack(alignment: .leading, spacing: 7) {
            liveToggle.padding(.bottom, 3)
            ModeSegments(mode: $state.mode, driveAllowed: state.driveConsent)
            Text(BrainLaunch.provider(named: state.provider).scripted && state.mode != .guide
                 ? "The Demo model always runs as a dry run (or Guide): it plans and clicks nothing."
                 : state.mode.note).font(T.callout).foregroundStyle(P.ink2)
                .animation(Theme.Motion.snappy, value: state.mode)
        }
    }

    /// The latest answer in words: copy it, or type it into the field you were in.
    func answerCard(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader(text: state.answerIsProblem ? state.uiLabel("What happened") : state.uiLabel("Answer"),
                          trailing: AnyView(Button(state.uiLabel("Dismiss")) { state.answer = nil }.buttonStyle(LinkButton())))
            Text(text).font(T.body).foregroundStyle(P.ink).lineLimit(6).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 8) {
                Button(state.uiLabel("Copy")) { state.copyAnswer() }.buttonStyle(SecondaryButton())
                if !state.answerIsProblem {  // an error is for reading, never for typing into an app
                    Button(state.uiLabel("Insert")) { state.insertAnswer() }.buttonStyle(SecondaryButton())
                        .help("Types the answer into the field you were in, through the safety checks, in the current mode.")
                } else {
                    Button(state.uiLabel("Copy a report")) { state.copyReport() }.buttonStyle(SecondaryButton())
                        .help(DiagnosticReport.contents)
                }
                Spacer()
                if let note = state.answerNote { Text(note).font(T.caption).foregroundStyle(P.ink2) }
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
    }

    /// Data read off the screen (csv, json or markdown): copy it, or save it to a file.
    /// Neither types anything into an app.
    func dataCard(_ d: DataResultEvent) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader(text: "Data · \(d.format.uppercased()) · \(d.rows) rows",
                          trailing: AnyView(Button(state.uiLabel("Dismiss")) { state.dismissData() }.buttonStyle(LinkButton())))
            ScrollView([.vertical, .horizontal]) {
                Text(verbatim: d.text).font(T.mono).foregroundStyle(P.ink).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 140)
            if d.format == "csv" {
                Text("Review the data first. Spreadsheets can run formulas in CSV cells.")
                    .font(T.caption).foregroundStyle(P.ink2)
            }
            HStack(spacing: 8) {
                Button(state.uiLabel("Copy")) { state.copyData(d) }.buttonStyle(SecondaryButton())
                Button("Save…") { state.saveData(d) }.buttonStyle(SecondaryButton())
                Spacer()
                if let note = state.dataNote { Text(note).font(T.caption).foregroundStyle(P.ink2) }
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
    }

    func now(_ t: TaskRecord) -> some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { ctx in
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(text: state.uiLabel("Now"))
                VStack(alignment: .leading, spacing: 0) {
                    HStack {
                        Text(t.title).font(T.headline).foregroundStyle(P.ink).lineLimit(1)
                        Spacer()
                        Text(elapsed(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink2)
                        Button { state.stop() } label: {
                            HStack(spacing: 4) {
                                RoundedRectangle(cornerRadius: 1.5).fill(P.cutaway).frame(width: 7, height: 7)
                                Text(state.uiLabel("Stop")).font(T.label).foregroundStyle(P.ink)
                            }
                            .padding(.horizontal, 7).frame(height: 22)
                            .background(Capsule().fill(P.surface))
                            .overlay(Capsule().stroke(P.hairlineStrong, lineWidth: 0.5))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(state.uiLabel("Stop task"))
                    }
                    .padding(.bottom, 8)
                    ZStack(alignment: .topLeading) {
                        Rectangle().fill(P.hairlineStrong).frame(width: 1).padding(.leading, 7.5).padding(.vertical, 8)
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(t.steps) { s in
                                stepRow(s, time: ctx.date.timeIntervalSinceReferenceDate)
                                    .transition(.move(edge: .top).combined(with: .opacity))
                            }
                        }
                    }
                }
                .padding(10)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
                .animation(Theme.Motion.soft, value: t.steps)
            }
        }
    }

    func stepRow(_ s: Step, time: Double) -> some View {
        HStack(spacing: 8) {
            StepGlyph(status: s.status, time: time).background(Circle().fill(P.surfaceSunken))
            Text(s.text).font(s.status == .active || s.status == .waiting ? T.headline : T.body)
                .foregroundStyle(s.status == .todo ? P.ink3 : P.ink).lineLimit(1)
            Spacer()
            if s.status == .waiting {
                Text("in \(state.countdown) s").font(T.mono).foregroundStyle(P.hold)
            } else if s.totalMs > 0 {
                Text(String(format: "%.1f s", s.totalMs / 1000)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
            }
        }
        .frame(height: 24)
        .accessibilityElement(children: .combine)
        .accessibilityValue("\(s.status.rawValue), \(String(format: "%.1f", s.totalMs / 1000)) seconds")
    }

    var recent: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader(text: state.uiLabel("Recent"), trailing: AnyView(HStack(spacing: 10) {
                RoutineMenu(state: state)
                Button(state.uiLabel("See all"), action: openHistory).buttonStyle(LinkButton())
            }))
            if state.recent.isEmpty {
                Text(state.uiLabel("Nothing yet. Ask for something above.")).font(T.callout).foregroundStyle(P.ink2).frame(height: 26)
            }
            ForEach(state.recent) { t in
                HStack(spacing: 8) {
                    StepGlyph(status: t.landed ? .done : .failed)
                    Text(t.title).font(T.body).foregroundStyle(P.ink).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Text(formatDuration(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
                    Text(ago(t.started)).font(T.caption).foregroundStyle(P.ink3).frame(width: 34, alignment: .trailing)
                }
                .frame(height: 26)
                .accessibilityElement(children: .combine)
            }
        }
    }

    var footer: some View {
        HStack(spacing: 14) {
            Button(state.uiLabel("History"), action: openHistory).buttonStyle(LinkButton())
            Button(state.uiLabel("Settings"), action: openSettings).buttonStyle(LinkButton())
            Spacer()
            Button { SignInHandoff.request(state) } label: { Image(systemName: "lock.shield") }
                .buttonStyle(.plain)
                .help("Quit for private sign-in…")
                .accessibilityLabel("Quit for private sign-in")
            Button(state.uiLabel("Quit")) { NSApp.terminate(nil) }.buttonStyle(LinkButton())
        }
    }

    func elapsed(_ s: Double) -> String { String(format: "%d:%02d", Int(s) / 60, Int(s) % 60) }

    func ago(_ d: Date) -> String {
        let s = Date().timeIntervalSince(d)
        if s < 3600 { return "\(max(1, Int(s / 60))) m" }
        if s < 86400 { return "\(Int(s / 3600)) h" }
        let f = DateFormatter()
        f.dateFormat = "EEE"
        return f.string(from: d)
    }
}
