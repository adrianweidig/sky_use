# Disposable Linux validation. No access to a host display, bus, model or keyboard.
FROM debian:trixie-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates cargo rustc gcc libc6-dev xvfb xauth x11-utils openbox libxtst6 \
    libxcomposite1 libxdamage1 libxfixes3 libxkbcommon0 fonts-dejavu-core \
    python3 python3-pip python3-tk python3-venv python3-dev python3-gi nodejs \
    libglib2.0-bin gir1.2-atspi-2.0 tesseract-ocr tesseract-ocr-eng \
    at-spi2-core dbus-x11 gir1.2-gtk-3.0 libatk-adaptor gir1.2-gstreamer-1.0 \
    gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base \
    && apt-get clean
RUN python3 -m venv --system-site-packages /opt/skyuse && \
    /opt/skyuse/bin/pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
    'pillow>=11.3,<14' 'pydantic>=2.11,<3' 'pydantic-settings>=2.14.2,<3' 'segno==1.6.6' 'h11==0.16.0' 'PyYAML>=6.0.2,<7' \
    'python-xlib>=0.33,<0.34'
RUN /opt/skyuse/bin/pip download -q --only-binary=:all: --dest /opt/wheels \
    'pillow>=11.3,<14' 'pydantic>=2.11,<3' 'pydantic-settings>=2.14.2,<3' 'segno==1.6.6' 'h11==0.16.0' 'PyYAML>=6.0.2,<7' \
    'python-xlib>=0.33,<0.34'
ENV PATH="/opt/skyuse/bin:${PATH}" HOME=/tmp/user CARGO_TARGET_DIR=/tmp/skyuse-target \
    PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels
WORKDIR /src
USER nobody:nogroup
