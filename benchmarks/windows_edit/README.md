# Win32 EDIT delivery checks

These two SkyUse 4.1.0 checks distinguish a text edit that reaches a Windows control after a delay from messages that remain in its queue.

## Run offline

Use native Windows, Python 3.11+, Git, a Rust MSVC toolchain with the Windows SDK and the locked crates already cached. The local clone must include commit [`93169402c31e2edf342be7260bd767c59bd2841b`](https://github.com/adrianweidig/sky_use/commit/93169402c31e2edf342be7260bd767c59bd2841b). A source ZIP alone is insufficient. From the repository root, run

```powershell
python -I -B -X utf8 benchmarks/windows_edit/run.py
```

The runner exports the pinned sources into a fresh directory under `%TEMP%` outside the checkout. It checks the SHA-256 digests of the Windows CRLF export of [`input.rs`](https://github.com/adrianweidig/sky_use/blob/93169402c31e2edf342be7260bd767c59bd2841b/vendor/freefall/clients/windows/src/win/input.rs#L209), [`edit.rs`](https://github.com/adrianweidig/sky_use/blob/93169402c31e2edf342be7260bd767c59bd2841b/vendor/freefall/clients/windows/src/win/edit.rs#L100) and `Cargo.lock`. Only the temporary copy of `input.rs` gains a test module for [probe.rs](probe.rs). Cargo runs both tests serially with `--frozen`. The temporary sources and build output are removed on exit.

## Expected result

Both probes passed on Windows ARM64 with Rust 1.100.1. Each posts three characters once to its own hidden Unicode multiline EDIT. The tuple records UTF-16 length, selection start and selection end.

| Dispatch | Expected result | ARM64 reference run |
|---|---|---|
| Delayed by at least 350 ms | The verifier confirms the selection replacement. `(4, 1, 3)` becomes `(5, 4, 4)`. | 358 ms, 23 reads |
| Withheld for the full one-second budget | The verifier returns `input_unverified`. All three queued messages are discarded and the tuple stays `(4, 1, 3)`. | 1,000 ms, 49 reads |

The test independently checks the fixture text. The production verifier reads only numbers. Neither test requests focus, sends global input or inspects other applications. The harness controls dispatch timing, so elapsed times cannot be used to estimate application latency. Discovery, UI Automation, cross-process delivery and completion of real application tasks are outside the scope of these checks.
