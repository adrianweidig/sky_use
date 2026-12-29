# Skydive interoperability on Windows

This review covers the installed ARM64 OpenAI.Codex package 26.1218.14179.0.
See the [implementation and verification matrix](skydive-coverage.md) for the
current local feature set, evidence offsets and remaining limitations.
The inventory and original review adapter on this page are opt-in and read-only.
The subsequent [movement integration](skydive-motion.md),
[media components](skydive-media.md) and [local control profile](skydive-commands.md)
have their own activation and safety rules. No application, model, UI session, remote
connection, input dispatch or release is required. The earlier
[SkydiveLocal review](legacy-settings.md) concerns a SkyUse 4.0 installation.

## Evidence and limits

Windows reported the installed package as Store-signed with status Ok.
The directory `app/resources/skydive` contained 311 files (156,480,782 bytes).
All 2,603 SHA-256 blocks matched the installed AppxBlockMap.xml. The 59
additional whole-file hashes also matched. This checks local consistency.
It does not independently verify the signing chain. See the
[Microsoft block map specification](https://learn.microsoft.com/en-us/uwp/schemas/blockmapschema/element-block).

REA 7.2.0 was installed in a dedicated per-user npm prefix. The CLI ran with
the existing compatible Node.js runtime. No MCP registration was changed.
The PE files were inspected as data. No Skydive executable or DLL was loaded.

| Local file | SHA-256 |
| --- | --- |
| Skydive.exe | `1aff97757c0a33bfabcc6231b367696ac5618cc71b4b8880f852275c5494c256` |
| SkydiveRTC.dll | `eaec2ee434013d851dc23ec46f7c8e67c1e1bae72504d8afcb270c4508d26ef7` |

| REA operation | Evidence ID |
| --- | --- |
| inspect-artifact, EXE | `ev_7e6bfe45dca2cc5f7f5151d21752b30fe1a796b40762539877b4088e8d72ff72` |
| inspect-artifact, DLL | `ev_4090ed31319f90716c7b9af348e922fabd8c20af48f0d472260376c2558458d6` |
| inspect-pe-imports, EXE | `ev_6c5b16c2e9f1458762ccc075a33931cb0b91e7b8e179d9a78ceb0ec8776f34d2` |
| inspect-native-exports, DLL | `ev_e2e72a177b5e76b68ceb7bc7e9b296a8207c4385fc1f1c8fcdae142d736d68c1` |

REA resolved both files as 64-bit ARM. The executable's import table includes
2,265 entries from 94 libraries with no delay imports. All 21 named imports
from SkydiveRTC.dll have matching exports. The library has 26 exports.
The EXE references create v5, audio v2, send v2 and statistics v4. Five
additional exports cover create v3/v4, statistics v2/v3 and unversioned video.
Import names alone do not prove execution, calling conventions or compatibility
with a third-party client. The adapter does not invoke this library.

## Findings from the packaged Swift metadata

[The inventory tool](../tools/skydive_inventory.py) combines the two REA table
reports with a separate reader for direct Swift type and field descriptors.
It resolves relative references in the PE sections and retains only a small
selection of names. The layout is based on Swift's
[field records](https://github.com/swiftlang/swift/blob/main/include/swift/RemoteInspection/Records.h)
and [type metadata](https://github.com/swiftlang/swift/blob/main/include/swift/ABI/Metadata.h).
The following offsets are file offsets for this build only.

| Descriptor | Offset | Finding |
| --- | --- | --- |
| SkydiveAppEvent | `0xbea4d4` | 17 cases including commands, safety outcomes and frame telemetry |
| SafetyOutcome | `0xbea5b0` | allowed, blocked, cancelled, unavailable |
| FrameTelemetry | `0xbea630` | frame identifier and capture timestamp |
| Update.Operation | `0xbea6e0` | begin, delta, ready, cancelled |
| Command.Kind | `0xbea7ec` | 33 cases, including pointer, keyboard, annotation and task operations |
| Point | `0xbea9fc` | x and y |
| Command.Keys | `0xbeab8c` | 31 keys including position, button, deltas and endpoints |
| Update.Keys | `0xbead9c` | 8 keys including operation, command, identifier and capture time |
| DesktopCommandRunner.InputGuard | `0xbe803c` | Includes interruption and fresh-picture checks |
| ScreenVideoEncoderWindows.InputPath | `0xbd81e0` | d3d, hardwareUpload and software |
| UserInputInterruption.Activity | `0xbd52a8` | pointer, keyboard and click |

The local inventory resolved 15 selected types and 20 literal spellings.
All 26 required field or case names were present in their six specific types.
The inventory reports missing fields separately even if matching strings remain elsewhere.
For example, the adjacent strings at `0xa55f49` include `op`, `command`,
`command_id` and `input_video_capture_ntp_ms`. Strings and field descriptors
do not establish the exact serialized message, sequencing, scale, scroll
units, clock correlation or permissions. No user messages, traffic, accounts,
credentials, session files or screen contents were inspected.

## What SkyUse can use offline

### Match accessible controls from a supplied XAML surface

[The catalog reader](../scripts/skydive_pipeline/xaml_controls.py) reads plain
UTF-8 markup as XML. It ignores bindings and unsupported roles. It never
instantiates XAML objects. Across ten packaged XAML files, 16 controls met the
literal name and role criteria (11 buttons, 2 fields and 3 combo boxes).
Seven are in Skydive.xaml, three in Feedback.xaml, and two each in
TaskNotes.xaml, TaskPill.xaml and Welcome.xaml. Availability, visibility,
localization and enabled state at runtime remain unverified.

Pass one surface and a complete, already scoped SkyUse UI Automation result.
The matcher normalizes roles and labels, uses the existing SkyUse duplicate
filter and refuses incomplete scans. It returns uniquely matched XAML names
only. A name is never a click target or a grant. For example, the main surface
declares the same accessibility label for Rest and TaskText. Their roles differ.
Matching one surface at a time also avoids mixing Stop entries from two files.

```python
from skydive_pipeline.xaml_controls import catalog, observed_names

surface = catalog(xaml_bytes)
names = observed_names(surface, already_scoped_controls)
```

### Review one normalized pointer command

[The pointer adapter](../scripts/skydive_pipeline/skydive_interop.py) requires a
caller-supplied normalized record. This local convention is deliberately
narrow. It does not claim wire compatibility with the native application.
Only an assembled ready command, optionally preceded by a begin marker and
empty delta markers for the same ID and capture, can produce a review.
The limit is 64 records per call. Cancellation, extra fields, partial payloads,
ambiguous coordinates and any safety outcome other than allowed are rejected.

| Input type | Required local fields | SkyUse review |
| --- | --- | --- |
| move | x, y | move |
| click | x, y, explicit left or right button | click or right |
| drag | from and to, each with integer x and y | drag with both endpoints checked |
| scroll | x, y, dx equal to zero and signed dy | wheel only with exact conversion to 1–12 notches in either direction |

The caller must independently associate the original capture time, anchor,
crop, orientation and pixel dimensions with the same SkyUse preview.
The signed `units_per_up` calibration is the input delta for one upward notch.
Never copy the capture timestamp or safety outcome from an untrusted request
as proof. This function checks consistency and does not establish provenance.
SkyUse rechecks the anchor, window generation, bounds, foreground state and
image content through its existing Anchors and Preview implementations.
The result holds window-relative positions and optional wheel ticks. It
contains no reusable anchor, session or executable plan.

```python
from skydive_pipeline.skydive_interop import review_pointer

# All variables except the synthetic update belong to an offline test fixture.
updates = [dict(op="ready", command_id="demo-1",
                input_video_capture_ntp_ms=4000000000000,
                command=dict(type="move", x=30, y=32))]
result = review_pointer(updates, anchors=anchors, anchor=original_anchor,
                        state=fixture_state, current_jpeg=fixture_jpeg,
                        capture_ms=original_capture_ms, coordinates="preview_pixels",
                        safety_outcome="allowed")
```

The [complete fixture](../test/test_skydive_interop.py) constructs both the
preview and synthetic JPEG in memory. Pointer actions are never dispatched.
Keyboard, text, held input, task actions, confirmations, drawing commands,
native RTC transport and streaming reconstruction remain outside this adapter.

## Reproduction

Run from the SkyUse tree with the project Python environment (including Pillow).
The three test files use generated fixtures only. Six pointer tests, six
inventory tests and four catalog tests passed on Windows ARM64.

```powershell
python -I -B -m unittest discover -s test -p 'test_skydive_*.py' -v
```

For another locally installed Codex build, use a new output directory outside
the repository. Preserve the existing reports if the build is unchanged.
The following commands require the local REA CLI. They do not update software.

```powershell
$package = Get-AppxPackage -Name OpenAI.Codex
$root = $package.InstallLocation
$target = Join-Path $root 'app/resources/skydive'
$reports = Join-Path $env:LOCALAPPDATA ("SkyUse-Analysis/Skydive-" + $package.Version)
$rea = Join-Path $env:LOCALAPPDATA 'Programs/REA/node_modules/.bin/rea.cmd'
New-Item -ItemType Directory -Path $reports -ErrorAction Stop | Out-Null
& $rea --version
foreach ($pair in @('Skydive.exe inspect-pe-imports', 'SkydiveRTC.dll inspect-native-exports')) {
    $file, $operation = $pair.Split(' ')
    $json = & $rea $operation (Join-Path $target $file) --detail complete --json
    if ($LASTEXITCODE) { throw 'REA inspection failed' }
    $json | Set-Content -LiteralPath (Join-Path $reports "$file-$operation.json") -Encoding utf8NoBOM
}
python -I -B tools/skydive_inventory.py $root $reports
```

Use the reported missing types, required fields, literal spellings and missing symbols as
review cues. A clean inventory is not proof of protocol or runtime behavior.
Keep the raw reports local. No vendor binaries, resources or captured data
are included in the repository.
