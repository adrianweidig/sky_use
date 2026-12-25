import Foundation
import FreefallCore

/// Only this non-secret metadata goes into preferences. Each resource has a
/// separate Keychain entry. A change to the URL in defaults cannot send the
/// key to a different resource, even one in the same Azure region.
struct AzureProfile: Codable, Equatable, Identifiable, Sendable {
    static let provider = "Azure"
    let id: UUID
    let name: String
    let resource: String
    let deployment: String
    let speech: String

    var account: String { "FREEFALL_AZURE_\(id.uuidString)_API_KEY" }

    init?(id: UUID = UUID(), name: String, resource: String, deployment: String, speech: String = "") {
        let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let endpoint = resource.trimmingCharacters(in: .whitespacesAndNewlines)
        let planner = deployment.trimmingCharacters(in: .whitespacesAndNewlines)
        let stt = speech.trimmingCharacters(in: .whitespacesAndNewlines)
        let host = #"[a-z0-9][a-z0-9-]{0,62}\.(?:openai|services\.ai|cognitiveservices)\.azure\.(?:com|us|cn)"#
        let route = #"^https://"# + host + #"(?::443)?(?:/openai/v1)?/?\z"#
        let model = #"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z"#
        guard !title.isEmpty, title.count <= 64,
              title.rangeOfCharacter(from: .controlCharacters) == nil,
              endpoint.range(of: route, options: [.regularExpression, .caseInsensitive]) != nil,
              let url = URL(string: endpoint), let domain = url.host?.lowercased(),
              ["", "/", "/openai/v1", "/openai/v1/"].contains(url.path),
              planner.range(of: model, options: .regularExpression) != nil,
              stt.isEmpty || stt.range(of: model, options: .regularExpression) != nil else { return nil }
        self.id = id
        self.name = title
        self.resource = "https://" + domain
        self.deployment = planner
        self.speech = stt
    }

    static func load(_ defaults: UserDefaults) -> [Self] {
        guard let data = defaults.data(forKey: "azureProfiles"), data.count <= 131_072,
              let items = try? JSONDecoder().decode([Self].self, from: data),
              items.count <= 64, Set(items.map(\.id)).count == items.count,
              Set(items.map { $0.name.lowercased() }).count == items.count,
              items.allSatisfy({ Self(id: $0.id, name: $0.name, resource: $0.resource,
                                      deployment: $0.deployment, speech: $0.speech) == $0 })
        else { return [] }
        return items
    }

    /// Keep the endpoint binding with the secret in the Keychain. Never
    /// return the wrapped value as a child environment variable.
    func credential(_ input: String) -> String? {
        let key = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty, key.utf8.count <= 4096,
              key.utf8.allSatisfy({ $0 >= 33 && $0 <= 126 }) else { return nil }
        return resource + "\n" + key
    }

    func launchValues(_ stored: [String: String]) -> [String: String] {
        guard let record = stored[account], let separator = record.firstIndex(of: "\n") else { return [:] }
        let key = String(record[record.index(after: separator)...])
        guard credential(key) == record else { return [:] }
        return ["AZURE_OPENAI_API_KEY": key, "FREEFALL_AZURE_BASE_URL": resource]
    }
}

extension AppState {
    var usesAzure: Bool { provider == AzureProfile.provider }

    var selectedAzure: AzureProfile? {
        azureProfiles.first(where: { $0.id == activeAzureID })
    }

    var selectedKeyAccount: String? {
        usesAzure ? selectedAzure?.account : BrainLaunch.provider(named: provider).keyAccount
    }

    var selectedKeyStatus: String {
        selectedKeyAccount.map { keyIsSaved($0) ? "saved" : "missing" } ?? (usesAzure ? "missing" : "not-needed")
    }

    private func persistAzureSelection(_ profile: AzureProfile?) {
        activeAzureID = profile?.id
        if let profile { defaults.set(profile.id.uuidString, forKey: "azureActiveProfile") }
        else { defaults.removeObject(forKey: "azureActiveProfile") }
        AppState.keyPresence.clear()
        endQueueConnection()
        model = profile?.deployment ?? ""
        applyBrainSettings()
    }

    @discardableResult
    func selectAzure(_ id: UUID) -> Bool {
        guard usesAzure, let item = azureProfiles.first(where: { $0.id == id }) else { return false }
        persistAzureSelection(item)
        return true
    }

    /// Editing a deployment can reuse its own saved key. A new endpoint
    /// always gets a separate profile and a fresh credential.
    func saveAzure(_ profile: AzureProfile, key: String, save: (String, String) -> Bool) -> Bool {
        guard usesAzure, !azureProfiles.contains(where: {
            $0.id != profile.id && $0.name.lowercased() == profile.name.lowercased()
        }) else { return false }
        var items = azureProfiles
        if let i = items.firstIndex(where: { $0.id == profile.id }) {
            guard items[i].resource == profile.resource else { return false }
            items[i] = profile
        } else {
            guard items.count < 64, !key.isEmpty else { return false }
            items.append(profile)
        }
        guard let encoded = try? JSONEncoder().encode(items), encoded.count <= 131_072 else { return false }
        if key.isEmpty {
            guard keyIsSaved(profile.account) else { return false }
        } else {
            guard let bound = profile.credential(key), save(bound, profile.account) else { return false }
        }
        defaults.set(encoded, forKey: "azureProfiles")
        azureProfiles = items
        persistAzureSelection(profile)
        return true
    }

    func removeAzure(_ profile: AzureProfile, remove: (String) -> Bool) -> Bool {
        let items = azureProfiles.filter { $0.id != profile.id }
        guard usesAzure, selectedAzure == profile, let encoded = try? JSONEncoder().encode(items),
              remove(profile.account) else { return false }
        defaults.set(encoded, forKey: "azureProfiles")
        azureProfiles = items
        persistAzureSelection(nil)
        return true
    }
}
