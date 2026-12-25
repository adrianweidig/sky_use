import AppKit
import FreefallClient
import FreefallCore
import SwiftUI

/// Settings: 700 x 520, sidebar + grouped forms.
struct SettingsView: View {
    enum Pane: String, CaseIterable, Identifiable {
        case general = "General", voice = "Voice", models = "Models", safety = "Safety", shortcuts = "Shortcuts", privacy = "Privacy", about = "About"
        var id: String { rawValue }
        var icon: (String, Color) {
            switch self {
            case .general: return ("gearshape.fill", .gray)
            case .voice: return ("mic.fill", P.canopy)
            case .models: return ("cpu", P.sky)
            case .safety: return ("shield.fill", P.hold)
            case .shortcuts: return ("command", .gray)
            case .privacy: return ("lock.fill", P.landed)
            case .about: return ("info", .gray)
            }
        }
    }

    @ObservedObject var state: AppState
    @ViewState var pane: Pane? = .general
    @ViewState var neverTouchPick = ""
    @StateObject var mic = MicrophonePermission()
    @StateObject var appNotes = AppNotesModel()
    @ViewState var reportNote: String?
    @ViewState var permissionRefresh = 0
    @ViewState var noteApp = ""
    @ViewState var noteText = ""
    /// The app whose notes Remove is about to delete (asks first).
    @ViewState var removeNotesApp: String?

    var body: some View {
        NavigationSplitView {
            List(Pane.allCases, selection: $pane) { p in
                Label {
                    Text(state.uiLabel(p.rawValue)).font(T.body).lineLimit(2)
                } icon: {
                    Image(systemName: p.icon.0).font(.system(size: 10, weight: .semibold)).foregroundStyle(.white)
                        .frame(width: 20, height: 20)
                        .background(RoundedRectangle(cornerRadius: 5).fill(p.icon.1.opacity(0.85)))
                }
                .tag(p)
            }
            .navigationSplitViewColumnWidth(170)
        } detail: {
            Group {
                switch pane ?? .general {
                case .general: general
                case .models: models
                case .safety: safety
                case .privacy: privacy
                case .shortcuts: shortcuts
                case .voice: voice
                case .about: about
                }
            }
            .formStyle(.grouped)
            .toggleStyle(CanopySwitch())
            .navigationTitle(state.uiLabel("Settings"))
        }
        .tint(P.canopy)
        .frame(width: 700, height: 520)
    }

    // The first section's header scrolls with the form without adding a card.
    #if DEBUG
    var headingFrame: ((Pane, CGRect) -> Void)?
    #endif
    private var paneHeading: some View {
        Text(state.uiLabel((pane ?? .general).rawValue))
            .font(T.title).foregroundStyle(P.ink)
            .accessibilityAddTraits(.isHeader)
            #if DEBUG
            .onGeometryChange(for: CGRect.self, of: { $0.frame(in: .global) }) { frame in
                headingFrame?(pane ?? .general, frame)
            }
            #endif
    }

