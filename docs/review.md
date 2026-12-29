# Review SkyUse 4.7.3

[GitHub source](https://github.com/adrianweidig/sky_use/tree/main) · [Raw copy of this guide](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/review.md) · [Security reporting](https://raw.githubusercontent.com/adrianweidig/sky_use/main/SECURITY.md) · [License](https://raw.githubusercontent.com/adrianweidig/sky_use/main/LICENSE)

The source links below open plain files without GitHub HTML. They follow `main`, which changes over time. For a repeatable review, record the commit with `git rev-parse HEAD` and replace `/main/` in each raw URL with that commit.

## Review the new paths

Start with [Windows setup](distribution.md), [pixel-only target selection](../paper/v47/README.md), the [local interoperability matrix](skydive-coverage.md) and [wake detection on CPU and DLA](../paper/v47/acceleration.md). The [privacy review](security-review.md#review-of-the-473-changes) records the limits. For an offline check use the stored [visual](../paper/v47/check.py) and [acceleration](../paper/v47/check_acceleration.py) observations.

## Follow one request

| Boundary | What to check in the source |
|---|---|
| Installation | [Bootstrap](https://raw.githubusercontent.com/adrianweidig/sky_use/main/bootstrap.py) selects the local interpreter and installed files. [Profile contents](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skyuse_profiles.py) show what [Core](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/core.md) leaves out. Core can still capture and control an authorized window. |
| Client → server | The [MCP server](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skytools.py) receives JSON over stdio. Follow `reply` from `tools/list` to the separate `tools/call` branch. The client must enforce the user's instructions. SkyUse sees tool arguments and cannot authenticate the original conversation. |
| Session → input | [Access checks](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/session_access.py) permit multiple readers and one controller. A reader cannot promote itself. Check the returned role after `access=auto`. [Task grants](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/simulation.py) bind specific effects to a target. Screen text and model replies grant no authority. |
| Window → result | [Windows](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/sky.py) and [macOS/X11](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skyportable.py) manage the selected window. The [Rust kernel](https://raw.githubusercontent.com/adrianweidig/sky_use/main/native/src/lib.rs) computes image features. [Wayland](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/wayland.md) allows one portal-selected window for observation only. Verify the resulting app state before retrying uncertain input. |
| Data leaving the window | A client can receive labels from `skyuse_inspect` and pass them to its provider. [Image previews](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/vision_marks.py) through `skyuse_observe` require `preview=true` and an explicit region. Review [model transport](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/transport.py) separately before authorizing a provider. |
| Optional retention | [SQLite memory](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/memory_store.py) starts off. Enabling it can retain notes and verification counts. [Hindsight](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/memory_hindsight.py) can receive data through a separate local service. Check that service's own storage and provider settings. |

**Press Esc to interrupt SkyUse desktop control.** The [Windows input guard](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/stream.cpp) checks `VK_ESCAPE` in `interrupted` and releases held inputs in `abortInput`. The [portable guard](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/portable_input.py) checks Esc in `watch` and `check`. This software stop depends on a responsive process and OS. It cannot undo delivered input. Use `skyuse_stop` to close only your own session. [Session rules](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/sessions.md)

## Trace a question and a click

1. Ask Live “Where is Save?” in one selected window. The [question parser](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/live_questions.py) extracts the label. The [Live tests](https://raw.githubusercontent.com/adrianweidig/sky_use/main/test/test_live_questions.py) check text and speech paths. Run the [two-client exercise](live-evidence.md#a-reader-beside-a-controller) to check a reader beside an existing controller.
2. In a separate, authorized session, request one click and verify its visible effect. The [evidence check](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/goal_evidence.py) and [fixture](https://raw.githubusercontent.com/adrianweidig/sky_use/main/test/test_goal_evidence.py) show why an ambiguous or incomplete scan gives no confirmation.
3. For the [Codex desktop preview](codex-preview.md), inspect the [session limits](https://raw.githubusercontent.com/adrianweidig/sky_use/main/distribution/codex/server/session.cjs) and compare the ten ZIP entries with the [local builder](https://raw.githubusercontent.com/adrianweidig/sky_use/main/distribution/build_codex.py). The regular MCP connection offers a wider tool set.

## Recheck the measurements

From the measured source revision, run these offline checks with Python 3.11 or later. They read archived evidence without driving the desktop.

```sh
python -I -B paper/paired_checks.py --release 4.4.0
python -I -B -S paper/v45/selection.py
python -I -B -S paper/v45/regression.py
python -I -B paper/reproduce.py --check
```

The [paired checker](https://raw.githubusercontent.com/adrianweidig/sky_use/main/paper/paired_checks.py) verifies the [recorded inputs](https://raw.githubusercontent.com/adrianweidig/sky_use/main/paper/data/desktop-4.4.json) against the [checksum list](https://raw.githubusercontent.com/adrianweidig/sky_use/main/paper/data.sha256). Inspect the [test panel](https://raw.githubusercontent.com/adrianweidig/sky_use/main/test/desktop_panel.py) and [SkyUse driver](https://raw.githubusercontent.com/adrianweidig/sky_use/main/test/desktop_sk.py) for how the observations were collected. The [new label policy](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/label_choice.py) has its own [4.5.0 evidence](../paper/v45/README.md). The click comparison still refers to 4.4.0. The [reproduction script](https://raw.githubusercontent.com/adrianweidig/sky_use/main/paper/reproduce.py) checks the published analysis.

Each measurement adds the click call to the following state read. On one Windows 11 ARM64 host, **SkyUse MCP 4.4.0** took less time in **14 of 14 pairs** against **Codex Windows Computer Use** (`@oai/sky` 26.1218.51550). The medians were **153.0 ms** and **288.6 ms** respectively. That is a 47.0% reduction, with a Codex/SkyUse ratio of 1.89. The app confirmed 32/32 events, including four text entries excluded from the click comparison. Setup and agent deliberation were excluded. Two blocks reused the same seven controls. Order and machine load may affect the result. Neither Anthropic Computer Use nor OpenAI Skydive participated.

For a separate local check, [`skyuse benchmark`](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/self-benchmark.md) measures [server startup and tool discovery](https://raw.githubusercontent.com/adrianweidig/sky_use/main/scripts/skydive_pipeline/self_benchmark.py) without desktop actions. The [decision-model comparison](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/decision-benchmark.md) addresses a different question.

## What remains unverified

[Session tests](https://raw.githubusercontent.com/adrianweidig/sky_use/main/test/test_session_access.py) and [grant tests](https://raw.githubusercontent.com/adrianweidig/sky_use/main/test/test_simulation.py) exercise specific rules. Passing them cannot establish safety for every app, driver or provider. The [dated maintainer review](https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/security-review.md) covers an earlier release and selected later features. This guide is a maintainer review. An independent audit remains open. [Report a suspected vulnerability privately](https://github.com/adrianweidig/sky_use/security/advisories/new) with synthetic data.
