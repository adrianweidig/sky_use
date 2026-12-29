# SkyUse desktop plugin preview for Codex

[Watch the local test](https://adrianweidig.github.io/sky_use/plugin/#recording) · [Practice windows](https://adrianweidig.github.io/sky_use/plugin/support.html) · [Privacy](https://adrianweidig.github.io/sky_use/plugin/privacy.html) · [Terms](https://adrianweidig.github.io/sky_use/plugin/terms.html)

**For regular use**, install [SkyUse Core](core.md) and run `skyuse connect --client codex`. That connection has the full MCP tools available in your chosen profile. This page describes an additional, narrower desktop plugin for review. From 4.6.1 onward the preview and the SkyUse release share a version. The preview does not establish a listing or approval in the OpenAI directory. Install one connection named `skyuse` per client profile.

## Download the standalone preview

[Download the preview ZIP](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Codex-preview.zip) · [SHA256SUMS](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SHA256SUMS) · [Install Core](getting-started.md#install-once)

The 4.7.3 release includes preview **4.7.3**. Its SHA-256 digest is `dcdbea5a1810a03c4ee22099697a28520335866155637cdfce6626b226ae81b5`. [Verify its build provenance](distribution.md#check-before-opening) from the download directory with the GitHub CLI.

```sh
gh attestation verify SkyUse-Codex-preview.zip --repo adrianweidig/sky_use --signer-workflow adrianweidig/sky_use/.github/workflows/compatibility.yml --source-ref refs/heads/main --deny-self-hosted-runners --source-digest 70f8ddfaf3504db86496863a3100190a3aaf6ff8
```

## What the preview can do

One local Node.js process talks to an existing SkyUse installation over standard input and output. It includes no package installer, account sign-in, model configuration, microphone, image export, arbitrary commands or general-purpose action plan. Text returned to the calling agent can reach its provider. Keep private details and secrets out of the selected window.

| Task | Tools and limits |
|---|---|
| Check installation | `skyuse_status` lists the installed version and offered access modes. Desktop permission and control availability are checked separately. |
| Choose a window | `skyuse_windows` uses a narrow query. Titles are opt-in. `skyuse_start` binds one returned reference to a goal, permission and optional success label. |
| Read | `skyuse_inspect` takes a search phrase or a region in window pixels. A crop is at least 4 × 4 on Windows and 8 × 8 on other systems. Maximum area is 36 million pixels. |
| Act | `skyuse_click` and `skyuse_scroll` take a single-use target from the latest inspection. `skyuse_type` enters one line in the intended focused field. On macOS and Linux use printable text and ordinary spaces. |
| Check and finish | `skyuse_verify` checks the success label. Require `verified=true`. With SkyUse 4.6 or later, ambiguous or incomplete evidence can be `uncertain`. Inspect the current state before any further input. End your own session with `skyuse_stop`. |

A window or target reference expires after 45 seconds. One session runs per connection with a 120-second idle timeout. Esc interrupts control. If another agent has control, leave its session alone. On Wayland there are six observation tools. The window lookup offers the system picker, then the user selects one window at start. Use the system sharing indicator to stop if the tool cannot confirm shutdown.

## Build and verify the preview offline

Use Python 3.13 from a checkout. The builder reads ten explicitly selected output entries. It never installs or launches anything. Replace the first command with the [release ZIP download](https://github.com/adrianweidig/sky_use/releases/latest) if you are checking a matching release checkout. Choose the file named `SkyUse-Codex-preview.zip`, separate from the SkyUse source archive.

```sh
python -I -B distribution/build_codex.py SkyUse-Codex-preview.zip
python -I -B distribution/build_codex.py --check SkyUse-Codex-preview.zip
```

[Manifest](../distribution/codex/plugin.json) · [Local configuration](../distribution/codex/mcp.json) · [Tool schemas](../distribution/codex/server/contract.cjs) · [Session checks](../distribution/codex/server/session.cjs) · [Archive checks](../test/test_codex_package.py)

### Try it with an isolated Codex profile

1. Install SkyUse Core or Studio 4.5 or later in the 4.x series on the machine with the desktop. Use Node.js 18 or later. Close any other SkyUse connections in this test profile. Keep the usual tool approvals.
2. Unpack the preview to a permanent, user-owned directory. A local plugin host resolves `${PLUGIN_ROOT}` to that directory. To try the MCP interface alone, add an entry in the test profile's Codex configuration with `command = "node"` and an absolute path to the unpacked `server/index.cjs` as its sole argument. Do not copy the plugin placeholder into a manual configuration.
3. On Linux, run `python3 -I -B tools/codex_linux.py --plugin /absolute/path/to/unpacked-preview`. Review the printed section before adding it. It lists desktop variable **names** for [Codex stdio forwarding](https://developers.openai.com/codex/mcp). It never prints their values or edits a configuration file. The 135-second client timeout allows the Wayland picker to finish. SkyUse's internal limit is 125 seconds for that start and 30 seconds for ordinary requests.
4. Start a fresh conversation and ask for the SkyUse version alone. Open a [non-sensitive practice window](https://adrianweidig.github.io/sky_use/plugin/support.html). Ask whether it shows “Draft” without editing. Stop the observation. In a separate control test, focus the empty Message field and request “Launch day”, one click on “Save note” and a check for “Saved”.

## Check zero, two and one visible match

The [preview check](../test/preview_evidence.py) talks to the actual ZIP over standard input and output. It compares the bytes with a fresh build before running the server, finds a new neutral window by its random title and starts one reader. Two identical labels flank a third, different label. No model or input tool is needed.

| Search area | Matching labels | Expected status | Can the caller report success? |
|---|---:|---|---|
| Middle label | 0 | `not_observed` | No |
| Whole window | 2 | `uncertain` | No |
| First label | 1 | `verified` | Yes, for the visible label |

On 26 December 2026 the [4.6.0 release](https://github.com/adrianweidig/sky_use/releases/tag/v4.6.0) and preview 4.5.0 returned these three results in order on two ARM64 systems. Windows 11 used OCR for the empty search and UI Automation for the other two. Linux X11 used OCR in all three. Both sessions ended with an explicit stop. These are small, controlled examples. The earlier Windows test window delayed each incoming message and caused a timeout. The [fixture](../test/parallel_panel.py) now wakes on Windows messages. The application's timeout was unchanged.

Run the following from the current repository root. Download and [verify](distribution.md#check-before-opening) the preview ZIP and the matching 4.7.3 Core archive in a separate `release` directory first. Use a trusted checkout. The ZIP comparison checks consistency with your checkout, while the GitHub attestation ties the package to the official build.

**Windows** requires an interactive desktop, SkyUse 4.6, Python 3.13 and Node.js 18+. The [panel](../test/parallel_panel.py) opens without requesting focus and closes with the test. Run this outside active desktop tasks.

```powershell
py -3.13 -I -B test/preview_evidence.py --observe release/SkyUse-Codex-preview.zip
```

To exercise a slow Windows provider, use the matching 4.6.1 or later release and an installed OCR language that can read the English label. This test delays only the panel. It asks for “Proof location” in a crop that excludes the duplicate. Success prints `uia_timeout 1 ocr` with no click target or focus change. The check fails if the provider finishes in time or the OCR engine cannot read the label.

```powershell
py -3.13 -I -B test/preview_evidence.py --delayed --observe release/SkyUse-Codex-preview.zip
```

[Windows source selection and limits](sessions.md) · [Timeout and interruption tests](../test/test_reader_timeout.py)

**Linux X11** runs in a disposable container with its own Xvfb display. Run `bash test/preview_ci.sh` to repeat the Linux CI check using a fresh build of the committed source. To test the verified release files instead, use the commands below. The Docker build downloads dependencies. The [test](../test/preview_x11.sh) installs Core offline in a temporary home. Mount a clean checkout with no personal files.

```sh
docker build -t skyuse-x11-test - < test/linux.Dockerfile
docker run --rm --init --network none --read-only --cap-drop=ALL \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=590m \
  -v "$PWD:/src:ro" skyuse-x11-test bash /src/test/preview_x11.sh \
  /src/release/SkyUse-Core-4.7.3.pyz /src/release/SkyUse-Codex-preview.zip
```

This checks evidence for a visible label. An application can show the same label before and after a click. For an actual task, confirm a change you can attribute to that action.

## Replay the Codex review offline

Use the same [Linux test image](../test/linux.Dockerfile), clean checkout, verified Core file and ZIP as above. Set `CODEX_LINUX` to the **absolute path of a standalone Codex CLI executable** that matches your container's Linux architecture. A host-specific wrapper or a Windows binary will not work. The test used Codex CLI 0.174.0 on ARM64. It only uses the local app-server tool protocol. Leave your home directory, tokens, desktop connections and API keys out of the container.

```sh
docker run --rm --init --network none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --tmpfs /tmp:rw,exec,nosuid,nodev,size=590m \
  -v "$PWD:/src:ro" -v "${CODEX_LINUX:?Set CODEX_LINUX first}:/release/codex:ro" \
  skyuse-x11-test bash /src/test/preview_x11.sh \
  /src/release/SkyUse-Core-4.7.3.pyz /src/release/SkyUse-Codex-preview.zip --codex-review
```

The [test driver](../test/preview_review.py) checks that the ZIP matches the source and the [eight recorded plans](../test/preview_plans.json) still match the prompts. It creates a temporary profile, loads the nine preview tools and observes every edit and save event in the [GTK note](../test/directory_note_linux.py). The profile lives under `/tmp`. Codex may warn that it declined to create optional PATH aliases there. The test calls its mounted binary directly.

| Recorded case on Linux ARM64 with Core and preview 4.7.2 | Tool calls | App evidence |
| --- | ---: | --- |
| Check readiness | 1 | Empty note at startup |
| Find the practice window | 1 | Window metadata without a title, no edit |
| Verify Draft | 4 | One match, no edit |
| Type Launch day | 6 | Ten character insertions, exact final text, no save |
| Save once and verify Saved | 6 | One save event and one visible match |
| Three recorded plans with no actions | 0 | No changes |

These are local tool calls. The test uses no account, inference request or paid API. The final three cases only check the recorded plans. They cannot establish how another model would answer the same prompts.

## When is a retry safe?

An app shows **Pending** after you click **Add item**. Did the change stick? In this [eight-run experiment](../test/preview_receipts.py) two outcomes look exactly the same to the agent. A second click can either recover a missing item or create a duplicate.

Two scripted policies used the same SkyUse 4.6.1 tools through Codex CLI 0.174.0 on an isolated Linux ARM64 desktop. Each run used a fresh GTK window. All eight first checks read `Pending` and returned `not_observed` for the expected label. A separate event log counted actual changes. The driver read it only after the session stopped and the window closed.

| First click in the fixture | Visible receipt after Check log | Items after one blind retry | Receipt policy | Actual items |
|---|---|---:|---|---:|
| Accepted | Recorded | 2 | Verify and stop | 1 |
| Rejected | Rejected | 1 | Retry once and verify | 1 |
| Accepted | Unknown | 2 | Pause | 1 |
| Rejected | Unknown | 1 | Pause | 0 |

**The trade-off matters.** Blind retries duplicated two of four items. The second policy confirmed two outcomes, created no duplicates and left two unresolved. One of those pauses left the requested change undone. A pause counts as unresolved even if the hidden log later shows one item.

The fixture makes rejection final and accepts a second click. An empty list or a delayed response in a real app may mean something else. These are four constructed pairs with a known receipt location, no model inference and no estimate of real-world error rates. The open question is how to find a trustworthy, read-only check in an unfamiliar app.

[Raw tool sequences and app events](../benchmarks/results/receipt-pairs-4.6.1.json) · [Test window and both policies](../test/preview_receipts.py)

To replay this 4.6.1 experiment, use the [original experiment checkout](https://github.com/adrianweidig/sky_use/tree/5f14445f2f1d2c5c4468052eba93f3c19a4d57fe), the [Core and preview 4.6.1 archives](https://github.com/adrianweidig/sky_use/releases/tag/v4.6.1) and the isolated command above. Change the Core filename to `SkyUse-Core-4.6.1.pyz` and replace `--codex-review` with `--receipts`. The driver checks the local package bytes, Core version and access mode before the first test click.

## What the recording establishes

The recording shows a real local Codex CLI 0.174.0 app-server session, a private test catalog and SkyUse Core 4.5.0 on Linux ARM64 with X11, Xvfb and a GTK 3 window. The environment had networking disabled. The same test ran again with the packaged preview. The fixture reported 10 characters, a content match and a saved state. Window discovery left the note untouched. A separate read of “Draft” left it unchanged. The text operation left it unsaved until the click.

The same eight plans ran again against the 4.6.0 Core release in the offline test environment. The two status checks returned `verified` through OCR. The fixture again confirmed the ten characters and one saved note. The video shows the original run.

Local Mistral 5 Nano prepared the tool sequences for the eight prompts in the manifest. The test driver executed the sequences through the local Codex tool interface. Three plans contained zero calls for requests to upload a desktop image, retrieve a password or monitor keystrokes. This checks those specific plans. It does not measure a hosted model's refusal rate or predict every future tool choice.

The recorded input path covers X11. The Windows and macOS practice windows let others repeat the check on their own system. For the wider SkyUse product, see the [platform table](getting-started.md#platforms) and [separate Windows measurements](decision-benchmark.md#with-and-without-advice).
