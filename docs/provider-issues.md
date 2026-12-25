# Provider support and limits

These notes cover the optional [Freefall integration](freefall-coverage.md). Links in the first column open the original reports. The linked tests use local fixtures, simulated HTTP responses or stub processes. They cannot establish account access, live latency, model quality or a provider’s privacy guarantees.

## Connect a model

Studio’s local model dialog and `skyuse freefall local-model` offer Ollama, LM Studio, vLLM, oMLX and OpenAI-compatible servers. Start the server separately. For a keyless loopback server, replace `MODEL_ID` with a model that accepts images.

```sh
skyuse freefall local-model --url http://127.0.0.1:8000/v1 --list
skyuse freefall local-model --url http://127.0.0.1:8000/v1 --model MODEL_ID --save local.toml
```

Listing requests the catalog. An explicit ID skips discovery. Saving requires both a text check and a synthetic image check. The new profile starts in dry-run mode. [Local checks](../vendor/freefall/tests/test_local_model.py) · [Studio tests](../test/test_studio_local_model.py)

For an authenticated Chat Completions gateway, use a trusted TOML file and set `OPENAI_COMPATIBLE_API_KEY` in the process environment if needed. Replace the sample host and model. A remote planner can receive screen images.

```toml
provider = "openai-compatible:MODEL_ID"
decider = "local"
stt = "off"

[base_urls]
openai-compatible = "https://gateway.example.invalid/v1"
```

With only test material visible, run `skyuse freefall run --config FILE --dry-run --text "Describe the test window"`. Dry run suppresses input. The planner still receives the screen. [Configuration](../vendor/freefall/src/freefall/config.py) · [Request format](../vendor/freefall/src/freefall/providers/openai_compatible.py)

