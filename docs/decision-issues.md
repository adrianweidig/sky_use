# Local decision models in SkyUse

SkyUse consumes a service you select. It never starts a model, discovers arbitrary ports, downloads weights or creates accounts. With the optional Freefall companion installed, select a decision backend separately from the planner. A local checker alone does not keep a hosted planner's inputs on your machine.

In **Studio → Connection → Checks**, **Built-in rules** maps to `local` and **Local decision model** to `skyuse`. If the second choice is disabled, set up Freefall, select a service in your model manager and choose **Check status**. A running server still needs to provide a connection to SkyUse.

| Choose | Use it for | What it receives |
| --- | --- | --- |
| `local` | Offline keyword checks | No network requests |
| `skyuse` | A ready SkyUse or Eclipse connection, including Clef-Flash | Only supported capabilities. A text-only binding cannot verify an image alone |
| `http:http://127.0.0.1:8787/decide` | A classifier implementing the typed JSON contract below | Text, task state and questions |
| `http:Cloudflare/clef-flash` | An explicitly configured System One model with named criteria | Text, task state and categorical questions |
| `http:choice:<model>` or `http:criteria:<model>` | An explicitly named System One implementation | Text and questions using the selected schema |
| `http:laya` or `http:jev:<model>` | A local Jev-compatible System One classifier | Text and native predicate, choice and score questions |
| `gemini-decision` | The optional hosted Gemini Decision 2 adapter | Text and, where requested, images sent to the configured Gemini service |

## Connect your own classifier

One possible dry run with separately configured local services is

```sh
skyuse freefall run --dry-run --provider ollama:your-vision-model --decider http:http://127.0.0.1:8787/decide --text "Describe this form"
```

Replace the example model and port with the ones you actually use. A dry run still captures screen content for the selected planner. Keep credentials, private paths and tokens out of URLs. Use a numeric loopback address and explicit port. Plain `localhost` resolves to `127.0.0.1` in this adapter. An HTTPS certificate must validate for the numeric address.

Each request combines questions about one observation. The server may return them in a different order. Every name must occur exactly once and every type must match.

```json
{
  "text": "Inspect the sample form",
  "state": {"panel": "sample"},
  "questions": [
    {"name": "ready", "type": "predicate", "instructions": "Is it ready?", "options": null, "levels": null},
    {"name": "target", "type": "choice", "instructions": "Pick a label.", "options": ["A", "B"], "levels": null},
    {"name": "risk", "type": "score", "instructions": "Estimate risk.", "options": null, "levels": 5}
  ]
}
```

A valid HTTP 200 response for that example is

```json
{"answers":[
  {"name":"risk","type":"score","score":0.5},
  {"name":"target","type":"choice","choice":"B","probabilities":{"A":0.1,"B":0.9}},
  {"name":"ready","type":"predicate","probability":0.98}
]}
```

Predicates are probabilities from 0 to 1. Choices use the original option strings. Scores range from zero through `levels - 1` and may be fractional. Request and response bodies are limited to 512 KiB each. Send uncompressed UTF-8 JSON. The HTTP adapter does not transmit frames and rejects image-only checks.

## Use a named System One model

In your trusted Freefall user config or an explicit `--config` file, choose the model and the local address together. The example uses the current `criteria` form of SkyUse's categorical questions.

```toml
decider = "http:Cloudflare/clef-flash"
risk_confirm_on_failure = true

[base_urls]
http = "http://127.0.0.1:8101"
```

The endpoint is `/v1/systemone`. A named response must echo the exact `model`. SkyUse's categorical questions use IDs such as `Q0` and `C0`. Predicates use the probability of Yes, scores use the expected zero-based level and choices map back to the original labels. For older servers with `choices` arrays, select `http:choice:Cloudflare/clef-flash`. For Jev-compatible services the `noul` field carries the probability of true.

`FREEFALL_HTTP_BASE_URL` can supply the base instead of TOML. Conflicting addresses are rejected. Only an exact trusted selection authorizes a local HTTP decider for an MCP client. A broad wildcard cannot select a new port. The client never follows redirects or sends API keys, cookies or proxy credentials. A changed binding or revoked grant stops further requests from that adapter. Select a new endpoint in a new session.

For a service managed by Eclipse, prefer `--decider skyuse`. It checks the current connection and capabilities, including whether the selected service accepts image input. The direct HTTP examples are for independent services that do not need credentials.

## Risk checks and failure handling

Set `risk_confirm_on_failure = true` or `FREEFALL_RISK_CONFIRM_ON_FAILURE=1` to require confirmation if the configured risk check fails or returns no usable score. This requirement remains in force with ordinary confirmations disabled. A refusal, timeout or missing confirmation blocks the action. Missing credentials for the selected checker stop strict setup before capture. A configuration discovered in the working directory cannot change this preference.

With the option off, an unavailable generic checker retains the offline safety fallback. Text-only results cannot lower the offline risk floor. The `skyuse` bridge preserves its own stricter failure checks. Mandatory rules, cancellation and existing fast paths remain in force.

## Coverage and limits

- [#1461](https://github.com/walidboulanouar/freefall/issues/1461), [PR 1493](https://github.com/walidboulanouar/freefall/pull/1493) and [PR 1678](https://github.com/walidboulanouar/freefall/pull/1678) informed the typed JSON adapter. [PR 1505](https://github.com/walidboulanouar/freefall/pull/1505) informed the separate System One format. This adapter does not change planner reasoning settings.
- [#1546](https://github.com/walidboulanouar/freefall/issues/1546) is covered by the existing Gemini Decision 2 adapter, its `gemini:gemini-decision-2` alias and explicit redirect refusal. The hosted option requires an existing key. This implementation supplies text and images only.
- [#2323](https://github.com/walidboulanouar/freefall/issues/2323) and [PR 2324](https://github.com/walidboulanouar/freefall/pull/2324) informed required confirmation on checker failure.

The [local transport tests](../vendor/freefall/tests/test_skyuse_http_decider.py), [risk policy tests](../vendor/freefall/tests/test_skyuse_risk_choice.py) and [bridge tests](../test/test_freefall_decider.py) use synthetic evidence and mocked services. A network-disabled Linux ARM64 container tested the wire formats and deadline handling. No live hosted model, real credentials or user desktop were involved. The SkyUse Core import was also checked with Freefall unavailable.
