import Foundation
import FreefallCore

/// Adapted from Freefall PR 2546. Permit one settled refresh after each command.
/// Even a delayed AX read must originate from the current input receiver.
struct ClientStateReports {
    var last: ClientState?
    private(set) var command: String?
    private var refreshAfter: Double?
    private var observation: ProcessIdentity?

    mutating func finished(_ id: String, at now: Double) {
        command = id
        refreshAfter = now + 1.2  // FOCUS_REPORT_LAG_S in server/dispatch.py
        observation = nil
    }

    func needsIdentity(at now: Double) -> Bool {
        guard let refreshAfter else { return false }
        return now >= refreshAfter
    }

    mutating func read(started: Double, app: ProcessIdentity?) {
        observation = needsIdentity(at: started) ? app : nil
    }

    mutating func discardRead() { observation = nil }

    mutating func shouldSend(_ state: ClientState, focusApp: ProcessIdentity?) -> Bool {
        defer { last = state; observation = nil }
        // A missing AX read can represent a temporary timeout. Keep the
        // refresh pending, but still report changes such as a held frame.
        if let observation, observation == focusApp, let focus = state.ax_focus, focus.after_cmd == command {
            refreshAfter = nil
            if AXNode.textRoles.contains(focus.role) { return true }
        }
        return state != last
    }

    /// A frontmost editor cannot supply a Return exemption for an unrelated
    /// background receiver. Require a live PID and an unchanged start time.
    static func receiver(_ app: ProcessIdentity?, keysPID: pid_t?, bound: ProcessIdentity?,
                         frontPID: pid_t?, drive: Bool) -> ProcessIdentity? {
        guard let app, app.pid == keysPID, bound == nil || bound == app,
              !drive || frontPID == app.pid else { return nil }
        return app
    }
}