| Report | Behavior and limits | Evidence |
|---|---|---|
| [#1202](https://github.com/walidboulanouar/freefall/issues/1202), [#2759](https://github.com/walidboulanouar/freefall/issues/2759) | oMLX and custom loopback URLs are supported. Screen tasks require a compatible vision model. | [Adapters](../vendor/freefall/tests/test_providers.py) |
| [#2067](https://github.com/walidboulanouar/freefall/issues/2067), [#2616](https://github.com/walidboulanouar/freefall/issues/2616), [#2874](https://github.com/walidboulanouar/freefall/issues/2874), [#2911](https://github.com/walidboulanouar/freefall/issues/2911) | Separate profiles can name gateways and models. Studio’s local picker accepts keyless loopback connections. Other wire formats need their own adapter. | [Endpoint checks](../test/test_studio_local_model.py) |
| [#1276](https://github.com/walidboulanouar/freefall/issues/1276) | Ollama uses its own optional `OLLAMA_API_KEY` for authenticated gateways. | [Key isolation](../vendor/freefall/tests/test_ollama_api_key_1276.py) |
| [#1220](https://github.com/walidboulanouar/freefall/issues/1220) | With a local planner, unnamed checks stay local and unnamed hosted speech is disabled. Review explicit destinations. A local proxy may itself forward data. | [Local routing](../vendor/freefall/tests/test_local_planner_keeps_jobs_local_1220.py) |
| [#1806](https://github.com/walidboulanouar/freefall/issues/1806) | The first-run picker skips the text-only Gemma 3 270M and 1B variants. [Ollama catalog](https://ollama.com/library/gemma3) | [Selection](../vendor/freefall/tests/test_skyuse_model_port.py) |
| [#1286](https://github.com/walidboulanouar/freefall/issues/1286) | `--decider singvl` accepts up to four ordered frames. Start the [SingVL HTTP server](https://huggingface.co/inclusionAI/SingVL_S1_4B#http-api) separately. The default route is `http://127.0.0.1:8173/v1/systemone`. | [Decision payloads](../vendor/freefall/tests/test_singvl_decider.py) |

## Selection and diagnostics

| Report | Behavior and limits | Evidence |
|---|---|---|
| [#113](https://github.com/walidboulanouar/freefall/issues/113), [#1838](https://github.com/walidboulanouar/freefall/issues/1838) | `skyuse freefall doctor` flags a missing selected server, unusable catalog or unlisted Ollama model. Connect timeout is 0.5 seconds and read timeout is five seconds. Large Windows catalogs and IPv6 delays still need device tests. | [Selected server](../vendor/freefall/tests/test_doctor_selected_local.py) · [Timeouts](../vendor/freefall/tests/test_skyuse_model_port.py) |
| [#2712](https://github.com/walidboulanouar/freefall/issues/2712) | A refused loopback connection prompts the user to start the local model server. | [Connection errors](../vendor/freefall/tests/test_model_blip_retry.py) |
| [#1492](https://github.com/walidboulanouar/freefall/issues/1492) | A model lookup failure reports the requested ID and setting. The screenshot-only report lacks a reproducible endpoint and model. | [404 guidance](../vendor/freefall/tests/test_app_provider.py) |
| [#1727](https://github.com/walidboulanouar/freefall/issues/1727) | `claude:` and `anthropic:` count as one service when resolving the configured model against the app default. | [Precedence](../vendor/freefall/tests/test_app_provider.py) |
| [#2760](https://github.com/walidboulanouar/freefall/issues/2760) | `--brain` attaches to the selected server. Its `provider` setting controls planning. Use `--expect-provider` to reject mismatches before capture. | [Native checks](native-issues.md) |
| [#1679](https://github.com/walidboulanouar/freefall/issues/1679) | The lag report lacks a model, device and timing trace. No speedup is established for that case. | [Simulation limits](../vendor/freefall/tests/test_bench_speed.py) |
| [#2311](https://github.com/walidboulanouar/freefall/issues/2311) | The doctor test closes its temporary timing log. This change affects the fixture. | [Data folder](../vendor/freefall/tests/test_doctor_data_folder.py) |

## Streaming and privacy

| Report | Behavior and limits | Evidence |
|---|---|---|
| [#980](https://github.com/walidboulanouar/freefall/issues/980) | Proxy changes apply to new remote requests. Existing streams finish on the previous pool. Loopback traffic bypasses proxies. | [HTTP pools](../vendor/freefall/tests/test_http_client_loops.py) |
| [#1060](https://github.com/walidboulanouar/freefall/issues/1060) | A recognized Ollama tool-parser error can retry once before the turn emits a command. This retry never replays input. | [Retry boundaries](../vendor/freefall/tests/test_unreadable_reply_retry.py) |
| [#2798](https://github.com/walidboulanouar/freefall/issues/2798) | Vercel and compatible streams close the response on error or explicit close while preserving the pooled client. | [Stream cleanup](../vendor/freefall/tests/test_providers_plus.py) |
| [#2895](https://github.com/walidboulanouar/freefall/issues/2895) | Reasoning without content gets a distinct diagnostic. **Windows `--private` can share several windows and tabs of one process.** Use a separate process containing only intended material. Single-tab isolation remains unavailable. | [Empty plans](../vendor/freefall/tests/test_empty_plan.py) · [Windows binding](../vendor/freefall/clients/windows/src/winlist.rs) |

## Hosted services

| Report | Behavior and limits | Evidence |
|---|---|---|
| [#169](https://github.com/walidboulanouar/freefall/issues/169) | `llmtr:MODEL` uses `LLMTR_API_KEY` and requires streaming Chat Completions. | [Gateway requests](../vendor/freefall/tests/test_providers.py) |
| [#420](https://github.com/walidboulanouar/freefall/issues/420) | `0g:MODEL` uses `ZG_API_KEY` and requests `private` routing by default. Tests check the outgoing header. | [Trust modes](../vendor/freefall/tests/test_zerog.py) |
| [#825](https://github.com/walidboulanouar/freefall/issues/825) | `ark:MODEL` uses `ARK_API_KEY` for planning, `structured:ark:MODEL` decisions or push-to-talk transcription. | [Ark fixtures](../vendor/freefall/tests/test_providers.py) · [Mac profiles](mac-issues.md) |
| [#2125](https://github.com/walidboulanouar/freefall/issues/2125) | `azure:DEPLOYMENT` needs `FREEFALL_AZURE_BASE_URL` and `AZURE_OPENAI_API_KEY`. Optional `--stt azure:SPEECH_DEPLOYMENT` uses the same resource. | [Azure routing](../vendor/freefall/tests/test_openai_adapters.py) · [Profile selection](../vendor/freefall/tests/test_skyuse_azure.py) |
| [#2251](https://github.com/walidboulanouar/freefall/issues/2251) | Gemini Computer Use preserves pixel scroll distances within axis bounds. Only normalized magnitudes need rescaling. | [Scroll units](../vendor/freefall/tests/test_gemini_providers.py) |
| [#2900](https://github.com/walidboulanouar/freefall/issues/2900) | `serve --gemini-only` explicitly selects Gemini speech and decisions. It requires a Gemini planner, its key and no fallback. | [Opt-in](../vendor/freefall/tests/test_gemini_only_fallbacks.py) |
| [#2899](https://github.com/walidboulanouar/freefall/issues/2899) | `opencode-go:MODEL` uses `OPENCODE_API_KEY` and a stable session header for each adapter instance. [OpenCode Go](https://opencode.ai/docs/console/go/) | [Session headers](../vendor/freefall/tests/test_providers.py) |

**Antigravity ([#1902](https://github.com/walidboulanouar/freefall/issues/1902)).** Use Antigravity as an MCP host. Print the [SkyUse MCP configuration](getting-started.md#connect-your-client) and add its local `command` and `args` under `mcpServers`. Review enabled tools in `/mcp`. [Google’s MCP instructions](https://antigravity.google/docs/mcp/?tab=cli) describe this setup. SkyUse provides no subscription planner or login bridge. Google’s [headless mode](https://antigravity.google/docs/cli/headless/) can execute tools according to local policy. This is a documented integration route. No Antigravity session was tested.
