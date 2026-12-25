# Learn local application names

Run `skyuse learn scan` once to opt in. SkyUse reads application registrations on this computer and builds a local search index. This operation uses no model, screen capture, document search or activity history. Repeat it after installing, moving or removing software.

## Find and open an app

For a quick start, enter or [dictate](studio.md#dictate-a-task-without-sharing-the-screen) `Open my editor` in Studio's window mode before selecting a window. **Start** opens the local search. It never automatically scans the device or launches the first match. Try a [short opening request in any of the seven Studio languages](studio.md#exact-local-instructions).

Select **Choose window after launch** before **Open app** to look for matching windows as soon as the launch is accepted. Studio waits up to two seconds plus the last system query and lets you choose the window and crop. If startup takes longer, use **Choose window** to check again without another launch.

In Studio choose **Learning → Index apps** on the first scan or **Refresh** to update an existing index. Browse the alphabetical list or start typing. Studio searches the local index as you type. Select one row. **Nicknames** saves a local nickname or removes a selected nickname. **Open app** asks before opening it. **Choose window** looks for a matching visible window without launching an app. Pick the window and confirm the crop. Studio keeps the draft task and resets the previous live, focus, external sharing and success-label settings. If a program cannot be matched reliably, pick a window manually. The CLI equivalent for the filtered list is `skyuse windows --app-id 0123456789abcdef`.

```sh
skyuse learn status
skyuse learn scan
skyuse learn browse --offset 0 --limit 10
skyuse learn find "Example Editor" --limit 3
```

Choose the intended result. Replace `0123456789abcdef` below with its exact `id`. A typo can produce suggestions. Check the name and `launchable` flag before opening one.

```sh
skyuse learn remember 0123456789abcdef "my editor"
skyuse learn open 0123456789abcdef
skyuse learn open 0123456789abcdef --apply --wait-window-ms 1500
```

The first `open` previews the selection. Only `--apply` requests a launch. SkyUse checks the current registration and name again. `launched: true` means the request was submitted. The optional wait looks for a matching visible window in the same call. It does not activate a window. A previously open window may also match.

## Address a visible window by nickname

After assigning the example nickname above, check the window and choose an appropriate crop. Replace the sample coordinates with window pixels for your application.

```sh
skyuse windows --app-id 0123456789abcdef
skyuse pilot --app "my editor" --region 24 48 600 320 --text 'Click "Continue".'
```

This example is a dry run. Pilot accepts an exact indexed name, nickname or `--app-id` only when there is one matching visible window. It does not open a program or pick the first of several documents. Choose a specific `--window` when needed. After selection the task stays on that window.

**MCP** uses `skyuse_apps` with exactly one of `query` or `id`. A query returns matching names and IDs to the caller. An ID previews the selection unless you also set `apply` to `true`. Scanning, assigning nicknames and clearing the index stay in Studio and the local CLI.

To open a second requested application during a task, include the current `session` with `id` and `apply=true`. Add `wait_window_ms=1500` to get candidate windows in the same reply. The optional polling budget is 1–5000 ms, plus any time a system query takes to finish. The session rechecks the goal and stop status after the system lookup. A different controller cannot launch while the session owns input. A rejected or expired session never triggers a separate launch.

The `windows` array omits titles. A `window_state` of `visible` means one candidate. For `multiple`, select the intended window. For `not_visible`, check again without repeating the launch. Stop on `interrupted`. An accepted launch always leaves `verified` false because finding a window cannot prove what the application did.

Look up `skyuse_windows(app_id=…)` using the same application ID. This returns candidate windows without titles. An app ID identifies a registration, not a window. Verify the intended window before using its `window` ID in a separate `focus` step in the same session. If the registration has no safe process mapping, inspect the visible window list instead. Do not retry a launch on a missing window.

An explicit `skyuse_windows` search first tries visible windows. If none match, the enabled index can resolve an exact nickname to a running app or suggest up to three installed matches. The lookup never launches an app on its own. The read-only Wayland adapter skips this MCP integration.

On Windows, indexed matches check the [owner of the window](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getwindowthreadprocessid) before and after a limited process query. For a registered executable, the [full image path](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-queryfullprocessimagenamew) must match. A packaged app needs the exact [application user model ID](https://learn.microsoft.com/en-us/windows/win32/api/appmodel/nf-appmodel-getapplicationusermodelid). A host process that does not expose the expected identity will be skipped. Paths, package IDs and window titles stay out of these results. On macOS and X11 a process name is a hint. Check the selected window and crop before enabling input.

![Studio learning mode with synthetic entries](media/skyuse-learning.png)

### When Windows keeps another window in front

Start an explicit `--activate` request from an active window. SkyUse can [pass an existing foreground permission to its worker](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-allowsetforegroundwindow). Windows can still refuse the switch. On `focus_denied`, bring the intended window forward, check what actually happened and continue from that state. Never replay a batch after a partial run.

## What qualifies for launch

| Platform | Sources and prerequisites |
|---|---|
| Windows | [Get-StartApps](https://learn.microsoft.com/en-us/powershell/module/startlayout/get-startapps) supplies current-user package IDs. [App Paths](https://learn.microsoft.com/en-us/windows/win32/shell/app-registration) and Start menu shortcuts can supply a local executable. SkyUse reads shortcut metadata and accepts a direct executable with no arguments. Registry installation names alone are searchable. |
| macOS | System, shared and user Applications folders. An app needs a valid bundle with an [executable](https://developer.apple.com/documentation/bundleresources/information-property-list/cfbundleexecutable) and permission to run. Launch uses `/usr/bin/open`. |
| Linux | [XDG desktop entries](https://specifications.freedesktop.org/desktop-entry-spec/latest/recognized-keys.html) in user and system application directories. Hidden entries take precedence. Launch requires `/usr/bin/gio` and a supported local executable. Terminal, D-Bus and complex argument forms remain search-only. |

On Windows, the launch check for a package ID verifies its [registration for the current user](https://learn.microsoft.com/en-us/windows/win32/api/appmodel/nf-appmodel-getpackagesbypackagefamily). It resolves that single [AppsFolder item](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shparsedisplayname) and checks its [ID and display name](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-shgetnamefromidlist). If those APIs are unavailable, SkyUse checks the current user's Start menu again. A mismatched registration blocks launch.

Coverage is intentionally partial. Redirected directories, network targets and unsupported registrations may be skipped. Inspect the warning codes in `status` if results seem incomplete.

On Linux the ID includes the resolved executable and allowed field codes. If the launcher target changes, scan again and select the new program. A `linux_rescan_required` warning means older entries lack that binding. Those entries remain searchable. A rescan enables eligible launches, without moving nicknames to a different executable. Registration checks do not verify the binary contents at a fixed path.

## Correct a nickname

Select the app and open **Nicknames**. Choose a saved nickname and click **Remove selected**. The app and its other names stay in the index.

![Nickname editor with two synthetic names for a text editor](media/skyuse-nicknames.png)

For the same change in a local terminal, substitute your selected ID and nickname.

```sh
skyuse learn nicknames 0123456789abcdef
skyuse learn forget 0123456789abcdef "my editor"
```

Only the local interface and CLI can browse the entire list or edit names. A blank search in Studio shows a page of up to ten entries. This operation never opens a program.

## Local data

The index contains names, launch references, aliases, nicknames and accepted launch counts used to rank matches. Treat it as private. Rescanning retains preferences for unchanged application IDs.

| OS | Index |
|---|---|
| Windows | `%LOCALAPPDATA%\SkyUse\learning\apps.json` |
| macOS | `~/Library/Application Support/SkyUse/learning/apps.json` |
| Linux | `$XDG_STATE_HOME/SkyUse/learning/apps.json`, defaulting to `~/.local/state/SkyUse/learning/apps.json` |

`skyuse learn clear --confirm` deletes the index and nicknames. An empty `edit.lock` may remain for coordinating concurrent operations.
