# Working on SkyUse

## Before editing

Read [CONTRIBUTING.md](CONTRIBUTING.md) and check the branch, working tree and relevant history. Keep unrelated work intact. Reuse evidence for the same inputs, revision and environment. Repeat a check when a relevant input changes, evidence is missing, a check fails or safety warrants it.

Use synthetic fixtures and isolated profiles by default. Keep the desktop, input devices, microphone, accounts, running models and active sessions untouched unless the task specifically authorizes their use. Retain the permission, stop, freshness and effect checks. Exclude real captures, private paths, credentials, session records, local SDKs, weights and compiled device plans from public files. Distinguish an offline check from a live result.

## When changing the runtime

Check the affected tests with Python 3.13. Inspect the packaged Core and Studio payloads as well as the checkout. Include new runtime files in the relevant installer, npm file list and managed manifest. For Freefall changes follow [the snapshot guide](docs/upstream.md). Preserve existing installation ownership and user data. Check the installed launcher and receipt when an update is in scope.

## When a maintainer requests a release

1. Compare the version in `package.json` with the latest stable tag, all launchers, manifests, the preview and the Linux helper. Keep historical experiment versions intact. Update the English and German READMEs, installation and review guides, Pages copy and metadata, agent reading lists, release notes and the paper with its matching sources. Regenerate indexes with `python -I -B tools/check_docs.py --write`.
2. Run `tools/check_export.py`, `tools/check_docs.py --check`, `tools/check_release_links.py` and the affected offline checks. Compile the manuscript, inspect the PDF and validate the TeX bundle. Review the actual tracked export. Use the existing [release procedure](docs/updates.md#preparing-an-official-release) for the exact tested commit.
3. Keep working downloads available while the new build is pending. Verify provenance and package contents before tagging. Check the draft against the full asset list and SHA256SUMS. Publish only for an authorized release. Verify public assets and registry metadata before advertising them.
4. Update versioned downloads and run `python -I -B tools/check_release_links.py --published`. Check the deployed Pages content, both README variants, generated indexes and the current release from the installed launcher. Record the release commit and any later documentation commit separately. Avoid repeating a submission whose outcome is unknown.
