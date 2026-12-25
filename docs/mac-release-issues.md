# SkyUse 4.1.1 on macOS

**Build verification.** The [compatibility workflow](../.github/workflows/compatibility.yml) targets `macos-26` on Apple silicon and `macos-26-intel` on Intel. [GitHub runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) identify the architectures. See [hosted results for each revision](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) for the architecture checks and test logs. Both the system and Python must report the expected architecture. The [CI check](../test/ci_compatibility.py) installs a fresh archive, builds `SkyUse.app` and runs Swift tests. Physical screen capture, permission prompts, typing and microphone use require separate device checks.

## Install the menu bar app

Use macOS 14 or later with Python 3.13, Swift 6, Apple Command Line Tools and Rust/Cargo for the same architecture. See the [platform requirements](getting-started.md#platforms). Choose a published [SkyUse release](https://github.com/adrianweidig/sky_use/releases/latest) and [verify the archive](distribution.md#check-before-opening). For 4.1.1, run the following from the folder containing the verified installer.

```sh
python3.13 ./SkyUse-4.1.1.pyz install --with-freefall
skyuse="$HOME/Library/Application Support/SkyUse/skyuse"
"$skyuse" app build
"$skyuse" app status
```

Status prints the architecture, bundle path and whether the build matches the current sources. Start it with `"$skyuse" app open`. After an [update](updates.md), rerun `app build`. A rebuilt app may need fresh macOS permissions.

**Intel prerequisite.** The [companion installer](../scripts/skyuse_companion.py) permits source builds on macOS. The [pinned dependency](../vendor/freefall/pyproject.toml) `cryptography==51.0.1` lists only ARM64 [macOS wheels on PyPI](https://pypi.org/project/cryptography/51.0.1/#files). On Intel, prepare the compiler, headers, Rust and a separate OpenSSL installation using the [version-specific build instructions](https://cryptography.io/en/51.0.1/installation/#building-cryptography-on-macos). Keep the dependency pin.

## Original reports

| Freefall issue | Scope in SkyUse |
|---|---|
| [#1238](https://github.com/walidboulanouar/freefall/issues/1238), [#1876](https://github.com/walidboulanouar/freefall/issues/1876), [#2670](https://github.com/walidboulanouar/freefall/issues/2670), [#2691](https://github.com/walidboulanouar/freefall/issues/2691) | The local build targets the Mac running setup. There is no prebuilt SkyUse Intel DMG in this path. Intel installation and live input remain separate validation steps. |
| [#941](https://github.com/walidboulanouar/freefall/issues/941) | The source build above addresses missing Intel wheels. The reported older machine and toolchain were not reproduced. |
| [#386](https://github.com/walidboulanouar/freefall/issues/386) | [DrawLayer](../vendor/freefall/app/Sources/FreefallClient/UI/DrawLayer.swift) uses an explicit [ViewState type alias](../vendor/freefall/app/Sources/FreefallClient/UI/ViewState.swift) to avoid the missing SwiftUI macro. The [source lint](../vendor/freefall/Makefile) guards against reintroducing bare `@State`. The reported SDK still needs verification. |
| [#776](https://github.com/walidboulanouar/freefall/issues/776) | The installer above bypasses the need for a Freefall Homebrew tap. SkyUse cannot restore a third-party repository. |
| [#883](https://github.com/walidboulanouar/freefall/issues/883) | The [builder](../scripts/skyuse_mac_app.py) uses a local ad hoc signature and verifies it. Apple Developer ID signing and notarization remain outside this build. Keep Gatekeeper enabled and review [Apple’s guidance](https://support.apple.com/en-us/102445). |
| [#349](https://github.com/walidboulanouar/freefall/issues/349), [#2331](https://github.com/walidboulanouar/freefall/issues/2331) | The download and launch reports lack reproducible steps. Record the release, CPU architecture, failed step and redacted error text. |
| [#1617](https://github.com/walidboulanouar/freefall/issues/1617), [#2611](https://github.com/walidboulanouar/freefall/issues/2611) | Both descriptions are empty. Include the affected component and expected behavior. For display issues, add the window and display scaling. |
| [#1528](https://github.com/walidboulanouar/freefall/issues/1528) | [Local model checks](provider-issues.md) help select a vision planner. SkyUse ships no pretrained desktop planner. The broader requests for training and faster Mac execution remain open. |
