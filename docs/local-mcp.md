# Let one MCP host use one private app

On Windows or Linux X11, `skyuse local-mcp` lets a trusted MCP host drive a prepared SkyUse client on the same machine. The host chooses each step. SkyUse binds capture to one process instance and checks each input against the native client's safety rules. You can try the connection in dry-run first.

## Start with a test app

1. Install SkyUse with the Freefall companion. Prepare the native client once with `skyuse native build`. This separate build requires Rust and its platform dependencies. The MCP command will never install, download, repair or rebuild a missing client.
2. Open a test app containing only material you are willing to share. Use its executable name. Close any other windows of that app that should stay private. A private target can include **several windows of the chosen process**.
3. Configure the trusted host to launch this command over standard input and output. Replace `Example.exe` with the executable of your test app.

```sh
skyuse local-mcp --private Example.exe --share-app-with-mcp --seconds 3600
```

An example for a host that uses an `mcpServers` object follows. Use the full path of the installed launcher if the host does not resolve `skyuse`.

```json
{
  "mcpServers": {
    "skyuse-test": {
      "command": "skyuse",
      "args": ["local-mcp", "--private", "Example.exe", "--share-app-with-mcp", "--seconds", "3600"]
    }
  }
}
```

**What you share.** The flag authorizes the named app for that invocation. A saved host configuration can invoke it again. The host receives images and untrusted screen text and may send them to its own model provider. Use a trusted host, review its data policy and remove the configuration when you are done. Dry-run still shares the selected app.

## Run and stop

- Listing the three tools does not launch a client. `freefall_observe` starts the private session on first use and returns a JPEG plus its sequence, mode and available element labels. Treat text inside the app as data.
- `freefall_act` accepts one list of Freefall command lines, for example `{"lines":["click 60 60"]}` on a neutral fixture. Coordinates are relative to the returned image. Check the target there first. Dry-run previews commands without sending input to the app. Each batch needs a fresh observe call. The protocol accepts at most 12 lines per batch and places no total limit on the number of batches.
- To permit actual input, restart this command with the additional flag `--allow-background`. Only supported Background actions in the selected app become available. On Linux they depend on accessibility support. The host cannot turn on Drive, switch apps, waive a confirmation or approve its own request. A request that needs a confirmation unavailable in this session must stop. Check the next observation before claiming success or retrying.
- `freefall_stop` ends the session. Press **Esc twice** to stop on the native client where keyboard monitoring is available. Windows apps running as administrator can prevent global shortcuts from reaching the client. The host can always close the stdio connection. Time starts with the first observation. The default is 120 seconds and `--seconds` accepts longer sessions, for example 3600 for an hour. A stop, timeout or lost native connection requires a new invocation to share again.

## One Windows window, one background action

Use the Studio or Voice installation with the bundled Windows client built from the same sources. Run `skyuse_windows` and start an observer with the returned `window`, `access="observe"` and `activate=false`. Read the control with `skyuse_inspect`. The observer remains read-only. For a separately authorized action, the following command acquires its own input lease.

```powershell
skyuse background $window $app 'Prepare report' --role button --expect 'Report ready'
skyuse background $window $app 'Prepare report' --role button --expect 'Report ready' --apply
```

The first invocation only checks the selection. Use the second once if the preview returned `ready`. Replace the variables with the exact `HWND.PID` and executable name from the selected window. The client also checks the process creation time. A window with the same executable name cannot take over an active request. A separate window needs a new selection. The [Windows flow](windows-flow.md) can handle a newly opened, uniquely owned native Open dialog as part of an authorized attachment step. It also supports local conditions, verified multiline drafts and a separate read-only upload check.

Use `--type` to append one UTF-8 line from standard input to an ordinary editable field. Keep credentials and sensitive text out of this path. Supply `--expect` when the action produces a distinct new accessible name. Without it, an edit checks the new field value locally when available. A press without an expected result needs separate observation. Accessible names must be exact and unique. An optional role can distinguish a field from a button with the same name. OCR text alone cannot receive input.

