import Testing
import FreefallCore
@testable import FreefallClient

@Suite struct AXDeliveryTests {
    @Test func aDelayedEffectRequiresReadBackWithoutASecondAction() {
        var reads = 0, pauses = 0
        let post = AXDelivery(refusal: "navigation_unverified") { reads += 1; return reads == 3 }
        let sent = ExecOutcome(ok: true, via: "ax-press", postedAt: 0.2, observed: ["role": "AXLink"])
        let out = post.checked(sent, pause: { pauses += 1 })
        #expect(out.ok && out.via == "ax-press" && out.observed == sent.observed)
        #expect(reads == 3 && pauses == 2 && out.postedAt == 0.2)
    }

    @Test func unchangedDialogOrPageCannotBeReportedAsSuccess() {
        for reason in ["dismissal_unverified", "navigation_unverified"] {
            var reads = 0
            let post = AXDelivery(refusal: reason) { reads += 1; return false }
            let sent = ExecOutcome(ok: true, via: "pid-events", observed: ["title": "stale"])
            let out = post.checked(sent, attempts: 2, pause: {})
            #expect(!out.ok && out.error == reason && out.observed.isEmpty && reads == 2)
            let refused = ExecOutcome(ok: false, error: "off_target_element", via: "none")
            #expect(post.checked(refused).error == refused.error)
            #expect(reads == 2)
        }
    }

    @Test func afterClickOrAfterAXRefusalNeverTypesIntoAChangedField() {
        for failedRead in [1, 2] {
            var checks = 0, attempts = 0, clicks = 0
            let poster = RecordingPoster()
            let executor = Executor(mode: .background, targetApp: "FixtureApp", poster: poster)
            let result = executor.typeIntoElement("sample", pid: 42, mapping: nil, focus: { failedRead == 2 },
                sameField: { checks += 1; return checks != failedRead },
                axInsert: { attempts += 1; return nil },
                clickCenter: { clicks += 1; return ExecOutcome(ok: true, via: "fixture") })
            #expect(!result.ok && result.error == "ax_focus_failed")
            #expect(checks == failedRead && attempts == failedRead - 1)
            #expect(clicks == (failedRead == 1 ? 1 : 0) && poster.log.isEmpty)
        }
    }
}
