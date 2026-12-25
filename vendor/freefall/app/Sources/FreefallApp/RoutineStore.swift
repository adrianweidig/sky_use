import Darwin
import Foundation
import FreefallClient
import FreefallCore

/// A display name is never a path. The UUID stays fixed when the name changes.
struct SavedRoutine: Identifiable, Equatable {
    let id: UUID
    let routine: NamedRoutine
    var name: String { routine.name }
    var plan: RoutinePlan { routine.plan }
}

struct RoutineStore {
    let directory: URL

    init(root: URL) {
        directory = root.appendingPathComponent("routines", isDirectory: true)
    }

    enum Problem: LocalizedError, Equatable {
        case invalidName, duplicate, full, unsafe, changed
        var errorDescription: String? {
            switch self {
            case .invalidName: return "Choose a name between 1 and 80 characters."
            case .duplicate: return "A routine already has that name."
            case .full: return "You can keep up to 32 routines. Delete one first."
            case .unsafe: return "Freefall couldn’t open a private routine file."
            case .changed: return "This routine changed. Reopen it and try again."
            }
        }
    }

    private func url(_ id: UUID) -> URL { directory.appendingPathComponent(id.uuidString + ".json") }

    private func check(_ url: URL, folder: Bool, root: Bool = false) throws {
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        guard let owner = attributes[.ownerAccountID] as? NSNumber, owner.uint32Value == getuid(),
              let mode = attributes[.posixPermissions] as? NSNumber, mode.intValue & (root ? 0o022 : 0o077) == 0,
              (attributes[.type] as? FileAttributeType) == (folder ? .typeDirectory : .typeRegular)
        else { throw Problem.unsafe }
    }

    func load() throws -> [SavedRoutine] {
        let fm = FileManager.default
        guard fm.fileExists(atPath: directory.path) else { return [] }
        try check(directory.deletingLastPathComponent(), folder: true, root: true)
        try check(directory, folder: true)
        let files = try fm.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        var rows = [SavedRoutine]()
        for file in files where file.pathExtension == "json" {
            guard let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent) else { continue }
            try check(file, folder: false)
            guard rows.count < 32, (try file.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? Int.max) <= 65536
            else { throw Problem.unsafe }
            let routine = try JSONDecoder().decode(NamedRoutine.self, from: Data(contentsOf: file))
            guard RoutineRules.valid(routine.plan), RoutineRules.line(routine.name, limit: 80),
                  !rows.contains(where: { $0.id == id || $0.name.caseInsensitiveCompare(routine.name) == .orderedSame })
            else { throw Problem.unsafe }
            rows.append(SavedRoutine(id: id, routine: routine))
        }
        return rows.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    @discardableResult
    func save(_ plan: RoutinePlan, name: String, replacing previous: SavedRoutine? = nil) throws -> SavedRoutine {
        let clean = name.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        guard RoutineRules.line(clean, limit: 80) else { throw Problem.invalidName }
        guard RoutineRules.valid(plan) else { throw Problem.unsafe }
        let rows = try load()
        if let previous {
            guard rows.contains(previous), previous.plan == plan else { throw Problem.changed }
        } else if rows.count >= 32 { throw Problem.full }
        guard !rows.contains(where: { $0.id != previous?.id && $0.name.caseInsensitiveCompare(clean) == .orderedSame })
        else { throw Problem.duplicate }
        let fm = FileManager.default
        let root = directory.deletingLastPathComponent()
        if !fm.fileExists(atPath: root.path) {
            try fm.createDirectory(at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        }
        try check(root, folder: true, root: true)
        if !fm.fileExists(atPath: directory.path) {
            try fm.createDirectory(at: directory, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        }
        try check(directory, folder: true)
        let row = SavedRoutine(id: previous?.id ?? UUID(), routine: NamedRoutine(name: clean, plan: plan))
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let bytes = try encoder.encode(row.routine)
        guard bytes.count <= 65_536 else { throw Problem.unsafe }
        try PrivateFile.write(bytes, to: url(row.id))
        return row
    }

    func delete(_ row: SavedRoutine) throws {
        guard try load().contains(row) else { throw Problem.changed }
        try FileManager.default.removeItem(at: url(row.id))
    }

}

extension RoutinePlan {
    var plainText: String {
        let words = request.split(whereSeparator: { $0.isWhitespace })
        let lines = steps.enumerated().map { index, step -> String in
            let prefix = "\(index + 1). "
            guard let label = step.label, let role = step.role else { return prefix + "Continue with the planner" }
            let target = "\(role) “\(label)”"
            if step.action == "plan" { return prefix + "Ask the planner about " + target }
            if let word = step.word, word > 0, word <= words.count {
                return prefix + "Type “\(words[word - 1])” into \(target)"
            }
            return prefix + step.action.capitalized + " " + target
        }
        return ([target, request, ""] + lines).joined(separator: "\n")
    }
}
