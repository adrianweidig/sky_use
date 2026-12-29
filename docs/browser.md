# A private browser task in SkyUse

Use this opt-in Freefall companion feature for a test page you own. It gives the local planner the labels of visible controls in **one temporary Chromium tab**. It supports `press #N`, `focus #N` and single-line `type #N "text"` on ordinary text fields. It is off by default.

### Optional Windows label reader

The separate Windows pipeline can connect to an explicitly configured local Chromium endpoint and exact page URL for label hints. It binds to the document it opened. Reloading the same URL or opening a second copy invalidates the lookup. The reader filters out hidden, obscured, disabled and credential-shaped controls. Its results contain labels and roles only. Windows resolves the actual control separately. Use the [isolated browser check](../test/browser_e2e.py) with `--reader-python` to test the installed reader dependencies alongside the companion.

## Start with a dry run

1. Have your own test harness create a fresh, **signed-out** Chromium profile in the system temporary directory. Name the directory `skyuse-browser-` followed by 32 random lowercase hexadecimal characters. Use a user-only directory, no extensions, no passwords, no sync, no account and no other pages. Keep the debugging interface on IPv4 loopback only. The harness must use Chromium's ephemeral debugging port and supply the resulting port and the target ID of the page it created. SkyUse launches no browser, selects no tab and scans no ports.
2. Open your own local fixture in that tab. Prepare a separate UTF-8 TOML file outside the repository. Supply a working local planner, your exact profile path, browser application name, numerical port, uppercase 32-digit hexadecimal tab ID, canonical origin and a short expiry in Unix seconds. The example is deliberately expired. Use a value such as the current Unix time plus 600 seconds. The maximum lease and maximum age of the Chromium port file are both one hour.
3. Start the native Windows or Linux client with your private app and this explicit file. The terminal client uses an authenticated local session. Approve only the intended data recipients. After starting, switch to the chosen page yourself. The first read allows up to five seconds to give it focus.

```toml
provider = "ollama:your-local-model"
decider = "local"
stt = "off"

[browser_lane]
profile = "/tmp/skyuse-browser-0123456789abcdef0123456789abcdef"
port = 56789
target_id = "1234567890ABCDEF1234567890ABCDEF"
target_app = "FixtureBrowser"
origin = "http://127.0.0.1:8082"
expires_at = 0
allow_input = false
```

```sh
skyuse native --config browser-test.toml --private FixtureBrowser --mode dry-run --text "Which visible control opens the next step?"
```

On Windows use the real temporary directory and a TOML literal path with single quotes. `target_app` must match the private application reported by the native client. Enter only the tab ID, never a browser-level WebSocket URL or token. If you have no such test harness, use the regular [Studio workflow](studio.md) without a browser grant.

For an authorized action, first review the dry run. Set `allow_input = true` in the dedicated file, keep confirmations on and start a fresh private session with `--mode background`. The tab must still be visible and focused. An owner app with its own Drive consent UI can use Drive too. The grant never turns on Drive. Scripted planners can only simulate the task.

```sh
skyuse native --config browser-test.toml --private FixtureBrowser --mode background --text "Press the Next button once. Tell me which control appears."
```

Stop using the client's usual stop control. Close the temporary browser and discard the temporary profile and grant yourself after the test. SkyUse does not manage or delete them.

## Boundaries

