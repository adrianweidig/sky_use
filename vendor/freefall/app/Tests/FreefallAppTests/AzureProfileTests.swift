import Foundation
import FreefallCore
import Testing
@testable import FreefallApp

@Suite struct AzureProfileTests {
    @Test func acceptsOnlyAResourceAndPlainDeploymentNames() throws {
        for host in ["example.openai.azure.com", "example.services.ai.azure.us", "example.cognitiveservices.azure.cn"] {
            let item = try #require(AzureProfile(name: "Sample", resource: "https://\(host):443/openai/v1/",
                                                 deployment: "abc_1.2-3"))
            #expect(item.resource == "https://\(host)")
        }
        let host = "sample.openai.azure.com"
        for value in ["http://" + host, "https://user@" + host, "https://" + host + ":8080",
                      "https://" + host + ".invalid", "https://" + host + "?key=private",
                      "https://" + host + "#fragment", "https://" + host + "/openai/v1/responses",
                      "https://a@b@" + host, "https://sample.invalid", "https://127.0.0.1"] {
            #expect(AzureProfile(name: "Demo", resource: value, deployment: "ok") == nil)
        }
        for item in ["", "-invalid", "region/deployment", "bad?x", "bad\nname", String(repeating: "a", count: 65)] {
            #expect(AzureProfile(name: "Demo", resource: "https://" + host, deployment: item) == nil)
        }
        #expect(AzureProfile(name: "Demo", resource: "https://" + host, deployment: "ok", speech: "bad&") == nil)
        #expect(PlannerPreview.parse("provider='azure:other'", environment: [:]) == nil)
    }

    @Test func credentialIsBoundToOneProfileAndOrigin() throws {
        let profile = try #require(AzureProfile(name: "One", resource: "https://first.openai.azure.com",
                                                deployment: "planner"))
        let changed = try #require(AzureProfile(id: profile.id, name: "One", resource: "https://second.openai.azure.com",
                                                deployment: "planner"))
        let stored = [profile.account: try #require(profile.credential("demo-a")),
                      "OPENAI_API_KEY": "demo-b", "AZURE_OPENAI_API_KEY": "not-used"]
        #expect(profile.account == "FREEFALL_AZURE_\(profile.id.uuidString)_API_KEY")
        #expect(profile.credential("invalid\nvalue") == nil)
        #expect(changed.launchValues(stored).isEmpty)
        #expect(profile.launchValues(["OPENAI_API_KEY": "demo-b"]).isEmpty)
        #expect(profile.launchValues([profile.account: "unbound"]).isEmpty)
        #expect(BrainLaunch.brainKeyAccounts(provider: AzureProfile.provider, liveProvider: "openai").isEmpty)
        let env = BrainLaunch.childEnvironment(
            base: ["AZURE_OPENAI_API_KEY": "inherited", "OPENAI_API_KEY": "other",
                   "FREEFALL_AZURE_BASE_URL": "https://ignored.invalid"],
            keys: profile.launchValues(stored))
        #expect(env["FREEFALL_APP_KEYS"] == "AZURE_OPENAI_API_KEY")
        #expect(env["AZURE_OPENAI_API_KEY"] == "demo-a")
        #expect(env["FREEFALL_AZURE_BASE_URL"] == profile.resource)
        #expect(env["OPENAI_API_KEY"] == nil && env[profile.account] == nil)
    }

    @MainActor @Test func explicitSwitchSeparatesKeyDeploymentSpeechAndRecipient() throws {
        let state = onboardingState()
        var saved: [String: String] = [:]
        var refreshes = 0
        state.applyBrainSettings = { refreshes += 1 }
        state.keyIsSaved = { saved[$0] != nil }
        state.provider = AzureProfile.provider
        let first = try #require(AzureProfile(name: "One", resource: "https://first.openai.azure.com",
                                              deployment: "plan-a", speech: "voice-a"))
        let second = try #require(AzureProfile(name: "Two", resource: "https://second.openai.azure.com",
                                               deployment: "plan-b"))
        func save(_ value: String, _ account: String) -> Bool { saved[account] = value; return true }
        #expect(state.missingKey != nil)
        let failed = state.saveAzure(first, key: "sample", save: { _, _ in false })
        #expect(!failed && refreshes == 0 && state.selectedAzure == nil)
        let createdA = state.saveAzure(first, key: "sample-one", save: save)
        let createdB = state.saveAzure(second, key: "sample-two", save: save)
        #expect(createdA && createdB && saved.count == 2 && state.selectedKeyStatus == "saved")
        #expect(state.brainAccounts == [second.account] && state.brainProviderSpec == "azure:plan-b")
        #expect(!state.brainArguments.contains("--stt"))
        #expect(AzureProfile.load(state.defaults) == [first, second])
        let settings = try #require(state.defaults.data(forKey: "azureProfiles"))
        #expect(!String(decoding: settings, as: UTF8.self).contains("sample-"))
        let selected = state.selectAzure(first.id)
        #expect(selected && refreshes == 3)
        #expect(state.defaults.string(forKey: "azureActiveProfile") == first.id.uuidString)
        state.model = "stale"
        #expect(state.brainAccounts == [first.account] && state.brainProviderSpec == "azure:plan-a")
        #expect(state.brainArguments.contains("azure:voice-a"))
        #expect(state.shownRecipients.contains("Azure resource at first.openai.azure.com"))
        #expect(!state.disclosureAccepted)
        state.voiceLocal = true
        #expect(!state.brainArguments.contains("azure:voice-a"))
        state.firstLook = true
        #expect(state.brainAccounts.isEmpty && !state.brainProviderSpec.hasPrefix("azure:"))
        state.firstLook = false
        let removed = state.removeAzure(first) { saved.removeValue(forKey: $0) != nil }
        #expect(removed && state.selectedAzure == nil && state.brainAccounts.isEmpty)
        #expect(saved[first.account] == nil && saved[second.account] != nil)
        #expect(state.defaults.string(forKey: "azureActiveProfile") == nil)
    }

    @Test func aKeyCheckNeverFollowsARedirect() async throws {
        let session = URLSession(configuration: .ephemeral)
        defer { session.invalidateAndCancel() }
        let url = try #require(URL(string: "https://first.invalid/"))
        let next = try #require(URL(string: "https://second.invalid/"))
        let response = try #require(HTTPURLResponse(url: url, statusCode: 307, httpVersion: nil, headerFields: nil))
        let task = session.dataTask(with: url)  // deliberately never resumed
        let allowed = await KeyCheckDestination().urlSession(session, task: task, willPerformHTTPRedirection: response,
                                                             newRequest: URLRequest(url: next))
        #expect(allowed == nil)
    }
}
