# SkyUse contributor roadmap

These are suggested contributions. [Check related work](../CONTRIBUTING.md#find-related-work) before starting. Pick one outcome and include a reproducible check.

| Task | Where to start | What to verify |
| --- | --- | --- |
| First test · tied choices | [Choice scoring](../scripts/skydive_pipeline/choice_benchmark.py) and [offline tests](../test/test_choice_benchmark.py) | Give two options equal top probabilities with both thresholds set to zero. The result should still be `uncertain`. Cover both option orders. |
| Windows · two displays | [Badge placement](../scripts/skydive_pipeline/indicator_activity.py) and [simulated monitors](../test/test_indicator_activity.py) | Move two simulated sessions between displays with different scales and negative coordinates. Check that the badges stay separate, old slots become available and the cursor stays on its target. |
| Linux · Wayland capture | [Portal setup](linux-dbus.md) and [PipeWire cases](linux-issues.md) | Test the native client in a disposable Niri session. Cancel a picker and check that capture stops. In a separate run, share a sample window and verify that a label change produces a fresh frame. Record compositor and PipeWire versions. |
| macOS · first-run permissions | [Mac client](mac-issues.md) and [sample app](../vendor/freefall/app/Sources/FixtureApp/main.swift) | On a test Mac, decline one requested permission. Record the recovery message and confirm that the sample app receives no unauthorized input. Report the OS and architecture. |

For a first contribution, run the [offline example](../CONTRIBUTING.md#make-a-first-change). For device checks, share sanitized observations and note any steps you could only simulate.

## Existing evidence

Start with the [published comparison and data](../paper/README.md), [benchmark methods](benchmark-issues.md) and [recorded Live task](live-evidence.md). When a task gains evidence, link the result and describe any remaining platform gaps. Keep measured results separate from proposed checks.
