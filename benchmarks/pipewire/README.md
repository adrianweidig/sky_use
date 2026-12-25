# PipeWire source selection and shutdown

Two publishers continuously produce 320 × 180 BGRA video at 12 frames/s. The capture client receives a synthetic grant for the blue stream. The red one stays available during and after the test. No host portal, camera, screen or input device participates.

## Run from a Linux Git checkout

Install Docker Engine and Bash, then run the following command at the SkyUse root. It tests the committed sources at `HEAD`.

```sh
bash benchmarks/pipewire/run.sh
```

The [runner](run.sh) exports only the fixture, two Python modules and the bundled Rust client sources. Building the [image](Dockerfile) downloads Debian packages and the locked Rust dependencies. The Rust probe is included only in a temporary build stage. Its compilation is capped at four jobs. Run the tests on a machine with enough space and RAM for the Rust build.

Each test uses a new, offline, unprivileged container with a read-only root and a temporary private runtime directory. The [launcher](launch.sh) rejects a shared session or display. [The test process](orchestrate.py) starts its own PipeWire, WirePlumber and GStreamer publishers. Keep the isolation options intact.

| Test | What must happen |
| --- | --- |
| [Python source loss](consumer.py) | The client chooses the blue serial, receives at least five blue frames and stops when the publisher exits. The feed clears its last image. No portal cancellation is sent. |
| [Python session close](consumer.py) | While both sources are live, the fixture emits the portal close signal. The client closes its pipeline and cannot serve a previous image. |
| [Rust source loss](native.rs) | The native client receives three distinct blue frames, then reports capture unavailable for two seconds after the publisher exits. No red frame may be delivered. |

## Scope of the evidence

On Linux ARM64 the separated checks used PipeWire 1.4.2 and GStreamer 1.26.2. The two Python cases each delivered five blue frames and zero red frames. The native case returned three blue frames and stopped on source loss. Red remained available in each case.

The Python fixture models the D-Bus response and passes a real file descriptor for its private PipeWire server. The Rust probe uses the same kind of isolated server. Neither reproduces a physical compositor's picker, GPU-specific DMA-BUF negotiation, suspend or a user changing hardware. The test deliberately supplies two ordinary in-memory video sources.

The [ScreenCast portal specification](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) recommends targeting the stream serial because node IDs may be reused. SkyUse requests [PipeWire link properties](https://docs.pipewire.org/page_man_pipewire-props_7.html) that prevent automatic reconnection, migration or fallback to a different source. Tests exercise the actual video path on a controlled graph.
