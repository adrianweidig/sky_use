# Live target and concurrency probe

This offline SkyUse 4.1.0 check covers two Freefall reports. A Tk window receives real X11 clicks inside a disposable virtual display. The client acknowledges a command only after a button press and the matching callback.

- [#71](https://github.com/walidboulanouar/freefall/issues/71) — Follow a moved control, find a newly appearing button and reject a replaced widget with the same label and position.
- [#85](https://github.com/walidboulanouar/freefall/issues/85) — Hold the acting turn during verification. Reject retries while the result is uncertain, then serialize two independent requests after verification.

## Run

Use a Linux Docker engine and a POSIX shell at the repository root. The [Dockerfile](Dockerfile) installs Debian's Python 3, Tk, Xvfb, Xauth, Openbox and D-Bus, plus python-xlib and Freefall's pinned [Python dependencies](../../vendor/freefall/pyproject.toml). Only the image build needs package downloads.

```sh
docker build -t skyuse-live-probe -f benchmarks/linux_live/Dockerfile vendor/freefall
docker run --rm --pull never --network none --read-only \
  --user 65534:65534 --cap-drop=ALL --security-opt=no-new-privileges \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777 \
  --mount "type=bind,src=$PWD/benchmarks/linux_live,dst=/project/benchmarks/linux_live,readonly" \
  --mount "type=bind,src=$PWD/vendor/freefall/src,dst=/project/vendor/freefall/src,readonly" \
  skyuse-live-probe
```

Keep the display, devices, home directory and network private to the container. [The launcher](run.sh) rejects inherited displays and creates its own Xvfb server. [The probe](probe.py) checks the server process, parent, socket and authority file before opening the window. Xvfb may warn that the temporary socket directory is owned by a non-root user. Keep the unprivileged user.

## Reading the result

Exit code zero and a `SKYUSE_PROBE` JSON line with `"result":"pass"` mean the checks completed. On Linux ARM64 the run recorded **three clicks and three distinct acknowledgments** in order, Amber → Indigo → Violet. Only Amber fired before the green check. A direct concurrent request returned `busy`. Both ARM64 runs used 13 frames, seven queries and a deliberate 25 ms delay. The pass criteria concern ordering and effects. The intervals below are individual observations.

| Linux ARM64 environment | First miss to next query | New frame and element table to next query |
| --- | ---: | ---: |
| Existing isolated test environment | 30.23 ms | 0.63 ms |
| Fresh build from the Dockerfile above | 31.44 ms | 1.10 ms |

The test exercises Freefall's resolver, Live tools, session, safety gate and command dispatch. It supplies widget geometry directly, checks the color of in-memory JPEG pixels and replaces the network transport with an in-process endpoint. Native accessibility discovery, the Rust client, speech, model latency and countdown UI remain outside this check.
