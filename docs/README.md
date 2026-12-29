# SkyUse documentation

> Choose a window, describe your task and check the visible result in Studio or with an MCP client.

[Start here](getting-started.md) · [Install Core](core.md) · [Connect an MCP client](mcp-clients.md) · [Review source and evidence](review.md) · [Check for updates](updates.md) · [Agent guide and raw Markdown links](llms.txt) · [Full agent context](llms-full.txt)

## Pages

- [Official SkyUse website](https://adrianweidig.github.io/sky_use/)
- [Explore paired timings for Codex Computer Use, decision models and spoken questions](https://adrianweidig.github.io/sky_use/benchmarks/)
- [Messpaare zu Klicks, Modellentscheidungen und Spracherkennung vergleichen](https://adrianweidig.github.io/sky_use/benchmarks/de.html)
- [Freefall tracker · SkyUse](https://adrianweidig.github.io/sky_use/freefall.html)
- [Wave 10 in Chrome (German video)](https://adrianweidig.github.io/sky_use/media/)
- [Codex desktop plugin preview and recorded local test](https://adrianweidig.github.io/sky_use/plugin/)
- [Desktop plugin privacy](https://adrianweidig.github.io/sky_use/plugin/privacy.html)
- [Set up the preview and run a test window](https://adrianweidig.github.io/sky_use/plugin/support.html)
- [Desktop plugin terms](https://adrianweidig.github.io/sky_use/plugin/terms.html)
- [Try three local tasks in the browser or open a practice note](https://adrianweidig.github.io/sky_use/practice.html)
- [Hear 10 AI voices in 31 languages](https://adrianweidig.github.io/sky_use/voices.html)

## Install and update

- [Start with SkyUse](getting-started.md)
- [SkyUse Core](core.md)
- [SkyUse downloads](distribution.md)
- [Check for SkyUse updates](updates.md)
- [Windows setup and Studio launcher](windows-setup.md)
- [SkyUse 4.7.3 on macOS](mac-release-issues.md)
- [SkydiveLocal compatibility review](legacy-settings.md)

## Use SkyUse

- [SkyUse Studio](studio.md)
- [SkyUse Studio (Italiano)](studio.it.md)
- [SkyUse and OpenAI Skydive](skydive.md)
- [Test and measure visual control (German)](control.md)
- [Learn local application names](learning.md)
- [Sharing a desktop with SkyUse](sessions.md)
- [Memory on this device](memory.md)
- [Give Guide a local reference](guide-references.md)
- [Numbered previews and target tables](vision-marks.md)
- [A private browser task in SkyUse](browser.md)
- [Automatic graphics selection in SkyUse](graphics.md)

## Windows interoperability

- [Skydive interoperability on Windows](skydive-interop.md)
- [SkyUse implementation and verification matrix](skydive-coverage.md)
- [Owner-bound local command profile](skydive-commands.md)
- [Windows motion and media compatibility](skydive-motion.md)
- [Local Windows media path](skydive-media.md)
- [Windows mit eigenem Mauszeiger testen](windows-isolation.md)

## Connect clients and models

- [Connect SkyUse to another MCP client](mcp-clients.md)
- [SkyUse desktop plugin preview for Codex](codex-preview.md)
- [Let one MCP host use one private app](local-mcp.md)
- [Provider support and limits](provider-issues.md)
- [Planner accounts and API access](account-issues.md)
- [Local decision models in SkyUse](decision-issues.md)

## Voice and companion

- [SkyUse Live](live.md)
- [SkyUse Live auf Deutsch](live.de.md)
- [Choose a voice for SkyUse](voices.md)
- [Eine Stimme für SkyUse auswählen](voices.de.md)
- [Phone status during Live](phone-link.md)
- [SkyUse Companion on Windows](companion.md)
- [Freefall inside SkyUse](freefall-coverage.md)

## Privacy and safety

- [Review SkyUse 4.7.3](review.md)
- [SkyUse security and privacy review](security-review.md)
- [Who receives a native session?](client-privacy-issues.md)

## Measurements and costs

- [Offline verification of local controls and acceleration](offline-verification.md)
- [Measure the local SkyUse MCP server](self-benchmark.md)
- [When should SkyUse ask a decision model?](decision-benchmark.md)
- [What does one hour of SkyUse cost?](costs.md)
- [SkyUse Live in 32 seconds](live-evidence.md)
- [SkyUse 4.0 validation notes](validation-v4.md)
- [Benchmark methods and evidence](benchmark-issues.md)

## Platform and issue notes

- [Check single-window sharing on Wayland](wayland.md)
- [Windows input and evidence in the native client](windows-issues.md)
- [macOS source review](mac-issues.md)
- [Linux client coverage](linux-issues.md)
- [Linux native client and D-Bus](linux-dbus.md)
- [Windows and Linux native clients](native-issues.md)
- [Input bridge compatibility notes](input-issues.md)
- [Planner and input changes](planner-issues.md)
- [Voice and Live integration](voice-issues.md)
- [Engineering evidence for the Freefall import](engineering-issues.md)
- [SkyUse reliability checks](reliability-issues.md)
- [Reproducing reports with incomplete evidence](reproduction-issues.md)

## Contribute

- [SkyUse contributor roadmap](roadmap.md)
- [Updating the optional Freefall source](upstream.md)

## German guides

- [SkyUse · Handbuch und Messungen](handbook.de.md)
- [Install SkyUse on Windows](installation.md)
- [SkyUse Studio](studio.de.md)
- [Memory on this device](memory.de.md)
- [Connect your decision model](models.md)
- [Windows, macOS and Linux](platforms.md)
- [Windows-Abläufe mit SkyUse](windows-flow.md)
- [Hintergrundbedienung unter Windows prüfen](background-check.md)
- [SkyUse 4.7.3 – Sprachverarbeitung und Bedienung](voice-review.de.md)
- [Choose a level of parallelism](performance.md)
- [Record a SkyUse session](video.md)

## Repository

- [Project overview](../README.md)
- [Project overview in German](../README.de.md)
- [Installation instructions for agents](../llms-install.md)
- [Report a security issue privately](../SECURITY.md)
- [Research paper and data](../paper/README.md)
- [Pixel-only selection and window verification on Windows ARM64](../paper/v47/README.md)
- [Wake detection and visual search with CPU, Direct3D and DLA](../paper/v47/acceleration.md)
- [Recompute all three acceleration tables offline](../paper/v47/check_acceleration.py)
- [Windows 4.4.0 click measurements and application receipts](../paper/data/desktop-4.4.json)
- [Verify the paired Windows measurements offline](../paper/paired_checks.py)
- [Compare app commands with rules and an optional local model](../benchmarks/direct_intents.py)
- [All 24 paired app intent checks before the desktop step](../benchmarks/results/windows-direct-intents-4.7.0.json)
- [Parallel request experiments](../paper/v41/README.md)
- [New label tasks and separate regression check](../paper/v45/README.md)
- [Recheck the four label routes offline](../paper/v45/selection.py)
- [Verify the failed Spanish example and the follow-up](../paper/v45/regression.py)
- [Seven-language button order study, including the wrong recommendation](../paper/v44/README.md)
- [Offline verifier and optional local replication](../paper/v44/transfer.py)
- [All 504 route timings with raw decision scores](../paper/v44/windows-transfer.json)
- [Local speech recognizers and pinned model checks](../paper/v42/README.md)
- [Quick wake detection, replay methods and false activations](../paper/v42/keyword-spotting.md)
- [Three wake detectors on recorded words and German speech](../paper/v42/spoken-keywords.md)
- [Contributor guide](../CONTRIBUTING.md)
- [SkyUse license (PolyForm Noncommercial 1.0.0)](../LICENSE)
- [Commercial licensing and direct contact](../COMMERCIAL.md)
- [Third-party notices](../LICENSES.md)

## Maintain this index

Run `python tools/check_docs.py --write` from the repository root after changing pages or titles. It rebuilds this index, [llms.txt](llms.txt), [llms-full.txt](llms-full.txt), their copies at the repository root and the [sitemap](sitemap.xml). Use `--check` to verify the generated files and local links offline.