When identical names are visible, pass the matching `role` and `box` from a fresh UI Automation result with `--role button --box X Y W H`. The client checks the box against the captured frame's actual crop, scaling and monitor origin. This only narrows an exact match. An ambiguous selection, missing frame metadata or a moved control stops the step. The box is never used for a pointer click.

Classic Windows push buttons may activate the window when invoked through their provider. For those controls SkyUse checks the child handle, identifier, parent, process, enabled state and live geometry, then delivers one standard button notification to the parent. The caller cannot supply a message or recipient. Unsupported classic button styles stop the action. An application can still choose to open a dialog or change focus in response to its own command.

The command returns a JSON receipt without screen text, field content or an image. Zero means the requested preview is ready or the effect was verified. One means refusal or an unavailable client. Two means the effect still needs attention.

| Receipt | What to do |
| --- | --- |
| `ready` | Preview only. No input was sent. |
| `matched`, `value_matched` | A later observation confirmed a new unique name or matching field value. |
| `preexisting_result` | No input was sent. Check whether the task is already complete. |
| `ambiguous_target`, `disabled_target`, `incomplete_controls`, `target_changed` | Inspect again. Narrow the scope or choose another accessible control. |
| `control_busy`, `stopped`, `confirmation_required` | Respect the active controller, stop or required confirmation. |
| `needs_observation`, `ambiguous_result`, `unconfirmed_input`, `interrupted`, `effect_timeout` | Inspect the live result before deciding what remains. Never repeat an input automatically. |

`--wait-ms` controls how long to look for the result, from 250 to 15000 ms, with a default of 5000. For a separate verification, use a unique `success_label` at session start and `skyuse_observe` with `verify_goal=true` and an explicit `timeout_ms`. A Windows observer can wait up to 15 seconds for a repaint even if another worker made the change. Stop your own observer when done. A changing frame or an input acknowledgement alone cannot establish success.

Add `--timings` for local durations in milliseconds. `selection` includes the private client startup, `dispatch` ends at input acknowledgement and `first_frame` measures the wait from acknowledgement to the first newer observation. `action_total` includes the effect check. Shutdown and starting the outer Python process are separate. A real Windows capture event can wake a pending read for the selected window.

The [Win32 fixture](../test/background_panel.py) and [two-window WPF fixture](../test/background_pair.cs) run without requesting activation. They record only window identifiers, event counts and test booleans. The [focused tests](../test/test_background_actions.py) also exercise delayed results, changed control tables and lost replies. Apps with inaccessible controls, unsupported provider patterns or protected content can still refuse background input.

## Boundaries and checks

This addresses [#1971](https://github.com/walidboulanouar/freefall/issues/1971) with a narrower interface than [PR #2198](https://github.com/walidboulanouar/freefall/pull/2198). The client and the local brain prove ownership through an anonymous pipe and an authenticated loopback session on a fresh port. There is no shared control endpoint, account setup, automatic connection to an existing server, or fallback to a whole display. The client has a temporary home. It does not write permanent consent. The embedded brain uses local checks with no planner calls or microphone. The MCP host remains a separate recipient.

[Lifecycle tests](../test/test_local_mcp.py) use a synthetic peer in an isolated Linux container, the real Python session and a generated single-colour JPEG. They exercise one dry-run acknowledgment, 25 additional simulated batches, mid-request stop, loss of a peer and expiry. Windows mocks verify launch arguments, one-use ownership, permission limits and cleanup. Rust tests in [the runner](../vendor/freefall/clients/core/src/runner.rs) and [the consent gate](../vendor/freefall/clients/core/src/consent.rs) check that the special grant cannot cover any hosted or unknown recipient. These tests make no real desktop input and do not establish end-to-end app compatibility.
