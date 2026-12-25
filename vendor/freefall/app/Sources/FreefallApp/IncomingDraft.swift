import Foundation
import FreefallClient
import FreefallCore
import SwiftUI

/// External content remains a preview until the user moves it to the field.
/// No event in this component can submit a request or switch input modes.
struct IncomingDraft: Equatable {
    let id = UUID()
    let ask: AppLink.Ask

    func canPresent(over current: IncomingDraft?, field: String, available: Bool) -> Bool {
        available && current == nil && field.isEmpty
    }

    func acceptedText(from current: IncomingDraft?, field: String, available: Bool) -> String? {
        guard available, current == self, field.isEmpty, !ask.truncated else { return nil }
        return ask.text
    }
}

extension AppState {
    private var canPreviewDraft: Bool {
        onboarded && pendingText.isEmpty && selection == nil && !selecting
            && current == nil && !live && !listening && !requestingRoutine && !firstLook
            && screenWatch.request == nil && tutorial == nil && !needsDisclosure && !awaitingConfirmation
            && status != .connecting && !letModelSeeFreefall && !queueView.running && queueView.adding == nil
    }

    @discardableResult
    func offer(_ incoming: IncomingDraft) -> Bool {
        guard incoming.canPresent(over: incomingDraft, field: draft, available: canPreviewDraft) else { return false }
        incomingDraft = incoming
        guard showIncomingDraft(), incomingDraft == incoming else {
            if incomingDraft == incoming { incomingDraft = nil }
            return false
        }
        return true
    }

    @discardableResult
    func acceptPreview(_ incoming: IncomingDraft) -> Bool {
        guard let text = incoming.acceptedText(from: incomingDraft, field: draft, available: canPreviewDraft) else { return false }
        incomingDraft = nil
        draft = text
        return true
    }
}

struct IncomingDraftView: View {
    @ObservedObject var state: AppState
    let incoming: IncomingDraft

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader(text: state.uiLabel("Review external request"))
            ScrollView {
                Text(verbatim: incoming.ask.text).font(T.body).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(height: 110)
            if incoming.ask.truncated {
                Text("Preview shortened. Open a shorter request to use it.").font(T.caption)
            } else {
                Text("Review the mode before submitting the request from the ask field.")
                    .font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Button(state.uiLabel("Dismiss")) { state.incomingDraft = nil }.keyboardShortcut(.cancelAction)
                Spacer()
                Button(state.uiLabel("Use draft")) { _ = state.acceptPreview(incoming) }
                    .buttonStyle(SecondaryButton()).disabled(incoming.ask.truncated)
            }
        }
    }
}
