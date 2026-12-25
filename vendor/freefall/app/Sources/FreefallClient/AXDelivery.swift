import ApplicationServices
import Foundation
import FreefallCore

/// Postconditions for specific accessible controls. A check may observe the
/// original element again. It cannot press, retype, select or follow a link.
struct AXDelivery {
    let refusal: String
    let read: () -> Bool

    func checked(_ result: ExecOutcome, attempts: Int = 6, pause: () -> Void = { usleep(50_000) }) -> ExecOutcome {
        guard result.ok else { return result }
        for index in 0..<max(1, attempts) {
            if index != 0 { pause() }
            if read() { return result }
        }
        var uncertain = result
        uncertain.ok = false
        uncertain.error = refusal
        uncertain.observed = [:]
        return uncertain
    }

    /// The field which actually owns keyboard focus, including process identity.
    static func focus(_ node: AXNode, in app: AXNode, process: ProcessIdentity?) -> Bool {
        AXUIElementSetMessagingTimeout(app.element, 0.1)
        guard let process, node.pid == process.pid, app.pid == process.pid,
              ProcessIdentity.stillBound(process, current: ProcessIdentity.of(process.pid)),
              let field = app.focused, field.pid == process.pid else { return false }
        return CFEqual(node.element, field.element)
    }

    /// A remembered URL stays in this process only as an equality marker.
    /// No destination or page content goes into history or telemetry here.
    private static func documentMarker(_ node: AXNode) -> Int? {
        guard let raw = node.attr("AXURL") else { return nil }
        if let url = raw as? URL { return url.absoluteString.hashValue }
        if let value = raw as? String, !value.isEmpty { return value.hashValue }
        return nil
    }

    /// A cancelled sheet must disappear. A browser link to a different
    /// document must either replace its web area or change the document.
    static func afterPress(_ item: AXNode, pid: pid_t, escape: Bool = false) -> Self? {
        let link = !escape && item.role == "AXLink"
        guard escape || link || item.role == "AXButton",
              item.pid == pid, let process = ProcessIdentity.of(pid) else { return nil }
        var candidate: AXNode? = item
        for _ in 0..<12 {
            guard let node = candidate, node.pid == pid else { break }
            if !CFEqual(node.element, item.element) { AXUIElementSetMessagingTimeout(node.element, 0.1) }
            let role = node.role
            if role == "AXApplication" { break }
            if link, role == "AXWebArea" {
                guard let before = documentMarker(node), let destination = documentMarker(item),
                      before != destination else { return nil }
                return Self(refusal: "navigation_unverified") {
                    guard ProcessIdentity.stillBound(process, current: ProcessIdentity.of(pid)) else { return false }
                    if gone(node) { return true }
                    guard let current = documentMarker(node) else { return false }
                    return current != before
                }
            }
            if !link, role == "AXSheet" || (role == "AXWindow" && node.subrole == "AXDialog") {
                if !escape {
                    guard let button = node.node("AXCancelButton"), button.pid == pid,
                          CFEqual(button.element, item.element) else { return nil }
                }
                return Self(refusal: "dismissal_unverified") {
                    ProcessIdentity.stillBound(process, current: ProcessIdentity.of(pid)) && gone(node)
                }
            }
            if role == "AXWindow" || role == "AXWebArea" { break }
            candidate = node.parent
        }
        return nil
    }

    /// A timeout or permission error does not prove that a window closed.
    private static func gone(_ node: AXNode) -> Bool {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(node.element, kAXRoleAttribute as CFString, &value) == .invalidUIElement
    }
}
