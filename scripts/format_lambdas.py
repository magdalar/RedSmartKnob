#!/usr/bin/env python3
"""Format the C++ lambdas in ESPHome YAML with clang-format.

Each `lambda: |-` or `!lambda |-` block is wrapped in a function, formatted
with the repo's .clang-format, unwrapped and put back at its indentation.
Substitutions (`${name}`, `$name`) are swapped for identifiers while
clang-format runs, and back afterwards. The C++ itself is held to 80 columns;
the YAML indentation comes on top.

    scripts/format_lambdas.py FILE...          format in place
    scripts/format_lambdas.py --check FILE...  list the files that would change

Runs `clang-format` from PATH (scripts/style.sh provides the pinned one).
"""

import argparse
import re
import subprocess
import sys

BLOCK_START = re.compile(
    r"^(\s*)(?:- )?(?:[\w.]+: )?(?:lambda:|!lambda) \|-?\s*$"
)
# clang-format takes `$` as part of an identifier, so `$name` can stay, and
# `${name}` becomes `$Bname$`: as long, so lines break where they will.
SUBST = re.compile(r"\$\{(\w+)\}")
UNSUBST = re.compile(r"\$B(\w+)\$")
# ESPHome turns `id(name).member` into `name->member` only when it's on one
# line, so it goes to clang-format as one identifier of the same length,
# `$Iname$D$member`.
ID_MEMBER = re.compile(r"\bid\((\w+)\)\.(\w+)")
UNID_MEMBER = re.compile(r"\$I(\w+)\$D\$(\w+)")
ID_SPLIT = re.compile(r"\bid\(\w+\)\s*\n\s*\.")
WRAP_OPEN = "void rsk_lambda_wrapper() {  // rsk-lambda"


def _hide_substitutions(code: str) -> str:
    code = ID_MEMBER.sub(lambda m: f"$I{m.group(1)}$D${m.group(2)}", code)
    return SUBST.sub(lambda m: f"$B{m.group(1)}$", code)


def _restore_substitutions(code: str) -> str:
    code = UNSUBST.sub(lambda m: "${" + m.group(1) + "}", code)
    return UNID_MEMBER.sub(lambda m: f"id({m.group(1)}).{m.group(2)}", code)


def format_cpp(body: list[str], style_file: str) -> list[str]:
    """Format a lambda's lines (already dedented) as a function body."""
    source = "\n".join(
        [WRAP_OPEN] + ["  " + l if l else l for l in body] + ["}"]
    )
    if _restore_substitutions(_hide_substitutions(source)) != source:
        raise ValueError("can't hide the substitutions from clang-format")
    result = subprocess.run(
        [
            "clang-format",
            f"--style=file:{style_file}",
            "--assume-filename=lambda.cpp",
        ],
        input=_hide_substitutions(source),
        capture_output=True,
        text=True,
        check=True,
    )
    formatted = _restore_substitutions(result.stdout)
    if ID_SPLIT.search(formatted):
        raise ValueError("a line break between id(...) and its member")
    lines = formatted.rstrip("\n").split("\n")
    if lines[0].split() != WRAP_OPEN.split() or lines[-1] != "}":
        raise ValueError(f"unexpected clang-format output: {lines[0]!r}")
    out = []
    for line in lines[1:-1]:
        if line and not line.startswith("  "):
            raise ValueError(f"line left the function body: {line!r}")
        out.append(line[2:])
    return out


def format_yaml(text: str, style_file: str) -> str:
    """Return `text` with every block lambda formatted."""
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = BLOCK_START.match(line)
        if not m or line.lstrip().startswith("#"):
            continue
        key_indent = len(m.group(1))
        # The block runs while lines are blank or indented past the key.
        end = i
        while end < len(lines) and (
            not lines[end].strip()
            or len(lines[end]) - len(lines[end].lstrip()) > key_indent
        ):
            end += 1
        # Trailing blank lines belong after the block.
        while end > i and not lines[end - 1].strip():
            end -= 1
        block = lines[i:end]
        if not block:
            continue
        indent = min(len(l) - len(l.lstrip()) for l in block if l.strip())
        body = [l[indent:].rstrip() for l in block]
        formatted = format_cpp(body, style_file)
        out.extend(" " * indent + l if l else l for l in formatted)
        i = end
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n", maxsplit=1)[0]
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--style", default=".clang-format")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    changed = []
    for path in args.files:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        try:
            new = format_yaml(text, args.style)
        except (ValueError, subprocess.CalledProcessError) as ex:
            print(f"{path}: {ex}", file=sys.stderr)
            return 2
        if new != text:
            changed.append(path)
            if not args.check:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
    for path in changed:
        print(path)
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
