import Foundation
import Testing
@testable import FreefallCore

struct SessionEndpointsTests {
    @Test func differentPortsNeedDistinctRecipientConsent() throws {
        var c = SessionCreated(session: "fixture", provider: "vllm:model", decider: "structured:ollama:model")
        c.endpoints = SessionEndpoints(provider: "https://example.invalid:8000", decider: "http://127.0.0.1:8000")
        let first = EndpointRecipients(c)
        #expect(first.names == ["the planner at https://example.invalid:8000"])
        let consent = Disclosure.Consent(accepted: Set(first.names))
        c.endpoints?.provider = "https://example.invalid:8001"
        #expect(!consent.covers(EndpointRecipients(c).names))
        let wire = try JSONEncoder().encode(c)
        let decoded = try JSONDecoder().decode(SessionCreated.self, from: wire)
        #expect(decoded.endpoints == c.endpoints)
    }

    @Test func missingAndInvalidAddressesCannotHideAnExternalJobOrExposeASecret() {
        var c = SessionCreated(session: "fixture", decider: "structured:vllm:model")
        let unknown = ["an unknown checker endpoint"]
        #expect(EndpointRecipients(c).names == unknown)
        for value in ["unknown", "https://example.invalid/path", "http://user:pass@example.invalid",
                      "https://example.invalid?token=redacted", "https://example.invalid#part", "http://host:0",
                      "http://example.invalid:99999", " https://example.invalid", "file:///test",
                      "https://example.invalid/\n", "https://" + String(repeating: "a", count: 260)] {
            c.endpoints = SessionEndpoints(decider: value)
            #expect(EndpointRecipients(c).names == unknown)
        }
        c.endpoints = SessionEndpoints(decider: "http://[::1]:8000")
        #expect(EndpointRecipients(c).names.isEmpty)
        c.endpoints = SessionEndpoints(decider: "http://localhost:8101", stt: "https://speech.invalid")
        #expect(EndpointRecipients(c).names == ["the speech at https://speech.invalid"])
    }
}
