#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
entry=bootstrap.py
if [ "$#" -eq 0 ] && [ -f "$base/setup_studio.py" ]; then entry=setup_studio.py; fi
exec "${SKYUSE_PYTHON:-python3}" -I -B -X utf8 "$base/$entry" "$@"