- Only an explicitly selected config file can enable access. The ordinary working-directory settings and environment cannot grant it. `freefall run`, replayed or external tasks, Live, app routines, MCP tool calls and browser control through a generic control session are unavailable here.
- SkyUse checks the supplied port against the numeric first line of the profile's `DevToolsActivePort` file. It rejects a replaced marker, symlinks, an expired grant, a changed model binding or an unverified owner. It contacts only the supplied page endpoint on `127.0.0.1`. No target list, proxy, redirects, cookies, browser-session tokens, keychain or stored profile data are requested. Control of the local test harness and its files remains a trust boundary.
- The allowed origin is one exact `http://127.0.0.1:PORT`, `https://127.0.0.1:PORT` or canonical HTTPS origin of a site you control. No URL paths, query strings, wildcards or credentials. An origin covers all paths on that origin. The grant cannot restrict network requests or side effects made by the site's own JavaScript. Use a disposable fixture and test data.
- The native private client still sends its normal app frames to the **local** brain for session timing and safety. Keep personal windows out of that app. The browser planner receives untrusted page labels without screenshots, field values, URLs or browser titles. The decision backend receives no images. The chosen services must be local and trusted. Labels and task text can themselves contain private data. Do not enter secrets.
- The lane targets top-level page controls through a fixed function in an isolated CDP world. It skips credential-shaped fields and controls with no safe label. It checks the current node, center hit, box, label, enabled state and foreground before acting. A hidden tab, changed document, lost consent or ambiguous acknowledgement stops input. It never substitutes desktop clicks or global keystrokes. Browsers whose main frame cannot be bound to the exact target ID are unsupported.
- A semantic DOM press is not a hardware gesture. Some components require trusted events, interact inside iframes or use a canvas. A full navigation can destroy the isolated world even on the same origin. Check the effect before issuing a new task. A dispatch acknowledgement proves neither the intended site outcome nor a completed transaction.

## When a page exposes no controls

For canvases, PDFs and remoted windows, use a separate regular SkyUse session and a small authorized region. `skyuse_inspect` can run on-device text recognition without an image reply.

```json
{"session":"<session>","region":[120,80,480,200],"ocr":true,"match":"Export"}
```

Windows uses Windows OCR. Linux and macOS use an installed Tesseract with the selected language pack. On Windows, an ordinary accessibility lookup with `match` and zero results tries OCR once unless `ocr` is explicitly set. Inspect fresh targets before authorized input. The [numbered preview](vision-marks.md) requires its own opt-in and its numbers are visual hints only. The Windows companion also supports [local text rows](windows-issues.md#local-text-recognition) in a separate, explicitly authorized private run. Neither option grants a browser session desktop access.

## Implementation and evidence

[Freefall #135](https://github.com/walidboulanouar/freefall/issues/135), [PR #728](https://github.com/walidboulanouar/freefall/pull/728) and [PR #742](https://github.com/walidboulanouar/freefall/pull/742) informed the [page adapter](../vendor/freefall/src/freefall/act/browser.py). SkyUse keeps browser sessions separate from desktop targeting. [Synthetic transport tests](../vendor/freefall/tests/test_skyuse_browser_lane.py) cover the parser, authenticated-session boundary, safety gate, dry run, refusal, cancellation, target drift and isolated dispatch. A [mock DOM test](../vendor/freefall/tests/test_skyuse_browser_page.py) exercises the actual page function using Node.js. These tests use no real browser, model, public site or desktop.

## Chromium on Windows ARM64

The [opt-in interoperability test](../test/browser_e2e.py) uses a new, empty Chromium profile, one local note and a loopback-only server. A test grants access to that page alone. The fixture checks that the adapter sees four controls, skips a hidden action and a password field, types a Unicode note and saves it exactly once. It checks the resulting text and the ordered input and save events in the page. A different plan fails before starting Chromium.

On 25 December 2026 a single run in Chromium 160.0.8195.19 on Windows ARM64 produced these timings. Times include the SkyUse page adapter and the browser exchange.

| Action | Read controls | Dispatch |
| --- | ---: | ---: |
| Type into Note | 56.43 ms | 34.95 ms |
| Press Save | 4.01 ms | 30.64 ms |

The first read opened the connection. In this experiment a separate local Mistral 5 Nano request selected the actions from a textual description of the four fixture controls. The harness compared its JSON against the two expected actions before running them. That request took 154.3 seconds wall time including scheduling while other local work was queued. The adapter timings exclude model time. This run checks Chromium interoperability, not perception from raw video, account access, arbitrary website coverage or end-to-end agent latency. The owner-session decision and approval path has separate offline tests linked above.

To reproduce the adapter check in an isolated Python environment containing the companion dependencies, install Playwright and its Chromium build. Run the following in the repository root. The default plan is fixed so reproduction does not require a model. Use `--companion PATH_TO_PYTHON` if Playwright uses a separate environment.

```sh
python -m pip install playwright
python -m playwright install chromium
python test/browser_e2e.py
```
