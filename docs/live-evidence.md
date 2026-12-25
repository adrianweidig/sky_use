# SkyUse Live in 32 seconds

[![Studio finds the saved note in the selected window](media/skyuse-live.png)](media/skyuse-live.mp4)

[Play the silent recording](media/skyuse-live.mp4) · 1920 × 1080 · 30 fps · H.264 · 2.03 MB

The clip shows one continuous [Live](live.md) session at normal speed. The recording includes time for reading the confirmation and entering follow-ups. The clock, English captions and Esc key display belong to the recording. The pink marker, Live badge, permission controls and counters come from SkyUse.

An automated operator used Studio on an isolated Debian ARM64 X11 desktop. The 540 × 332 region of a GTK test window was preselected. The operator approved focus and input, entered four requests and pressed Esc. SkyUse alone entered the note title and clicked the save button. The fixture recorded one save in memory. An independent OCR request found the new **Saved** label.

| Action | Observed result | Elapsed |
|---|---|---:|
| `Show "Save note"` | First match, timed from the Live worker's own start | 513 ms |
| `Type "Launch day"` | The field received the complete title | 360 ms |
| `Click "Save note"` | The test app recorded the save | 274 ms |
| `Show "Saved"` | Studio reported a match and the marker was visible | 317 ms |
| Esc | Both overlay windows disappeared | 143 ms |
| Esc | Studio returned to idle and cleared permissions | 251 ms |

These are single observations. Follow-up times run from pressing **Send** to the indicated event, including the 64 ms button hold. Esc timings start at key-down. GUI polling adds some delay. The session reported four requests, two applied inputs and 63 frame samples over 19.96 s. It ended with `manual_stop`. No automatic completion label was configured.

The test ran without external networking, model calls, audio or access to the host desktop. It measures the local direct-command and OCR path in a virtual display. Results on physical desktops and with a planner can differ.

## Reproduce the recording

Use Docker with Linux containers from the repository root. Building the two images downloads dependencies. The [recorder](../test/live_evidence/run.sh) then runs offline as an unprivileged user, using its own X server, D-Bus and temporary home. It verifies the note, the final session record and the video stream before returning. Choose a new output directory for each run.

```sh
docker build -t skyuse-x11-test -f test/linux.Dockerfile test
docker build -t skyuse-live-test test/live_evidence
docker run --name skyuse-live-check --network none --mount "type=bind,src=$PWD,dst=/src,readonly" skyuse-live-test
docker cp skyuse-live-check:/evidence ./live-evidence
docker rm skyuse-live-check
```

The output includes the silent MP4, a PNG poster and `events.json` with relative times. Timings and frame counts vary between runs. The [Studio driver](../test/live_evidence/film.py) enters instructions and presses Esc. The separate [note fixture](../test/live_evidence/note.py) records input and save events.
