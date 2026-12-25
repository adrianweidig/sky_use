# SkyUse security and privacy review

**25 December 2026 · 4.1 release series.** This is a maintainer review of specific controls and published dependency advisories. It covers the shipped SkyUse tree. The local all-PR integration branch is separate. This report does not certify third-party services, the operating system, the user's account or every possible desktop action.

## Advisory status

| Check | Result | Limits |
| --- | --- | --- |
| Python | OSV-Scanner 2.8.1 matched one advisory in 62 pinned entries, Pillow 13.0.0. | The input combines the selected pipeline, companion, speech and platform pins. Resolution of the Windows-only wheel set was incomplete on a separate host. The reported count uses `--no-resolve` and excludes unlisted transitive packages. |
| Rust | OSV-Scanner matched no known advisory for the 140 packages in the [client lock file](../vendor/freefall/clients/Cargo.lock) after migrating the Linux D-Bus client to zbus 6. | A lock-file result describes the advisory database on the scan date. It does not cover OS libraries. |
| Settings | The [core requirements](../requirements-core.txt) require pydantic-settings 2.14.2 or newer. The [pipeline](../requirements-pipeline.txt) pins 2.16.4. | Existing environments should update their dependencies. [Advisory GHSA-4xgf-cpjx-pc3j](https://github.com/advisories/GHSA-4xgf-cpjx-pc3j) |
| Public reporting | GitHub private vulnerability reporting is enabled for SkyUse. | Use the [private reporting route](../SECURITY.md). |

**Open dependency risk.** [Pillow GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) concerns integer arithmetic in ImageMath. At the review date no patched release was available for that pin. The SkyUse scripts and bundled Freefall application source have no direct ImageMath calls. This reduces exposure to the reported operation. It does not establish safety for unrelated code using the same interpreter. Keep the advisory visible until an updated dependency is available, then recheck the resolved environment. The issue register leaves [Freefall #2860](https://github.com/walidboulanouar/freefall/issues/2860) partial.

The D-Bus migration also removes earlier informational notices for the zvariant family from this lock. See [RUSTSEC-2026-0370](https://rustsec.org/advisories/RUSTSEC-2026-0370.html), [0371](https://rustsec.org/advisories/RUSTSEC-2026-0371.html) and [0372](https://rustsec.org/advisories/RUSTSEC-2026-0372.html).

## What the regression checks protect

| Boundary | Enforced behavior | Evidence |
| --- | --- | --- |
| Shared desktop | One controller. Each additional reader has its own token. Losing focus or the selected target stops affected commands. Reader sessions cannot grant themselves input. | [Access](../test/test_session_access.py) · [focus and repeated input](../vendor/freefall/tests/test_skyuse_focus_replay.py) |
| Actions | A parser rejection remains a denial. Local policy still applies with an external decider. Remote predictions do not extend the user's grant. | [Gate](../vendor/freefall/src/freefall/safety/gate.py) · [Windows regression](../vendor/freefall/tests/test_safety_tasks_capture.py) |
| Observations | The client can explicitly request a bounded preview. Read-only sessions are still sensitive because they can see window content. Protect their tokens. | [Sessions](sessions.md) · [client privacy](client-privacy-issues.md) |
| Remote control | Pairing is optional and expires. A single paired device can suggest a limited draft. The local user decides whether to accept it. | [Phone scope](phone-link.md) · [transport checks](../test/test_phone_link.py) |
| Memory | SQLite and its journal files stay outside releases. Hindsight sync has a separate local bank. Memory contains preferences and evidence, never authority to approve actions. | [Memory controls](memory.md) · [storage checks](../test/test_memory.py) |
| Packaging | The export check rejects device databases, credentials by file name, private-key headers, private clipboard references and missing third-party notices. | [Export checks](../tools/check_export.py) · [long-line fixture](../test/test_export.py) |
| Updates | GitHub provenance must match the release repository, workflow, branch and source digest. The Windows updater checks ZIP paths, digest and version and waits for active readers and controllers. | [Updater tests](../test/test_managed_update.py) · [release gate](../tools/release_check.py) |

## Reproducing the review

From a checkout, use Python 3.13 for the portable checks. They use synthetic inputs. The GitHub workflow runs in isolated profiles. A direct scan of the current user's desktop is unnecessary.

```sh
python -I -B tools/check_export.py
python -I -B -m unittest discover -s test -p test_export.py
python -I -B -m unittest discover -s test -p test_managed_update.py
python -I -B -m unittest discover -s test -p test_release_check.py
gitleaks git . --log-opts=main --redact=100
osv-scanner scan source --no-resolve -L vendor/freefall/clients/Cargo.lock
```

Gitleaks 8.30.1 reported 15 generic-key candidates in the ten public commits through 4.0. Each was an exact SHA-256 match to the referenced vendor file in that same commit. The first 4.1 change (commit `599359fda`) added eight candidates. Six were verified SHA-256 digests and two were copies of the same upstream diagnostic-test canary, in a fixture and the replayable patch. Check new hits individually. No rule is suppressed for a whole directory. A pass cannot detect every secret. The release archives are also checked separately for machine-specific files and paths. The working directory and the complete pull-request history never enter the release archive.

Signed provenance establishes the builder and commit that produced an artifact. It does not measure code quality, completeness or safety. Review requested tool permissions, the active window and external model settings before granting a live session. [Local privacy and upstream license choices](../LICENSES.md) also apply to redistributed builds.
