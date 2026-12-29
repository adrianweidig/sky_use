# Measure the local SkyUse MCP server

For GPU detection and synthetic image tests, use [the separate graphics
benchmark](graphics.md) with `skyuse benchmark --graphics`. That option
does not start an MCP server.

Run this command on the computer where you [installed SkyUse](getting-started.md). SkyUse Core is enough.

```sh
skyuse benchmark
```

The check starts a separate local server and asks which tools it offers. It never calls a tool. It needs no agent, model, network connection or API credit. It opens no windows, captures no screen and sends no desktop input.

## Read the result

- **Process start through initialize** measures one launch of the installed Python interpreter and MCP server through the first decoded handshake reply. The operating system may already have files in memory. Treat this single observation as a startup sample.
- **Warm tools/list** measures 50 sequential requests to that same server after five discarded warmups. Each interval starts just before writing a prepared request to standard input and ends after reading and decoding the complete JSON reply. The median is the midpoint. The p95 is the 48th shortest of 50 times.

SkyUse checks the server identity, installed version, protocol, reply IDs, tool names and input schemas. The tool catalog must stay unchanged. These checks happen outside the timed request intervals. An invalid reply or a run that exceeds the 15-second deadline produces an error without a partial score.

These times describe MCP discovery. They cannot predict how long it takes to find a button, click it or verify an application change. The [Windows click and follow-up read](../paper/README.md) measured a separate task.

## Compare two runs of your own

Choose a new local filename. Keep the computer, power mode and background workload as similar as possible.

```sh
skyuse benchmark --json > skyuse-before.json
skyuse benchmark --compare skyuse-before.json
```

The differences are the current times minus the earlier times in milliseconds. A negative value means the current time was shorter. A single difference can reflect normal variation.

Use the plain `--json` output as your baseline. It includes individual timings in nanoseconds, summary times in milliseconds and a fingerprint of the tool catalog. It omits paths and tool descriptions. SkyUse recalculates the summaries and checks that the method, protocol, platform, sample count and catalog match. A release change is allowed if the workload still matches. Use your own trusted file because the report cannot prove which machine produced it.

For a different sample count, pass the same `--samples` value from 20 to 200 to both commands. Add `--json` to the comparison command for a machine-readable result.
