#!/bin/sh
set -eu

project=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
source_binary=${1:-"$project/build/controller-utils-pc-puck"}
app="$HOME/.local/share/controller-utils/app"
target="$app/controller-utils-pc-puck"

if [ "$(uname -m)" != aarch64 ]; then
    echo 'Run this on Steam Frame.' >&2
    exit 1
fi
if [ ! -x "$app/controller-utils" ] || [ ! -d "$app/optical" ]; then
    echo 'Install Controller Utils v0.4.2 on the Frame first.' >&2
    exit 1
fi
python3 - "$app/release.json" <<'PY'
import json
import sys
from pathlib import Path

version = json.loads(Path(sys.argv[1]).read_text())["version"]
if version != "0.4.2":
    sys.exit(f"Expected Controller Utils 0.4.2, found {version}")
PY
if [ ! -f "$source_binary" ] || [ ! -r "$source_binary" ]; then
    echo "Build the ARM64 executable first: $source_binary" >&2
    exit 1
fi
if command -v readelf >/dev/null 2>&1 &&
    ! LC_ALL=C readelf -h "$source_binary" | grep -q 'Machine:.*AArch64'; then
    echo 'The supplied executable is not an ARM64 Linux binary.' >&2
    exit 1
fi
if ! cmp -s "$source_binary" "$target"; then
    temporary=$(mktemp "$app/.controller-utils-pc-puck.XXXXXX")
    trap 'rm -f -- "$temporary"' EXIT
    install -m 755 "$source_binary" "$temporary"
    mv -f -- "$temporary" "$target"
    trap - EXIT
fi
if [ -f "$project/frame_camera_worker.py" ]; then
    export FRAME_PUCK_CAMERA_RUNTIME="$project/puck_camera_runtime.py"
    export FRAME_PUCK_CAMERA_WORKER="$project/frame_camera_worker.py"
else
    export FRAME_PUCK_CAMERA_RUNTIME="$project/frame/puck_camera_runtime.py"
    export FRAME_PUCK_CAMERA_WORKER="$project/build/controller-utils-v0.4.2/tools/frame_camera_worker.py"
fi
if [ ! -f "$FRAME_PUCK_CAMERA_WORKER" ] || [ ! -f "$FRAME_PUCK_CAMERA_RUNTIME" ]; then
    unset FRAME_PUCK_CAMERA_RUNTIME FRAME_PUCK_CAMERA_WORKER
fi
export FRAME_PUCK_OPTICAL="$app/optical"
CONTROLLER_UTILS_PC_PUCK=1 exec "$target" --show
