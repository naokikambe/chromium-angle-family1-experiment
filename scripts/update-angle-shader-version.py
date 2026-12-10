#!/usr/bin/env python3
"""Increment ANGLE_SH_VERSION once from the pinned ANGLE source, with checks."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys


class VersionUpdateError(ValueError):
    pass


DEFINE = re.compile(r"^#define ANGLE_SH_VERSION ([0-9]+)$")
DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+ANGLE_SH_VERSION\b")
PATCH_CHANGE = re.compile(r"^[+-][ \t]*#[ \t]*define[ \t]+ANGLE_SH_VERSION\b")


def increment_shader_api_version(header: Path, compatibility_patch: Path) -> tuple[int, int]:
    try:
        with header.open("r", encoding="utf-8", newline="") as stream:
            before = stream.read()
        patch = compatibility_patch.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise VersionUpdateError(f"cannot read source header or compatibility patch: {exc}") from exc

    if any(PATCH_CHANGE.match(line) for line in patch.splitlines()):
        raise VersionUpdateError(
            "compatibility patch also changes ANGLE_SH_VERSION; refusing duplicate version update"
        )

    lines = before.splitlines(keepends=True)
    directives = [(index, line) for index, line in enumerate(lines)
                  if DIRECTIVE.match(line.rstrip("\r\n"))]
    if len(directives) != 1:
        reason = "missing" if not directives else "duplicated"
        raise VersionUpdateError(f"ANGLE_SH_VERSION definition is {reason}; expected exactly one")
    index, old_line = directives[0]
    old_match = DEFINE.fullmatch(old_line.rstrip("\r\n"))
    if old_match is None:
        raise VersionUpdateError(
            "ANGLE_SH_VERSION definition has unexpected format; expected '#define ANGLE_SH_VERSION <integer>'"
        )

    old_value = int(old_match.group(1))
    new_value = old_value + 1
    newline = "\r\n" if old_line.endswith("\r\n") else "\n" if old_line.endswith("\n") else ""
    after_lines = list(lines)
    after_lines[index] = f"#define ANGLE_SH_VERSION {new_value}{newline}"
    after = "".join(after_lines)

    before_lines = before.splitlines()
    result_lines = after.splitlines()
    differences = [(old, new) for old, new in zip(before_lines, result_lines) if old != new]
    if (len(before_lines) != len(result_lines) or len(differences) != 1 or
            differences[0] != (f"#define ANGLE_SH_VERSION {old_value}",
                               f"#define ANGLE_SH_VERSION {new_value}")):
        raise VersionUpdateError("version transformation changed more than the intended definition line")
    after_directives = [line for line in result_lines if DIRECTIVE.match(line)]
    if len(after_directives) != 1 or DEFINE.fullmatch(after_directives[0]) is None:
        raise VersionUpdateError("transformed ANGLE_SH_VERSION is missing, duplicated, or malformed")
    if int(DEFINE.fullmatch(after_directives[0]).group(1)) != new_value:
        raise VersionUpdateError("transformed ANGLE_SH_VERSION did not increment exactly once")

    with header.open("w", encoding="utf-8", newline="") as stream:
        stream.write(after)
    return old_value, new_value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--header", type=Path, required=True)
    parser.add_argument("--compatibility-patch", type=Path, required=True)
    args = parser.parse_args()
    try:
        old_value, new_value = increment_shader_api_version(args.header, args.compatibility_patch)
    except VersionUpdateError as exc:
        print(f"shader API version update rejected: {exc}", file=sys.stderr)
        return 2
    print(f"ANGLE_SH_VERSION incremented once: old={old_value} new={new_value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
