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

## Boundaries and checks

This addresses [#1971](https://github.com/walidboulanouar/freefall/issues/1971) with a narrower interface than [PR #2198](https://github.com/walidboulanouar/freefall/pull/2198). The client and the local brain prove ownership through an anonymous pipe and an authenticated loopback session on a fresh port. There is no shared control endpoint, account setup, automatic connection to an existing server, or fallback to a whole display. The client has a temporary home. It does not write permanent consent. The embedded brain uses local checks with no planner calls or microphone. The MCP host remains a separate recipient.

[Lifecycle tests](../test/test_local_mcp.py) use a synthetic peer in an isolated Linux container, the real Python session and a generated single-colour JPEG. They exercise one dry-run acknowledgment, 25 additional simulated batches, mid-request stop, loss of a peer and expiry. Windows mocks verify launch arguments, one-use ownership, permission limits and cleanup. Rust tests in [the runner](../vendor/freefall/clients/core/src/runner.rs) and [the consent gate](../vendor/freefall/clients/core/src/consent.rs) check that the special grant cannot cover any hosted or unknown recipient. These tests make no real desktop input and do not establish end-to-end app compatibility.
