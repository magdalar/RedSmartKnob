#!/bin/bash
# Format and lint the code to Google's style guides (see CLAUDE.md).
#
#   scripts/style.sh          format everything in place, then lint
#   scripts/style.sh --check  change nothing; fail if anything is off
#
# C++ (include/ and the YAML lambdas): clang-format with .clang-format.
# Python (tests/): pyink and isort (pyproject.toml), pylint with .pylintrc.
# Shell (scripts/): shfmt, shellcheck.
# The tools run through uvx at the versions pinned below.

set -euo pipefail
cd "$(dirname "$0")/.."

CLANG_FORMAT=clang-format==23.1.5
PYINK=pyink==26.5.1
ISORT=isort==9.0.2
PYLINT=pylint==4.1.5
SHFMT=shfmt-py==4.3.0
SHELLCHECK=shellcheck-py==0.11.0.1
SHFMT_FLAGS=(-i 2 -ci -bn -sr)

check=0
case "${1:-}" in
  --check) check=1 ;;
  "") ;;
  *)
    sed -n '2,10p' "$0"
    exit 2
    ;;
esac

mapfile -t cpp < <(git ls-files '*.h' '*.cpp')
mapfile -t yaml < <(git ls-files '*.yaml')
mapfile -t sh < <(git ls-files '*.sh')
mapfile -t py < <(git ls-files '*.py')

failed=()
step() { # step <label> <command...>
  local label="$1"
  shift
  if "$@"; then
    echo "ok    $label"
  else
    echo "FAIL  $label"
    failed+=("$label")
  fi
}

if [ "$check" -eq 1 ]; then
  step "clang-format" uvx "$CLANG_FORMAT" --dry-run -Werror "${cpp[@]}"
  step "lambdas" uv tool run --from "$CLANG_FORMAT" \
    python3 scripts/format_lambdas.py --check "${yaml[@]}"
  step "pyink" uvx "$PYINK" --check --quiet "${py[@]}"
  step "isort" uvx "$ISORT" --check-only --quiet "${py[@]}"
  step "shfmt" uvx --from "$SHFMT" shfmt "${SHFMT_FLAGS[@]}" -d "${sh[@]}"
else
  uvx "$CLANG_FORMAT" -i "${cpp[@]}"
  uv tool run --from "$CLANG_FORMAT" \
    python3 scripts/format_lambdas.py "${yaml[@]}"
  uvx "$ISORT" --quiet "${py[@]}"
  uvx "$PYINK" --quiet "${py[@]}"
  uvx --from "$SHFMT" shfmt "${SHFMT_FLAGS[@]}" -w "${sh[@]}"
fi
step "pylint" uvx --from "$PYLINT" --with-requirements tests/requirements.txt \
  pylint --rcfile=.pylintrc --score=n "${py[@]}"
step "shellcheck" uvx --from "$SHELLCHECK" shellcheck "${sh[@]}"

if [ ${#failed[@]} -gt 0 ]; then
  printf '\nstyle check failed:\n'
  printf '  %s\n' "${failed[@]}"
  if [ "$check" -eq 1 ]; then
    echo "scripts/style.sh fixes formatting; lint findings need fixing by hand"
  fi
  exit 1
fi
