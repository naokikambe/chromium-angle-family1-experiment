"""Parse public Chromium tag contents and resolve the DEPS ANGLE pin."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .stable import VERSION_RE

REVISION_RE = re.compile(r"^[0-9a-f]{40}$")
VERSION_FIELDS = {"MAJOR", "MINOR", "BUILD", "PATCH"}


class SourceError(ValueError):
    pass


def parse_chrome_version(version_file: str) -> str:
    found: dict[str, str] = {}
    for line in version_file.splitlines():
        match = re.fullmatch(r"\s*(MAJOR|MINOR|BUILD|PATCH)\s*=\s*([0-9]+)\s*", line)
        if match:
            key, value = match.groups()
            if key in found:
                raise SourceError(f"duplicate Chrome version field: {key}")
            found[key] = value
    if set(found) != VERSION_FIELDS:
        raise SourceError("chrome/VERSION must provide MAJOR, MINOR, BUILD, and PATCH")
    version = ".".join(found[key] for key in ("MAJOR", "MINOR", "BUILD", "PATCH"))
    if not VERSION_RE.fullmatch(version):
        raise SourceError("chrome/VERSION is malformed")
    return version


def parse_angle_revision(deps_file: str) -> str:
    matches = re.findall(r"['\"]angle_revision['\"]\s*:\s*['\"]([0-9a-f]{40})['\"]", deps_file)
    if len(matches) != 1 or not REVISION_RE.fullmatch(matches[0]):
        raise SourceError("DEPS must contain exactly one full angle_revision pin")
    return matches[0]


def _git_output(repo: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], check=True,
                              capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SourceError("Chromium release tag source could not be inspected") from exc


def resolve_chromium_source(repo: Path, expected_version: str) -> dict[str, str]:
    """Read the exact Chromium tag version, commit, and DEPS ANGLE pin."""
    repo = repo.resolve(strict=True)
    version = parse_chrome_version(_git_output(repo, "show", "HEAD:chrome/VERSION"))
    angle_revision = parse_angle_revision(_git_output(repo, "show", "HEAD:DEPS"))
    chromium_revision = _git_output(repo, "rev-parse", "HEAD^{commit}").strip()
    if version != expected_version:
        raise SourceError("tag version does not match the selected Chrome release")
    if not REVISION_RE.fullmatch(chromium_revision):
        raise SourceError("Chromium commit is not a full SHA-1")
    return {"chrome_version": version, "chromium_revision": chromium_revision,
            "angle_revision": angle_revision}


def fetch_chromium_tag_source(expected_version: str, checkout: Path) -> dict[str, str]:
    """Fetch and resolve the selected public Chromium version tag once."""
    if not VERSION_RE.fullmatch(expected_version):
        raise SourceError("selected Chrome version is malformed")
    checkout = checkout.resolve()
    if checkout.exists() and any(checkout.iterdir()):
        raise SourceError("Chromium source checkout path is not empty")
    try:
        checkout.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(checkout), "init", "-q"], check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(checkout), "remote", "add", "origin",
                        "https://chromium.googlesource.com/chromium/src.git"], check=True,
                       capture_output=True, text=True)
        tag = f"refs/tags/{expected_version}"
        subprocess.run(["git", "-C", str(checkout), "fetch", "--depth=1", "origin",
                        f"{tag}:{tag}"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(checkout), "checkout", "--detach", tag], check=True,
                       capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SourceError("selected Chromium version tag could not be fetched") from exc
    return resolve_chromium_source(checkout, expected_version)
