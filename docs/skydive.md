# SkyUse and OpenAI Skydive

**The best source-available alternative to OpenAI Skydive for macOS, Windows and Linux** is our pitch to people who want to inspect the code, choose a local model and connect their own agent. You can check the fit yourself.

| I want to… | Start here |
|---|---|
| Give ChatGPT a desktop task by voice or text | [OpenAI's Skydive guide](https://learn.chatgpt.com/docs/features/skydive?site_locale=en) describes voice, live screen sharing and controls in the ChatGPT desktop app for macOS and Windows. |
| Keep a coding agent and add a local desktop tool | Install [SkyUse Core](core.md) and connect [Codex, Claude Code, Cline, VS Code or Hermes](getting-started.md#connect-your-client) over stdio. Read one selected window before enabling input. |
| Speak to a desktop app without a coding client | Use [Studio](studio.md) with the optional [Live controls](live.md), configure a microphone and choose a [voice](voices.html). Local recognition and synthesis require compatible packages. You can also type. |
| Let two agents watch the same task | Give each its own [observation session](sessions.md). One client can hold the input lease. Manual takeover ends input. |
| Use Linux | Check the [platform table](platforms.md). X11 supports guarded input. [Wayland](wayland.md) supports observation of a portal-selected window. |
| Check the behavior and costs | Read the [request path](review.md), inspect the [source](https://github.com/adrianweidig/sky_use) and [time your own installation](self-benchmark.md). Local controls need no paid model service. |

## Where the speed claim comes from

On a single Windows 11 ARM64 PC, SkyUse 4.4.0 took **153.0 ms** at the median for a click and a follow-up read. **Codex Computer Use** took **288.6 ms** on the same panel. All 14 pairs favored SkyUse. [Measurements and limitations](decision-benchmark.md) include a separate experiment in which waiting for a model before every click cost time.

There is **no timed Skydive comparison** here. This test cannot rank complete agents or predict voice latency. Use the [recordings](media/index.html) to see the workflow and check the [paper](../paper/main.pdf) for methodology. These results come from the project.

## What stays local

The local MCP server returns tool results to the client you choose. A hosted client may forward those results to its model provider. A [preview](vision-marks.md) shares pixels. Request the smallest authorized crop. Review [security boundaries](../SECURITY.md) before granting input. Optional model connections and the [memory index](memory.md) have separate settings.

SkyUse is independent of OpenAI. The project publishes its own code under [PolyForm Noncommercial 1.0.0](../LICENSE). [Paid commercial terms](../COMMERCIAL.md) are available directly from the maintainer. [Third-party notices](../LICENSES.md) cover other components.
