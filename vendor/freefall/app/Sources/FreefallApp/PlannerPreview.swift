import Darwin
import Foundation
import FreefallCore
import SwiftUI

/// A one-time copy of a simple top-level selection. The Python brain remains
/// responsible for full TOML parsing. No key, executable or URL is imported.
struct PlannerPreview: Equatable {
    let provider: String
    let model: String
    private static let limit = 1_048_576

    /// A subset of the brain's user configuration. Reject ambiguous forms
    /// and gateways rather than guessing what a general TOML parser will do.
    static func parse(_ text: String, environment: [String: String]) -> Self? {
        guard text.utf8.count <= limit,
              !text.contains("\"\"\""), !text.contains("'''"),
              !text.contains("\u{0}"),
              !text.lowercased().contains("base_urls"), !text.lowercased().contains("base-urls")
        else { return nil }
        var selection: String?
        for line in text.split(whereSeparator: \.isNewline) {
            let item = line.trimmingCharacters(in: .whitespaces)
            if item.isEmpty || item.hasPrefix("#") { continue }
            if item.hasPrefix("[") { break }
            let pair = item.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            guard pair.count == 2 else { return nil }
            let key = pair[0].trimmingCharacters(in: .whitespaces)
            guard key == "provider" else { continue }
            let value = pair[1].prefix { $0 != "#" }.trimmingCharacters(in: .whitespaces)
            guard selection == nil, value.count > 2, let quote = value.first,
                  quote == "'" || quote == "\"", quote == value.last else { return nil }
            selection = String(value.dropFirst().dropLast())
        }
        guard let selection,
              selection.range(of: #"^[a-z][a-z0-9-]*:[A-Za-z0-9][A-Za-z0-9._+:/-]{0,191}$"#,
                              options: .regularExpression) != nil,
              !selection.contains("//"), !selection.contains(".."),
              environment["FREEFALL_PROVIDER"].map({ $0 == selection }) ?? true
        else { return nil }
        let parts = selection.split(separator: ":", maxSplits: 1)
        let model = String(parts[1])
        guard !["sk-", "ghp_", "github_pat_", "hf_", "xai-"].contains(where: { model.lowercased().hasPrefix($0) }),
              let item = BrainLaunch.providers.first(where: { $0.vendor == String(parts[0]) }),
              item.vendor != "fake", item.vendor != "chatgpt", item.vendor != "azure",
              Disclosure.baseURL(vendor: item.vendor, env: environment, configText: nil) == nil,
              item.vendor != "gemini-computer-use" || Disclosure.baseURL(vendor: "gemini", env: environment, configText: nil) == nil
        else { return nil }
        return Self(provider: item.name, model: model)
    }

    /// Keep a FIFO, symlink or oversized file from blocking the Settings form.
    static func load(_ file: URL, environment: [String: String]) -> Self? {
        guard file.isFileURL else { return nil }
        let fd = Darwin.open(file.path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW)
        guard fd >= 0 else { return nil }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? handle.close() }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_uid == geteuid(),
              (info.st_mode & mode_t(S_IFMT)) == mode_t(S_IFREG), info.st_mode & 0o022 == 0,
              info.st_size > 0, info.st_size <= off_t(limit),
              let bytes = try? handle.read(upToCount: limit + 1), off_t(bytes.count) == info.st_size,
              let text = String(data: bytes, encoding: .utf8) else { return nil }
        return parse(text, environment: environment)
    }
}

extension AppState {
    var mayPreviewPlanner: Bool {
        autoStartBrain && !firstLook && !live && !listening &&
            BrainLaunch.localEndpoint(brainURL) != nil && remoteBrain == nil
    }

    func configuredPlanner() -> PlannerPreview? {
        guard mayPreviewPlanner else { return nil }
        let file = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".config/freefall/config.toml")
        return PlannerPreview.load(file, environment: ProcessInfo.processInfo.environment)
    }

    @discardableResult
    func selectPlanner(_ expected: PlannerPreview, read: () -> PlannerPreview?) -> Bool {
        guard mayPreviewPlanner, read() == expected else { return false }
        provider = expected.provider
        model = expected.model
        applyBrainSettings()
        return true
    }
}

struct PlannerPreviewRow: View {
    @ObservedObject var state: AppState
    @ViewState private var draft: PlannerPreview?
    @ViewState private var unavailable = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Button("Preview planner from config.toml") {
                draft = state.configuredPlanner()
                unavailable = draft == nil
            }
            .disabled(!state.mayPreviewPlanner)
            if let draft {
                Text("\(draft.provider) · \(draft.model)").textSelection(.enabled).font(T.mono)
                Text("Copy this selection once. Sharing still requires your approval.")
                    .font(T.callout).foregroundStyle(P.ink2)
                HStack {
                    Button("Use this planner") {
                        unavailable = !state.selectPlanner(draft, read: state.configuredPlanner)
                        self.draft = nil
                    }
                    .disabled(!state.mayPreviewPlanner)
                    Button("Cancel") { self.draft = nil }
                }
            } else if unavailable {
                Text("Check the top-level provider in ~/.config/freefall/config.toml. Choose a built-in model without a gateway and preview again.")
                    .font(T.callout).foregroundStyle(P.ink2)
            }
        }
        .onChange(of: state.brainURL) { _, _ in draft = nil }
        .onChange(of: state.provider) { _, _ in draft = nil }
        .onChange(of: state.model) { _, _ in draft = nil }
    }
}
