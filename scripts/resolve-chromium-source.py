#!/usr/bin/env python3
"""Read a fetched Chromium version tag and its exact DEPS ANGLE revision."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.maintenance_angle.chromium import (  # noqa: E402
    SourceError, fetch_chromium_tag_source, resolve_chromium_source,
    parse_angle_revision, parse_chrome_version,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", type=Path, help="fetched Chromium tag checkout")
    source.add_argument("--fetch-tag", type=Path, help="fetch the exact Chromium tag into this empty directory")
    source.add_argument("--fixture-dir", type=Path, help="synthetic dir with chrome/VERSION and DEPS")
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--revision", help="required with --fixture-dir")
    args = parser.parse_args()
    try:
        if args.fetch_tag:
            result = fetch_chromium_tag_source(args.expected_version, args.fetch_tag)
        elif args.repo:
            result = resolve_chromium_source(args.repo, args.expected_version)
        else:
            if not args.revision:
                raise SourceError("fixture mode requires --revision")
            fixture = args.fixture_dir.resolve(strict=True)
            version_data = (fixture / "chrome/VERSION").read_text(encoding="utf-8")
            deps_data = (fixture / "DEPS").read_text(encoding="utf-8")
            revision = args.revision
            version = parse_chrome_version(version_data)
            angle_revision = parse_angle_revision(deps_data)
            if version != args.expected_version:
                raise SourceError("tag version does not match the Stable release version")
            if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
                raise SourceError("Chromium commit is not a full SHA-1")
            result = {"chrome_version": version, "chromium_revision": revision,
                      "angle_revision": angle_revision}
    except (OSError, SourceError) as exc:
        print(f"Chromium source resolution failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
