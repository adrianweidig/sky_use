FROM debian:trixie-slim AS python-probe
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    dbus-daemon pipewire-bin pipewire wireplumber libspa-0.2-modules \
    gstreamer1.0-tools gstreamer1.0-pipewire gstreamer1.0-plugins-base \
    python3 python3-pil python3-gi python3-gst-1.0 gir1.2-gstreamer-1.0 && \
    apt-get clean
RUN useradd --uid 1002 --no-create-home --shell /bin/bash synthetic
COPY scripts/desktop_portal.py scripts/portable_stream.py /src/scripts/
COPY benchmarks/pipewire/launch.sh benchmarks/pipewire/orchestrate.py benchmarks/pipewire/consumer.py /probe/
USER 1002:1002
WORKDIR /tmp
ENV HOME=/tmp/user LANG=C.UTF-8
ENTRYPOINT ["/bin/bash","/probe/launch.sh"]
CMD ["loss"]

FROM rust:1.100.1-slim-trixie AS build
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    libpipewire-0.3-dev libclang-dev pkg-config && apt-get clean
COPY --chown=1002:1002 vendor/freefall/clients /stage/clients
COPY --chown=1002:1002 benchmarks/pipewire/native.rs /stage/clients/linux/
WORKDIR /stage/clients
USER 1002:1002
ENV HOME=/tmp CARGO_HOME=/tmp/cargo CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
RUN cargo fetch --locked --target "$(rustc -vV | sed -n 's/^host: //p')"
# Add the private probe only to this build. No client binary is installed.
# Cargo can place the executable in deps/ or a nested build/*/out/ directory.
RUN printf '\n#[cfg(test)] mod synthetic_raw_video { include!(concat!(env!("CARGO_MANIFEST_DIR"), "/native.rs")); }\n' >> linux/src/pw.rs && \
    cargo test --frozen --jobs 4 -p freefall-linux --lib --features pipewire --no-run && \
    find target/debug -name 'freefall_linux-*' -type f -executable -print > /tmp/test-name && \
    test "$(wc -l < /tmp/test-name)" = 1 && cp "$(cat /tmp/test-name)" /tmp/verify-pw

FROM python-probe AS combined
COPY --from=build /tmp/verify-pw /testbin/verify-pw
CMD ["native"]
