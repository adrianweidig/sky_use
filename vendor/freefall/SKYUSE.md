# Freefall source in SkyUse

[Freefall](https://github.com/walidboulanouar/freefall/tree/23c2f77a6c980ef8a0a006e224c8325723bce5bb) 0.3.2, © 2026 Freefall contributors, is redistributed under the accompanying [MIT license](LICENSE). SkyUse is an independent integration. The [upstream README](README.md) and release workflow definitions here describe the upstream project. The upstream update command checks or downloads Freefall releases. Use the [SkyUse installer](../../docs/getting-started.md) to update SkyUse.

The snapshot includes all application, client, protocol, test, build and benchmark sources. Only text fixtures required by the upstream tests are needed from the website and CI definitions. The original sponsor artwork, marketing images, site deployment metadata, ownership files and unrelated repository workflows are not part of the installed runtime.

The local README omits upstream promotional artwork and sponsorship links. Sixteen optional recordings in `tests/fixtures/voice/` and `tests/fixtures/voice-bench/` are excluded from source and binary releases. Only the dependent tests skip when those directories are empty. The audio benchmark needs recordings with the original fixture names and appropriate permissions. See [third-party notices](../../LICENSES.md) for the voice and Dexter licensing notes.

SkyUse adds a local decider adapter, selection, transport restrictions, disclosure text and fail-closed checks for that adapter. The SkyUse-only launchers, local index, Studio, input bridge, single-window controller and MCP transport live outside this tree in [scripts](../../scripts). The release keeps [an allowlist of runtime files](skyuse-runtime.json). The original test harness and CI fixtures are source material and never run during installation.

From the SkyUse root, verify with `python benchmarks/freefall_manifest.py --upstream PATH_TO_PINNED_CHECKOUT`. The output lists omitted and modified upstream paths. See the [feature matrix](../../docs/freefall-coverage.md) for supported modes and validation boundaries.

For the optional SkyUse background command, the Windows client can narrow private capture and UI Automation to one HWND, PID and process creation time. This path accepts accessibility actions only. The local bridge checks the observed element table again before dispatch. Ordinary Freefall sessions retain their original scope. The pinned Windows client forwards a new pending capture after a bounded interval even when no further command arrives. The acquisition timestamp stays attached to the original frame. SkyUse's optional local flow uses the same pinned client for observation and checked button presses. The Windows draft and common file dialog adapters live outside this tree.

Both Windows capture clients try a D3D11 WARP device only if hardware device creation reports `DXGI_ERROR_UNSUPPORTED`. The chosen window, access checks and Windows Graphics Capture requirements are unchanged.

The Windows test fixture opts into the same per-monitor DPI handling as the capture client. This keeps resize assertions in physical pixels at fractional display scaling.

On Unix, a control socket path of 104 bytes or more moves to a short, owner-only directory in /tmp. The server, MCP and brain_ctl share this rule. Task data stays in the user profile. The launcher distinguishes socket errors from occupied ports and watches the parent pipe without holding Python's buffered stdin lock at shutdown.

The v0.3.2 maintenance release is the reproducible baseline. SkyUse retains changes from the previous [development snapshot](https://github.com/walidboulanouar/freefall/tree/3e3ff81aa4eb66c88b6e5cfe7e66a194e7bd8209) and the existing integration. The release and that snapshot branched at [88520b2](https://github.com/walidboulanouar/freefall/commit/88520b21c6afdb85ad616d3486ca6cf988a40eeb). The local patch preserves per-field focus checks and also requires confirmation when an unnamed payment target already has a high risk score.
