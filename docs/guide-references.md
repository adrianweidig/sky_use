# Give Guide a local reference

Guide can quote a short passage from a text or Markdown file when you ask a related question. Each document is off until you approve the destination. Use a copy that is safe to show to the selected planner. Screen sharing and the planner's normal answer handling still apply.

## Try it with a synthetic note

Save a UTF-8 file named `algebra.md` containing the line `An eigenvalue tells how a linear map scales its eigenvector.` Use a planner you have already configured. These examples use your default configuration.

```sh
skyuse freefall references add algebra.md
skyuse freefall references list
skyuse freefall references recipient
```

The first command prints a file ID. The last displays the planner, its network origin and a destination fingerprint. Review that recipient. Substitute both values in the next commands.

```sh
skyuse freefall references enable FILE_ID --share-with FINGERPRINT
skyuse freefall run --guide --text "What is an eigenvalue? Cite your source."
skyuse freefall references disable FILE_ID
skyuse freefall references remove FILE_ID
```

To select one specific model instead, pass the same `--provider vllm:your-model` **before** the `recipient` and `enable` commands and on the `run` command. The service must already be running. `--config PATH` chooses an explicit TOML configuration. Guide cannot be combined with `--live`.

## What goes where

- Adding a file creates a private local snapshot, up to 256 KiB. It records the file name without the source path. Later source edits are ignored. To update a reference remove the snapshot and add a new one.
- The library takes up to 32 regular text files in the companion data directory under `guide-library`. The default parent is `~/.freefall`. Removing a snapshot leaves the original alone.
- For a direct owner question in Guide, local matching selects up to three passages of at most 300 characters each. Matching uses normalized terms and pairs of Chinese characters. The planner receives only matching passages with file names and line numbers, marked as untrusted data. A model can still misquote a source, so verify important claims against the file.
- No matches, no reference payload. A different model, changed URL or configured fallback disables sharing. One supported destination is required. Choose `vllm`, `ollama`, `lmstudio`, `openai-compatible`, `openai`, `anthropic` or `gemini` with a concrete model name. A local proxy may itself forward requests.
- References stay out of Drive, Background, dry-run, Live, MCP requests, saved routines, replays, queued tasks and browser automation. Guide reference turns do not supply tools. The private excerpt is excluded from logged prompt context and later Guide history. The model's answer may itself quote material in the UI or in normal answer logs. Disabling a file affects future questions, never copies already sent.
- This is independent of [SkyUse Memory](memory.md). Files and passages are never synchronized to Hindsight by this feature.

The [offline regression suite](../vendor/freefall/tests/test_skyuse_guide_library.py) covers multi-language matching, recipient changes, session isolation, scope, snapshot limits, log exclusion and removal. This implements the text-file scope of [Freefall issue 2987](https://github.com/walidboulanouar/freefall/issues/2987). Management currently uses the CLI.
