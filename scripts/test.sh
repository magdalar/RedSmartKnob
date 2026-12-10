#!/bin/bash
# Run the checks that need no hardware. See tests/README.md.
#
#   scripts/test.sh            check the code style, validate every config,
#                              build the host firmware, run the UI tests
#   scripts/test.sh --devices  also compile every device's dev configs (slow)
#   scripts/test.sh -- -k swipe --update-golden    extra arguments go to pytest
#   scripts/test.sh -- tests/test_volume.py        just those tests
#
# ESPHOME_VERSION picks the ESPHome release (default: .esphome-version), so a
# new release can be tried with `ESPHOME_VERSION=2026.12.0 scripts/test.sh`.
# PYTHON is the interpreter that has tests/requirements.txt (default: .venv).
# TEST_WORKERS is how many tests run at once (default: twice the CPU cores, as
# they mostly wait; 0 runs them one at a time).

set -euo pipefail
shopt -s nullglob
cd "$(dirname "$0")/.."

devices=0
while [ $# -gt 0 ]; do
  case "$1" in
    --devices) devices=1 ;;
    --)
      shift; break
      ;;
    -h | --help)
      sed -n '2,14p' "$0"; exit 0
      ;;
    *)
      echo "unknown option: $1 (pytest arguments go after --)" >&2; exit 2
      ;;
  esac
  shift
done

ESPHOME_VERSION="${ESPHOME_VERSION:-$(tr -d '[:space:]' < .esphome-version)}"
PYTHON="${PYTHON:-.venv/bin/python}"
TEST_WORKERS="${TEST_WORKERS:-$(($(nproc) * 2))}"
export ESPHOME_VERSION
# The pinned version with a shared build cache; see scripts/esphome.sh.
esphome() { "$repo/scripts/esphome.sh" "$@"; }
repo="$PWD"
# The tests run a copy of the host firmware, so another worktree rebuilding it
# in the shared cache can't swap it out mid-run.
firmware=tests/host/.esphome/knob-host

missing=()
command -v uvx > /dev/null || missing+=(uv)
command -v g++ > /dev/null || missing+=("g++ (build-essential)")
command -v cmake > /dev/null || missing+=(cmake)
command -v sdl2-config > /dev/null || missing+=("sdl2-config (libsdl2-dev)")
command -v Xvfb > /dev/null || missing+=("Xvfb (xvfb)")
[ -x "$PYTHON" ] || missing+=("$PYTHON with tests/requirements.txt")
if [ ${#missing[@]} -gt 0 ]; then
  printf 'missing: %s\n' "${missing[@]}" >&2
  echo "see tests/README.md for setup" >&2
  exit 1
fi

echo "== ESPHome $ESPHOME_VERSION"

# Dev configs read secrets.yaml; make a throwaway one where there is none.
for example in devices/*/secrets.yaml.example; do
  secrets="${example%.example}"
  if [ ! -e "$secrets" ]; then
    echo "creating $secrets with a random API key"
    key="$(openssl rand -base64 32)"
    sed "s|^api_encryption_key:.*|api_encryption_key: \"$key\"|" \
      "$example" > "$secrets"
  fi
done

failed=()
run() { # run <label> <dir> <args...>
  local label="$1" dir="$2"; shift 2
  local log
  log="$(mktemp)"
  if (cd "$dir" && esphome "$@") > "$log" 2>&1; then
    echo "ok    $label"
  else
    echo "FAIL  $label"
    sed 's/^/      /' "$log" | tail -30
    failed+=("$label")
  fi
  rm -f "$log"
}

echo "== style"
scripts/style.sh --check || failed+=("style (scripts/style.sh)")

echo "== config"
for config in devices/*/*.dev.yaml tests/host/*.yaml; do
  run "config $config" "$(dirname "$config")" config "$(basename "$config")"
done

if [ "$devices" -eq 1 ]; then
  echo "== compile devices"
  for config in devices/*/*.dev.yaml; do
    run "compile $config" "$(dirname "$config")" compile "$(basename "$config")"
  done
fi

echo "== C++ unit tests"
# GoogleTest programs over RedSmartKnob/include/ (tests/cpp/CMakeLists.txt).
# The build stays in tests/cpp/build, so later runs only rebuild what changed.
cpp_build=tests/cpp/build
cpp_log="$(mktemp)"
if cmake -S tests/cpp -B "$cpp_build" > "$cpp_log" 2>&1 \
  && cmake --build "$cpp_build" -j "$(nproc)" > "$cpp_log" 2>&1 \
  && ctest --test-dir "$cpp_build" -j "$(nproc)" --output-on-failure \
    > "$cpp_log" 2>&1; then
  echo "ok    tests/cpp ($(sed -n 's/.*failed out of //p' "$cpp_log") tests)"
else
  echo "FAIL  tests/cpp"
  sed 's/^/      /' "$cpp_log"
  failed+=(tests/cpp)
fi
rm -f "$cpp_log"

echo "== compile host"
cache="$(esphome --cache-dir)"
mkdir -p "$cache" "$(dirname "$firmware")"
# shellcheck disable=SC2030,SC2031  # the subshell has its own `failed`
(
  # Hold the cache's lock until the firmware is copied.
  exec 9> "$cache.lock"
  flock 9
  export ESPHOME_CACHE_LOCKED=1
  failed=() # this subshell's own, to know whether to copy the firmware
  run "compile tests/host/controls.yaml" tests/host compile controls.yaml
  [ ${#failed[@]} -eq 0 ] || exit 1
  cp "$cache/build/knob-host/.pioenvs/knob-host/program" "$firmware.new"
  mv "$firmware.new" "$firmware"
) || failed+=("compile tests/host/controls.yaml")

if [ ${#failed[@]} -eq 0 ]; then
  echo "== UI tests"
  # The whole suite, unless the arguments name tests to run.
  targets=(tests)
  for arg in "$@"; do
    case "$arg" in tests/* | tests) targets=() ;; esac
  done
  "$PYTHON" -m pytest -n "$TEST_WORKERS" "${targets[@]}" "$@" \
    || failed+=("UI tests")
fi

if [ ${#failed[@]} -gt 0 ]; then
  printf '\nfailed:\n'
  printf '  %s\n' "${failed[@]}"
  exit 1
fi
echo "all passed"

# vim: set tabstop=2 shiftwidth=2 expandtab:
