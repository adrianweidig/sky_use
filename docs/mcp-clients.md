# Connect SkyUse to another MCP client

Use the [standard installer](getting-started.md) on the computer with the desktop. Skip client registration if you only need one of the clients below. SkyUse runs locally over standard input and output (stdio). No port, access token or separate model is needed for direct window actions.

## Get a ready-to-paste entry

Open **one** of these interpreters in a terminal after installation. These commands start Python in the SkyUse environment.

| Platform | Command |
|---|---|
| Windows PowerShell, including managed ASUS | `& "$env:LOCALAPPDATA\SkyUse\pipeline-venv\Scripts\python.exe" -I -B -X utf8` |
| macOS | `"$HOME/Library/Application Support/SkyUse/pipeline-venv/bin/python" -I -B -X utf8` |
| Linux | `"${XDG_DATA_HOME:-$HOME/.local/share}/SkyUse/pipeline-venv/bin/python" -I -B -X utf8` |

Set `client` in the first line to the name from the table below. Paste the block at the Python prompt. It prints JSON without editing any settings. Run `exit()` when finished.

```python
client = "vscode"
import json, sys
from pathlib import Path
home = Path(sys.prefix).parent
script = home / "scripts" / "skytools.py"
assert home.name == "SkyUse" and script.is_file(), "Open the installed SkyUse interpreter"
args = ["-I", "-B", "-X", "utf8", str(script)]
server = {"command": sys.executable, "args": args}
tools = ["skyuse_status", "skyuse_windows", "skyuse_start", "skyuse_inspect", "skyuse_observe", "skyuse_run", "skyuse_stop"]
configs = {
    "vscode": {"servers": {"skyuse": {"type": "stdio", **server}}},
    "zed": {"context_servers": {"skyuse": server}},
    "antigravity": {"mcpServers": {"skyuse": {**server, "enabledTools": tools}}},
    "copilot": {"mcpServers": {"skyuse": {"type": "local", **server, "tools": tools}}},
    "opencode": {"mcp": {"servers": {"skyuse": {"type": "local", "command": [sys.executable, *args]}}}},
}
print(json.dumps(configs[client], indent=2))
```

Merge the `skyuse` entry into the matching section of the user configuration. Keep existing servers. Avoid checking machine-specific paths into a shared repository. If SkyUse already appears through automatic discovery, use that entry once.

| `client` | Where to paste | Official configuration |
|---|---|---|
| `vscode` | Run **MCP: Open User Configuration** from the Command Palette. Use the editor-managed `mcp.json`. | [VS Code](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) |
| `zed` | Run **zed: open settings file** and use `context_servers`. | [Zed](https://zed.dev/docs/ai/mcp) |
| `antigravity` | Use `~/.gemini/config/mcp_config.json`. Check the entry in `/mcp`. | [Google Antigravity CLI](https://antigravity.google/docs/mcp/?tab=cli) |
| `copilot` | Use `~/.copilot/mcp-config.json`. Check it with `copilot mcp get skyuse`. | [GitHub Copilot CLI](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) |
| `opencode` | Use `~/.config/opencode/opencode.json`. Version 2 groups entries under `mcp.servers` with the entire command in one array. | [OpenCode v2](https://opencode.ai/docs/mcp-servers/) · [Files](https://opencode.ai/docs/config/) |

<details>
<summary>Manual alternative and example JSON</summary>

For the standard install, `setup.cmd config` or `sh setup.sh config` from the extracted package prints the [installed command and arguments](../bootstrap.py). The following examples use `PYTHON` and `SCRIPT` as placeholders for the absolute interpreter and `skytools.py` paths. Replace both, retaining JSON escaping. Each path is one argument even when it contains spaces.

**VS Code**

```json
{"servers":{"skyuse":{"type":"stdio","command":"PYTHON","args":["-I","-B","-X","utf8","SCRIPT"]}}}
```

**Zed**

```json
{"context_servers":{"skyuse":{"command":"PYTHON","args":["-I","-B","-X","utf8","SCRIPT"]}}}
```

**Antigravity CLI**

```json
{"mcpServers":{"skyuse":{"command":"PYTHON","args":["-I","-B","-X","utf8","SCRIPT"],"enabledTools":["skyuse_status","skyuse_windows","skyuse_start","skyuse_inspect","skyuse_observe","skyuse_run","skyuse_stop"]}}}
```

**GitHub Copilot CLI**

```json
{"mcpServers":{"skyuse":{"type":"local","command":"PYTHON","args":["-I","-B","-X","utf8","SCRIPT"],"tools":["skyuse_status","skyuse_windows","skyuse_start","skyuse_inspect","skyuse_observe","skyuse_run","skyuse_stop"]}}}
```

**OpenCode v2**

```json
{"mcp":{"servers":{"skyuse":{"type":"local","command":["PYTHON","-I","-B","-X","utf8","SCRIPT"]}}}}
```

</details>

## Check the connection

Restart the client or reload its MCP settings. In a new conversation, ask **“Call `skyuse_status` with no arguments. Report the version and available capabilities. Do not start a session.”** Check that the server is `skyuse`. An inactive decision service is fine for direct control. Use `skyuse update --check` to [check the installation version](updates.md).

The two explicit allowlists include status, window discovery, session start, inspection, observation, input and stop. Other clients can discover additional installed tools. Linux Wayland supports observation only. The [server](../scripts/skytools.py) keeps the same session and input checks across clients. Give the client a specific goal and scope. Review tool permissions and keep preview crops small. A host may transmit tool results to its own model. [Permissions and stopping](getting-started.md#delegate-a-task)

## Optional model setup

**Local decisions.** Start your own image-capable Chat Completions server. From the extracted SkyUse package, replace `MODEL_ID` and the port, then run the following in PowerShell. On macOS or Linux use `sh setup.sh` in place of `.\setup.cmd`.

```powershell
.\setup.cmd model --protocol openai --url http://127.0.0.1:8000/v1 --name MODEL_ID
.\setup.cmd check
```

The first command saves your connection. The second uses synthetic examples. Open a new SkyUse session after changing the connection. [Model protocols and limits](getting-started.md#optional-models)

**Gemini planner.** This is a separate, optional [companion](freefall-coverage.md) workflow. Pick an accessible text-output [Gemini model](https://aistudio.google.com/docs/models) with image input. Set [`GEMINI_API_KEY`](https://aistudio.google.com/docs/api-key) in your terminal environment. Keep keys out of MCP configuration and chat. Replace `MODEL_ID` with the model ID alone. The following diagnostic sends a small text request to the selected provider. Charges may apply.

```sh
skyuse freefall doctor --ping --ping-spec gemini:MODEL_ID
```

Read the ping line for that exact ID. If it fails, check model availability, key scope and quota. A text response verifies only text access. For a first visual dry run on macOS or Windows, show only synthetic test content. **The following command sends screen images to the planner** while suppressing real input.

```sh
skyuse freefall run --dry-run --provider gemini:MODEL_ID --decider local --text "Describe this test window"
```

[Separate speech and decision options](provider-issues.md) · [Planner account limits](account-issues.md)

## Coverage

For [#163](https://github.com/walidboulanouar/freefall/issues/163), the five JSON layouts were checked against SkyUse 4.1.0 using synthetic Windows, macOS and Linux paths. No third-party client version was launched or certified. The [installed stdio test](../test/ci_compatibility.py) covers SkyUse’s side. This guide provides local connections only. A hosted HTTP service and an [MCP Registry listing](https://modelcontextprotocol.io/registry/quickstart) remain outside this setup.

For [#423](https://github.com/walidboulanouar/freefall/issues/423), the [ping tests](../vendor/freefall/tests/test_doctor_ping.py) and [Gemini fixtures](../vendor/freefall/tests/test_gemini_providers.py) use simulated replies. The report lacks the model ID and error needed to reproduce a specific account failure.
