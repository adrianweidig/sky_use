# Windows · SkyUse Studio launcher

The optional **SkyUse Studio launcher** entry in **Settings → Apps → Installed apps** manages the Start menu shortcut for your account. The SkyUse runtime, Python environment, client connections, settings, learning data, databases, models and other shortcuts all stay installed. This is a deliberately limited response to [Freefall #1578](https://github.com/walidboulanouar/freefall/issues/1578).

## Add or inspect the entry

In the graphical installer, select the Studio shortcut and **List the shortcut in Windows Installed apps**. The second option starts off. From an extracted release, the equivalent launcher options are

```powershell
.\setup.cmd install --shortcut --register-launcher
```

For an existing standard installation, use PowerShell. These commands do not start Studio.

```powershell
$skyuse = Join-Path $env:LOCALAPPDATA 'SkyUse\skyuse.cmd'
& $skyuse shortcut install
& $skyuse launcher register
& $skyuse launcher status
```

The read-only status command returns `absent`, `registered`, `changed` or `unsupported`. An explicit `register` after an update refreshes the displayed version if the registered launcher is unchanged.

## Remove exactly what you intend

| Your goal | Action |
| --- | --- |
| Keep the shortcut and hide the listing | Run `& $skyuse launcher unregister`. |
| Remove the listing and the shortcut | In **Installed apps**, select **SkyUse Studio launcher → Uninstall**. Read the second prompt and confirm. **No** is the default. |
| Manage the shortcut directly | Unregister the listing first, then use `& $skyuse shortcut remove`. |

The Settings action checks the launcher, its icon and its receipt before and after confirmation. The only files it can remove are `SkyUse Studio.lnk` in the current user's Start menu, `studio.ico` and `.studio-shortcut.json` in the standard SkyUse folder. It never follows a deletion path supplied by a receipt.

**If removal stops**, inspect `launcher status` and `shortcut status`. A changed or missing shortcut can leave a valid listing. In that case `launcher unregister` removes the listing alone. A partial cleanup reports remaining filenames. Check them before taking any further action. A changed registry entry, redirected path, hard link or separately managed SkyUse installation requires review through its original owner. There is no force option.

## What setup records

SkyUse uses the [Windows uninstall value names](https://learn.microsoft.com/en-us/windows/win32/msi/uninstall-registry-key) in a per-user key at `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\io.github.skyuse.Studio.Launcher`. The entry points to the installed Studio icon and invokes the installed `pythonw.exe` directly with isolated Python flags. It uses no shell, silent uninstall command or machine-wide registration. The [RegCreateKeyExW disposition](https://learn.microsoft.com/en-us/windows/win32/api/winreg/nf-winreg-regcreatekeyexw) distinguishes a new key from a competing registration. Receipt hashes detect changes and provide no publisher authentication.

The [isolated tests](../test/test_studio_installation.py) use temporary synthetic files and simulated Windows registry and dialog calls. They check ownership, cancellation, updates, partial failures and preservation of user data. They do not confirm how an individual Windows build displays the entry.
