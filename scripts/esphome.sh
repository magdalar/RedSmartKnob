#!/bin/bash
# ESPHome at the version CI pins, with its builds kept outside the checkout.
#
#   scripts/esphome.sh compile redknob.sendspin.dev.yaml   any esphome arguments
#   scripts/esphome.sh --cache-dir                         print the build cache in use
#
# Builds go to ~/.cache/red-smart-knob/esphome/<version>/ (ESPHOME_DATA_DIR)
# instead of each config's .esphome/, so every checkout and worktree shares
# them and rebuilds incrementally. ESPHOME_BUILD_CACHE moves that root.
#
# ESPHOME_VERSION picks another release to try; its cache is kept. Running the
# pinned version removes the caches of older versions, which CI has moved past,
# unless ESPHOME_KEEP_CACHES=1 (for bisecting, or comparing versions).
#
# One lock per version: two runs of the same version (from other worktrees or
# sessions) take turns rather than share a build directory. A caller that
# already holds "$(scripts/esphome.sh --cache-dir).lock" sets ESPHOME_CACHE_LOCKED=1.

set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
pinned="$(sed -n 's/.*esphome==\([0-9.]*\).*/\1/p' "$repo/.github/workflows/publish-firmware.yaml")"
version="${ESPHOME_VERSION:-$pinned}"
root="${ESPHOME_BUILD_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/red-smart-knob/esphome}"
export ESPHOME_DATA_DIR="$root/$version"

if [ "${1:-}" = "--cache-dir" ]; then
  echo "$ESPHOME_DATA_DIR"
  exit 0
fi

mkdir -p "$ESPHOME_DATA_DIR"

if [ "$version" = "$pinned" ] && [ -z "${ESPHOME_KEEP_CACHES:-}" ]; then
  for dir in "$root"/*/; do
    old="$(basename "$dir")"
    [ "$old" != "$pinned" ] || continue
    [ "$(printf '%s\n%s\n' "$old" "$pinned" | sort -V | head -n1)" = "$old" ] || continue
    # Skip it if something is still building with that version.
    if flock -n "$root/$old.lock" rm -rf "$root/$old"; then
      rm -f "$root/$old.lock"
      echo "removed the build cache for ESPHome $old" >&2
    fi
  done
fi

if [ -z "${ESPHOME_CACHE_LOCKED:-}" ]; then
  exec 9>"$ESPHOME_DATA_DIR.lock"
  if ! flock -n 9; then
    echo "waiting for another ESPHome $version build to finish..." >&2
    flock 9
  fi
fi
exec uvx --quiet --from "esphome==$version" esphome "$@"
