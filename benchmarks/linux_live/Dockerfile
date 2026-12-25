# Build with vendor/freefall as the context. Source enters at run time, read-only.
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates dbus-daemon fonts-dejavu-core openbox python3-tk python3-venv \
    xauth xvfb && rm -rf /var/lib/apt/lists/*
ENV PATH="/opt/probe/bin:$PATH"
COPY pyproject.toml /tmp/freefall.toml
RUN /usr/bin/python3 -m venv /opt/probe && \
    python3 -c 'import tomllib; print(*tomllib.load(open("/tmp/freefall.toml", "rb"))["project"]["dependencies"], sep="\n")' \
        > /tmp/requirements.txt && \
    python3 -m pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.txt python-xlib==0.33
USER 65534:65534
WORKDIR /project
CMD ["bash", "benchmarks/linux_live/run.sh"]
