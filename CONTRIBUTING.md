# Contributing to SkyUse

A clear reproduction, a documentation fix or a review is a useful first contribution. [Pick a small task](docs/roadmap.md) or start with a problem you can reproduce.

**Report suspected vulnerabilities [privately](https://github.com/adrianweidig/sky_use/security/advisories/new).** Keep personal details, real desktop captures, recordings, keys, private service addresses and raw logs out of public issues and pull requests. Use sample data.

## Find related work

1. Search [issues](https://github.com/adrianweidig/sky_use/issues?q=is%3Aissue) and [pull requests](https://github.com/adrianweidig/sky_use/pulls?q=is%3Apr) by component and symptom, such as `Wayland picker`. Check closed work too.
2. If a fix is in progress, share a failing example or test the proposed change. For a different approach, explain what it adds. A short comment outlining your scope helps others coordinate.
3. For a new problem, use the [bug or feature form](https://github.com/adrianweidig/sky_use/issues/new/choose). For a small correction, you can go straight to a pull request.

## Make a first change

Fork the repository, create a branch and keep the change focused. From the repository root, try this offline example with Python 3.13.

```sh
python -I -B test/test_choice_benchmark.py
```

The [test](test/test_choice_benchmark.py) uses simulated choices and needs no packages, model or desktop. For your change, run the relevant checks and describe what you observed. Use a disposable test window for UI work. A dry run can still capture images or call a provider.

Preserve permission checks, focus checks and manual stops. For changes under `vendor/freefall`, follow the [snapshot guide](docs/upstream.md). Open a pull request from your branch to `main` and include the [review details](.github/pull_request_template.md).

## Help review

Choose an [open change](https://github.com/adrianweidig/sky_use/pulls), check the diff and report a specific result, missing test or overlap. Mention your platform and what you could not verify. Anyone can offer feedback. Repository owners manage access separately.

<details>
<summary>Related Freefall discussions and proposals</summary>

| Discussion | Proposed changes |
| --- | --- |
| [Contributor roadmap #165](https://github.com/walidboulanouar/freefall/issues/165) and [keeping it current #2206](https://github.com/walidboulanouar/freefall/issues/2206) | [Refresh the roadmap](https://github.com/walidboulanouar/freefall/pull/2207) and [separate published results](https://github.com/walidboulanouar/freefall/pull/2219) |
| [First contributions #2525](https://github.com/walidboulanouar/freefall/issues/2525) | [A first-change guide](https://github.com/walidboulanouar/freefall/pull/2647) |
| [Duplicate work #1565](https://github.com/walidboulanouar/freefall/issues/1565) | [Search for existing work](https://github.com/walidboulanouar/freefall/pull/2973) |
| [Issue forms #1112](https://github.com/walidboulanouar/freefall/issues/1112) | [Bug and feature forms](https://github.com/walidboulanouar/freefall/pull/1114) and [an alternative layout](https://github.com/walidboulanouar/freefall/pull/1481) |
| [Pull request template #309](https://github.com/walidboulanouar/freefall/issues/309) | [Related work and test results](https://github.com/walidboulanouar/freefall/pull/720) |
| [Review capacity #2279](https://github.com/walidboulanouar/freefall/issues/2279) | Volunteers can help by checking one change on their platform. |

</details>
