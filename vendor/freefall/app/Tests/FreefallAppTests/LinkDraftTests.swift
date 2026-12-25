import FreefallCore
import Testing
@testable import FreefallApp

/// No AppState, launch services, files or live automation in these tests.
@Suite struct LinkDraftTests {
    @Test func aPreviewCanNeitherReplaceExistingTextNorSubmit() throws {
        guard case .ask(let ask) = AppLink.parse("skyuse-freefall://ask?text=Preview%20items&mode=drive&run=1")
        else { Issue.record("missing draft"); return }
        let preview = IncomingDraft(ask: ask)
        #expect(preview.canPresent(over: nil, field: "", available: true))
        #expect(!preview.canPresent(over: preview, field: "", available: true))
        #expect(!preview.canPresent(over: nil, field: "draft", available: true))
        #expect(!preview.canPresent(over: nil, field: "", available: false))
        #expect(preview.acceptedText(from: preview, field: "", available: true) == "Preview items")
        #expect(preview.acceptedText(from: nil, field: "", available: true) == nil)
        #expect(preview.acceptedText(from: IncomingDraft(ask: ask), field: "", available: true) == nil)
        #expect(preview.acceptedText(from: preview, field: "draft", available: true) == nil)
        #expect(preview.acceptedText(from: preview, field: "", available: false) == nil)
    }

    @Test func anOversizedRequestIsOnlyAPreview() {
        let long = String(repeating: "x", count: AppLink.maxTextLength + 1)
        guard case .ask(let ask) = AppLink.preview(long) else { Issue.record("missing preview"); return }
        let preview = IncomingDraft(ask: ask)
        #expect(preview.ask.truncated)
        #expect(preview.acceptedText(from: preview, field: "", available: true) == nil)
    }
}
