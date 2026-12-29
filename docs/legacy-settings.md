# SkydiveLocal compatibility review

The installed scripts/skytools.py declares SkyUse 4.0.0. bootstrap.py recognises
SkydiveLocal as a legacy installation. Against tag v4.0.0
(b0bb167e7814d4d011d4f560cfe2e7fc999c2161), Git blob comparisons after CRLF
normalisation matched 82 scripts, 391 vendor files and 16 benchmark files.
The comparison selected .py, .swift, .rs, .json and .md under scripts, vendor,
benchmarks and catalog. One catalog file differed and 331 tag paths were absent.
This is a subset comparison. Companion contents and the virtual environment
were not authenticated. No OpenAI Skydive exchange format was established.

## Static evidence

Cached rea-agents 7.1.0, single CLI invocation, no target execution.

    rea inspect-artifact "$env:LOCALAPPDATA/SkydiveLocal/scripts/features.dll" --detail complete

Provider rea-artifact-graph reported PE arm64.
Evidence ID ev_7d1e4f2a5924d58ec27f81aaa0627ff1fc75495ecc88312afb1a550f5e7c1da5
SHA256 6b1f353c7c425d88871576332e36a744e6162df136c0d60963a8fc2dda13f425
also matched Get-FileHash. The legacy skydive_pipeline/motion.py expects
skyuse_vision_abi() == 1. The check was not executed. Architecture alone
does not establish ABI compatibility. Raw evidence contains local paths and
is excluded from this repository.

## Offline use

With scripts on the Python import path, pass an already decoded plain mapping.

    from skyuse_legacy_settings import preview_settings
    preview = preview_settings({"max_steps": 8, "live": {}})
    assert preview == {"max_steps": 8}

Only min_confidence, min_margin, min_visual_confidence, delta_threshold,
settle_timeout_s and max_steps are projected. Their bounds match both versions
of skydive_pipeline/config.py. The adapter rejects coercion and reports invalid
field names without values. No defaults, file access, activation or automatic
migration. Review any threshold changes before applying them.

Run python -I -B test/test_legacy_settings.py from the project root.
Two tests passed. A separate synthetic YAML smoke check validated all six
outputs against SkyUse 4.7.3 Settings field annotations with Pydantic TypeAdapter.
No live integration was exercised.
