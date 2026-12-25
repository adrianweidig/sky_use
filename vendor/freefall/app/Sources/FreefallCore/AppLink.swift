import Foundation

/// Parser for links that open Freefall with a request awaiting review.
///
///     freefall://ask?text=open%20my%20calendar
///
/// Parsing only turns a URL into the text to place in the field. Nothing here
/// submits a task, connects to the brain or changes app state. The user
/// reviews a separate preview before copying anything to the ask field.
public enum AppLink {
    public static let scheme = "freefall"
    public static let askHost = "ask"
    /// Longest accepted request text, in characters. The popover field shows
    /// only part of a long line, so the cap stays at what a person can read
    /// in full before pressing Return. Longer text is cut here.
    public static let maxTextLength = 500

    public struct Ask: Equatable, Sendable {
        public let text: String
        /// Query parameters other than `text`. Values are discarded.
        public let ignoredParameters: [String]
        /// True when the decoded text was longer than `maxTextLength`.
        public let truncated: Bool

        public init(text: String, ignoredParameters: [String] = [], truncated: Bool = false) {
            self.text = text
            self.ignoredParameters = ignoredParameters
            self.truncated = truncated
        }

    }

    public enum Outcome: Equatable, Sendable {
        case ask(Ask)
        /// The link did not ask to fill the field. The reason is safe to log.
        case ignored(String)
    }

    /// Parse a URL delivered by macOS. Unknown hosts, paths and schemes are ignored.
    public static func parse(_ url: URL) -> Outcome {
        guard url.absoluteString.utf8.count <= 32_768,
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            return .ignored("malformed URL")
        }
        return parse(components)
    }

    /// Parse a raw link string. Malformed strings are ignored, never trapped.
    public static func parse(_ string: String) -> Outcome {
        guard string.utf8.count <= 32_768, string.removingPercentEncoding != nil,
              let components = URLComponents(string: string) else {
            return .ignored("malformed URL")
        }
        return parse(components)
    }

    private static func parse(_ components: URLComponents) -> Outcome {
        guard let urlScheme = components.scheme?.lowercased(), [scheme, "skyuse-freefall"].contains(urlScheme) else {
            return .ignored("unsupported scheme")
        }
        guard let host = components.host?.lowercased(), !host.isEmpty else {
            return .ignored("missing host")
        }
        guard host == askHost else { return .ignored("unknown host") }
        guard components.user == nil, components.password == nil, components.port == nil,
              components.fragment == nil else { return .ignored("unexpected URL components") }
        guard components.path.isEmpty || components.path == "/" else {
            return .ignored("unknown path")
        }

        // Parse the encoded query (components.query is already decoded, so
        // %26 would look like a separator) so a "+" counts as a space
        // (launchers build query strings that way) while %2B stays a plus.
        var text: String?
        var ignored: [String] = []
        for pair in (components.percentEncodedQuery ?? "").split(separator: "&", omittingEmptySubsequences: false) {
            let parts = pair.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            let rawName = parts.first.map(String.init) ?? ""
            let name = rawName.replacingOccurrences(of: "+", with: " ").removingPercentEncoding ?? rawName
            if name == "text" {
                guard text == nil else { return .ignored("ambiguous request") }
                let rawValue = parts.count > 1 ? String(parts[1]) : ""
                guard let decoded = rawValue.replacingOccurrences(of: "+", with: " ").removingPercentEncoding
                else { return .ignored("malformed URL") }
                text = decoded
            } else {
                ignored.append(name)
            }
        }
        guard let raw = text else { return .ignored("missing text") }
        // One visible line: control characters and line separators become
        // spaces, format characters (bidi overrides, zero-width marks, BOM)
        // are dropped, and whitespace runs collapse to a single space. What
        // the user sees in the field is what Return sends.
        return preview(raw, ignored: ignored)
    }

    public static func preview(_ raw: String, ignored: [String] = []) -> Outcome {
        guard raw.utf8.count <= 32_768 else { return .ignored("oversized request") }
        let clean = visibleLine(raw)
        guard !clean.isEmpty else { return .ignored("empty text") }

        let truncated = clean.count > maxTextLength
        let capped = truncated ? String(clean.prefix(maxTextLength)) : clean
        guard capped.unicodeScalars.count <= 2_000 else { return .ignored("oversized request") }
        return .ask(Ask(text: capped, ignoredParameters: ignored, truncated: truncated))
    }

    /// Collapse decoded text to the single line the ask field can show.
    static func visibleLine(_ raw: String) -> String {
        var scalars: [Unicode.Scalar] = []
        for scalar in raw.unicodeScalars {
            switch scalar.properties.generalCategory {
            case .control:
                scalars.append(" ")
            case .format:
                continue
            default:
                if scalar.value == 0x2028 || scalar.value == 0x2029 {
                    scalars.append(" ")
                } else {
                    scalars.append(scalar)
                }
            }
        }
        let flat = String(String.UnicodeScalarView(scalars))
        return flat.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }
}
