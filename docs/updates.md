# Check for SkyUse updates

Run the [installed launcher](getting-started.md) from the installation you want to check. The same commands work on portable and managed ASUS installations.

```sh
skyuse update --check
skyuse update --check --json
```

The check compares your local SkyUse version with GitHub’s [latest stable SkyUse release](https://github.com/adrianweidig/sky_use/releases/latest). It leaves the installation, models and running sessions untouched. It never downloads or starts an installer.

| `status` | Meaning | Next step |
|---|---|---|
| `available` | GitHub lists a newer stable version. | Review the release notes and [verify the download](distribution.md#check-before-opening). |
| `current` | Both versions have equal precedence. | Keep the installed version. |
| `ahead` | The local version is newer. | Keep the installed version to avoid a downgrade. |
| `error` | The release or installed version could not be verified. | Read the error message. If GitHub is unavailable or rate-limiting requests, try again later. |

For a manual update, use the SkyUse installer from the release you verified. Select the same installation folder, features and clients. If you use the native Mac menu bar app, quit it before updating and run `skyuse app build` afterward.

## What goes over the network

The metadata check makes one anonymous HTTPS request to [GitHub’s latest release endpoint](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) for `adrianweidig/sky_use`. It sends no local version, credentials, screenshots or configuration. Redirects and compressed responses are rejected. The metadata limit is 512 KiB, socket timeout is four seconds and the caller waits up to eight seconds. An outstanding request blocks additional checks in the same process until it finishes.

Only stable published tags with a valid [semantic version](https://semver.org/#spec-item-11) are accepted. A leading `v` is optional. Build metadata does not change precedence. A local pre-release sorts below the final release with the same major, minor and patch numbers.

## Managed Windows installations

The managed Windows installer offers opt-in updates. A portable setup always keeps its own installation method. Use `skyuse update --status --json` to see which installation you have, whether updates are enabled and the result of the last attempt. The [companion and model selection](getting-started.md#optional-models) remain separate.

```powershell
skyuse update --auto on
skyuse update --status
skyuse update --apply
skyuse update --auto off
```

These commands enable automatic checks, read state, request a one-time application and disable automatic checks, respectively. They are separate examples. The default on a new installation is off. Both automatic and one-time application require PowerShell 7 and an installed [GitHub CLI](https://cli.github.com/) with release and attestation access. Use `gh auth status` separately to diagnose account access.

A real MCP tool call or a Studio launch can trigger a hidden worker. Merely listing the tool schemas does not trigger a network check. Checks run at most once per 15 minutes under normal use. When another client controls or reads the desktop the update is deferred and can be retried on use after 30 seconds. Updates do not wake the machine, create scheduled tasks, start models or terminate clients. An idle PC receives its next check on use.

| Result | What to do |
| --- | --- |
| `deferred` or `busy` | Leave the active session alone. A later request can retry. |
| `installed` | A managed SkyUse 4.1 stdio connection switches to the installed code at the next request. Reconnect older clients or refresh a client that caches tool names and schemas. |
| `restart` | Another updater already replaced the files. Check `skyuse_status` on the next request. Reconnect if the client still reports an old version. |
| `error` | Inspect the local error code. Missing provenance, digest or tools stops the automatic installation. Retain the verified installation and check [manual downloads](distribution.md). |

When the installation receipt changes, the stdio host checks the installed entry point against it. One replacement worker handles subsequent calls. The client connection stays open and the original worker never replays requests. An interrupted reply can mean that the action succeeded. Check its effect before retrying. This mechanism covers the managed Codex and Hermes transports. It does not update an open Studio window or restart the app hosting the plugin.

The worker uses a temporary folder, downloads the named stable ZIP with the GitHub CLI, checks its size and SHA-256 digest, and verifies a build attestation against the official repository, workflow, main branch and archive commit. Archive entries must remain inside a single extraction root. Three internal version declarations must agree. The installer then acquires exclusive access, rechecks whether the user disabled updates and preserves the managed profile. A later installation failure can require running the installer again. Keep any application containing unsaved work open until its task finishes.

### When a Windows update reports 9009

If the updater printed `installed` before the shell returned 9009, run `skyuse update --status --json` in a fresh command. Check the installed version and the last result before retrying. This happened when switching between a checkout using LF and a release using CRLF. Windows resumed reading the running batch file at its previous byte offset.

Starting with 4.1.2, the [managed installer](../distribution/managed_files.ps1) keeps the running launcher and its exact recorded hash when only the line endings differ. It checks ownership first. Files with local edits and unrecognized conflicting files remain untouched. The [Windows test](../test/test_managed_launchers.py) checks both directions, including a nonzero exit from the child process.

## Preparing an official release

Start from the [repository instructions](../AGENTS.md). Use the version in `package.json` for current instructions. Keep the date, measured version and scope on older studies. Run `python -I -B tools/check_release_links.py` and `python -I -B tools/check_docs.py --check` before pushing. The version check reads local files only. The optional `--published` check also requires final download links. During the build, point new package instructions at the release list until those exact assets are public.

The [compatibility workflow](../.github/workflows/compatibility.yml) runs a clean install on Windows and Linux plus Apple silicon and Intel macOS. Its provenance job runs only after those checks succeed for a push to main. Before tagging, run `python -I -B tools/release_check.py RUN_ID` in a clean checkout. This read-only check rejects a different head, a failed or skipped job and a build from a different workflow. Verify the downloaded artifacts as described in the [distribution guide](distribution.md#check-before-opening). This is a maintainer release procedure. It does not impose a GitHub organization rule on unrelated forks.

The Windows job builds the executable and checks the embedded resource without starting it. The provenance job independently compares that payload with the Studio archive. Verify all eight files of `skyuse-attested-source` against the source commit, including the installer, both Python archives, source ZIP, npm tarball, MCP bundle, registry metadata and Codex preview. Package the matching [paper](../paper/README.md), source bundle, dependency inventory and demonstration files. Check each release asset against its draft digest. Include all assets except the checksum list itself in `SHA256SUMS`.

Once public, compare the tag target, asset digests and registry bundle with the verified records. Publish the exact download links in both READMEs and the Pages site. Point the registry links in both READMEs, the distribution guide and the MCP client guide at the confirmed version. Rebuild the agent indexes with `python -I -B tools/check_docs.py --write`. They follow the MCP client guide. Run `python -I -B tools/check_release_links.py --published` and verify the actual Pages build against the final documentation commit. Inspect the live language and platform selectors, paper, download links and generated indexes. The tag and the final link update can have different commit IDs.

The site uses `data-preparing="true"` on the main download link while a new build is pending. In that state, offer the release list and use the registry's `latest` link. Remove the attribute when the new files are available. CI then checks for all direct links on each push. The explicit `--published` option also catches a site left in the pending state.

## Machine-readable results for the metadata check

Use `--check --json` for a single JSON object. A completed check exits with `0`, including when a newer version is available. The process exits with `1` on a failed check and `2` for invalid arguments.

The Python entry point `skyuse_update.check_update()` returns the same success object. Supply `current="4.1.0"` to compare an explicit version. Exceptions of type `UpdateError` expose a short `code` and a display-safe message.

| Field | Contract |
|---|---|
| `ok`, `status`, `update_available` | On success, `ok` is true and only `available` sets `update_available` to true. |
| `current`, `version`, `tag`, `release_url` | Installed version, published version, original GitHub tag and the exact SkyUse release page. |
| `assets` | Each uploaded asset has `name`, `size` in bytes, `url` for that tag and `digest` as `sha256:` followed by 64 lowercase hexadecimal digits, or `null` if unavailable. |
| `error` | On failure, `ok` is false, `status` is `error` and this object contains `code` and `message`. |

A consumer should proceed only on `available` and match the expected file name, byte count and SHA-256 digest. If the digest is missing, stop. A checksum verifies the bytes against GitHub’s [release asset metadata](https://docs.github.com/en/rest/releases/assets#get-a-release-asset). It cannot establish the publisher’s identity.
