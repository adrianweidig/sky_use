# Reproducing reports with incomplete evidence

These 20 Freefall reports describe different kinds of requests. The checks below use neutral fixtures and cover specific behaviors. The original user sessions have not been reproduced.

## Three checks worth separating

| Report | Neutral reproduction | Evidence and remaining gap |
|---|---|---|
| #2210 · Unrelated drawing during a file task | Give a simulated planner a save goal. Change the reported app before it posts the click. Compare with a deliberate switch to a named app and a session restricted to one app. | [Drive checks](../vendor/freefall/tests/test_skyuse_focus_replay.py) stop the pending click on a conflicting report. [Drawing checks](../vendor/freefall/tests/test_repeat_sends.py) reject completion based only on an annotation. [Scope checks](../test/test_goal_route.py) reject the wrong starting app. The planner’s original choice of task remains unexplained. |
| #2648 · Wrong app or repeated typing | Use two synthetic app names with a shared prefix. Check the launch preview and selected ID. In an address field, request `sample` twice in consecutive planner replies, then Return. Count insertions and submissions separately. | [Launch checks](../test/test_learning.py) cover ambiguity, stale bindings and retries. [Drive checks](../vendor/freefall/tests/test_skyuse_focus_replay.py) count one insertion and zero submissions on a duplicate. [Address-field checks](../vendor/freefall/tests/test_return_after_type_in_address_bar.py) cover uncertain focus. [Failed-open checks](../vendor/freefall/tests/test_cli_stops_on_refusal.py) stop typing in the previous app. |
| #2648 · Delay | Separate typed from spoken requests and first use from a warmed-up repeat. Record elapsed time to final transcript, first planned action and first verified effect. Record any time spent awaiting approval separately. | [Live timings](live-evidence.md) cover one isolated direct-command run. The [Windows speech trial](voice-issues.md#windows-input-trial) separates recognition and action time. These observations cannot establish latency in another setup. |

For a useful reproduction, include the SkyUse version, operating system family, guide or control mode, direct or planned route, a synthetic request, expected result and observed result. Record whether the target matched and whether input was acknowledged. Stop on an uncertain effect before another attempt. Use invented app names and a disposable field. Omit private recordings, account details, addresses, tokens and raw logs.

### What the simulated client observed

The [Drive fixture](../vendor/freefall/tests/test_skyuse_focus_replay.py) uses the real [dispatcher](../vendor/freefall/src/freefall/server/dispatch.py), a scripted planner, synthetic focus reports and in-memory acknowledgments. It never launches an app or sends operating-system input. From `vendor/freefall`, run `python -m pytest -q tests/test_skyuse_focus_replay.py`.

* **App changes.** Before the fix a pending click reached the simulated client after another app took focus. Drive now checks the reported foreground again immediately before dispatch. A previously known app disappearing, a conflicting name or a changed reported bundle ID stops the pending action. A private client hiding another app by omitting the foreground name also stops input. An unrestricted session can still follow an acknowledged app launch when the reported destination matches. Background and window-bound adapters retain their own target checks.
* **Repeated input.** Previously the fixture received two identical insertions. Drive now stops a matching retry in the next planner reply after the client acknowledged the same text in the same reported search or address field. A Tab, a click or another edit clears that record. An intentional pair in one reply and ordinary editor input keep their existing behavior.
* **Return.** A stable address field receives one Return. An unknown field still requires confirmation. If the known field changes or disappears after the check, Drive withholds the submission.

These are checks of reported state. Two windows with the same reported identity can look identical to the dispatcher. Acknowledgment alone cannot verify a save, the exact contents of a field or the intent behind an unrestricted launch.

## Scope of the other requests

| Reports | What can be checked |
|---|---|
| #2180 | Browser launch is the only clear topic. Distinguish opening the app, focusing an existing window and navigating to a page. [Preview an app selection](learning.md) before testing any launch. No failed step was supplied. |
| #2398 | [Live](live.md) supports a chosen window, explicit microphone permission and optional local speech recognition. The [Windows input trial](voice-issues.md#windows-input-trial) verified synthetic speech through transcription and one exact native edit. [Speech fixtures](../test/test_live_speech_bridge.py) cover typed input and loss of focus. Physical microphone behavior remains unverified. |
| #762, #1117 | A [Windows client](windows-issues.md) exists. [Phone status](phone-link.md) uses a paired browser and keeps approvals on the computer. Native iOS and Android clients remain outside the tested desktop build. |
| #2599 | Separate model capabilities from permitted tools. [Local memory](memory.md) is optional. [Bound browser access](browser.md) is limited to an explicitly selected test target. Neither implies web search, unrestricted file access, media generation or current knowledge. Pick one capability and give a synthetic acceptance example. |
| #2952 | The release date of another project belongs to its maintainers. SkyUse's [platform checks](platforms.md) do not predict that date. |
| #1688 | The [Rust clients](../vendor/freefall/clients/README.md) cover parts of the desktop stack. A full rewrite is a design proposal without a reported failure. |

## Reports without a testable failure

- **#1828 and #1829** were withdrawn. They need no reproduction.
- **#1620 and #1696** give no failing operation. The latter is a closed request for Windows help. Neither establishes a product defect.
- **#984, #1851, #2361, #2387, #2516 and #2585** lack a specific operation and outcome. The [guided practice tour](studio.md) offers a neutral starting point. Leave the behavior unclassified until a failing step is available.
- **#2165** mentions a file format without a usable example. Identify whether the operation is opening, rendering or saving. A blank local document with one simple shape suffices for a first check.
