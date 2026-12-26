# Connect SkyUse to another MCP client

[Install SkyUse](getting-started.md) on the computer with the desktop. **Core is enough.** All three 4.6.1 profiles use the same local [MCP server](../scripts/skytools.py) over standard input and output (stdio). Direct window tools need no server port, API key or separate decision model.

**Using Codex?** Choose the regular connection below for the full SkyUse toolset. The [desktop plugin preview](codex-preview.md) is a separate, limited profile with a recorded local test and nine tools on supported input platforms. Avoid duplicate connections.

## Get a ready-to-paste entry

1. In Studio, open **Connection → Connect an agent**, choose the client and select **Copy JSON**. Or use the [installed launcher](getting-started.md#installed-launcher) in a terminal. For example, run `skyuse config --client vscode`.
2. Use the file and section below. In an empty file, paste the complete JSON. Otherwise merge only `skyuse` into the indicated section. Keep existing servers and avoid adding SkyUse twice.
3. Save, reload the client's MCP settings and [check the connection](#check-the-connection).

Both routes generate settings without changing the client or granting permission. The output contains local paths. Keep it out of shared repositories. For an unlisted client accepting `mcpServers`, use `skyuse config`.

| Client | Value after `--client` | Destination |
|---|---|---|
| [VS Code](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) | `vscode` | Run **MCP: Open User Configuration** from the Command Palette. Add to `servers` in `mcp.json`. |
| [Cline extension for VS Code](https://docs.cline.bot/mcp/mcp-overview) | `cline` | **MCP Servers → Configure MCP Servers**. Under `mcpServers`, the entry has `command` and `args` directly. |
| [Cline CLI 3](../llms-install.md) | `cline-cli` | Active `cline_mcp_settings.json` under `mcpServers`. The entry wraps `command` and `args` in `transport`. |
| Cursor | `cursor` | `~/.cursor/mcp.json` under `mcpServers`. |
| Claude Code | `claude` | Project `.mcp.json` under `mcpServers`, or use the [plugin](#claude-code-marketplace-and-mcpb). |
| Gemini CLI | `gemini` | `~/.gemini/settings.json` under `mcpServers`. |
| [Zed](https://zed.dev/docs/ai/mcp) | `zed` | Run **zed: open settings file**. Add to `context_servers`. |
| [Antigravity CLI](https://antigravity.google/docs/mcp/?tab=cli) | `antigravity` | `~/.gemini/config/mcp_config.json` under `mcpServers`. Check with `/mcp`. |
| [GitHub Copilot CLI](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) | `copilot` | `~/.copilot/mcp-config.json` under `mcpServers`. Check with `copilot mcp get skyuse`. |
| [OpenCode v2](https://opencode.ai/docs/mcp-servers/) | `opencode` | [`~/.config/opencode/opencode.json`](https://opencode.ai/docs/config/) under `mcp.servers`. Keep the command in one array. |

For a **VS Code import link**, run `skyuse config --client vscode --link`. Open the printed `vscode:mcp/install?…` link on this computer and review the command before approving. The link contains the same local paths as the JSON.

For a **fresh Cline CLI 3 profile**, run `skyuse connect --client cline-cli` to create the settings file. The default is `~/.cline/data/settings/cline_mcp_settings.json`. SkyUse leaves an existing file untouched. To add the server there, merge the output of `skyuse config --client cline-cli` manually. For the editor extension, use `skyuse config --client cline`.

On Windows, Cline CLI 3.0.77 launches stdio servers through the command shell. Keep the quotes emitted by the `cline-cli` profile when a path contains spaces. The CLI profile rejects paths with variable expansion characters. Do not copy its shell quoting to other clients.

**Installation check, 26 December 2026.** In an empty Windows ARM64 profile with a space in its name, Cline CLI 3.0.77 and local Mistral 5 Nano used the [installation instructions](../llms-install.md) and the verified [4.4.0 Core installer](https://github.com/adrianweidig/sky_use/releases/download/v4.4.0/SkyUse-Core-4.4.0.pyz). The candidate matched the release byte for byte. The command was reviewed before execution. A fresh session discovered eleven SkyUse tools and returned 4.4.0 from `skyuse_status`. No desktop session was started. This checks Cline CLI. The VS Code extension uses a different profile. The [Cline Marketplace submission](https://github.com/cline/mcp-marketplace/issues/5456) is awaiting review.

## Claude Code marketplace and MCPB

Use one route per client. Install SkyUse first.

- **Claude Code with the installed plugin** · Run `skyuse connect --client claude`. The Claude CLI registers the [local marketplace](../.claude-plugin/marketplace.json) and installs `skyuse@skyuse-local`. The plugin runs the installed Python command directly. Check it with `claude plugin details skyuse@skyuse-local`.
- **Claude Code with the repository marketplace** · Run `claude plugin marketplace add adrianweidig/sky_use` or pass the absolute path to a local checkout. Then run `claude plugin install skyuse@skyuse-local`. Both marketplace routes use the same name.
- **MCP bundle** · Download [SkyUse-4.6.1.mcpb](https://github.com/adrianweidig/sky_use/releases/download/v4.6.1/SkyUse-4.6.1.mcpb), [verify the file](distribution.md#check-before-opening) and import it in a client that accepts local MCP bundles.

The [repository plugin](../plugins/skyuse/claude.mcp.json) and [bundle](../distribution/build_mcpb.py) use the same [launcher](../plugins/skyuse/launch.cjs). Use Node.js 18 or later. It starts the existing SkyUse runtime without downloading software or starting a model.

The [official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.6.1) lists `io.github.adrianweidig/skyuse` with the release URL and SHA-256 digest. Installing from a launcher still requires SkyUse on the computer that owns the desktop. SkyUse is [source-available under PolyForm Noncommercial 1.0.0](../LICENSE). Arrange [paid commercial use](../COMMERCIAL.md) separately with [the maintainer](https://github.com/adrianweidig).

## Check the connection

Open a fresh conversation and ask the client to do just this.

> Call `skyuse_status` with no arguments. Report the installed version and capabilities. Do not list windows or start a session.

An inactive decision service is fine. If SkyUse is missing, check that the client runs on the desktop computer and that the generated command and script paths still exist. [`skyuse benchmark`](self-benchmark.md) checks local startup and tool discovery independently of the client.

The Antigravity and Copilot profiles expose seven basic tool names. Other profiles let the client discover the installed tools. Review access in the client. A provider may receive tool results, including any [preview crop](vision-marks.md) you authorize. Use `access=observe` for reading. [Wayland](wayland.md) supports observation only. [Permissions and stopping](getting-started.md#delegate-a-task)

## Read one Windows label

In a session with `access=observe`, a narrow lookup can confirm what the app calls a control. Use a valid session reference, the visible label and a rectangle inside the chosen window. Coordinates are physical window pixels.

```json
{"session":"<reader session>","match":"Save note","region":[120,240,310,90]}
```

Pass that object to `skyuse_inspect`. Leave `ocr` out for automatic source selection. With SkyUse 4.6.1 or later, a confirmed UI Automation timeout can return `source="ocr"` and `fallback="uia_timeout"`. That search checks the same crop once for an exact line and returns no input target. Use `ocr=false` for controls only or `ocr=true` for direct OCR. [Read the limits](sessions.md).

## Choose a label without clicking

In SkyUse 4.5 or later, pass a short goal and **two to eight approved labels** to `skyuse_observe`. Replace the sample session with the ID from `skyuse_start`. Read the labels in the selected window first. Keep private text out of the request.

```json
{
  "session": "0123456789abcdef01234567",
  "suggest": {
    "goal": "Show me the document before my last edit.",
    "labels": ["Print preview", "Version history", "Word count"]
  }
}
```

A `suggestion.index` of `1` points to **Version history**. Counting starts at zero. With `null`, pause and inspect the target. Each suggestion is advisory. It never proves a label is visible, grants permission or performs an action. Verify the current target and user authorization separately.

1. With one exact match after folding case and spaces, SkyUse returns its position immediately. A duplicated target causes an abstention.
2. On a miss with distinct labels, SkyUse can ask one existing [local text-choice model](models.md) on `127.0.0.1` or `::1`. Only the goal and options you supplied, the selection instruction and the option to abstain enter the decision request. There is no automatic forwarding of session text, screenshots or other labels.
3. For an accepted positive model score below 0.90, SkyUse shifts every label by one position and asks again. A different label or a refusal ends in `null`. If the service is unavailable, the session stops or the window changes, check the returned state before proceeding.

Use `suggest` only with `session` and optional `after_frame` and `timeout_ms`. The latter limits the frame wait. Model calls use the configured provider timeout. [Study and known failure](../paper/v45/README.md) · [Policy implementation](../scripts/skydive_pipeline/label_choice.py)

## Optional model setup

**Local decisions.** To connect an existing image-capable Chat Completions server, replace `MODEL_ID` and the port. The first command saves the connection. The second uses synthetic examples. Open a new SkyUse session after changes. [Model protocols and limits](getting-started.md#optional-models)

```sh
skyuse model --protocol openai --url http://127.0.0.1:8000/v1 --name MODEL_ID
skyuse check
```

**Gemini planner.** This separate workflow requires the optional [Freefall companion](getting-started.md#studio-and-the-optional-companion). Choose a [Gemini model](https://aistudio.google.com/docs/models) with image input and text output. Set [`GEMINI_API_KEY`](https://aistudio.google.com/docs/api-key) in the terminal environment. Keep keys out of MCP configuration and chat. Replace `MODEL_ID` with the model ID alone. This diagnostic sends a small text request to the provider. Charges may apply.

```sh
skyuse freefall doctor --ping --ping-spec gemini:MODEL_ID
```

Read the ping line for that ID. A successful response verifies only text access. For failures, check model availability, key scope and quota. For a visual dry run on macOS or Windows, show only synthetic test content. **The following command sends screen images to the planner** while suppressing real input.

```sh
skyuse freefall run --dry-run --provider gemini:MODEL_ID --decider local --text "Describe this test window"
```

[Separate speech and decision options](provider-issues.md) · [Planner account limits](account-issues.md)

## Coverage

For [#163](https://github.com/walidboulanouar/freefall/issues/163), the original five layouts were checked against SkyUse 4.1.0. The [4.4.0 profile tests](../test/test_mcp_profiles.py) cover ten JSON formats with synthetic paths for Windows, macOS and Linux. VS Code 1.150.0 and Cline CLI 3.0.77 accepted registration in isolated profiles. Claude Code 2.1.358 installed the plugin from both the local marketplace and GitHub. The [stdio handshake](../test/ci_compatibility.py) was checked separately. Registration alone does not demonstrate desktop control through each client.

For [#423](https://github.com/walidboulanouar/freefall/issues/423), the [ping tests](../vendor/freefall/tests/test_doctor_ping.py) and [Gemini fixtures](../vendor/freefall/tests/test_gemini_providers.py) use simulated replies. The report lacks the model ID and error needed to reproduce a specific account failure.
