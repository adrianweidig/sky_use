import FreefallClient
import FreefallCore
import Foundation
import SwiftUI

/// The button confirms one particular session, layout and recipient list.
/// An app restart or a different session never inherits this decision.
struct DisplayOffer: Equatable {
    let displays: DisplayShare
    let sessionID: String
    let recipients: [String]
    let mode: InputMode
    let description: String

    init(displays: DisplayShare, sessionID: String, recipients: [String], mode: InputMode,
         voiceLocal: Bool, memoryOn: Bool) {
        self.displays = displays
        self.sessionID = sessionID
        self.recipients = recipients
        self.mode = mode
        let names = displays.displays.enumerated().map { index, screen in
            "d\(index + 1) · " + String(format: "%.0f × %.0f pt · %.2g×", screen.widthPt, screen.heightPt, screen.scale)
        }
        let disclosure = Disclosure.firstRun(recipients: recipients, voiceLocal: voiceLocal,
                                             memoryOn: memoryOn, displayCount: displays.count)
        description = disclosure + "\n\n" + names.joined(separator: "\n")
            + "\n\nEvery display above will be shared in \(mode.rawValue) mode. A layout change ends sharing."
    }
}

extension AppState {
    var sharedDisplayCount: Int {
        guard captureMode == .screen, status == .connected || status == .connecting else { return 1 }
        return session?.config.displayShare?.count ?? 1
    }

    var canOfferDisplays: Bool {
        guard captureMode == .screen, effectiveMode != .background, !letModelSeeFreefall,
              !quietSessions, !firstLook, forcedMode == nil, !menuBarActivity.isActive,
              !listening, !live, !wantsLive, !selecting, selection == nil, screenWatch.request == nil,
              tutorial == nil, !queueView.running, queueView.adding == nil, pendingText.isEmpty,
              status == .connected, disclosureAccepted, !needsDisclosure, let session,
              session.config.displayShare == nil, session.sessionID != nil, !session.inputUnfinished,
              session.config.captureEnabled, session.config.captureMode == .screen,
              effectiveMode == session.config.mode, session.config.targetApp == nil,
              !session.config.capture.includeOwnWindows,
              let owner = brain.ownerConnection(for: session.config.brainURL) else { return false }
        return session.config.ownerToken == owner.token && session.config.brainURL == owner.url
    }

    func displayOffer() -> DisplayOffer? {
        guard canOfferDisplays, let sessionID = session?.sessionID, let displays = DisplayShare.current() else { return nil }
        return DisplayOffer(displays: displays, sessionID: sessionID, recipients: shownRecipients, mode: effectiveMode,
                            voiceLocal: voiceStaysOnThisMac, memoryOn: companion.memoryEnabled)
    }

    func acceptDisplays(_ offer: DisplayOffer) {
        guard offer == displayOffer(), let session else {
            showProblem("Display sharing did not change. Review the current screens and connection again.")
            return
        }
        incomingDraft = nil
        openSession(at: session.config.brainURL, share: offer.displays)
    }

    func endDisplayShare() {
        guard let session, session.config.displayShare != nil else { return }
        stop()
        session.close()
        self.session = nil
        status = .off
    }
}

struct DisplayShareSettings: View {
    @ObservedObject var state: AppState
    @ViewState private var review: DisplayOffer?
    @ViewState private var reviewing = false
    @ViewState private var note: String?

    var body: some View {
        if state.sharedDisplayCount > 1 {
            Button("Stop sharing all \(state.sharedDisplayCount) screens") { state.endDisplayShare() }
            Text("Reconnect to share one display. The screen under the pointer is the default for requests.")
                .font(T.callout).foregroundStyle(P.ink2)
        } else {
            Button("Review all displays…") {
                if let offer = state.displayOffer() {
                    note = nil
                    review = offer
                    reviewing = true
                } else {
                    note = "Connect two to eight distinct displays and review them again."
                }
            }
            .disabled(!state.canOfferDisplays)
            .confirmationDialog("Share this desktop?", isPresented: $reviewing,
                                titleVisibility: .visible, presenting: review) { offer in
                Button("Share \(offer.displays.count) displays for this session") { state.acceptDisplays(offer) }
                Button("Cancel", role: .cancel) {}
            } message: { offer in Text(offer.description) }
            Text(note ?? "For multiple displays, connect to Freefall’s own local service in Guide, Drive or Dry Run. Hide Freefall from capture and finish any active task first.")
                .font(T.callout).foregroundStyle(P.ink2)
        }
    }
}
