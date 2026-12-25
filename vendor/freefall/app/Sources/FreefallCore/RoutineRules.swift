import Foundation

/// Validation shared by the private file store and the wire boundary. The
/// brain independently checks each step again against the current frame.
public enum RoutineRules {
    public static let maxSteps = 40
    public static let maxRoutines = 32
    private static let teachable: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXDisclosureTriangle", "AXTab",
    ]
    private static let roles = teachable.union([
        "AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXLink", "AXTextField", "AXTextArea",
        "AXSearchField", "AXComboBox", "AXCell", "AXRow", "AXSlider", "AXIncrementor", "AXColorWell",
    ])

    public static func line(_ value: String, limit: Int) -> Bool {
        guard (1...limit).contains(value.unicodeScalars.count),
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              !value.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains),
              !value.contains("@"), !value.contains("://") else { return false }
        let lower = value.lowercased()
        return !["password", "passwort", "passcode", "one-time code", "api_key", "api key",
                 "secret", "private key", "bearer ", "access token", "credit card", "sk-"].contains {
            lower.contains($0)
        }
    }

    public static func valid(_ plan: RoutinePlan) -> Bool {
        guard line(plan.target, limit: 256), line(plan.request, limit: 512),
              (1...maxSteps).contains(plan.steps.count) else { return false }
        let words = plan.request.split(whereSeparator: \.isWhitespace)
        return plan.steps.allSatisfy { step in
            if step.action == "plan", step.role == nil { return step.label == nil && step.word == nil }
            guard let role = step.role, roles.contains(role), let label = step.label,
                  line(label, limit: 200) else { return false }
            if step.action == "type" {
                guard ["AXTextField", "AXSearchField", "AXComboBox"].contains(role),
                      role == "AXSearchField" || label.lowercased().contains("search"),
                      let word = step.word, word > 0, word <= words.count else { return false }
                let term = words[word - 1]
                return term.count <= 40 && term.allSatisfy(\.isLetter)
            }
            return ["plan", "press", "focus"].contains(step.action) && step.word == nil
        }
    }

    /// Use only a visible, unambiguous title or a label. Field values,
    /// placeholders, help text, key events and screenshots are never examples.
    public static func examples(_ elements: [AXElementInfo]) -> [RoutineExample] {
        let options: [RoutineExample] = elements.compactMap { item in
            guard teachable.contains(item.role), item.enabled != false, item.dialog == nil,
                  item.layer == nil, item.x >= 0, item.y >= 0, item.w > 0, item.h > 0 else { return nil }
            let names = [item.title, item.label].compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
            guard let name = names.first(where: { !$0.isEmpty }), line(name, limit: 200) else { return nil }
            return RoutineExample(kind: "click", role: item.role, label: name)
        }
        let groups = Dictionary(grouping: options, by: { $0.role + "\u{1F}" + $0.label.lowercased() })
        return options.filter { groups[$0.role + "\u{1F}" + $0.label.lowercased()]?.count == 1 }
    }

    public static func matches(_ plan: RoutinePlan, lesson: RoutineTeach) -> Bool {
        guard valid(plan), plan.request == lesson.request, plan.target == lesson.target,
              plan.steps.count == lesson.steps.count else { return false }
        return zip(plan.steps, lesson.steps).allSatisfy { step, example in
            example.kind == "click" && teachable.contains(example.role) && step.action == "press"
                && step.role == example.role && step.label == example.label && step.word == nil
        }
    }
}
