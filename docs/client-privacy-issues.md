# Who receives a native session?

A local brain can still send frames or text to a remote model. Before sharing, read the **planner**, **safety check** and **speech-to-text** entries. An unexpected address is a reason to decline and review the brain's configuration. A dry run still allows analysis of the selected content.

The [Windows and Linux terminal clients](native-issues.md) support a connection check with synthetic devices and a scripted planner.

```sh
skyuse native --fake
```

With no task, expect `brain verified`, `no screen sent` and `hosted services: none` for the scripted private brain. This checks the launch path. It does not test your model settings or grant permission for subsequent sessions.

## Recipient disclosure

[Issue #2286](https://github.com/walidboulanouar/freefall/issues/2286) and [PR #2320](https://github.com/walidboulanouar/freefall/pull/2320) describe a mismatch when clients infer self-hosted locations from their own environment. The client now advertises `disclosure.endpoints`. A compatible brain reports the effective origins in `session.created.endpoints`, with separate optional `provider`, `decider` and `stt` fields.

| What the brain reports | What to expect in the terminal |
| --- | --- |
| A self-hosted service on a recognized loopback address | The recipient remains local. A hosted model tag can still identify a remote service. |
| A self-hosted service at `https://example.invalid:8443/models` | The vLLM planner in the test fixture appears as `the vLLM server at https://example.invalid:8443 (planner)`. |
| An older server that omits an address, or a malformed origin | The self-hosted recipient is marked `address unverified`. A previous approval cannot silently authorize this unknown address. |

The brain sends only an HTTP(S) scheme, host and optional port for each applicable origin. Credentials, path, query and fragment are excluded. The client validates these fields again and distinguishes recipients by origin. Ports matter. A remote host name can itself be private, so review the disclosure before sharing terminal output. This mechanism relies on an honest server and cannot audit a server's subsequent forwarding.

## Starting a private brain

[Issue #2275](https://github.com/walidboulanouar/freefall/issues/2275), [PR #2376](https://github.com/walidboulanouar/freefall/pull/2376) and [PR #2820](https://github.com/walidboulanouar/freefall/pull/2820) concern the local launch credential. SkyUse's native launcher generates a fresh proof secret per run. It passes the secret to the Rust child through an inherited pipe. Only the handle number and expected local server address are needed in the child environment. The terminal input stream remains available for consent.

The bundled Windows brain launcher and Linux AppRun pass the brain its secret through a dedicated stdin line with `--owner-token-stdin`. A malformed line stops startup. The existing challenge and response still bind the client to the brain before a task or frame. The older `FREEFALL_OWNER_TOKEN` environment option remains for compatibility with legacy launchers and does not provide the same protection. This change limits accidental disclosure through process arguments and initial environments. A compromised process or administrator is outside this guarantee.

## Focused evidence

- The [Python disclosure tests](../vendor/freefall/tests/test_skyuse_client_privacy.py) cover role-specific addresses, origin sanitization and old clients. The [owner pipe tests](../vendor/freefall/tests/test_skyuse_owner_pipe.py) and [AppRun tests](../vendor/freefall/tests/test_linux_appimage_signals.py) cover malformed input, child lifetime and signal handling on isolated Linux ARM64.
- The [SkyUse launcher tests](../test/test_native_client.py) exercised synthetic child pipes on Linux and Windows ARM64. Rust tests exercised protocol compatibility, disclosure, consent and synthetic owner handoff. No real credentials were used.
- Two Windows ARM64 runs paired the Python launcher with the built Rust binary, synthetic devices, a private loopback instance and no task. Both reported `brain verified` and `no screen sent`. One used the scripted planner. The second showed only `https://example.invalid:8443` for the fixture's remote planner. Neither run sent data to a model.

For input restrictions, see [Windows background actions](windows-issues.md#guarding-background-input). For a single app and a trusted MCP host, see [private local MCP](local-mcp.md).