    @ViewBuilder private func firstHeader(_ label: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            paneHeading
            if label != (pane ?? .general).rawValue { FormHeader(state.uiLabel(label)) }
        }
    }

    var general: some View {
        Form {
            Section(header: firstHeader("Behaviour")) {
                Picker(state.uiLabel("Language"), selection: $state.uiLanguage) {
                    Text(state.uiLabel("System default")).tag("")
                    ForEach(AppLanguage.all, id: \.code) { choice in
                        Text(verbatim: choice.name).tag(choice.code)
                    }
                }
                LabeledContent(state.uiLabel("Input mode")) {
                    ModeSegments(mode: $state.mode, driveAllowed: state.driveConsent).frame(width: 320)
                }
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(state.uiLabel("Speed")).accessibilityHidden(true)
                        Spacer()
                        Text(state.uiLabel("Careful")).font(T.caption).foregroundStyle(P.ink3)
                        Slider(value: $state.speed, in: 0...1, step: 0.5).frame(width: 150)
                            .accessibilityLabel(state.uiLabel("Speed"))
                        Text(state.uiLabel("Fast")).font(T.caption).foregroundStyle(P.ink3)
                    }
                    Text(state.uiLabel("Careful waits for the screen to settle after every step.")).font(T.callout).foregroundStyle(P.ink2)
                }
                Toggle(state.uiLabel("Show the buddy"), isOn: $state.showBuddy)
                Toggle(state.uiLabel("Follow my cursor when idle"), isOn: $state.followCursor)
                Toggle(isOn: $state.iconOnlyWhenIdle) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Icon only when idle")
                        Text("The icon still shows sharing details on hover. The title returns during tasks, watches and voice use.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
            }
            Section(header: FormHeader("Screen watches")) {
                Text(state.screenWatch.offer?.cost ?? "Connect with a supported visual checker to see the hourly estimate.")
                Text("Only changed frames are checked while a watch is active. Any follow-up is a separate task with its own cost.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
            Section(header: FormHeader(state.uiLabel("Drawing on screen"))) {
                Toggle(isOn: $state.drawingOn) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(state.uiLabel("Let Freefall draw on my screen"))
                        Text("Boxes, arrows, numbered steps, notes and written answers. Esc clears them; click one to dismiss it.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
                Toggle(isOn: $state.drawingsVisible) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(state.uiLabel("Let the model see its drawings"))
                        Text("On: the drawings are in the screenshots, so the model can check where it drew. Private mode never includes them.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
                Picker(state.uiLabel("Pointer speed"), selection: $state.cursorSpeed) {
                    Text(state.uiLabel("Slow")).tag(Theme.Buddy.Speed.slow)
                    Text(state.uiLabel("Normal")).tag(Theme.Buddy.Speed.normal)
                    Text(state.uiLabel("Fast")).tag(Theme.Buddy.Speed.fast)
                }
                .pickerStyle(.segmented)
            }
            startupSection
            Section(header: FormHeader("Task queue")) {
                Toggle("Keep waiting requests on this Mac", isOn: $state.queueEnabled)
                    .disabled(!state.queueEnabled && state.letModelSeeFreefall)
                Text("Requires the local brain started by this app. Keep Freefall hidden from capture. The queue stores request text locally. Reconnecting pauses pending work.")
                    .font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            }
            safetySection
            brainSection
            Section(header: FormHeader(state.uiLabel("Setup"))) {
                LabeledContent(state.uiLabel("Onboarding")) {
                    Button(state.uiLabel("Run onboarding again")) { state.runOnboarding() }
                        .accessibilityHint("Opens the first-run setup from the start. Your settings and consent stay.")
                }
            }
        }
    }

    var safetySection: some View {
        Section {
            Toggle(isOn: $state.confirmRisky) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(state.uiLabel("Ask before sending, deleting, paying or entering a password"))
                    Text("Off: Freefall asks only before quitting an app or closing a window or tab.").font(T.callout).foregroundStyle(P.ink2)
                }
            }
            Stepper(value: $state.countdown, in: 1...10) {
                VStack(alignment: .leading, spacing: 2) {
                    HStack { Text(state.uiLabel("Countdown")); Spacer(); Text("\(state.countdown) s").font(T.mono.monospacedDigit()).foregroundStyle(P.ink2) }
                    Text("How long a confirmation waits. If you don't choose Now, Freefall does not do it.").font(T.callout).foregroundStyle(P.ink2)
                }
            }
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Minimum target confidence")
                    Spacer()
                    Text(state.actMinConfidence <= 0 ? state.uiLabel("Off") : "\(Int((state.actMinConfidence * 100).rounded()))%")
                        .font(T.mono.monospacedDigit()).foregroundStyle(P.ink2)
                }
                Slider(value: $state.actMinConfidence, in: 0...1, step: 0.05) { editing in
                    if !editing { state.captureChanged(true) }
                }
                .accessibilityIdentifier("act-min-confidence")
                Text("Low confidence points at the candidate and asks before acting. 0% turns it off.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
            Toggle(isOn: Binding(get: { state.driveConsent }, set: { state.changeDriveConsent($0) })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(state.uiLabel("Allow Drive mode"))
                    Text("Drive uses your real mouse and keyboard. Press Esc twice to stop.").font(T.callout).foregroundStyle(P.ink2)
                }
            }
            if state.drivePostNotice {
                Text(ClientSession.driveNeedsPostAccess).font(T.callout).foregroundStyle(P.ink2)
                Button("Open \(ControlPermission.page())") { PermissionsModel.open("Privacy_Accessibility") }
            }
            LabeledContent(state.uiLabel("Stop")) { Text(state.uiLabel("Esc twice, always on")).foregroundStyle(P.ink2) }
            VStack(alignment: .leading, spacing: 4) {
                Picker(state.uiLabel("Pointer tolerance"), selection: $state.pointerTolerance) {
                    ForEach(PointerTolerance.allCases, id: \.self) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
                Text(state.pointerTolerance.note + " Used in Drive and Dry-run.").font(T.callout).foregroundStyle(P.ink2)
            }
        } header: {
            if pane == .safety { firstHeader("Safety") }
            else { FormHeader(state.uiLabel("Safety")) }
        }
    }

    var brainSection: some View {
        Section {
            LabeledContent(state.uiLabel("Brain")) {
                HStack(spacing: 8) {
                    statusDot
                    TextField("", text: $state.brainURL).font(T.mono).textFieldStyle(.roundedBorder).frame(width: 230)
                    if state.offersRetry { Button(state.uiLabel("Retry")) { state.connect() } }
                }
            }
            if let note = state.brainNote {
                Text(note).font(T.callout).foregroundStyle(P.ink2).textSelection(.enabled)
            }
            Toggle(isOn: $state.autoStartBrain) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(state.uiLabel("Start the brain automatically"))
                    Text("When nothing answers at a local brain URL, Freefall starts one with your model and keys.")
                        .font(T.callout).foregroundStyle(P.ink2)
                }
            }
            LabeledContent(state.uiLabel("Provider and model")) {
                HStack {
                    Picker("", selection: Binding(get: { state.provider }, set: { name in
                        state.provider = name
                        state.model = state.usesAzure ? state.selectedAzure?.deployment ?? "" : ModelChoice.preselectedModel(provider: name)
                        state.brainSettingsChanged()
                    })) {
                        ForEach(BrainLaunch.providers, id: \.name) { Text($0.name).tag($0.name) }
                    }.labelsHidden().frame(width: 110)
                    if !state.usesAzure {
                        TextField("", text: $state.model).font(T.mono).textFieldStyle(.roundedBorder).frame(width: 130)
                            .onSubmit { state.brainSettingsChanged() }
                    }
                }
            }
            if state.usesAzure { AzureProfilePicker(state: state) }
            else { ModelPicksNote(provider: state.provider, model: state.model) }
            PlannerPreviewRow(state: state)
            ChatGPTPlanRow(state: state)
        } header: {
            if pane == .models { firstHeader("Brain") }
            else { FormHeader(state.uiLabel("Brain")) }
        }
    }

    var statusDot: some View {
        let (text, color): (String, Color) = {
            switch state.status {
            case .connected: return (state.uiLabel("Connected"), P.landed)
            case .connecting: return (state.uiLabel("Connecting"), P.hold)
            case .unreachable: return (state.uiLabel("Not reachable"), P.cutaway)
            case .off: return (state.uiLabel("Not connected"), P.ink3)
            }
        }()
        return HStack(spacing: 5) {
            Circle().fill(color).frame(width: 6, height: 6)
            Text(text).font(T.caption).foregroundStyle(P.ink2)
        }
    }

    @ViewState var keyDraft = KeychainDraft()
    @ViewState var keyAccount = "OPENAI_API_KEY"

    var models: some View {
        Form {
            brainSection
            Section(header: FormHeader(state.uiLabel("API keys"))) {
                Picker(state.uiLabel("Key"), selection: $keyAccount) {
                    ForEach(BrainLaunch.keyAccounts, id: \.self) { Text($0).font(T.mono) }
                }
                .onChange(of: keyAccount) { _, _ in
                    keyDraft = KeychainDraft()
                }
                if KeychainStore.has(account: keyAccount) && !keyDraft.replacing {
                    LabeledContent(state.uiLabel("Saved in Keychain")) {
                        Button(state.uiLabel("Replace")) { keyDraft.beginReplacement() }
                    }
                } else {
                    HStack {
                        SecureField(state.uiLabel("Paste the key"), text: $keyDraft.value)
                        Button(state.uiLabel("Save")) {
                            if keyDraft.save(using: { KeychainStore.save($0, account: keyAccount) }) {
                                state.keySaved(account: keyAccount)
                            }
                        }.disabled(!keyDraft.canSave)
                    }
                }
                if keyDraft.saveFailed { Text(state.uiLabel("Could not save to Keychain. Try again.")).foregroundStyle(.red) }
                Text("Keys stay in your login Keychain. Freefall hands the selected model's key (and the OpenAI key, for voice) only to the brain it starts on this Mac, as that process's environment: never over the network, never to files or logs. Saving a key or changing the model restarts that brain. A brain you start yourself, or a remote one, uses its own environment.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
        }
    }

    var safety: some View { Form { safetySection } }

    var privacy: some View {
        Form {
            Section(header: firstHeader("What leaves your Mac")) {
                Button("Quit for private sign-in…") { SignInHandoff.request(state) }
                Text("Stop sharing before you open a sign-in form. Use AutoFill yourself, then close the form before restarting Freefall.")
                    .font(T.callout).foregroundStyle(P.ink2)
                Picker(state.uiLabel("Share"), selection: $state.captureMode) {
                    Text(state.uiLabel("Whole screen")).tag(CaptureMode.screen)
                    Text(state.uiLabel("Private mode: one app")).tag(CaptureMode.app)
                }
                if state.captureMode == .app {
                    Picker(state.uiLabel("App to share"), selection: $state.privateApp) {
                        Text(state.uiLabel("Pick an app")).tag("")
                        ForEach(Self.appChoices(state.privateApp), id: \.self) { Text($0).tag($0) }
                    }
                } else {
                    DisplayShareSettings(state: state)
                    Text("Whole-screen mode uses pixels for targeting. To address named controls, select Private mode and share one app.")
                        .font(T.callout).foregroundStyle(P.ink2)
                }
                Text(state.sendingText + ".").font(T.callout).foregroundStyle(P.ink2)
                Text(state.captureMode == .screen
                     ? (state.sharedDisplayCount > 1
                         ? "All approved displays are shared. The display with the pointer is primary. A display change ends sharing."
                         : "Every window on the display you are using streams to the model while Freefall runs, plus your voice and the text of the app you are using.")
                     : "Only that app's windows are sent; everything else is blacked out, and Freefall reads and acts in that app only.")
                    .font(T.callout).foregroundStyle(P.ink2)
                if state.companion.memoryEnabled {
                    Text(state.shownRecipients.isEmpty ? Disclosure.memoryLocal : Disclosure.memorySent)
                        .font(T.callout).foregroundStyle(P.ink2)
                }
                if appNotes.answer.enabled, !appNotes.answer.apps.isEmpty {
                    Text(Disclosure.appNotesLine(recipient: state.notesRecipient))
                        .font(T.callout).foregroundStyle(P.ink2)
                }
            }
            neverTouchSection
            Section(header: FormHeader("Task history")) {
                Toggle("Save first and last frame thumbnails", isOn: $state.keepReceiptImages)
                Text("Images may show private text. Turning this off removes thumbnails from local History. Existing exports remain separate.")
                    .font(T.callout).foregroundStyle(P.ink2)
                if let warning = state.receiptPrivacyWarning { Text(warning).font(T.callout).foregroundStyle(P.cutaway) }
            }
            Section(header: FormHeader(state.uiLabel("What the model sees"))) {
                Toggle(state.uiLabel("Let the model see Freefall"), isOn: $state.letModelSeeFreefall)
                Text("Off: the buddy, pills and popover are hidden from screen capture.").font(T.callout).foregroundStyle(P.ink2)
                Toggle("Hide password managers", isOn: $state.hidePasswordManagers)
                Text("On: the visible part of 1Password, Bitwarden, KeePassXC, Dashlane, LastPass, Proton Pass, Keychain Access, Passwords and password prompt windows is black in every frame. Browser extension popups are not covered.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
            memorySection
            appNotesSection
            Section(header: FormHeader(state.uiLabel("Permissions"))) {
                let _ = permissionRefresh
                let granted = state.currentPermissions()
                let receipt = granted.screenRecording ? nil : state.permissionFrame
                permissionRow("Screen Recording", granted.screenRecording, sawFrame: receipt != nil) {
                    PermissionsModel.open("Privacy_ScreenCapture", lastScreenFrame: state.permissionFrame)
                }
                .task(id: receipt) {
                    guard let receipt else { return }
                    let left = InputReadiness.framesSeenWindow - Date().timeIntervalSince(receipt)
                    do { try await Task.sleep(for: .seconds(min(InputReadiness.framesSeenWindow, max(0, left)) + 0.05)) }
                    catch { return }
                    permissionRefresh &+= 1
                }
                permissionRow(ControlPermission.name(), granted.accessibility) {
                    PermissionsModel.open("Privacy_Accessibility")
                }
                if let note = ControlPermission.note() {
                    Text(note).font(T.callout).foregroundStyle(P.ink2)
                }
                if let stale = InputReadiness.staleGrantNote(granted) {
                    Text(stale).font(T.callout).foregroundStyle(P.ink2)
                }
                permissionRow("Microphone", mic.status == .authorized,
                              button: mic.status == .notDetermined ? "Allow" : "Open") {
                    Task { await mic.resolve { PermissionsModel.open("Privacy_Microphone") } }
                }
                .disabled(mic.requesting)
                .onAppear { mic.refresh() }
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                    mic.refresh()
                }
            }
        }
    }

    /// Running apps for the Private mode picker, keeping the saved one listed.
    static func appChoices(_ saved: String) -> [String] {
        var apps = AppState.shareableApps()
        if !saved.isEmpty, !apps.contains(saved) { apps.insert(saved, at: 0) }
        return apps
    }

    var neverTouchSection: some View {
        Section(header: FormHeader("Never touch")) {
            Text("Never touch apps are blacked out in every frame, left out of element lists, and refused for clicks, typing and open.")
                .font(T.callout).foregroundStyle(P.ink2)
            Text(Self.neverTouchLimitations)
                .font(T.callout).foregroundStyle(P.ink2)
            if !state.neverTouchBundleIDs.isEmpty {
                ForEach(state.neverTouchBundleIDs, id: \.self) { id in
                    LabeledContent(Self.neverTouchName(id)) {
                        HStack(spacing: 8) {
                            Text(id).font(T.mono).foregroundStyle(P.ink2)
                            Button(state.uiLabel("Remove")) { Self.removeNeverTouch(id, state: state) }
                        }
                    }
                }
            }
            Picker("Add a running app", selection: $neverTouchPick) {
                Text("Choose an app").tag("")
                ForEach(Self.runningAppChoices(excluding: state.neverTouchBundleIDs), id: \.bundleID) { app in
                    Text("\(app.name) (\(app.bundleID))").tag(app.bundleID)
                }
            }
            .onChange(of: neverTouchPick) { _, pick in
                guard !pick.isEmpty else { return }
                Self.addNeverTouch(pick, state: state)
                neverTouchPick = ""
            }
            ForEach(NeverTouchApps.suggestions, id: \.bundleID) { app in
                Toggle(isOn: Binding(
                    get: { Self.isNeverTouch(app.bundleID, state.neverTouchBundleIDs) },
                    set: { on in
                        if on { Self.addNeverTouch(app.bundleID, state: state) }
                        else { Self.removeNeverTouch(app.bundleID, state: state) }
                    })) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(app.name)
                        Text(app.bundleID).font(T.mono).foregroundStyle(P.ink2)
                    }
                }
            }
        }
    }

    static let neverTouchLimitations = "The menu bar may stay visible. Global hotkeys, Spotlight launches, the Windows client and the freefall-client CLI are not covered yet."

    static func neverTouchName(_ id: String) -> String {
        AppState.appName(forBundleID: id) ?? id
    }

    static func isNeverTouch(_ id: String, _ list: [String]) -> Bool {
        let n = NeverTouchApps.normalize(id)
        return list.contains { NeverTouchApps.normalize($0) == n }
    }

    static func addNeverTouch(_ id: String, state: AppState) {
        let n = NeverTouchApps.normalize(id)
        guard !n.isEmpty, !isNeverTouch(n, state.neverTouchBundleIDs) else { return }
        state.neverTouchBundleIDs = (state.neverTouchBundleIDs + [n]).sorted()
    }

    static func removeNeverTouch(_ id: String, state: AppState) {
        state.neverTouchBundleIDs.removeAll { NeverTouchApps.normalize($0) == NeverTouchApps.normalize(id) }
    }

    struct RunningAppChoice: Identifiable {
        var bundleID: String
        var name: String
        var id: String { bundleID }
    }

    /// Running apps that expose a bundle id, for the Never touch picker.
    static func runningAppChoices(excluding list: [String]) -> [RunningAppChoice] {
        let own = ProcessInfo.processInfo.processIdentifier
        let excluded = NeverTouchApps.normalized(list)
        var seen = Set<String>()
        var out: [RunningAppChoice] = []
        for app in NSWorkspace.shared.runningApplications where app.processIdentifier != own {
            guard let raw = app.bundleIdentifier, !raw.isEmpty else { continue }
            let id = NeverTouchApps.normalize(raw)
            guard !excluded.contains(id), seen.insert(id).inserted else { continue }
            out.append(RunningAppChoice(bundleID: id, name: app.localizedName ?? id))
        }
        return out.sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    static func permissionLabel(_ name: String, request: Bool) -> String {
        request ? "Allow \(name)" : "Open System Settings for \(name)"
    }

    func permissionRow(_ name: String, _ ok: Bool, button: String = "Open", sawFrame: Bool = false,
                       action: @escaping () -> Void) -> some View {
        let title = state.uiLabel(name)
        return LabeledContent(title) {
            HStack {
                if sawFrame {
                    Text("Frame received").help("macOS hasn’t confirmed Screen Recording access.")
                        .accessibilityHidden(true)
                } else {
                    Image(systemName: ok ? "checkmark.circle.fill" : "circle").foregroundStyle(ok ? P.landed : P.ink3)
                        .accessibilityHidden(true)
                }
                Button(state.uiLabel(button), action: action)
                    .accessibilityLabel(Self.permissionLabel(title, request: button == "Allow"))
                    .accessibilityValue(sawFrame ? "Frame received. Access unconfirmed." : ok ? "Allowed" : "Not enabled")
            }
        }
    }

    @ViewBuilder var talkShortcut: some View {
        LabeledContent(state.uiLabel("Push to talk (hold)")) {
            ShortcutRecorder(current: state.companion.talk, others: state.talkAlternatives, clearable: false) {
                if let shortcut = $0 { state.setTalkShortcut(shortcut) }
            }
        }
        if let note = state.shortcutNote { Text(note).font(T.callout).foregroundStyle(P.cutaway) }
        if state.companion.talk != .defaultTalk {
            let conflict = state.talkConflict(.defaultTalk)
            Button(state.uiLabel("Restore ⌃Space")) { state.setTalkShortcut(.defaultTalk) }
                .buttonStyle(LinkButton()).disabled(conflict?.blocking == true)
            if let conflict, conflict.blocking {
                Text(conflict.message).font(T.callout).foregroundStyle(P.cutaway)
            }
        }
    }

    var shortcuts: some View {
        Form {
            Section(header: firstHeader("Keys")) {
                talkShortcut
                LabeledContent(state.uiLabel("Open the command box")) {
                    ShortcutRecorder(current: state.companion.open, others: [state.companion.talk, state.companion.stop, state.companion.askRegion],
                                     clearable: true) { s in
                        state.companion.open = s
                    }
                }
                if let note = state.openShortcutNote { Text(note).font(T.callout).foregroundStyle(P.cutaway) }
                LabeledContent("Ask about an area in Guide") {
                    ShortcutRecorder(current: state.companion.askRegion,
                                     others: [state.companion.talk, state.companion.open, state.companion.stop],
                                     clearable: true) { state.companion.askRegion = $0 }
                }
                LabeledContent(state.uiLabel("Stop everything")) { Keycap(text: "Esc Esc") }
                LabeledContent(state.uiLabel("Also stop with")) {
                    ShortcutRecorder(current: state.companion.stop, others: [state.companion.talk, state.companion.open, state.companion.askRegion],
                                     clearable: true) { s in
                        state.companion.stop = s
                    }
                }
                LabeledContent(state.uiLabel("Confirm / cancel")) { HStack { Keycap(text: "Return"); Keycap(text: "Esc") } }
                Text("Esc twice always stops everything and cannot be changed. Shortcuts macOS already uses (Spotlight, screenshots, app switching and others) are refused.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
        }
    }

    @ViewState var microphoneList: [AudioInputDevice] = []

    var voice: some View {
        Form {
            Section(header: firstHeader("Voice")) {
                talkShortcut
                Picker(state.uiLabel("Microphone"), selection: Binding(get: { state.companion.microphoneUID ?? "" },
                                                        set: { state.companion.microphoneUID = $0.isEmpty ? nil : $0 })) {
                    Text(state.uiLabel("System default")).tag("")
                    ForEach(microphoneList) { Text($0.name).tag($0.uid) }
                    if let uid = state.companion.microphoneUID, MicrophoneChoice.resolve(uid: uid, in: microphoneList) == nil {
                        Text(state.uiLabel("Not connected (system default)")).tag(uid)
                    }
                }
                LabeledContent(state.uiLabel("Format")) { Text("24 kHz mono, 40 ms chunks").font(T.mono).foregroundStyle(P.ink2) }
                Toggle(isOn: $state.duckWhileTalking) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Lower other audio during push to talk")
                        Text("Uses Apple voice processing with the default microphone. Device support varies. System volume and Live are unchanged.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }.disabled(state.live || state.listening || state.companion.microphoneUID != nil)
                Text("The microphone opens while you hold the talk keys, and stays open while Live is on. A chosen microphone that is unplugged falls back to the system default.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
            Section(header: FormHeader(state.uiLabel("Speech to text"))) {
                Toggle(isOn: Binding(get: { state.voiceLocal }, set: { on in state.setVoiceLocal(on) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(state.uiLabel("Voice stays on this Mac"))
                        Text("Your speech is turned into text by a Whisper server on this Mac (\(BrainLaunch.Voice.localURL)), never sent to a cloud service. The text of your request still goes to the model you picked. Live mode stays off while this is on, because it streams your voice to its model. Set up the server once: the README section Voice that stays on your Mac.")
                            .font(T.callout).foregroundStyle(P.ink2)
                        if let m = LocalSpeechModel.named(state.speechModel) {
                            // The model wins over this switch, so off here does not mean Live can start.
                            Text("\(m.name) is picked below, in Speech recognition. Live mode stays off while it is, even with this switch off.")
                                .font(T.callout).foregroundStyle(P.ink2)
                        }
                    }
                }
                Picker(state.uiLabel("Language"), selection: Binding(get: { state.voiceLanguage }, set: { code in
                    state.voiceLanguage = code
                    state.brainSettingsChanged()
                })) {
                    ForEach(BrainLaunch.Voice.languages, id: \.code) { Text($0.name).tag($0.code) }
                }
                Text("The language you speak. It goes to speech to text and tells the model how to read your request. Applies to the brain Freefall starts.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
            SpeechRecognitionSection(state: state)
            Section(header: FormHeader(state.uiLabel("Spoken replies"))) {
                Toggle(isOn: $state.voiceOn) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(state.uiLabel("Speak replies"))
                        Text("Off by default. Answers are always written on screen; this reads them out loud too.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
                Picker(state.uiLabel("Voice engine"), selection: $state.voiceEngine) {
                    Text(state.uiLabel("On this Mac")).tag(SpeechSettings.Engine.system)
                    Text("OpenAI (cloud)").tag(SpeechSettings.Engine.openai)
                }
                .disabled(!state.voiceOn)
                .onChange(of: state.voiceEngine) { _, _ in state.voiceName = "" }
                Picker(state.uiLabel("Voice"), selection: $state.voiceName) {
                    Text(state.uiLabel("Default")).tag("")
                    if state.voiceEngine == .system {
                        ForEach(SystemSpeech.voices, id: \.id) { v in Text(v.name).tag(v.id) }
                    } else {
                        ForEach(SpeechSettings.cloudVoices, id: \.self) { Text($0.capitalized).tag($0) }
                    }
                }
                .disabled(!state.voiceOn)
                HStack {
                    Text(state.uiLabel("Rate")).accessibilityHidden(true)
                    Spacer()
                    Text(state.uiLabel("Slow")).font(T.caption).foregroundStyle(P.ink3)
                    Slider(value: $state.voiceRate, in: 0...1).frame(width: 150)
                        .accessibilityLabel(state.uiLabel("Speech rate"))
                    Text(state.uiLabel("Fast")).font(T.caption).foregroundStyle(P.ink3)
                }
                .disabled(!state.voiceOn)
                LabeledContent(state.uiLabel("Test")) {
                    Button(state.uiLabel("Play a test reply")) { state.playTestReply() }
                        .accessibilityHint("Speaks one sample line in the chosen voice. No microphone needed.")
                }
                .disabled(!state.voiceOn)
                Text(state.voiceEngine == .system
                     ? "Spoken on this Mac: no key, nothing leaves your computer. The talk keys or Esc stop it at once."
                     : (KeychainStore.has(account: "OPENAI_API_KEY")
                        ? "Each reply's text goes to OpenAI with your OpenAI key and plays as it streams. The talk keys or Esc stop it at once."
                        : "Needs an OpenAI key (Settings > Models). Until then replies are spoken on this Mac."))
                    .font(T.callout).foregroundStyle(P.ink2)
            }
        }
        .onAppear { microphoneList = state.microphones.inputDevices() }
    }

    @ViewState var launchAtLogin = false
    @ViewState var launchNote: String?

    var startupSection: some View {
        Section(header: FormHeader(state.uiLabel("Startup"))) {
            Toggle(state.uiLabel("Open Freefall at login"), isOn: Binding(get: { launchAtLogin }, set: { on in
                state.loginItem.set(on)
                launchAtLogin = state.loginItem.isOn
                launchNote = state.loginItem.note
            }))
            if let launchNote { Text(launchNote).font(T.callout).foregroundStyle(P.ink2) }
            if UpdateController.managedBySkyUse {
                Text(UpdateController.managedUpdateNote).font(T.callout).foregroundStyle(P.ink2)
                if let url = UpdateController.managedReleases { Link("SkyUse releases", destination: url) }
            } else {
                Toggle(isOn: $state.updateDaily) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(state.uiLabel("Check for updates once a day"))
                        Text("Asks GitHub for a newer signed release and only tells you; nothing downloads without your OK. Off: Freefall checks only when you pick Check for Updates in the menu-bar icon's right-click menu.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
            }
        }
        .onAppear {
            launchAtLogin = state.loginItem.isOn
            launchNote = state.loginItem.note
        }
    }

    @ViewState var memoryContents = MemoryStore.Contents()

    var memorySection: some View {
        Section(header: FormHeader(state.uiLabel("Memory"))) {
            Toggle(isOn: $state.companion.memoryEnabled) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(state.uiLabel("Remember my recent tasks and preferences"))
                    Text("Kept only on this Mac in ~/.freefall/memory.json (readable by you alone). A short summary goes to the model you picked with each request, so it plans with your context. Nothing else leaves the Mac.")
                        .font(T.callout).foregroundStyle(P.ink2)
                }
            }
            if memoryContents.isEmpty {
                Text(state.uiLabel("Nothing remembered yet.")).font(T.callout).foregroundStyle(P.ink3)
            } else {
                ForEach(memoryContents.preferences) { e in
                    LabeledContent(state.uiLabel("Preference")) { Text(e.text).font(T.callout).lineLimit(2).textSelection(.enabled) }
                }
                ForEach(memoryContents.tasks) { e in
                    LabeledContent(state.uiLabel("Task")) { Text(e.text).font(T.callout).lineLimit(1).truncationMode(.middle).textSelection(.enabled) }
                }
            }
            Button(state.uiLabel("Clear memory")) {
                state.clearMemory()
                memoryContents = state.memory.load()
            }
            .disabled(memoryContents.isEmpty)
        }
        .onAppear { memoryContents = state.memory.load() }
    }

    /// Per-app notes (#143): the brain keeps them and sends an app's notes
    /// only while that app is the one Freefall works in or the one in front.
    var appNotesSection: some View {
        Section(header: FormHeader(state.uiLabel("Notes for one app"))) {
            Text("Instructions the model follows in one app only, such as how to sign emails in your mail app. An app's notes are sent only with requests while that app is the one Freefall works in or the one in front, never for other apps. They never turn confirmations off.")
                .font(T.callout).foregroundStyle(P.ink2)
            Text(Disclosure.appNotesLine(recipient: state.notesRecipient)).font(T.callout).foregroundStyle(P.ink2)
            if !appNotes.answer.enabled {
                Text("Notes are off in the brain's config (app_notes = false), so none are sent.")
                    .font(T.callout).foregroundStyle(P.ink3)
            }
            ForEach(appNotes.answer.appNames, id: \.self) { app in
                LabeledContent(app) {
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 2) {
                            // Keyed by position, never by the text: two equal notes
                            // would make SwiftUI log a fault that quotes them.
                            ForEach(Array((appNotes.answer.apps[app] ?? []).enumerated()), id: \.offset) { _, line in
                                Text(line).font(T.callout).lineLimit(2).textSelection(.enabled)
                            }
                        }
                        Button(state.uiLabel("Remove")) { removeNotesApp = app }
                            .disabled(appNotes.working)
                    }
                }
            }
            Picker(state.uiLabel("App"), selection: $noteApp) {
                Text(state.uiLabel("Choose a running app")).tag("")
                ForEach(appNotes.choices, id: \.self) { Text($0).tag($0) }
            }
            TextField(state.uiLabel("Note"), text: $noteText, prompt: Text(state.uiLabel("One line, up to 200 characters")))
            Button(state.uiLabel("Add note")) {
                appNotes.add(app: noteApp, note: noteText) { ok in if ok { noteText = "" } }
            }
            .disabled(appNotes.working || noteApp.isEmpty || noteText.trimmingCharacters(in: .whitespaces).isEmpty)
            if let why = appNotes.error { Text(why).font(T.callout).foregroundStyle(.red) }
        }
        .confirmationDialog(
            "Remove all notes for \(removeNotesApp ?? "this app")?",
            isPresented: Binding(get: { removeNotesApp != nil }, set: { if !$0 { removeNotesApp = nil } }),
            titleVisibility: .visible
        ) {
            Button(state.uiLabel("Remove all notes"), role: .destructive) {
                if let app = removeNotesApp { appNotes.remove(app: app) }
                removeNotesApp = nil
            }
            Button(state.uiLabel("Cancel"), role: .cancel) { removeNotesApp = nil }
        } message: {
            Text(state.uiLabel("Every note for this app is deleted. This cannot be undone."))
        }
        .onAppear {
            appNotes.refreshChoices()
            appNotes.refresh()
        }
    }

    var about: some View {
        Form {
            Section(header: paneHeading) {
                HStack(spacing: 12) {
                    DropMark(size: 36)
                    VStack(alignment: .leading) {
                        Text("Freefall").font(T.title)
                        Text("Version \(Freefall.version). Open source, model-agnostic.").font(T.callout).foregroundStyle(P.ink2)
                    }
                }
            }
            Section(header: FormHeader(state.uiLabel("Something not working?"))) {
                TimelineView(.periodic(from: .now, by: 2)) { tick in
                    Text(state.connectionSummary(now: tick.date))
                        .font(T.callout).foregroundStyle(P.ink2).textSelection(.enabled)
                }
                Button("Copy connection status") {
                    reportNote = state.pasteboard.write(state.connectionSummary()) ? state.uiLabel("Copied") : state.uiLabel("Could not copy")
                }
                Text("Only the app, helper, socket and screen states are copied. This excludes logs, app names, addresses and task text.")
                    .font(T.caption).foregroundStyle(P.ink2)
                HStack {
                    Button(state.uiLabel("Copy a report")) { reportNote = state.pasteboard.write(state.diagnosticReport()) ? state.uiLabel("Copied") : state.uiLabel("Could not copy") }
                    if let reportNote { Text(reportNote).font(T.caption).foregroundStyle(P.ink2) }
                }
                Text(DiagnosticReport.contents).font(T.callout).foregroundStyle(P.ink2)
            }
        }
    }
}
