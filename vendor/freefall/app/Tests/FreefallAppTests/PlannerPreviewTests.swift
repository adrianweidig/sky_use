import Foundation
import Testing
@testable import FreefallApp

@Suite struct PlannerPreviewTests {
    @Test func acceptsOnlyAPlainBuiltInSelection() {
        let local = "provider = 'ollama:sample-vl:4b' # local"
        let value = PlannerPreview.parse(local, environment: [:])
        #expect(value == PlannerPreview(provider: "Local", model: "sample-vl:4b"))
        let other = "provider = \"openrouter:example/vision\"\n[keys]\nprovider = 'hidden'"
        #expect(PlannerPreview.parse(other, environment: [:]) == PlannerPreview(provider: "OpenRouter", model: "example/vision"))
        for bad in ["[keys]\n" + local, local + "\n" + local, "provider='openai:sk-example'",
                    "provider='demo:test'", "provider='openai:https://example.invalid'",
                    "provider='chatgpt:default'", "provider='openai:sample?token=hidden'",
                    local + "\n[base_urls]\nollama = 'https://example.invalid'",
                    "note = '''\n" + local + "\n'''"] {
            #expect(PlannerPreview.parse(bad, environment: [:]) == nil)
        }
        #expect(PlannerPreview.parse(local, environment: ["FREEFALL_PROVIDER": "openai:sample"]) == nil)
        #expect(PlannerPreview.parse(local, environment: ["FREEFALL_OLLAMA_BASE_URL": "https://example.invalid"]) == nil)
    }

    @Test func ignoresLinksAndUnsafeFiles() throws {
        let manager = FileManager.default
        let dir = manager.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try manager.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? manager.removeItem(at: dir) }
        let file = dir.appendingPathComponent("config.toml")
        let link = dir.appendingPathComponent("alternate.toml")
        try "provider='ollama:sample'".write(to: file, atomically: true, encoding: .utf8)
        try manager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        #expect(PlannerPreview.load(file, environment: [:])?.model == "sample")
        try manager.createSymbolicLink(at: link, withDestinationURL: file)
        #expect(PlannerPreview.load(link, environment: [:]) == nil)
        try manager.setAttributes([.posixPermissions: 0o622], ofItemAtPath: file.path)
        #expect(PlannerPreview.load(file, environment: [:]) == nil)
        #expect(PlannerPreview.load(dir, environment: [:]) == nil)
    }

    @MainActor @Test func selectionMustStillMatchThePreview() {
        let state = onboardingState()
        state.autoStartBrain = true
        state.brainURL = "ws://127.0.0.1:8765/v1/session"
        var applications = 0
        state.applyBrainSettings = { applications += 1 }
        let prior = state.providerSpec
        let item = PlannerPreview(provider: "Local", model: "sample")
        let changed = state.selectPlanner(item) { PlannerPreview(provider: "DeepSeek", model: "other") }
        #expect(!changed && applications == 0 && state.providerSpec == prior)
        let selected = state.selectPlanner(item) { item }
        #expect(selected && applications == 1 && state.providerSpec == "ollama:sample")
        state.brainURL = "wss://service.invalid/v1/session"
        let remote = state.selectPlanner(item) { item }
        #expect(!remote && applications == 1)
    }
}
