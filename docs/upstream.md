# Updating the optional Freefall source

SkyUse ships a reviewed [Freefall snapshot](../vendor/freefall/SKYUSE.md). A normal installation uses the checked-in files. Only maintainers need this workflow. Use Python 3.11 or newer and Git, from the SkyUse repository root.

| File | Purpose |
| --- | --- |
| [pin.json](../tools/freefall/pin.json) | Exact upstream commit, excluded paths, local changes and SHA-256 digests |
| [skyuse.patch](../tools/freefall/skyuse.patch) | Reproducible unified diff of SkyUse changes against that commit |
| [skyuse-runtime.json](../vendor/freefall/skyuse-runtime.json) | File allowlist and hashes for the optional installation |
| [freefall_upstream.py](../tools/freefall_upstream.py) | Import rules and commands |

## Verify

```sh
python tools/freefall_upstream.py check
python tools/freefall_upstream.py check --source ../freefall
```

The first command verifies the local snapshot offline. The second also reads the pinned Git object from a local Freefall clone, regenerates the canonical patch and replays it in a temporary directory. A bare repository works. The tool ignores changes to the clone's working files. Use `--source .` when the required commits already exist in your SkyUse repository.

For an explicit network check, replace `--source ../freefall` with `--fetch`. This gets only the required commit IDs from [Freefall](https://github.com/walidboulanouar/freefall) into a temporary bare repository. There is no branch tracking or scheduled update.

## Keep a local fix

Edit the relevant text files in `vendor/freefall/` and review all changes there, including new files. Run the following in a quiet working tree.

```sh
python tools/freefall_upstream.py record --dry-run --source ../freefall
python tools/freefall_upstream.py record --source ../freefall
python tools/freefall_upstream.py check --source ../freefall
```

`record` refreshes the patch, pin and runtime list together. It includes **all** eligible edits under the snapshot. Review the diff before committing these files together. Avoid hand-editing generated metadata.

## Advance the pinned revision

Choose a reviewed 40-character upstream commit ID. The source must contain both the current and proposed commits. Substitute the placeholders below before running the commands.

```sh
python tools/freefall_upstream.py plan --revision FULL_COMMIT_ID --source ../freefall
python tools/freefall_upstream.py apply --revision FULL_COMMIT_ID --expect SNAPSHOT_SHA256 --source ../freefall
python tools/freefall_upstream.py check --source ../freefall
```

1. Read the upstream diff and the plan's path list. Check changes to dependencies, data recipients, privacy controls, build files and licenses.
2. Use the plan's `snapshot_sha256` for `--expect`. Apply repeats the plan and verifies the digest before publishing any file.
3. Review the resulting diff, including the license and [coverage](freefall-coverage.md) links. Run `python test/test_freefall_upstream.py` and the affected runtime and platform tests. Rebuild the installer before shipping.

On overlap the importer performs a three-way merge using the previous Git blob, the SkyUse version and the proposed Git blob. A conflict stops the import before writing. Put a reviewed full replacement in a separate folder at its path relative to `vendor/freefall/`, for example `../resolved/src/freefall/cli.py`. Add `--resolved ../resolved` to **both** plan and apply, then use the new digest.

The importer checks paths, modes, case collisions, the license and approved asset hashes. The pin records omitted material such as release artwork and audio fixtures. New binary resources or changed licenses require explicit policy review. The importer executes no upstream scripts and leaves the Git index untouched. It stages replacements in a temporary folder, rechecks destinations and rolls back ordinary write failures. A power loss can interrupt a multi-file update. Recover from the existing Git revision and recheck before release.
