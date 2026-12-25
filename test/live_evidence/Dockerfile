# Build test/linux.Dockerfile as skyuse-x11-test first. Run with --network none.
ARG BASE=skyuse-x11-test
FROM ${BASE}
USER root
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ffmpeg fonts-inter fonts-noto-color-emoji && apt-get clean && \
    install -d -m 0700 -o nobody -g nogroup /evidence
USER nobody:nogroup
ENTRYPOINT ["/bin/bash", "/src/test/live_evidence/run.sh"]
