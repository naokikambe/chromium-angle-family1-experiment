# Architecture

## Repository role

The maintained output is a pair of unsigned ANGLE dynamic libraries for an exact Chrome Stable version and macOS architecture. The repo stores public source pins, the Family 1 patch, the recipe, tests, and generic local tooling in `src/maintenance_angle/`. It does not store Chrome apps, generated binaries, user profiles, signing material, private receipts, or device observations.

## Processing paths

```mermaid
flowchart LR
  VH[Mac Stable release data] --> TAG[Exact Chromium tag]
  TAG --> DEPS[chrome/VERSION and DEPS pins]
  DEPS --> PATCH[Fixed patch and source checks]
  PATCH --> POLICY[Synthetic Family 1 policy tests]
  POLICY --> BUILD[Two-library ANGLE build]
  BUILD --> VERIFY[Manifest, license, architecture, unsigned checks]
  VERIFY --> PUBLISH[Upload candidate artifact]
  PUBLISH --> INDEX[Persist successful index and state]
  INDEX --> WATERMARK[Advance last successful version]
  INDEX -. manual exact-version fetch .-> LOCAL[Owner-selected Chrome copy]
  LOCAL --> SIGN[Owner signing, strict verification]
  SIGN --> ACCEPT[Owner device acceptance and adoption decision]
```

The monitor keeps four separate pieces of state: `last_detected_version` is a history marker; `monitor_start_version` is the configured starting boundary and is not a success; `last_successful_version` is the comparison watermark; and the per-version candidate ledger retains attempts, fingerprints, failure reasons, and source pins. Detection and checkpoints do not move the success watermark. A new success is first written as `CI_BUILD_SUCCEEDED_PENDING_STATE`; only a validated build artifact and manifest followed by publication of the final monitor-state artifact can be promoted to `CI_BUILD_SUCCEEDED` and advance the watermark when that final artifact is read back. A PR artifact is not eligible for this path.

The candidate ledger records exact-version failed/interrupted attempts and suppresses matching automatic retries with `ACTION_REQUIRED`. Scheduled monitoring selects the newest fully rolled out Mac Stable above the formal success watermark and assesses only that version during the run. A failed latest version can be retried once after its selected build inputs change. If it is held because its inputs are unchanged or cannot be compared, the monitor persists the reason and ends the run with `ACTION_REQUIRED`; a newer eligible release is selected on the next scheduled run. Failed versions below the watermark and partially served releases are not selected. An interrupted checkpoint is converted to a failed attempt with its checkpoint fingerprint, so trimming recent records does not allow a duplicate. A successful record is never erased by a later failed attempt for the same Chrome version. CI success still reports `device_compatibility=not-assessed` and `adoption_status=not-assessed`.

## Source of truth

`catalog/chrome/` maps a Chrome four-part version to its Chromium commit, DEPS-pinned ANGLE commit, and exact baseline patchset/recipe IDs and hashes. `catalog/angle-revisions/` records ANGLE source revisions. `catalog/patchsets/` binds the patch hash, source blobs, ordered diff paths, and the default-selection marker for unregistered ANGLE. `catalog/recipes/` fixes target, runner, Xcode/SDK, GN arguments, depot_tools revision, and the new-version default marker. Known versions use their source-record binding; unregistered versions require one unique candidate patchset and recipe pair. Ambiguous or missing mappings fail closed, and an explicit alternate pair is marked as a trial. Build keys hash the selected source, patch, recipe, selection mode, and workflow commit.

The catalog is reviewed source, not an automated database. The automatic-retry fingerprint hashes the exact Chrome version plus build and verification scripts/modules, dependency initialization, license files and synthetic policy tests, that version's selected Chrome/ANGLE source mapping, patchset, patch bytes and recipe, and only the workflow steps that resolve the source and run the build. It hashes file contents, not the workflow commit SHA; documentation, scheduler-only changes and unselected patch/recipe changes do not create a new retry condition. A prior fingerprint is compared using the recorded selected input IDs, hashes, source pins and workflow revision; unavailable evidence holds the version for attention. Failures without a fingerprint are not automatically migrated. The exact Chromium and ANGLE pins are separately recorded and compared; a different pin for the same Chrome version stops before build. The monitor writes no catalog changes, commits, PRs, issues, tags, releases, or notifications.

## Supported entrypoints and retired experiments

The supported workflow entrypoints are the Stable monitor/candidate builder, read-only pull request validation, and fixed Chrome 156 baseline reproduction. The local helper is `scripts/local-angle.py`.

The maintenance migration removed the old standalone ANGLE, Phase 3D, full-Chromium diagnostic, preflight, test-stub, and unsigned-browser workflows together with their dedicated support files. Shared CDP and synthetic media/WebGL probes remain under `src/probes/` and use package imports; they no longer import from `scripts/page-recovery`. Removing source files from the maintained tree did not erase old workflow runs or artifacts, or copies on other branches.

Publication privacy files and hooks remain unchanged. Work on maintenance changes starts from a verified current `main` tip in a dedicated local repair branch. The existing safe-push rules remain in force; no earlier branch or PR approval carries over to new work. Commit, publication, PR operations, and integration each require their applicable separate owner approval. See the [publication plan](main-publication-plan.md).
