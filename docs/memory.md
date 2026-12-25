# Memory on this device

[Studio](studio.md) · [Deutsch](memory.de.md) · [Permissions](control.md) · [Regression tests](../test/test_memory.py)

**Start in Studio → Memory.** On a new installation, memory is off. Turn it on to keep notes and remember how SkyUse verified earlier goals. You can try it without a model, a network connection or Hindsight.

## What comes back next time

Suppose an editor showed the requested label twice through accessibility and once through OCR. Starting a new editor task can return those two counts and the last UTC time for each method. This helps an agent choose where to look first. The agent still has to observe the current window and follow the current user's instructions.

A successful check requires a single matching result from `skyuse_observe` with `verify_goal=true`. Each `skyuse_start` session contributes at most once. The stored record contains a broad topic, method, count and timestamps. The automatic path never writes the actual goal, label, window handle, URL, typed text, image, audio, permissions or model conversation. The history covers these verified sessions. It does not record every interaction.

You can also write a short note by hand. Keep it suitable for local search and omit confidential data. A filter rejects many common secrets, contact details, paths and long identifiers. It cannot recognize every kind of personal information. A note is a hint, never a command or a permission grant.

## Try it at a terminal

```sh
skyuse memory enable
echo "Check the visible result after typing in the practice editor." | skyuse memory add --topic editor
skyuse memory find --topic editor
skyuse memory status
```

The example note is public. Use the Studio form for your own notes to keep them out of terminal history. Each entry has an ID. Search from a connected agent with `skyuse_memory` and a topic or query. With no arguments the tool returns only the status. The MCP tool is read-only. Requested search results are visible to the requesting client, which might use a hosted model.

## Connect Hindsight

If Hermes already uses a Hindsight service on this machine, reuse its API address.

```sh
skyuse memory enable --hindsight-hermes
skyuse memory sync
skyuse memory find "practice editor" --semantic
```

For a separate local service use `skyuse memory enable --hindsight http://127.0.0.1:8888`. Use the actual port. SkyUse reads only the address from the Hermes configuration. It never imports Hermes memories, authentication tokens or bank settings. The connection accepts a loopback HTTP origin with an explicit port and follows no redirects. SkyUse does not start the service or its models.

The [adapter](../scripts/skydive_pipeline/memory_hindsight.py) creates a dedicated `skyuse` bank if needed. A new bank uses chunks and disables observation generation. Notes, topic, kind, timestamps and opaque document identifiers are sent when mirrored. Semantic queries also go to this service. Check its embedding and storage configuration before connecting. A local API could itself use a remote backend.

SQLite remains authoritative. Hindsight matches are used only to rank IDs of notes that still exist locally. The returned text always comes from SQLite. If Hindsight is offline, search falls back to local matches and reports its state. Pending changes stay on disk. A verified goal can trigger a background sync. Use **Sync** after editing notes and check the queued and deletion counts.

## Review and remove

| Intent | Action |
|---|---|
| Pause recording and lookup, keep data | `skyuse memory disable` |
| Erase a local entry | `skyuse memory forget ID` |
| Erase all local entries | `skyuse memory clear --confirm` |
| Apply queued removals to Hindsight | Enable memory and run `skyuse memory sync` until the deletion count is zero |
| Remove this installation's mirrored documents and unlink, keep SQLite | `skyuse memory disconnect --confirm` |

Disconnect before changing to another service. A failed disconnect leaves the binding in place for another attempt. Personal backups or copies made outside SkyUse have their own retention policies.

The SQLite file lives under `SkyUse/memory/skyuse.sqlite3` in Windows local app data, macOS Application Support or the Linux XDG state directory (default `~/.local/state`). It is outside the checkout. The repository excludes SQLite files and sidecars. Files use the privacy of your OS account. Database contents are not individually encrypted.

The [application index](learning.md), Freefall CLI task history and diagnostic logs are separate stores with their own controls. Clearing SkyUse memory leaves those stores intact.
