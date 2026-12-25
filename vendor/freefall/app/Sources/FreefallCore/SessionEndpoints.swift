import Foundation

/// Optional origins returned by the brain for one active configuration.
/// Raw wire values must pass the origin check before they appear in a view.
public struct SessionEndpoints: Codable, Equatable, Sendable {
    public var provider: String?
    public var decider: String?
    public var stt: String?

    public init(provider: String? = nil, decider: String? = nil, stt: String? = nil) {
        self.provider = provider
        self.decider = decider
        self.stt = stt
    }
}

public struct EndpointRecipients: Equatable, Sendable {
    public private(set) var planner: String?
    public private(set) var checker: String?
    public private(set) var speech: String?

    public init() {}

    public init(_ created: SessionCreated) {
        let wire = created.endpoints
        planner = Self.recipient("planner", spec: created.provider, value: wire?.provider)
        checker = Self.recipient("checker", spec: created.decider, value: wire?.decider)
        if created.voice_local != true || wire?.stt != nil {
            speech = Self.recipient("speech", spec: created.stt, value: wire?.stt)
        }
    }

    public var names: [String] { [planner, checker, speech].compactMap { $0 } }

    /// A reported local URL can only suppress this extra label. The separate
    /// brain address and cloud provider disclosures still apply.
    private static func recipient(_ job: String, spec: String?, value: String?) -> String? {
        var parts = (spec ?? "").lowercased().split(separator: ":", maxSplits: 2)
        if parts.first == "structured" { parts.removeFirst() }
        let vendor = String(parts.first ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let selfHosted = ["ollama", "vllm", "sglang", "lmstudio", "nemotron",
                          "openai-compatible", "whisper-http"].contains(vendor)
        guard value != nil || selfHosted else { return nil }
        guard let value, let origin = canonical(value) else { return "an unknown \(job) endpoint" }
        if Disclosure.isLoopback(host: origin.host) { return nil }
        return "the \(job) at \(origin.address)"
    }

    /// Reject permissive URL repairs and never interpolate invalid input.
    static func canonical(_ raw: String) -> (host: String, address: String)? {
        guard (1...256).contains(raw.utf8.count),
              raw.utf8.allSatisfy({ (33...126).contains($0) }),
              let u = URLComponents(string: raw), let scheme = u.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              u.user == nil, u.password == nil, u.path.isEmpty, u.query == nil, u.fragment == nil,
              let spelling = u.host?.lowercased(), !spelling.isEmpty else { return nil }
        let host = spelling.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        guard !host.isEmpty, host.utf8.allSatisfy({ (97...122).contains($0) || (48...57).contains($0)
            || $0 == 45 || $0 == 46 || $0 == 58 }) else { return nil }
        var canonical = scheme + "://" + (host.contains(":") ? "[\(host)]" : host)
        if let port = u.port {
            guard (1...65535).contains(port) else { return nil }
            canonical += ":\(port)"
        }
        guard raw.lowercased() == canonical else { return nil }
        return (host, canonical)
    }
}
