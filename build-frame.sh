#!/bin/sh
set -eu

project=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
upstream="$project/build/controller-utils-v0.4.2"
expected=0505d0942c9df5bdcf15b112fc1ce046d3af72cc

mkdir -p "$project/build"
if [ ! -d "$upstream/.git" ]; then
    git clone --depth 1 --branch v0.4.2 \
        "${1:-https://github.com/kallupx/controller-utils.git}" "$upstream"
fi
if [ "$(git -C "$upstream" rev-parse HEAD)" != "$expected" ]; then
    echo 'Expected the Controller Utils v0.4.2 release checkout.' >&2
    exit 1
fi
# Update an existing checkout that already has the generic-only route patch.
dashboard="$upstream/src/ui/dashboard.h"
if grep -Fq '"Check PC input", "Gamepad unavailable"};' "$dashboard"; then
    sed -i 's/"Check PC input", "Gamepad unavailable"};/"Check PC input", "Gamepad unavailable", "Frame (Steam Controller)"};/' "$dashboard"
fi
for patch in "$project/frame/controller-utils-v0.4.2.patch" "$project/frame/desktop-control.patch" "$project/frame/input-route.patch" "$project/frame/heading.patch" "$project/frame/model-controls.patch"; do
  if ! git -C "$upstream" apply --ignore-space-change --reverse --check "$patch" 2>/dev/null; then
    git -C "$upstream" apply --ignore-space-change --check "$patch"
    git -C "$upstream" apply --ignore-space-change "$patch"
  fi
done
cp "$project/frame/desktop_control.cpp" "$project/frame/desktop_control.h" "$upstream/src/app/"
cp "$project/frame/input_route.cpp" "$project/frame/input_route.h" "$upstream/src/app/"
for file in remote_hid.cpp remote_hid.h; do
    target="$upstream/src/controller/$file"
    if ! cmp -s "$project/frame/$file" "$target"; then
        cp "$project/frame/$file" "$target"
    fi
done
make -C "$upstream" -j "${JOBS:-2}" build/controller-utils
install -m 755 "$upstream/build/controller-utils" "$project/build/controller-utils-pc-puck"
file "$project/build/controller-utils-pc-puck"
