import SwiftUI
import FreefallCore
import FreefallClient

struct AzureProfilePicker: View {
    @ObservedObject var state: AppState
    @ViewState private var draft: AzureDraft?
    @ViewState private var deleting: AzureProfile?
    @ViewState private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                if !state.azureProfiles.isEmpty {
                    Picker("Azure profile", selection: Binding(
                        get: { state.selectedAzure?.id },
                        set: { if let id = $0 { state.selectAzure(id) } }
                    )) {
                        if state.selectedAzure == nil { Text("Select…").tag(nil as UUID?) }
                        ForEach(state.azureProfiles) { Text(verbatim: $0.name).tag(Optional($0.id)) }
                    }
                }
                Button("New profile…") { draft = AzureDraft() }
                if let profile = state.selectedAzure {
                    Button("Edit…") { draft = AzureDraft(profile) }
                    Button("Remove…") { deleting = profile }
                }
            }
            if let profile = state.selectedAzure {
                Text(verbatim: "\(profile.resource) · \(profile.deployment)").textSelection(.enabled)
                if !profile.speech.isEmpty {
                    Text(state.voiceKeptLocal ? "Local speech takes priority." : "Speech deployment · \(profile.speech)")
                }
            }
            Text("Azure profiles require the app-managed brain. Use push to talk for voice.")
                .font(.callout).foregroundStyle(.secondary)
            if failed { Text("Could not remove the selected key. The profile was kept.").foregroundStyle(.red) }
        }
        .sheet(item: $draft) { item in AzureProfileEditor(state: state, draft: item) }
        .alert("Remove this profile and its saved key?", isPresented: Binding(
            get: { deleting != nil }, set: { if !$0 { deleting = nil } }
        ), presenting: deleting) { profile in
            Button("Remove", role: .destructive) {
                failed = !state.removeAzure(profile, remove: { KeychainStore.delete(account: $0) })
            }
            Button("Cancel", role: .cancel) {}
        } message: { profile in Text(verbatim: "\(profile.name) · \(profile.resource)") }
    }
}

private struct AzureDraft: Identifiable {
    let id: UUID
    let original: AzureProfile?
    var name: String
    var resource: String
    var deployment: String
    var speech: String

    init(_ existing: AzureProfile? = nil) {
        id = existing?.id ?? UUID()
        original = existing
        name = existing?.name ?? ""
        resource = existing?.resource ?? ""
        deployment = existing?.deployment ?? ""
        speech = existing?.speech ?? ""
    }

    var validated: AzureProfile? {
        AzureProfile(id: id, name: name, resource: resource, deployment: deployment, speech: speech)
    }
}

private struct AzureProfileEditor: View {
    @ObservedObject var state: AppState
    @ViewState var draft: AzureDraft
    @ViewState private var key = ""
    @ViewState private var failed = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Azure OpenAI").font(.title2)
            Form {
                TextField("Profile name", text: $draft.name)
                TextField("Resource URL", text: $draft.resource,
                          prompt: Text("https://name.openai.azure.com"))
                    .disabled(draft.original != nil)
                TextField("Planner deployment", text: $draft.deployment)
                TextField("Speech deployment", text: $draft.speech, prompt: Text("Optional"))
                SecureField("Resource key", text: $key)
            }
            if draft.original != nil {
                Text("Leave the key empty to keep it. Create a new profile for another resource.")
            }
            Text("Save only a resource you trust. The resource and deployment names stay in preferences. Each key stays in its own Keychain entry.")
            if failed { Text("Check the profile name, resource URL, deployment and Keychain access.").foregroundStyle(.red) }
            HStack {
                Spacer()
                Button("Cancel") { key = ""; dismiss() }
                Button("Save and use") {
                    guard let profile = draft.validated,
                          draft.original == nil || state.selectedAzure == draft.original,
                          state.saveAzure(profile, key: key, save: { KeychainStore.save($0, account: $1) })
                    else { failed = true; return }
                    key = ""
                    dismiss()
                }
                .disabled(draft.validated == nil || (draft.original == nil && key.isEmpty))
            }
        }
        .padding(22)
        .frame(width: 500)
    }
}
