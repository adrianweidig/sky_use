import Foundation

/// The per-app language is independent from model, dictation and voice settings.
/// Catalog rows use the order below, excluding English (the source and fallback).
/// Portable SwiftPM builds ship the strings in the executable itself.
public enum AppLanguage {
    public struct Option: Equatable, Sendable {
        public let code: String
        public let name: String
    }

    public static let all: [Option] = [
        .init(code: "en", name: "English"),
        .init(code: "zh-Hans", name: "简体中文"),
        .init(code: "zh-Hant", name: "繁體中文"),
        .init(code: "ja", name: "日本語"),
        .init(code: "ko", name: "한국어"),
        .init(code: "es", name: "Español"),
        .init(code: "fr", name: "Français"),
        .init(code: "de", name: "Deutsch"),
        .init(code: "pt", name: "Português"),
        .init(code: "it", name: "Italiano"),
        .init(code: "ru", name: "Русский"),
        .init(code: "ar", name: "العربية"),
        .init(code: "hi", name: "हिन्दी"),
    ]

    public static let defaultsKey = "appLanguage"
    private static let columns = Dictionary(uniqueKeysWithValues:
        all.dropFirst().enumerated().map { ($0.element.code, $0.offset) }
    )

    public static func normalize(_ tag: String) -> String? {
        let trimmed = tag.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let bare = trimmed.prefix { $0 != "." && $0 != "@" }
        let parts = String(bare).replacingOccurrences(of: "_", with: "-").split(separator: "-")
        guard let language = parts.first else { return nil }
        if language == "zh" {
            if parts.contains("hans") { return "zh-Hans" }
            let traditional = parts.contains { ["hant", "hk", "mo", "tw"].contains(String($0)) }
            return traditional ? "zh-Hant" : "zh-Hans"
        }
        return all.first { $0.code == String(language) }?.code
    }

    public static func resolved(stored: String, preferred: [String]) -> String {
        if all.contains(where: { $0.code == stored }) { return stored }
        for tag in preferred {
            if let code = normalize(tag) { return code }
        }
        return "en"
    }

    public static func storedCode(in defaults: UserDefaults) -> String {
        let code = defaults.string(forKey: defaultsKey) ?? ""
        return all.contains { $0.code == code } ? code : ""
    }

    public static func store(_ code: String, in defaults: UserDefaults) {
        if all.contains(where: { $0.code == code }) {
            defaults.set(code, forKey: defaultsKey)
        } else {
            defaults.removeObject(forKey: defaultsKey)
        }
    }

    /// The caller supplies static interface labels only. The returned string
    /// is never interpreted as a template, markup or an automation command.
    public static func text(_ key: String, language: String) -> String {
        guard let column = columns[language], let row = labels[key],
              row.indices.contains(column), !row[column].isEmpty else { return key }
        return row[column]
    }
}
