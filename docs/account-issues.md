# Planner accounts and API access

Pick the planner explicitly. A dry run still sends the task and selected screen data to the chosen service. For a test with no account or external service, use `skyuse native --fake --text "demo"` on Windows or Linux.

| Planner | What it uses | Platform and limits |
|---|---|---|
| `chatgpt:` or `codex:<model>` | An installed Codex CLI with its own sign-in. Verify the account type with `skyuse freefall doctor`. | macOS and Linux with POSIX ownership checks. Use `codex_bin` in trusted configuration or `FREEFALL_CODEX_BIN` for a specific installation. |
| `github-copilot:<model>` | An eligible existing GitHub CLI identity, a matching Copilot runtime and the optional Microsoft SDK. Copilot usage counts against that account. | Experimental macOS and Linux CLI path. Requires a specific vision-capable model. No automatic model selection, alternate API billing or native setup wizard. |
| `xai:<model>` or `grok:<model>` | `XAI_API_KEY` and separate Grok API credits. A consumer subscription does not authenticate this adapter. | All platforms with the Python planner. Choose an image-capable model. Fixed Responses endpoint, text output only. |
| `cursor:` or `acp:<agent>` | Disabled before process launch. | Use the supported Codex path or an explicit local vision provider such as `ollama:<model>`. An editor can still call SkyUse as an MCP client. |

## Run with a selected account

Examples assume an installed SkyUse companion and existing accounts. Replace the model IDs with ones your account can access. Use a neutral test window and check what is visible before a real run.

```sh
skyuse freefall run --dry-run --provider chatgpt: --decider local --text "Describe the visible controls"
skyuse freefall run --dry-run --provider "xai:$GROK_MODEL" --decider local --text "Describe the visible controls"
```

For GitHub Copilot, the administrator or user must separately install [microsoft-copilot-sdk 2.0.16](https://pypi.org/project/microsoft-copilot-sdk/2.0.16/) in the companion Python environment. Use the compatible protocol 4 standalone stdio runtime and a trusted, already signed-in `gh` installation. These shell variables are explicit opt-ins. The paths shown are examples.

```sh
export FREEFALL_COPILOT_BIN=/opt/copilot/bin/copilot-runtime
export FREEFALL_GH_BIN=/usr/local/bin/gh
skyuse freefall run --dry-run --provider "github-copilot:$COPILOT_MODEL" --decider local --text "Describe the visible controls"
```

The adapter only starts a local process for an actual turn. It gives the process a fresh working folder, a temporary Copilot data folder and a limited environment. The official runtime can use the [GitHub CLI authentication path](https://github.com/microsoft/copilot-sdk/blob/v2.0.16/docs/auth/authenticate.md#authentication-priority). SkyUse does not read the CLI credential files, pass token variables, initiate login or install a runtime. If that path is unavailable, the request fails. An existing Copilot keychain entry alone may be insufficient with isolated storage.

The [SDK’s empty mode](https://github.com/microsoft/copilot-sdk/blob/v2.0.16/python/copilot/_mode.py) is combined with an empty tool allowlist, denial callbacks, disabled user and repository hooks, and model and MCP checks before and after the turn. The model receives inline JPEG attachments. Only the final checked answer reaches the ordinary command parser and safety gate, once. This trades incremental output for a chance to reject a late tool event or model switch. Local temporary data is removed on normal completion, errors and cancellation. The runtime may write session state during the turn. The service’s own policies and any crash remnants are outside that cleanup.

The Grok planner follows the current [official API quickstart](https://docs.grok.com/developers/quickstart) and [Responses reference](https://docs.grok.com/developers/rest-api-reference/inference/responses). It posts to `https://api.grok.com/v1/responses` with `store: false`. It refuses alternate targets or another vendor’s key. The setting controls stored responses for retrieval. It does not promise zero service-side retention.

## Upstream review and evidence

| Issue and proposed change | SkyUse result |
|---|---|
| [#1533](https://github.com/walidboulanouar/freefall/issues/1533), [PR 1757](https://github.com/walidboulanouar/freefall/pull/1757) | Preserved the fix already in the imported source. A signed-out app-server is closed before caching. The next request can pick up a new login. |
| [#2124](https://github.com/walidboulanouar/freefall/issues/2124), [PR 2130](https://github.com/walidboulanouar/freefall/pull/2130) | The Python planner, selected-provider check and macOS account picker skip broken automatic Codex candidates using a bounded `--version` check. Discovery includes the macOS ChatGPT app bundle. An explicit `FREEFALL_CODEX_BIN` prevents fallback. The app distinguishes an unusable CLI from a signed-out one. |
| [#884](https://github.com/walidboulanouar/freefall/issues/884), [PR 896](https://github.com/walidboulanouar/freefall/pull/896) | Partial. Optional [official SDK](https://github.com/microsoft/copilot-sdk/tree/v2.0.16/python) with a pinned interface. The old protocol 3 peer, account menu and model picker are outside this port. No live Copilot sign-in or paid request was tested. |
| [#2365](https://github.com/walidboulanouar/freefall/issues/2365), [PR 1901](https://github.com/walidboulanouar/freefall/pull/1901) | API access only. No Grok subscription session reuse. Explicit model and dedicated key required. |
| [#769](https://github.com/walidboulanouar/freefall/issues/769), [PR 777](https://github.com/walidboulanouar/freefall/pull/777), [PR 778](https://github.com/walidboulanouar/freefall/pull/778) | A clear refusal is returned before binary discovery. The reviewed [permission controls](https://cursor.com/docs/cli/reference/permissions) and [headless interface](https://docs.grok.com/build/cli/headless-scripting) do not provide the required pre-turn proof that all independent tools are disabled. No executable override is accepted. |
| [#829](https://github.com/walidboulanouar/freefall/issues/829), [PR 841](https://github.com/walidboulanouar/freefall/pull/841) | No generic agent launcher. [ACP tool calls](https://agentclientprotocol.com/protocol/v1/tool-calls) run in the agent and permission requests are optional. A client with no filesystem or terminal capability cannot guarantee a tool-free turn. |

The focused offline suites are [account routing](../vendor/freefall/tests/test_account_routes.py), [Copilot SDK boundary](../vendor/freefall/tests/test_copilot_account.py) and the existing [Codex stub tests](../vendor/freefall/tests/test_chatgpt_provider.py). They use synthetic inputs. They cannot establish account entitlements or live provider compatibility.
