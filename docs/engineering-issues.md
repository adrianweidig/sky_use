# Engineering evidence for the Freefall import

The [interactive register](https://adrianweidig.github.io/sky_use/freefall.html) connects the original reports to the SkyUse files and checks. The snapshot belongs to 25 December 2026. A report stays open or closed on GitHub independently of the SkyUse result.

## How to read the register

| Evidence | Meaning |
| --- | --- |
| Tested | The specific behavior in the note has a focused passing check. A fixture, headless run or mocked provider covers only its own inputs. |
| Partial | Some part works, or one implementation is verified while another remains open. See the limitation in the note. |
| Review | A relevant implementation or test exists. Evidence for the target configuration is pending. |
| Documented | Instructions, contribution guidance or an operational setting addresses the request. |
| External | The result depends on another maintainer, a device, provider, account or third-party decision. |

One row can include several clients. Mixed evidence is recorded conservatively. Search terms and issue notes are in English. The controls support English, German, Spanish, French, Italian, Portuguese and Simplified Chinese. Local language-model drafts helped categorize and summarize the reports. Test links and the linked source provide the evidence. A classification alone cannot close an upstream issue.

## Import and release

A local integration branch combines all 2,536 recorded pull-request heads from 2,535 distinct numbers. One pull request had two observed head revisions. The branch was created before the source review. Git reported 482 path conflicts over 36 integrations, including deletion conflicts where another branch later edited a removed file. These totals describe the import order. They do not measure defective pull requests. The [ledger](data/freefall-import.json) records head, merge and tree identifiers without issue bodies, author details or embedded patches.

SkyUse builds from a [pinned Freefall snapshot and a reviewable patch](upstream.md). The complete import remains a separate local research history. Combining every competing implementation produced 13 Python syntax failures and 25 duplicate-definition signals across the inspected application and test files. Those counts apply to the combined tree. The latter are review signals because duplicate declarations can be intentional. The distribution keeps selected changes and regressions, including later ports from [Freefall 37d747d1](https://github.com/walidboulanouar/freefall/commit/37d747d110e1093595deb28cd495682382e15e0a) where noted.

For [#1673](https://github.com/walidboulanouar/freefall/issues/1673), `make ci-types` now returns the type checker's exit status. The Linux compatibility job installs just the six hash-locked checker packages in a disposable environment. It checks the source against the Python packages installed by SkyUse. To repeat locally, run `python -I -B tools/check_freefall_types.py /path/to/companion-venv/bin/python`. Pass `--wheel-dir DIRECTORY` to use cached wheels offline.

Mypy 2.4.1 checked 148 Python source files on Linux ARM64. The configuration targets Python 3.11 and permits unavailable imports. It does not check every unannotated function body. During this work the checker caught a call to a missing HTTP pool method. A separate loopback test now sends two decisions over one real connection and verifies the second request carries no cookies, credentials or frame bytes.

Run these checks in the SkyUse tree.

```sh
python -I -B tools/freefall_coverage.py
python -I -B tools/freefall_history.py
python -I -B tools/check_docs.py --check
```

The public checks validate row identity, evidence paths, status values, the merge ledger and local links. Only a checkout with the complete integration objects can run `python -I -B tools/freefall_history.py --source .` to validate the actual parent and tree hashes. A hosted checkout contains the public release history only.

## Release and support cases

| Freefall issue | SkyUse result |
| --- | --- |
| [#162](https://github.com/walidboulanouar/freefall/issues/162) | [Dated provider costs](costs.md) include a reproducible one-hour example. |
| [#268](https://github.com/walidboulanouar/freefall/issues/268) | [Private disclosure](../SECURITY.md) is enabled for SkyUse. |
| [#460](https://github.com/walidboulanouar/freefall/issues/460) | [Parser refusals](../vendor/freefall/src/freefall/safety/gate.py) remain denials. Both Windows and platform-independent rule fixtures were checked on Windows ARM64. |
| [#1029](https://github.com/walidboulanouar/freefall/issues/1029) | The [original license](../vendor/freefall/LICENSE) and [third-party notices](../LICENSES.md) retain the original contributors. |
| [#1086](https://github.com/walidboulanouar/freefall/issues/1086), [#1102](https://github.com/walidboulanouar/freefall/issues/1102), [#1132](https://github.com/walidboulanouar/freefall/issues/1132) | The [documentation check](../tools/check_docs.py) compares the sitemap, documentation index, llms.txt and relative links. |
| [#1090](https://github.com/walidboulanouar/freefall/issues/1090) | The [export check](../tools/check_export.py) uses bounded searches and a fixture with an 800,000-byte unbroken value. |
| [#1775](https://github.com/walidboulanouar/freefall/issues/1775), [#1776](https://github.com/walidboulanouar/freefall/issues/1776) | [Release checks and verified updates](updates.md) bind the artifact to the source commit. |
| [#2709](https://github.com/walidboulanouar/freefall/issues/2709) | Badges link to SkyUse builds and releases. An upstream project's external ranking belongs to that project. |
| [#2860](https://github.com/walidboulanouar/freefall/issues/2860) | The [security review](security-review.md) records the unresolved Pillow advisory and the affected operation. |

The [feature comparison](freefall-coverage.md), [platform matrix](platforms.md), [contribution guide](../CONTRIBUTING.md) and [current roadmap](roadmap.md) document remaining work.
