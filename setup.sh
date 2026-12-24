#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${SKYUSE_PYTHON:-python3}" -I -B -X utf8 "$base/bootstrap.py" "$@"
