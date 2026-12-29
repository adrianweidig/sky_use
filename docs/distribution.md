# SkyUse downloads

Use the [SkyUse 4.7.3 release](https://github.com/adrianweidig/sky_use/releases/tag/v4.7.3). SkyUse is an independent program with a bundled copy of [Freefall](freefall-coverage.md). For the standalone upstream application, use the [Freefall releases](https://github.com/walidboulanouar/freefall/releases).

| File | Purpose |
|---|---|
| [SkyUse-Setup-4.7.3.exe](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Setup-4.7.3.exe) | [Windows setup](windows-setup.md) with the full Studio payload. Can install a private Python runtime after approval. No Windows publisher signature. |
| [SkyUse-Core-4.7.3.pyz](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Core-4.7.3.pyz) | Local CLI and MCP server for agents. Install with Python 3.13 and the `install` argument. No Studio, Tk or voice libraries. |
| [SkyUse-4.7.3.mcpb](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.mcpb) | Launcher for a local SkyUse installation. Requires Node.js 18 or later. [MCP Registry record](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.7.3). |
| [SkyUse-4.7.3.pyz](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.pyz) | Graphical installer and command-line setup for this user. Requires Python. |
| [SkyUse-Codex-preview.zip](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Codex-preview.zip) | Optional [desktop preview](codex-preview.md) for a separate Codex test profile. The preview and Core now carry the same version. Use the regular MCP connection for the full tool set. |
| [SkyUse-4.7.3.zip](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.zip) | Source export with setup scripts, tests and documentation. |
| [skyuse-4.7.3.tgz](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/skyuse-4.7.3.tgz) | Optional npm launcher for Node 18 or later. Install the local tarball with `npm install --ignore-scripts ./skyuse-4.7.3.tgz` and run `npx --no-install skyuse install --with-freefall --shortcut`. |
| [SHA256SUMS](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SHA256SUMS) | Checksums of the listed release assets, including the dependency report, paper and videos. |
| [skyuse-sbom.spdx.json](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/skyuse-sbom.spdx.json) | Source dependency inventory. Runtime packages depend on your platform, Python version and selected options. |

## Choose a profile

The [4.7.3 profiles](core.md) share one installer and local MCP server. The smaller Core archive excludes the graphical interface, voice stack and Freefall. The full archive can install Core, Studio or Voice. A [launcher bundle](mcp-clients.md#claude-code-marketplace-and-mcpb) connects an MCP client to an existing installation. Inspect the [launcher](../plugins/skyuse/launch.cjs) before importing the bundle. The registry metadata describes the bundle and its SHA-256 digest.

## Check before opening

Download your chosen file and `SHA256SUMS` to the same folder. Replace `SkyUse-4.7.3.pyz` below with the exact filename you downloaded. Compare with the SHA-256 digest displayed on GitHub. All values for that file should agree. These checks detect corruption or a mismatch. The installer has no operating-system publisher code signature. Release 4.1 adds a separate GitHub build attestation.

For independent verification, install the [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify) through your normal software channel. In the download directory, run the following command before opening the installer. Replace the filename for the ZIP or npm package. Check that the reported source commit matches the release tag. Stop if verification fails.

```sh
gh attestation verify SkyUse-4.7.3.pyz --repo adrianweidig/sky_use --signer-workflow adrianweidig/sky_use/.github/workflows/compatibility.yml --source-ref refs/heads/main --deny-self-hosted-runners
```

For a known source commit add `--source-digest` followed by its full 40-character Git identifier. [Managed updates](updates.md#managed-windows-installations) require this check as well as a matching SHA-256 digest. The following checksum commands can also detect transfer errors.

Windows PowerShell

```powershell
Get-FileHash .\SkyUse-4.7.3.pyz -Algorithm SHA256
Select-String -Path .\SHA256SUMS -SimpleMatch '  SkyUse-4.7.3.pyz'
```

macOS

```sh
grep '  SkyUse-4.7.3.pyz$' SHA256SUMS | shasum -a 256 -c -
```

Linux

```sh
grep '  SkyUse-4.7.3.pyz$' SHA256SUMS | sha256sum --check -
```

## Run the installer

On Windows, verify and open the EXE. It offers to install a private Python runtime if necessary. See [Windows setup](windows-setup.md) for the options and remaining test limits. Managed installations retain their [existing update method](updates.md).

For the PYZ file use [Python 3.13](https://www.python.org/downloads/) with Tk. Check [platform requirements](getting-started.md#platforms) first. On macOS and Linux, the local vision library builds with Rust and Cargo. On Windows the archive contains prebuilt libraries for ARM64, x64 and x86. Freefall requires 64-bit Python on Windows.

```powershell
py -3.13 .\SkyUse-4.7.3.pyz
```

```sh
python3.13 ./SkyUse-4.7.3.pyz
```

The Python archive validates the embedded file list, unpacks to a temporary directory, runs the same user-scoped setup as the ZIP and removes the temporary files on normal exit. Add `--verify` to check internal consistency without installing. With `install --with-freefall --shortcut` it runs in the terminal. Add `--client codex`, `--client claude` or `--client hermes` to connect a client. GUI users can choose the clients directly. Install each selected client's CLI first.

The first setup downloads Python packages. Selecting local speech installs its runtime. [Speech model weights](freefall-coverage.md) require a separate request. Setup leaves the microphone, model services, window capture and [learning scan](learning.md) off. Use the same distribution channel to update an existing installation. A separately managed Windows integration has its own update path.

## Build from the repository

To reproduce the extra 4.7.3 release files from a matching source ZIP, run these three commands in a clean output directory with the source checkout as the working directory.

```sh
python -I -B distribution/build_setup.py --core --source SkyUse-4.7.3.zip SkyUse-Core-4.7.3.pyz
python -I -B distribution/build_mcpb.py --source SkyUse-4.7.3.zip SkyUse-4.7.3.mcpb --metadata server.json
python -I -B distribution/build_codex.py SkyUse-Codex-preview.zip
```

The [official entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.7.3) lists `io.github.adrianweidig/skyuse`. [GitHub verified the 4.7.3 publication](https://github.com/adrianweidig/sky_use/actions/runs/52505029336). The [manual publishing workflow](https://github.com/adrianweidig/sky_use/blob/main/.github/workflows/publish-mcp.yml) checks release status, trusted build attestations and the exact package identity before sending `server.json`. The [MCP Registry terms](https://modelcontextprotocol.io/registry/terms-of-service) apply to the submitted metadata. The [source license](../LICENSE) and [commercial agreement](../COMMERCIAL.md) remain separate.

To build the Windows launcher, first create the full archive. Use Windows with Pillow and the .NET Framework C# compiler for the second command. The compiler can produce different executable bytes across builds. The embedded Python archive must match exactly.

```powershell
python -I -B distribution/build_setup.py --source SkyUse-4.7.3.zip SkyUse-4.7.3.pyz
python -I -B distribution/build_windows.py SkyUse-4.7.3.pyz SkyUse-Setup-4.7.3.exe
```

From the repository root run `python distribution/build_setup.py SkyUse-local.pyz`. It reads `git archive HEAD`, which excludes worktree settings and local caches. Use `--source SkyUse-4.7.3.zip` to build from the exported tree. Only selected bootstrap files and the Freefall runtime manifest are included. The [compatibility workflow](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) checks the installation with temporary client profiles and synthetic app records.

The source inventory uses [Syft 1.58.0](https://github.com/anchore/syft/releases/tag/v1.58.0) over the extracted release ZIP. From the extracted root run `syft scan dir:. --source-name SkyUse --source-version 4.7.3 -o spdx-json`. Source metadata cannot describe every dynamically resolved wheel, operating system library, optional model or hosted service. See the [third-party notices](../LICENSES.md).
