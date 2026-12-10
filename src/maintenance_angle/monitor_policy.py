"""Durable policy state and effective-input fingerprints for Stable monitoring."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from .stable import version_key
from .inputs import InputError, resolve_inputs

STATE_SCHEMA_V1 = "angle-stable-monitor-state-v1"
STATE_SCHEMA_V2 = "angle-stable-monitor-state-v2"
SUCCESS_STATUS = "CI_BUILD_SUCCEEDED"
PENDING_SUCCESS_STATUS = "CI_BUILD_SUCCEEDED_PENDING_STATE"
FAILED_STATUSES = {
    "CI_BUILD_FAILED", "CI_BUILD_INTERRUPTED", "ARTIFACT_MISSING_OR_EXPIRED",
    "ARTIFACT_METADATA_MISMATCH", "SOURCE_PIN_MISMATCH",
}
ACTIVE_STATUSES = {"STABLE_RELEASE_DETECTED", "RETRY_REQUESTED", "REACQUIRE_REQUESTED"}

_CODE_MODULES = {"artifact.py", "chromium.py", "inputs.py"}
_CODE_SCRIPTS = {
    "resolve-build-inputs.py", "resolve-chromium-source.py",
    "write-angle-manifest.py", "verify-angle-artifact.py",
    "update-angle-shader-version.py",
}
_COMMON_EFFECTIVE_PATHS = {
    ".gitattributes", "LICENSE", "scripts/build-and-verify-angle.sh",
    "scripts/build-angle-candidate.sh", "scripts/bootstrap-depot-tools.sh",
    "scripts/verify-artifact.sh", "scripts/verify-angle-binaries.sh",
    "scripts/validate-angle-build-tools.sh", "scripts/resolve-build-inputs.py",
    "scripts/resolve-chromium-source.py", "scripts/write-angle-manifest.py",
    "scripts/verify-angle-artifact.py", "src/maintenance_angle/artifact.py",
    "src/maintenance_angle/chromium.py", "src/maintenance_angle/inputs.py",
    "scripts/update-angle-shader-version.py",
}
_BUILD_WORKFLOW_STEPS = (
    "Resolve the exact Chromium release tag and ANGLE pin",
    "Build the two unsigned ANGLE libraries",
)


class MonitorStateError(ValueError):
    pass


class FingerprintError(MonitorStateError):
    pass


def _valid_version(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        version_key(value)
        return True
    except ValueError:
        return False


def _tracked_paths(root: Path) -> list[str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"], check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise FingerprintError("cannot inspect tracked effective build inputs") from exc
    try:
        paths = [item.decode("utf-8") for item in result.stdout.split(b"\0") if item]
    except UnicodeDecodeError as exc:
        raise FingerprintError("tracked input path is not UTF-8") from exc
    return sorted(paths)


def _is_effective_input(path: str) -> bool:
    if path in {".gitattributes", "LICENSE"}:
        return True
    if path.startswith(("licenses/", "tests/angle-policy/")):
        return True
    if path.startswith("scripts/"):
        name = Path(path).name
        return name in _CODE_SCRIPTS or name in {
            "build-and-verify-angle.sh", "build-angle-candidate.sh",
            "bootstrap-depot-tools.sh", "verify-artifact.sh",
            "verify-angle-binaries.sh", "validate-angle-build-tools.sh",
        }
    if path.startswith("src/maintenance_angle/"):
        return Path(path).name in _CODE_MODULES
    return False


def effective_input_paths(root: Path, chrome_version: str) -> list[str]:
    """Return actual build/verification files plus this version's selected inputs."""
    if not _valid_version(chrome_version):
        raise FingerprintError("candidate version is malformed")
    root = root.resolve(strict=True)
    tracked = set(_tracked_paths(root))
    required = _COMMON_EFFECTIVE_PATHS
    paths = {path for path in tracked if _is_effective_input(path)}
    missing = required.difference(tracked)
    if missing:
        raise FingerprintError("required effective build inputs are not tracked")
    catalog = root / "catalog"
    chrome_files = sorted((catalog / "chrome").glob("*.json"))
    matches = []
    chrome_entries = []
    for path in chrome_files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FingerprintError("Chrome source catalog cannot be inspected") from exc
        chrome_entries.append((path, data))
        if data.get("chrome_version") == chrome_version:
            matches.append((path, data))
    if len(matches) > 1:
        raise FingerprintError("Chrome source catalog selection is ambiguous")
    chromium_revision = "0" * 40
    if matches:
        chrome_path, chrome = matches[0]
        paths.add(chrome_path.relative_to(root).as_posix())
        chromium_revision = chrome.get("chromium_revision", chromium_revision)
        angle_revision = chrome.get("angle_revision")
        if not isinstance(angle_revision, str):
            raise FingerprintError("Chrome source catalog has no ANGLE pin")
    else:
        angle_revision = ""
        target_key = version_key(chrome_version)
        compatible_sources = []
        for path, item in chrome_entries:
            if (item.get("candidate_only") is not True or
                    not isinstance(item.get("candidate_inputs"), dict)):
                continue
            source_version = item.get("chrome_version")
            if not isinstance(source_version, str) or not _valid_version(source_version):
                raise FingerprintError("candidate Chrome source version cannot be inspected")
            if version_key(source_version) <= target_key:
                compatible_sources.append((path, item))
        if compatible_sources:
            newest_key = max(version_key(item["chrome_version"]) for _, item in compatible_sources)
            newest = [(path, item) for path, item in compatible_sources
                      if version_key(item["chrome_version"]) == newest_key]
            if len(newest) != 1:
                raise FingerprintError("candidate Chrome source mapping is ambiguous")
            source_path, source = newest[0]
            paths.add(source_path.relative_to(root).as_posix())
            chromium_revision = source.get("chromium_revision", chromium_revision)
            angle_revision = source.get("angle_revision", "")
        else:
            for path in sorted((catalog / "patchsets").glob("*.json")):
                try:
                    item = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise FingerprintError("candidate patch catalog cannot be inspected") from exc
                if item.get("candidate_for_new_angle") is True:
                    if angle_revision:
                        raise FingerprintError("candidate patch selection is ambiguous")
                    angle_revision = item.get("angle_revision", "")
        if (not isinstance(angle_revision, str) or len(angle_revision) != 40 or
                any(char not in "0123456789abcdef" for char in angle_revision)):
            raise FingerprintError("candidate source mapping has no exact ANGLE pin")
    try:
        resolved = resolve_inputs(catalog, chrome_version, chromium_revision,
                                  angle_revision, "0" * 40)
    except (InputError, OSError, json.JSONDecodeError) as exc:
        raise FingerprintError("selected version patch and recipe cannot be resolved") from exc
    for relative in (resolved["patch_path"],):
        path = (root / relative).resolve(strict=True)
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise FingerprintError("selected patch path escapes the repository") from exc
        paths.add(path.relative_to(root).as_posix())
    for directory, identifier in (("patchsets", resolved["patchset_id"]),
                                  ("recipes", resolved["recipe_id"])):
        matches_by_id = []
        for path in sorted((catalog / directory).glob("*.json")):
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise FingerprintError("selected catalog entry cannot be inspected") from exc
            if item.get("id") == identifier:
                matches_by_id.append(path)
        if len(matches_by_id) != 1:
            raise FingerprintError("selected patch or recipe catalog entry is ambiguous")
        paths.add(matches_by_id[0].relative_to(root).as_posix())
    for path in sorted((catalog / "angle-revisions").glob("*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FingerprintError("ANGLE source catalog cannot be inspected") from exc
        if item.get("revision") == angle_revision:
            paths.add(path.relative_to(root).as_posix())
    if resolved.get("recipe", {}).get("chrome_source"):
        source_version = resolved["recipe"]["chrome_source"]
        source_paths = []
        for path in chrome_files:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("chrome_version") == source_version:
                source_paths.append(path)
        if len(source_paths) != 1:
            raise FingerprintError("selected recipe source mapping is missing or ambiguous")
        paths.add(source_paths[0].relative_to(root).as_posix())
    return sorted(paths)


def _workflow_build_plan(root: Path, revision: str | None = None) -> bytes:
    """Return only the runner and the workflow steps that resolve/build inputs.

    Checkout depth, scheduling, state selection, and other monitor policy are
    deliberately outside this plan so scheduler-only edits cannot trigger a
    repeat build of the same selected inputs.
    """
    workflow_path = ".github/workflows/watch-chrome-stable.yml"
    if revision is None:
        try:
            raw = (root / workflow_path).read_bytes()
        except OSError as exc:
            raise FingerprintError("Stable build workflow cannot be inspected") from exc
    else:
        result = subprocess.run(
            ["git", "-C", str(root), "show", f"{revision}:{workflow_path}"],
            capture_output=True, check=False,
        )
        if result.returncode != 0:
            raise FingerprintError("prior Stable build workflow cannot be inspected")
        raw = result.stdout
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FingerprintError("Stable build workflow is not UTF-8") from exc
    job = re.search(r"(?ms)^  monitor-and-build:\n(.*?)(?=^  [A-Za-z0-9_-]+:|\Z)", text)
    if not job:
        raise FingerprintError("Stable build job is missing")
    body = job.group(1)
    runner = re.search(r"(?m)^    runs-on:\s*(.+?)\s*$", body)
    if not runner:
        raise FingerprintError("Stable build runner is missing")
    step_blocks: list[str] = []
    for name in _BUILD_WORKFLOW_STEPS:
        marker = f"      - name: {name}"
        start = body.find(marker)
        if start < 0:
            raise FingerprintError("Stable build workflow step is missing")
        end = re.search(r"(?m)^      - (?:name|uses):", body[start + len(marker):])
        stop = start + len(marker) + end.start() if end else len(body)
        block = body[start:stop].rstrip()
        step_blocks.append("\n".join(line.rstrip() for line in block.splitlines()))
    plan = "runner: " + runner.group(1).strip() + "\n" + "\n".join(step_blocks) + "\n"
    return plan.encode("utf-8")


def effective_input_fingerprint(root: Path, chrome_version: str) -> str:
    """Hash the effective common build code and selected version inputs only.

    Documentation, commit IDs, and patch/recipe files that this version will not
    use are excluded. Source pins are checked separately against the exact tag.
    """
    paths = effective_input_paths(root, chrome_version)
    root = root.resolve(strict=True)
    digest = hashlib.sha256()
    digest.update(b"angle-stable-selected-build-inputs-v3\0")
    digest.update(chrome_version.encode("ascii") + b"\0")
    for relative in paths:
        path = root / relative
        if path.is_symlink() or not path.is_file():
            raise FingerprintError("effective build input is missing or not a regular file")
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise FingerprintError("effective build input could not be inspected") from exc
        encoded = relative.encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(hashlib.sha256(content).digest())
    plan = _workflow_build_plan(root)
    digest.update(b"workflow-build-plan\0")
    digest.update(hashlib.sha256(plan).digest())
    return digest.hexdigest()


def effective_inputs_unchanged_since(root: Path, chrome_version: str,
                                     workflow_revision: str | None,
                                     previous_inputs: dict[str, Any] | None = None) -> bool | None:
    """Compare recorded old inputs with today's selected build inputs only.

    The saved failure metadata must prove what patch, recipe, and source pins
    were used. Scheduler code and unrelated catalog entries are excluded.
    ``None`` means the previous build cannot be compared safely.
    """
    if not isinstance(workflow_revision, str) or len(workflow_revision) != 40 or \
            any(char not in "0123456789abcdef" for char in workflow_revision):
        return None
    required = ("patchset_id", "patch_sha256", "recipe_id", "recipe_sha256",
                "selection_mode", "chromium_revision", "angle_revision")
    if not isinstance(previous_inputs, dict) or any(
        not isinstance(previous_inputs.get(key), str) or not previous_inputs[key]
        for key in required
    ):
        return None
    if any(not re.fullmatch(r"[0-9a-f]{64}", previous_inputs[key])
           for key in ("patch_sha256", "recipe_sha256")):
        return None
    if any(not re.fullmatch(r"[0-9a-f]{40}", previous_inputs[key])
           for key in ("chromium_revision", "angle_revision")):
        return None
    try:
        root = root.resolve(strict=True)
        paths = effective_input_paths(root, chrome_version)
        catalog = root / "catalog"
        source_matches = []
        for path in sorted((catalog / "chrome").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("chrome_version") == chrome_version:
                source_matches.append(data)
        if len(source_matches) > 1:
            return None
        if source_matches:
            source = source_matches[0]
            if (source.get("chromium_revision") != previous_inputs["chromium_revision"] or
                    source.get("angle_revision") != previous_inputs["angle_revision"]):
                return False
            chromium_revision = source["chromium_revision"]
            angle_revision = source["angle_revision"]
        else:
            chromium_revision = previous_inputs["chromium_revision"]
            angle_revision = previous_inputs["angle_revision"]
        resolved = resolve_inputs(catalog, chrome_version, chromium_revision,
                                  angle_revision, workflow_revision)
        current_inputs = {
            "patchset_id": resolved["patchset_id"], "patch_sha256": resolved["patch_sha256"],
            "recipe_id": resolved["recipe_id"], "recipe_sha256": resolved["recipe_sha256"],
            "selection_mode": resolved["selection_mode"],
            "chromium_revision": resolved["chromium_revision"],
            "angle_revision": resolved["angle_revision"],
        }
        if any(current_inputs[key] != previous_inputs[key] for key in required):
            return False
        old_plan = _workflow_build_plan(root, workflow_revision)
        current_plan = _workflow_build_plan(root)
        if old_plan != current_plan:
            return False
        exists = subprocess.run(["git", "-C", str(root), "cat-file", "-e",
                                 f"{workflow_revision}^{{commit}}"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if exists.returncode != 0:
            return None
        result = subprocess.run(["git", "-C", str(root), "diff", "--quiet",
                                 workflow_revision, "HEAD", "--", *paths],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    except (OSError, FingerprintError, InputError, json.JSONDecodeError, KeyError, TypeError):
        return None
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    return None


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "chrome_version", "platform", "architecture", "run_id", "status", "artifact_id",
        "artifact_name", "created_at",
        "expires_at", "chromium_revision", "angle_revision", "patchset_id", "patch_sha256",
        "recipe_id", "recipe_sha256", "selection_mode", "build_key", "workflow_revision",
        "effective_fingerprint", "device_compatibility", "adoption_status",
    )
    return {key: record[key] for key in fields if key in record}


def _fingerprint_history(*values: Any) -> list[str]:
    history: list[str] = []
    for value in values:
        if isinstance(value, list):
            for item in value:
                if item not in history:
                    history.append(item)
        elif isinstance(value, str) and value not in history:
            history.append(value)
    return history


def _attempt_history(outcome: dict[str, Any]) -> list[str]:
    # Accept the pre-release v2 spelling during local development of this schema.
    return outcome.get("attempted_fingerprints", outcome.get("automatic_attempt_fingerprints", []))


def _carry_attempt_metadata(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key in ("attempt_kind", "effective_fingerprint_scope", "requires_action",
                "source_pin_mismatch", "source_pin_mismatch_reason",
                "observed_chromium_revision", "observed_angle_revision"):
        if key in source:
            target[key] = source[key]


def normalize_state(state: dict[str, Any], *, final_state_artifact: bool = False) -> dict[str, Any]:
    """Validate and migrate v1 state without rolling back or dropping its records."""
    if not isinstance(state, dict) or state.get("schema") not in {STATE_SCHEMA_V1, STATE_SCHEMA_V2}:
        raise MonitorStateError("unsupported monitor state schema")
    records = state.get("records")
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        raise MonitorStateError("monitor state records are malformed")
    detected = state.get("last_detected_version")
    if not _valid_version(detected):
        raise MonitorStateError("monitor state has no valid last detected version")
    start = state.get("monitor_start_version", state.get("baseline"))
    if not _valid_version(start):
        raise MonitorStateError("monitor state has no valid start baseline")
    legacy_baseline = state.get("baseline", start)
    if not _valid_version(legacy_baseline):
        raise MonitorStateError("monitor state baseline is malformed")
    watermark = state.get("last_successful_version")
    if watermark is not None and not _valid_version(watermark):
        raise MonitorStateError("monitor state successful version is malformed")

    state["monitor_start_version"] = start
    state["baseline"] = state.get("baseline", start)
    state["schema"] = STATE_SCHEMA_V2

    successes = state.get("success_index", {})
    if not isinstance(successes, dict) or any(
        not _valid_version(version) or not isinstance(summary, dict)
        for version, summary in successes.items()
    ):
        raise MonitorStateError("monitor state success index is malformed")
    for version, summary in successes.items():
        if summary.get("status") != SUCCESS_STATUS:
            raise MonitorStateError("monitor state success index contains a non-success record")
        fingerprint = summary.get("effective_fingerprint")
        if fingerprint is not None and (not isinstance(fingerprint, str) or len(fingerprint) != 64 or
                                        any(char not in "0123456789abcdef" for char in fingerprint)):
            raise MonitorStateError("monitor state success index has a malformed effective-input fingerprint")
        if watermark is None or version_key(version) > version_key(watermark):
            watermark = version
    outcomes = state.get("candidate_outcomes", {})
    if not isinstance(outcomes, dict) or any(
        not _valid_version(version) or not isinstance(outcome, dict)
        for version, outcome in outcomes.items()
    ):
        raise MonitorStateError("monitor state candidate ledger is malformed")
    for outcome in outcomes.values():
        attempts = _attempt_history(outcome)
        if (not isinstance(attempts, list) or any(
            not isinstance(item, str) or len(item) != 64 or
            any(char not in "0123456789abcdef" for char in item) for item in attempts
        )):
            raise MonitorStateError("monitor state attempt fingerprint history is malformed")

    attempt_histories = {
        version: _fingerprint_history(_attempt_history(outcome))
        for version, outcome in outcomes.items()
    }
    for version, summary in successes.items():
        fingerprint = summary.get("effective_fingerprint")
        if isinstance(fingerprint, str):
            attempt_histories[version] = _fingerprint_history(attempt_histories.get(version, []), fingerprint)

    for record in records:
        version = record.get("chrome_version")
        if version is not None and not _valid_version(version):
            raise MonitorStateError("monitor state contains an invalid recorded Chrome version")
        fingerprint = record.get("effective_fingerprint")
        if fingerprint is not None and (not isinstance(fingerprint, str) or len(fingerprint) != 64 or
                                        any(char not in "0123456789abcdef" for char in fingerprint)):
            raise MonitorStateError("monitor state contains a malformed effective-input fingerprint")
        record_attempts = record.get("attempted_fingerprints", [])
        if (not isinstance(record_attempts, list) or any(
            not isinstance(item, str) or len(item) != 64 or
            any(char not in "0123456789abcdef" for char in item) for item in record_attempts
        )):
            raise MonitorStateError("monitor state record attempt fingerprint history is malformed")
        if not _valid_version(version):
            continue
        status = record.get("status")
        history = _fingerprint_history(attempt_histories.get(version, []), record_attempts)
        if status in ACTIVE_STATUSES | FAILED_STATUSES | {SUCCESS_STATUS, PENDING_SUCCESS_STATUS}:
            history = _fingerprint_history(history, fingerprint)
        attempt_histories[version] = history
        if status == PENDING_SUCCESS_STATUS and final_state_artifact:
            run_id = str(record.get("run_id", ""))
            expected_name = f"angle-macos-x86_64-chrome-{version}-run-{run_id}"
            if (not run_id or isinstance(record.get("artifact_id"), bool) or
                    not isinstance(record.get("artifact_id"), int) or record["artifact_id"] <= 0 or
                    record.get("artifact_name") != expected_name or
                    not isinstance(record.get("created_at"), str) or
                    not isinstance(record.get("expires_at"), str)):
                raise MonitorStateError("pending success lacks confirmed Stable artifact metadata")
            record["status"] = SUCCESS_STATUS
            status = SUCCESS_STATUS
        elif status == PENDING_SUCCESS_STATUS:
            previous = outcomes.get(version, {})
            outcomes[version] = {
                "status": "IN_PROGRESS", "run_id": str(record.get("run_id", "")),
                "effective_fingerprint": record.get("effective_fingerprint"),
                "source_pins": _source_pins(record, previous.get("source_pins")),
                "source_pin_run_id": _source_pin_run_id(record, previous.get("source_pin_run_id")),
                "attempted_fingerprints": history,
            }
            _carry_attempt_metadata(outcomes[version], record)
        if status == SUCCESS_STATUS:
            if watermark is None or version_key(version) > version_key(watermark):
                watermark = version
            old = successes.get(version)
            if old is None or str(record.get("created_at", "")) >= str(old.get("created_at", "")):
                successes[version] = _summary(record)
            outcomes[version] = {
                "status": SUCCESS_STATUS, "run_id": str(record.get("run_id", "")),
                "effective_fingerprint": record.get("effective_fingerprint"),
                "source_pins": _source_pins(record, outcomes.get(version, {}).get("source_pins")),
                "source_pin_run_id": _source_pin_run_id(
                    record, outcomes.get(version, {}).get("source_pin_run_id")),
                "attempted_fingerprints": history,
            }
            _carry_attempt_metadata(outcomes[version], record)
        elif status in FAILED_STATUSES:
            previous = outcomes.get(version, {})
            outcome = {
                "status": status, "run_id": str(record.get("run_id", "")),
                "effective_fingerprint": record.get("effective_fingerprint"),
                "failure_stage": record.get("failure_stage") or record.get("reason"),
                "source_pins": _source_pins(record, previous.get("source_pins")),
                "source_pin_run_id": _source_pin_run_id(record, previous.get("source_pin_run_id")),
                "attempted_fingerprints": history,
            }
            for key in ("patchset_id", "patch_sha256", "recipe_id", "recipe_sha256",
                        "selection_mode", "workflow_revision", "build_key"):
                if key in record:
                    outcome[key] = record[key]
            for key in ("requires_action", "auto_retry_suppressed", "auto_retry_suppression_reason"):
                if key in record:
                    outcome[key] = record[key]
            _carry_attempt_metadata(outcome, record)
            if not isinstance(outcome["effective_fingerprint"], str):
                outcome.update({"auto_retry_blocked": True,
                                "auto_retry_block_reason": "legacy-failure-fingerprint-unavailable"})
                record.setdefault("auto_retry_suppressed", True)
                record.setdefault("auto_retry_suppression_reason", outcome["auto_retry_block_reason"])
            outcomes[version] = outcome
        elif status in ACTIVE_STATUSES:
            previous = outcomes.get(version, {})
            outcomes[version] = {
                "status": "IN_PROGRESS", "run_id": str(record.get("run_id", "")),
                "effective_fingerprint": record.get("effective_fingerprint"),
                "source_pins": _source_pins(record, previous.get("source_pins")),
                "source_pin_run_id": _source_pin_run_id(record, previous.get("source_pin_run_id")),
                "attempted_fingerprints": history,
            }
            _carry_attempt_metadata(outcomes[version], record)

    if final_state_artifact:
        for version, outcome in list(outcomes.items()):
            if outcome.get("status") == PENDING_SUCCESS_STATUS:
                outcome["status"] = "IN_PROGRESS"
    if watermark is not None and watermark not in successes:
        raise MonitorStateError("successful version watermark has no formal success record")
    state["last_successful_version"] = watermark
    state["success_index"] = successes
    state["candidate_outcomes"] = outcomes
    return state


def _source_pins(record: dict[str, Any], fallback: Any = None) -> dict[str, str] | None:
    chromium = record.get("chromium_revision")
    angle = record.get("angle_revision")
    if isinstance(chromium, str) and isinstance(angle, str):
        return {"chromium_revision": chromium, "angle_revision": angle}
    expected = record.get("expected_source_pins")
    if isinstance(expected, dict):
        chromium = expected.get("chromium_revision")
        angle = expected.get("angle_revision")
        if isinstance(chromium, str) and isinstance(angle, str):
            return {"chromium_revision": chromium, "angle_revision": angle}
    if isinstance(fallback, dict):
        chromium = fallback.get("chromium_revision")
        angle = fallback.get("angle_revision")
        if isinstance(chromium, str) and isinstance(angle, str):
            return {"chromium_revision": chromium, "angle_revision": angle}
    return None


def _source_pin_run_id(record: dict[str, Any], fallback: Any = None) -> str | None:
    for key in ("source_resolution_run_id", "retry_source_pin_run_id",
                "expected_source_pin_run_id", "reacquire_of_run_id"):
        value = record.get(key)
        if isinstance(value, str) and value:
            return value
    if record.get("chromium_revision") and record.get("angle_revision"):
        value = record.get("run_id")
        if isinstance(value, str) and value:
            return value
    return fallback if isinstance(fallback, str) and fallback else None


def update_outcome(state: dict[str, Any], record: dict[str, Any]) -> None:
    """Mirror non-success decisions outside the bounded per-run records array."""
    version = record.get("chrome_version")
    if not _valid_version(version):
        raise MonitorStateError("version record has no exact Chrome version")
    if record.get("status") == SUCCESS_STATUS:
        raise MonitorStateError("formal success can only be promoted from a validated final-state artifact")
    state = normalize_state(state)
    status = record.get("status")
    previous_outcome = state["candidate_outcomes"].get(version, {})
    history = _fingerprint_history(
        _attempt_history(previous_outcome) if isinstance(previous_outcome, dict) else [],
        record.get("attempted_fingerprints", []),
    )
    if status in ACTIVE_STATUSES | FAILED_STATUSES | {SUCCESS_STATUS, PENDING_SUCCESS_STATUS}:
        history = _fingerprint_history(history, record.get("effective_fingerprint"))
    record["attempted_fingerprints"] = history
    if status == PENDING_SUCCESS_STATUS:
        state["candidate_outcomes"][version] = {
            "status": PENDING_SUCCESS_STATUS, "run_id": str(record.get("run_id", "")),
            "effective_fingerprint": record.get("effective_fingerprint"),
            "source_pins": _source_pins(record, previous_outcome.get("source_pins")),
            "source_pin_run_id": _source_pin_run_id(record, previous_outcome.get("source_pin_run_id")),
            "attempted_fingerprints": history,
        }
        _carry_attempt_metadata(state["candidate_outcomes"][version], record)
    elif status in FAILED_STATUSES:
        outcome = {
            "status": status, "run_id": str(record.get("run_id", "")),
            "effective_fingerprint": record.get("effective_fingerprint"),
            "failure_stage": record.get("failure_stage") or record.get("reason"),
            "source_pins": _source_pins(record, previous_outcome.get("source_pins")),
            "source_pin_run_id": _source_pin_run_id(record, previous_outcome.get("source_pin_run_id")),
            "attempted_fingerprints": history,
        }
        for key in ("patchset_id", "patch_sha256", "recipe_id", "recipe_sha256",
                    "selection_mode", "workflow_revision", "build_key"):
            if key in record:
                outcome[key] = record[key]
        _carry_attempt_metadata(outcome, record)
        if not outcome["effective_fingerprint"]:
            outcome.update({"auto_retry_blocked": True,
                            "auto_retry_block_reason": "legacy-failure-fingerprint-unavailable"})
        state["candidate_outcomes"][version] = outcome
    elif status in ACTIVE_STATUSES:
        state["candidate_outcomes"][version] = {
            "status": "IN_PROGRESS", "run_id": str(record.get("run_id", "")),
            "effective_fingerprint": record.get("effective_fingerprint"),
            "source_pins": _source_pins(record, previous_outcome.get("source_pins")),
            "source_pin_run_id": _source_pin_run_id(record, previous_outcome.get("source_pin_run_id")),
            "attempted_fingerprints": history,
        }
        _carry_attempt_metadata(state["candidate_outcomes"][version], record)


def confirm_final_state(state: dict[str, Any]) -> dict[str, Any]:
    """A final state artifact proves the pending success index was persisted."""
    return normalize_state(state, final_state_artifact=True)


def comparison_baseline(state: dict[str, Any]) -> str:
    """Use the later of the explicit start boundary and formal success watermark."""
    start = state["monitor_start_version"]
    successful = state.get("last_successful_version")
    if successful is None or version_key(successful) < version_key(start):
        return start
    return successful
