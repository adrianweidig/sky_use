# SkyUse Companion on Windows

The click-through badge shows what the Windows MCP client is doing. These examples come from the renderer at 200% display scaling. They contain no desktop images or task data.

![Six examples of the SkyUse window list, read-only observation, click, background, pause and ready badges](media/skyuse-companion-states.png)

| Badge | Meaning |
| --- | --- |
| Fensterliste | `skyuse_windows` briefly identifies a window lookup. Listing windows opens no capture session. |
| Nur lesen | An observation session can read its shared target. Its activity line is blue and there is no input pointer. |
| Steuern | The session permits guarded control. Actual input still requires an authorized `skyuse_run`. A pink glow highlights input and the pointer follows confirmed physical coordinates. |
| Im Hintergrund / Pausiert | The target lost focus or became unavailable. Minimizing it can end the native capture session. Check the current state before continuing. |
| Bereit | Optional standby. No screen capture, pointer tracking or keyboard hook. |

Use `skyuse_start` with `access="observe"` for reading or `access="control"` for authorized input. The moving line indicates session activity. It does not certify fresh frames or successful actions. Use `skyuse_observe` for evidence. Press **Esc** to interrupt active work or call `skyuse_stop` for the intended session.

## Optional ready badge

| Windows command | Effect |
| --- | --- |
| `skyuse indicator on` | Enable standby for running and future MCP hosts on this Windows account. |
| `skyuse indicator show` | Keep the badge available until sign-out or `off`, even after the last client exits. Repeated calls share a single helper. The saved preference stays unchanged. |
| `skyuse indicator status` | Check `enabled` for the preference, `owner` for an active renderer and `standalone` for a helper that survives client shutdown. Active work can temporarily hide the ready badge. |
| `skyuse indicator off` | Disable standby and dismiss a temporary badge. Active work and its safety indicators continue. |

Standby starts disabled. Hosts check `%LOCALAPPDATA%\SkyUse\indicator.json` every 350 ms. No scheduled task or startup entry is created. Enabled hosts share one symbol on the primary display. If the owner exits, another enabled host can take over within its next two-second check. A helper requested with `show` checks for the free display slot every 150 ms. The timer controls polling, so actual handoff time depends on the system. Neither command starts screen capture or reserves the mouse.

[Rendering tests](../test/test_indicator_activity.py) use simulated displays and isolated Windows kernel names. [CLI tests](../test/test_indicator_cli.py) use temporary profiles and an inert child process. No test needs a user desktop.
