import Foundation
import Testing
@testable import FreefallCore

@Suite struct RoutineRulesTests {
    private let press = RoutineStep(action: "press", role: "AXButton", label: "Preview")
    private let example = RoutineExample(kind: "click", role: "AXButton", label: "Preview")

    private func plan(_ steps: [RoutineStep]) -> RoutinePlan {
        RoutinePlan(request: "Repeat these selected controls", target: "Fixture", steps: steps)
    }

    @Test func manualExamplesContainOnlyVisibleUniqueControlNames() throws {
        func row(_ title: String, role: String = "AXButton", layer: String? = nil,
                 enabled: Bool = true, width: Int = 20) -> AXElementInfo {
            AXElementInfo(role: role, title: title, placeholder: "hidden placeholder", value: "private value",
                          x: 4, y: 8, w: width, h: 12, enabled: enabled, layer: layer)
        }
        let rows = [row("Preview"), row("Ignore", role: "AXTextField"), row("Login", role: "AXSecureTextField"),
                    row("Password"), row("Hidden", width: 0), row("Disabled", enabled: false),
                    row("Sheet", layer: "sheet"), row("Name"), row(" name "), row("")]
        let examples = RoutineRules.examples(rows)
        #expect(examples == [example])
        let first = try #require(examples.first)
        let object = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(first)) as? [String: String])
        #expect(object == ["kind": "click", "role": "AXButton", "label": "Preview"])
    }

    @Test func draftCannotChangeTheTargetsOrAddAnAction() {
        let lesson = RoutineTeach(request: plan([]).request, target: "Fixture", steps: [example])
        #expect(RoutineRules.matches(plan([press]), lesson: lesson))
        #expect(!RoutineRules.matches(plan([press, press]), lesson: lesson))
        #expect(!RoutineRules.matches(plan([RoutineStep(action: "plan")]), lesson: lesson))
        #expect(!RoutineRules.matches(plan([RoutineStep(action: "press", role: "AXButton", label: "Close")]), lesson: lesson))
        var draft = plan([press])
        draft.target = "Different"
        #expect(!RoutineRules.matches(draft, lesson: lesson))
        draft = plan([press])
        draft.request = "Different"
        #expect(!RoutineRules.matches(draft, lesson: lesson))
        var invalid = lesson
        invalid.steps[0].kind = "key"
        #expect(!RoutineRules.matches(plan([press]), lesson: invalid))
    }

    @Test func plansAreBoundedAndNeverReferToPasswords() {
        #expect(!RoutineRules.valid(plan([])))
        #expect(RoutineRules.valid(plan(Array(repeating: press, count: 40))))
        #expect(!RoutineRules.valid(plan(Array(repeating: press, count: 41))))
        for bad in [RoutineStep(action: "press", role: "AXSecureTextField", label: "Test"),
                    RoutineStep(action: "type", role: "AXTextField", label: "Username", word: 1),
                    RoutineStep(action: "type", role: "AXSearchField", label: "Search", word: 8),
                    RoutineStep(action: "press", role: "AXButton", label: "OK", word: 1),
                    RoutineStep(action: "press", role: "AXButton", label: "A\nB"),
                    RoutineStep(action: "unknown")] {
            #expect(!RoutineRules.valid(plan([bad])))
        }
    }
}
