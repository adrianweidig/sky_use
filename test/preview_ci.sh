#!/usr/bin/env bash
# Build from the trusted checkout. The desktop probe itself runs without a network.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d /tmp/skyuse-preview.XXXXXXXX)
trap 'rm -rf -- "${tmp:?}"' EXIT
mkdir "$tmp/src"
git archive --format=zip --prefix=sky_use/ -o "$tmp/source.zip" HEAD
git archive HEAD distribution/codex distribution/build_codex.py package.json LICENSE LICENSES.md COMMERCIAL.md \
    docs/plugin docs/media/skyuse-codex-review.mp4 docs/media/skyuse-mcp.png \
    test/preview_evidence.py test/preview_x11.sh test/linux.Dockerfile | tar xf - -C "$tmp/src"
python3 -I -B distribution/build_setup.py --core --source "$tmp/source.zip" "$tmp/core.pyz"
python3 -I -B "$tmp/src/distribution/build_codex.py" "$tmp/plugin.zip"
chmod 755 "$tmp/src"
chmod 644 "$tmp/core.pyz" "$tmp/plugin.zip"
docker build --iidfile "$tmp/image" - < "$tmp/src/test/linux.Dockerfile"
image=$(cat "$tmp/image")
[[ "$image" =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
docker run --rm --init --pull never --network none --read-only --cap-drop=ALL \
    --security-opt=no-new-privileges --pids-limit=190 \
    --tmpfs /tmp:rw,exec,nosuid,nodev,size=590m,mode=1777 \
    -v "$tmp/src:/src:ro" -v "$tmp/core.pyz:/release/core.pyz:ro" \
    -v "$tmp/plugin.zip:/release/plugin.zip:ro" "$image" \
    bash /src/test/preview_x11.sh /release/core.pyz /release/plugin.zip
