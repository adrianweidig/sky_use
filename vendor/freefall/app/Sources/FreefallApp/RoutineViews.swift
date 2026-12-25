import FreefallClient
import FreefallCore
import SwiftUI

extension AppState {
    func reloadRoutines() {
        guard HistoryStore.enabled else { return }
        do {
            savedRoutines = try routineStore.load()
            routineError = nil
        } catch {
            savedRoutines = []
            routineError = "Couldn’t read the private files in Freefall’s routines folder."
        }
        syncRoutines()
    }

    private var localRoutineSession: ClientSession? {
        guard status == .connected, let session, session.supportsRoutines, disclosureAccepted,
              captureMode == .app, session.config.mode == effectiveMode, sharedApp == session.config.routineTarget,
              let own = brain.ownerConnection(for: session.config.brainURL),
              own.url == session.config.brainURL, own.token == session.config.ownerToken else { return nil }
        return session
    }

    func syncRoutines() {
        localRoutineSession?.setRoutines(savedRoutines.map(\.routine))
    }

    var idleForRoutine: Bool {
        current == nil && pendingText.isEmpty && !live && !listening && !selecting && selection == nil && incomingDraft == nil
            && screenWatch.request == nil && tutorial == nil && !queueView.running && queueView.adding == nil
            && localRoutineSession?.routineScope != nil
    }

    func canRun(_ row: SavedRoutine) -> Bool {
        idleForRoutine && !requestingRoutine && sharedApp == row.plan.target && savedRoutines.contains(row)
    }

    func runRoutine(_ row: SavedRoutine) {
        // A file may have been changed or removed since this menu opened.
        reloadRoutines()
        guard canRun(row), localRoutineSession?.runRoutine(row.routine) == true else {
            routineError = "Check the shared app and reopen Routines."
            return
        }
    }

    var canTeach: Bool {
        idleForRoutine && session?.supportsTeaching == true && session?.stopped == false
    }

    func discardLesson() {
        session?.discardLesson()
        routineDraft = nil
        requestingRoutine = false
    }

    func previewLesson(_ steps: [RoutineExample], scope: ClientSession.RoutineScope) {
        let request = RoutineTeach(request: "Repeat these selected controls", target: scope.target, steps: steps)
        guard canTeach, !requestingRoutine, session?.requestDraft(request, for: scope) == true else {
            routineError = "The shared window changed. Start a new lesson."
            return
        }
        routineError = nil
        requestingRoutine = true
    }
}

struct RoutineMenu: View {
    @ObservedObject var state: AppState
    @ViewState private var editing: SavedRoutine?
    @ViewState private var teaching = false

