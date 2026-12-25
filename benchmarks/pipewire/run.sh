#!/usr/bin/env bash
# Image construction uses public package registries. The tests run offline.
set -euo pipefail
cd "$(dirname "$0")/../.."
iid=$(mktemp)
trap 'rm -f -- "$iid"' EXIT
git archive HEAD benchmarks/pipewire scripts/desktop_portal.py scripts/portable_stream.py vendor/freefall/clients |
    docker build --iidfile "$iid" --file benchmarks/pipewire/Dockerfile -
image=$(cat "$iid")
[[ "$image" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "Image build failed." >&2; exit 1; }
for mode in loss closed native; do
    docker run --rm --pull never --network none --read-only \
        --cap-drop=ALL --security-opt=no-new-privileges \
        --tmpfs /tmp:rw,noexec,nosuid,nodev,size=160m,mode=1777 \
        "$image" "$mode"
done
