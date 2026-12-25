import Foundation
import FreefallClient
import FreefallCore

/// Only a full, authenticated snapshot can acknowledge an addition. A second
/// submission must not consume an unrelated edit or reuse an earlier row.
struct QueueViewState {
    struct Addition {
        let id = UUID()
        let text: String
        let previous: Set<Int>
    }

    let generation = UUID()
    private(set) var snapshot: QueueUpdated?
    private(set) var adding: Addition?
    var error: String?
    var running: Bool { snapshot?.paused == false && snapshot?.items.isEmpty == false }

    static func key(in defaults: UserDefaults) -> String {
        if let key = defaults.string(forKey: "taskQueueKey"), SessionConfig.validQueueKey(key) { return key }
        let key = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        defaults.set(key, forKey: "taskQueueKey")
        return key
    }

    mutating func begin(text: String) -> UUID? {
        guard let snapshot, adding == nil, QueueUpdated.accepts(text), snapshot.items.count < QueueUpdated.maxItems
        else { return nil }
        let addition = Addition(text: text, previous: Set(snapshot.items.map(\.id)))
        adding = addition
        error = nil
        return addition.id
    }

    mutating func failed(_ message: String) {
        adding = nil
        error = String(message.prefix(240))
    }

    /// The caller can clear the field only if its text still matches.
    mutating func receive(_ next: QueueUpdated, field: String) -> Bool {
        guard next.valid else { return false }
        snapshot = next
        guard let adding, let last = next.items.last, last.text == adding.text, !adding.previous.contains(last.id)
        else { return false }
        self.adding = nil
        error = nil
        return field.trimmingCharacters(in: .whitespacesAndNewlines) == adding.text
    }
}

extension AppState {
    /// An owner proof belongs to one app-started process. A change to the
    /// configured provider, model or server needs a fresh verified session.
    func endQueueConnection() {
        guard let session, session.config.localQueueKey != nil else { return }
        session.userStop()
        session.close()
        self.session = nil
        status = .off
        if live { endLive(notify: false) }
        if listening { stopListening() }
    }

    var queueConnection: ClientSession? {
        guard queueEnabled, !letModelSeeFreefall, status == .connected, disclosureAccepted,
              let session, session.queueVerified, session.config.mode == effectiveMode,
              session.config.captureMode == captureMode, session.config.confirmations == confirmRisky,
              session.config.targetApp == (captureMode == .app ? sharedApp : nil),
              let own = brain.ownerConnection(for: session.config.brainURL),
              own.url == session.config.brainURL, own.token == session.config.ownerToken else { return nil }
        return session
    }

    var queueAvailable: Bool {
        queueEnabled && !letModelSeeFreefall && !firstLook && !live && !listening && !requestingRoutine
            && incomingDraft == nil && pendingText.isEmpty && selection == nil && !selecting
            && screenWatch.request == nil && tutorial == nil && queueView.adding == nil
    }

    var canEnqueue: Bool {
        guard queueAvailable, let queue = queueView.snapshot, queue.items.count < QueueUpdated.maxItems else { return false }
        return QueueUpdated.accepts(draft.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    func enqueueDraft() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard canEnqueue, let session = queueConnection, let queue = queueView.snapshot,
              let id = queueView.begin(text: text) else { return }
        guard session.enqueue(text, in: queue) else {
            queueView.failed("Check the shared window and the waiting list before adding a request.")
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self, weak session] in
            guard let self, let session, self.session === session, self.queueView.adding?.id == id else { return }
            self.queueView.failed("No queue acknowledgement. Review the list before submitting again.")
        }
    }

    func changeQueue(_ queue: QueueUpdated, generation: UUID, _ action: (ClientSession) -> Bool) {
        guard queueView.generation == generation, queueView.snapshot == queue, let session = queueConnection else { return }
        if action(session) { queueView.error = nil }
        else { queueView.error = "Queue or sharing state changed. Review the waiting list." }
    }
}