    var body: some View {
        if HistoryStore.enabled {
            Menu(state.uiLabel("Routines")) {
                Button(state.uiLabel("Teach a routine") + "…") { teaching = true }
                    .disabled(!state.canTeach)
                if !state.canTeach {
                    Text("Share one app in Private mode with the local brain to teach.")
                }
                if let error = state.routineError {
                    Text(error)
                    Button(state.uiLabel("Try again")) { state.reloadRoutines() }
                }
                ForEach(state.savedRoutines) { row in
                    Menu {
                        Button(state.uiLabel("Run") + " · " + state.effectiveMode.rawValue) { state.runRoutine(row) }
                            .disabled(!state.canRun(row))
                        Button("View, rename or delete…") { editing = row }
                    } label: {
                        Text(verbatim: row.name)
                    }
                }
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .sheet(item: $editing) { row in
                RoutineEditor(state: state, plan: row.plan, existing: row)
            }
            .sheet(isPresented: $teaching, onDismiss: { state.discardLesson() }) {
                TeachRoutineView(state: state)
            }
        }
    }
}

/// A deliberate, visible list of controls. Only Refresh reads the filtered
/// table, and only Review sends the chosen example labels to the local brain.
private struct TeachRoutineView: View {
    @ObservedObject var state: AppState
    @Environment(\.dismiss) private var dismiss
    @ViewState private var scope: ClientSession.RoutineScope?
    @ViewState private var available: [RoutineExample] = []
    @ViewState private var selected: [RoutineExample] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let plan = state.routineDraft, scope == state.session?.routineScope, state.canTeach {
                RoutineEditor(state: state, plan: plan)
            } else {
                Text(state.uiLabel("Teach a routine")).font(.headline)
                Text("Choose controls from the shared app. Review sends only the listed roles and labels to the local brain. No keystrokes or field values are recorded.")
                    .fixedSize(horizontal: false, vertical: true)
                if scope == nil {
                    Text("Shared app · \(state.sharedApp ?? "None")")
                    Button("Show available controls") {
                        guard state.canTeach, let token = state.session?.routineScope else { return }
                        state.discardLesson()
                        scope = token
                        available = state.session?.examples(for: token) ?? []
                    }
                    .disabled(!state.canTeach)
                } else if let token = scope, token == state.session?.routineScope, state.canTeach {
                    HStack {
                        Text(verbatim: token.target).font(.headline)
                        Spacer()
                        Button(state.uiLabel("Refresh")) { available = state.session?.examples(for: token) ?? [] }
                            .disabled(state.requestingRoutine)
                    }
                    if available.isEmpty { Text("No unique controls are available. Refresh after the app settles.") }
                    List(Array(available.enumerated()), id: \.offset) { _, step in
                        Button {
                            guard state.session?.examples(for: token).contains(step) == true else {
                                available = state.session?.examples(for: token) ?? []
                                return
                            }
                            selected.append(step)
                        } label: { Text(verbatim: "+  \(step.label) · \(step.role)") }
                            .disabled(state.requestingRoutine || selected.count >= RoutineRules.maxSteps)
                    }
                    .frame(height: 140)
                    Text("Selected · \(selected.count)/\(RoutineRules.maxSteps)").font(.headline)
                    List(Array(selected.enumerated()), id: \.offset) { index, step in
                        Text(verbatim: "\(index + 1). \(step.label) · \(step.role)")
                    }
                    .frame(height: 120)
                    HStack {
                        Button("Undo last") { _ = selected.popLast() }
                        Spacer()
                        Button("Review") { state.previewLesson(selected, scope: token) }
                    }
                    .disabled(state.requestingRoutine || selected.isEmpty)
                    if state.requestingRoutine { Text("Checking your examples…") }
                } else {
                    Text("The sharing session changed. Close this lesson and reopen it when ready.")
                }
                if let error = state.routineError { Text(error).font(T.callout).foregroundStyle(P.cutaway) }
                Button(state.uiLabel("Cancel")) { dismiss() }.keyboardShortcut(.cancelAction)
            }
        }
        .padding(22)
        .frame(width: 520)
    }
}

struct SaveRoutineButton: View {
    @ObservedObject var state: AppState
    let plan: RoutinePlan
    @ViewState private var editing = false

    var body: some View {
        Button("Save as routine…") { editing = true }
            .buttonStyle(SecondaryButton())
            .sheet(isPresented: $editing) { RoutineEditor(state: state, plan: plan) }
    }
}

private struct RoutineEditor: View {
    @ObservedObject var state: AppState
    let plan: RoutinePlan
    let existing: SavedRoutine?
    @Environment(\.dismiss) private var dismiss
    @ViewState private var name: String
    @ViewState private var problem: String?
    @ViewState private var deleting = false

    init(state: AppState, plan: RoutinePlan, existing: SavedRoutine? = nil) {
        self.state = state
        self.plan = plan
        self.existing = existing
        _name = ViewState(initialValue: existing?.name ?? "")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(existing == nil ? "Save as routine" : "Edit routine").font(.headline)
            TextField("Routine name", text: $name)
            ScrollView {
                Text(verbatim: plan.plainText)
                    .font(.system(.body, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
            }
            .frame(height: 165)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
            Text("Saved on this Mac. Share \(plan.target) in Private mode with the local brain, then say or type “run” and the name. If a step can’t be matched, your planner gets the original request.")
                .font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            if let problem { Text(problem).font(T.callout).foregroundStyle(.red) }
            HStack {
                if let existing {
                    Button("Delete…", role: .destructive) { deleting = true }
                        .confirmationDialog("Delete this routine?", isPresented: $deleting) {
                            Button("Delete routine", role: .destructive) {
                                change { try state.routineStore.delete(existing) }
                            }
                        } message: {
                            Text("The original task will stay in History.")
                        }
                }
                Spacer()
                Button(state.uiLabel("Cancel")) { dismiss() }.keyboardShortcut(.cancelAction)
                Button(state.uiLabel(existing == nil ? "Save" : "Rename")) {
                    change { _ = try state.routineStore.save(plan, name: name, replacing: existing) }
                }
                .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || name == existing?.name)
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(22)
        .frame(width: 470)
    }

    private func change(_ action: () throws -> Void) {
        do {
            try action()
            state.reloadRoutines()
            dismiss()
        } catch {
            problem = error.localizedDescription
        }
    }
}
