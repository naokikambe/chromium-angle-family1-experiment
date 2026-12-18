# Catalog selection and hashes

The catalog stores exact source mappings and separately identifies defaults for unregistered Chrome/ANGLE revisions. The resolver does not use file order.

## Known Chrome versions

Each `chrome/*.json` entry records the exact Chromium and ANGLE pins plus a `baseline_inputs` object with the required `patchset_id`, `patch_sha256`, `recipe_id`, and `recipe_sha256`. The resolver uses these bindings for known versions and rejects missing, duplicate, inconsistent, or hash-mismatched records.

A source record with `candidate_only: true` is an exact pin record for investigation and retry checks. It deliberately has no `baseline_inputs` and is never resolved as a fixed reproduction. A candidate record may include a `candidate_inputs` pair to pin a version-specific patchset and recipe. The resolver uses it for the exact recorded version, and reuses the newest earlier candidate pair when an unregistered Chrome version resolves to the same ANGLE pin. This lets a Chrome patch-level advance keep using its reviewed compatibility patch and any required shader API increment. If no earlier candidate mapping matches the ANGLE pin, the resolver selects the unique candidate defaults with `new-revision-candidate` mode. Chrome 158 remains bound to its existing non-incrementing patch; Chrome 159.0.8154.113 has an exact source-to-recipe binding, and new unregistered Chrome/ANGLE pairs use the dynamic 159 patch and recipe by default.

The patch hash is SHA-256 over the patch file bytes. The recipe hash is SHA-256 over canonical JSON (`sort_keys=True`, compact separators, UTF-8) after removing only `candidate_default`. That field selects a recipe for unregistered versions and does not change the build itself. The recipe ID and every other recipe field remain covered by the digest.

## Unregistered versions and explicit trials

For an unregistered version without a matching candidate-only ANGLE pin, exactly one patchset must have `candidate_for_new_angle: true` and exactly one recipe must have `candidate_default: true`. Those entries form the reviewed default pair. A dynamic shader API patch may be paired with a recipe for another exact ANGLE source revision because the patch reads and increments `ANGLE_SH_VERSION` from the checked-out source at build time. The default recipe still points to its candidate-only seed source mapping rather than a fixed baseline source record. Zero or multiple default choices stop resolution.

An operator may pass both a patchset ID and a recipe ID to run a separate input trial. The manifest and build key label that selection as `explicit-known-version-trial` or `explicit-unlisted-revision-trial`; an explicit trial is not a reproduction of a known baseline. Normal known-version reproduction uses `catalog-baseline`, while automatic new-version candidate builds use `new-revision-candidate`.
