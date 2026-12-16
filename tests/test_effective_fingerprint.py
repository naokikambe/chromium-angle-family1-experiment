import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.maintenance_angle import monitor_policy
from src.maintenance_angle.inputs import resolve_inputs


ROOT = Path(__file__).resolve().parents[1]
VERSION = "158.0.8127.37"
UNLISTED_159 = "159.0.8154.60"
CHROMIUM_158 = "b8c2be851f62f6a394ec57955d7f31335d7cb6d4"
ANGLE_158 = "1f6526a566c27c7c33aa73a78517450a4a2a1714"
CHROMIUM_159 = "feb46ee808abee961e9321277b70b55697d3f8ad"
ANGLE_159 = "2ec7b6db14f29fe82a4e69f8037811717b9cd92f"


class EffectiveFingerprintTests(unittest.TestCase):
    def make_tree(self, root: Path) -> list[str]:
        names = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"]).split(b"\0")
        tracked = [name.decode() for name in names if name]
        selected = [path for path in tracked if (
            path in {".gitattributes", "LICENSE", ".github/workflows/watch-chrome-stable.yml"} or
            path == "scripts/update-angle-shader-version.py" or
            path.startswith(("catalog/", "patches/", "licenses/", "tests/angle-policy/")) or
            monitor_policy._is_effective_input(path)
        )]
        for relative in selected:
            source, target = ROOT / relative, root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        return selected

    def test_docs_and_unselected_version_inputs_do_not_change_fingerprint(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tracked = self.make_tree(root)
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                initial = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

                (root / "README.md").write_text("documentation-only change")
                (root / "catalog/README.md").write_text("catalog prose only")
                after_docs = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

                other_recipe = root / "catalog/recipes/macos-x64-metal-v1.json"
                recipe_data = json.loads(other_recipe.read_text())
                recipe_data["gn_args"]["symbol_level"] = 1
                other_recipe.write_text(json.dumps(recipe_data))
                other_patch = root / "patches/metal-family1-v1/runtime.patch"
                other_patch.write_text(other_patch.read_text() + "\n# unrelated baseline patch change\n")
                after_other_version = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

                selected_recipe = root / "catalog/recipes/macos-x64-metal-158-v1.json"
                recipe_data = json.loads(selected_recipe.read_text())
                recipe_data["gn_args"]["symbol_level"] = 1
                selected_recipe.write_text(json.dumps(recipe_data))
                after_selected_recipe = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

                patch_catalog = root / "catalog/patchsets/metal-family1-158-v1.json"
                patch_data = json.loads(patch_catalog.read_text())
                patch_path = root / patch_data["patch_path"]
                patch_path.write_text(patch_path.read_text() + "\n# selected patch change\n")
                import hashlib
                patch_data["patch_sha256"] = hashlib.sha256(patch_path.read_bytes()).hexdigest()
                patch_catalog.write_text(json.dumps(patch_data))
                after_selected_patch = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

                bootstrap = root / "scripts/bootstrap-depot-tools.sh"
                bootstrap.write_text(bootstrap.read_text() + "\n# dependency initialization changed\n")
                after_dependency_init = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

                build_script = root / "scripts/build-angle-candidate.sh"
                build_script.write_text(build_script.read_text() + "\n# build behavior changed\n")
                after_build_code = monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

            self.assertEqual(initial, after_docs)
            self.assertEqual(initial, after_other_version)
            self.assertNotEqual(initial, after_selected_recipe)
            self.assertNotEqual(after_selected_recipe, after_selected_patch)
            self.assertNotEqual(after_selected_patch, after_dependency_init)
            self.assertNotEqual(after_dependency_init, after_build_code)

    def test_fingerprint_fails_closed_if_required_input_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tracked = ["scripts/angle-monitor.py"]
            (root / tracked[0]).parent.mkdir(parents=True)
            (root / tracked[0]).write_text("stub")
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                with self.assertRaises(monitor_policy.FingerprintError):
                    monitor_policy.effective_input_fingerprint(root, VERSION, CHROMIUM_158, ANGLE_158)

    def test_159_fingerprint_covers_its_patch_and_shader_version_processor(self):
        version = "159.0.8154.59"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tracked = self.make_tree(root)
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                paths = monitor_policy.effective_input_paths(root, version, CHROMIUM_159, ANGLE_159)
                initial = monitor_policy.effective_input_fingerprint(root, version, CHROMIUM_159, ANGLE_159)
                self.assertIn("scripts/update-angle-shader-version.py", paths)
                self.assertNotIn("scripts/prepare-pr-angle-inputs.py", paths)
                self.assertIn("patches/metal-family1-159-v1/runtime.patch", paths)
                pr_helper = root / "scripts/prepare-pr-angle-inputs.py"
                pr_helper.write_text("# PR-only preparation behavior changed\n")
                after_pr_helper = monitor_policy.effective_input_fingerprint(root, version, CHROMIUM_159, ANGLE_159)
                self.assertEqual(initial, after_pr_helper)

                updater = root / "scripts/update-angle-shader-version.py"
                updater.write_text(updater.read_text() + "\n# effective build behavior changed\n")
                after_updater = monitor_policy.effective_input_fingerprint(root, version, CHROMIUM_159, ANGLE_159)
                self.assertNotEqual(after_pr_helper, after_updater)

                patch_path = root / "patches/metal-family1-159-v1/runtime.patch"
                patch_path.write_text(patch_path.read_text() + "\n# selected compatibility input changed\n")
                patch_catalog = root / "catalog/patchsets/metal-family1-159-v1.json"
                patch_data = json.loads(patch_catalog.read_text())
                import hashlib
                patch_data["patch_sha256"] = hashlib.sha256(patch_path.read_bytes()).hexdigest()
                patch_catalog.write_text(json.dumps(patch_data, sort_keys=True))
                self.assertNotEqual(after_updater, monitor_policy.effective_input_fingerprint(
                    root, version, CHROMIUM_159, ANGLE_159))

    def test_unlisted_newer_chrome_version_uses_deps_pin_to_select_159_dynamic_patch(self):
        version = UNLISTED_159
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tracked = self.make_tree(root)
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                paths = monitor_policy.effective_input_paths(root, version, CHROMIUM_159, ANGLE_159)
                resolved = resolve_inputs(root / "catalog", version, CHROMIUM_159, ANGLE_159, "0" * 40)
            self.assertIn("catalog/chrome/159.0.8154.59.json", paths)
            self.assertIn("catalog/patchsets/metal-family1-159-v1.json", paths)
            self.assertIn("catalog/recipes/macos-x64-metal-159-v1.json", paths)
            self.assertIn("patches/metal-family1-159-v1/runtime.patch", paths)
            self.assertTrue(resolved["patch_increment_shader_api_version"])
            self.assertIn("scripts/update-angle-shader-version.py", paths)
            self.assertNotIn("patches/metal-family1-158-v1/runtime.patch", paths)
            self.assertNotIn("scripts/prepare-pr-angle-inputs.py", paths)

    def test_unlisted_version_with_158_deps_pin_fingerprints_only_the_selected_158_pair(self):
        version = UNLISTED_159
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tracked = self.make_tree(root)
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                paths = monitor_policy.effective_input_paths(root, version, CHROMIUM_159, ANGLE_158)
                initial = monitor_policy.effective_input_fingerprint(root, version, CHROMIUM_159, ANGLE_158)
            self.assertIn("catalog/patchsets/metal-family1-158-v1.json", paths)
            self.assertIn("catalog/recipes/macos-x64-metal-158-v1.json", paths)
            self.assertIn("patches/metal-family1-158-v1/runtime.patch", paths)
            self.assertNotIn("catalog/patchsets/metal-family1-159-v1.json", paths)
            self.assertNotIn("patches/metal-family1-159-v1/runtime.patch", paths)
            self.assertNotIn("scripts/update-angle-shader-version.py", paths)

            patch_path = root / "patches/metal-family1-159-v1/runtime.patch"
            patch_path.write_text(patch_path.read_text() + "\n# unselected 159 patch change\n")
            catalog_path = root / "catalog/patchsets/metal-family1-159-v1.json"
            catalog_data = json.loads(catalog_path.read_text())
            import hashlib
            catalog_data["patch_sha256"] = hashlib.sha256(patch_path.read_bytes()).hexdigest()
            catalog_path.write_text(json.dumps(catalog_data, sort_keys=True))
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                after_unselected = monitor_policy.effective_input_fingerprint(
                    root, version, CHROMIUM_159, ANGLE_158)
            self.assertEqual(initial, after_unselected)

            patch_path = root / "patches/metal-family1-158-v1/runtime.patch"
            patch_path.write_text(patch_path.read_text() + "\n# selected 158 patch change\n")
            catalog_path = root / "catalog/patchsets/metal-family1-158-v1.json"
            catalog_data = json.loads(catalog_path.read_text())
            catalog_data["patch_sha256"] = hashlib.sha256(patch_path.read_bytes()).hexdigest()
            catalog_path.write_text(json.dumps(catalog_data, sort_keys=True))
            with patch.object(monitor_policy, "_tracked_paths", return_value=tracked):
                after_selected = monitor_policy.effective_input_fingerprint(
                    root, version, CHROMIUM_159, ANGLE_158)
            self.assertNotEqual(after_unselected, after_selected)

    def test_scheduler_only_history_changes_do_not_trigger_a_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_tree(root)
            (root / "scripts/angle-monitor.py").write_text("# monitor selector\n")
            (root / "src/maintenance_angle/monitor_policy.py").write_text("# scheduler policy\n")
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Synthetic Test"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "synthetic@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "initial selected build inputs"], check=True)
            prior_revision = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
            pins = {"chromium_revision": "b8c2be851f62f6a394ec57955d7f31335d7cb6d4",
                    "angle_revision": "1f6526a566c27c7c33aa73a78517450a4a2a1714"}
            previous = resolve_inputs(root / "catalog", VERSION, pins["chromium_revision"],
                                      pins["angle_revision"], prior_revision)
            previous.update(pins)

            monitor_code = root / "scripts/angle-monitor.py"
            monitor_code.write_text("# monitor selector changed\n")
            policy_code = root / "src/maintenance_angle/monitor_policy.py"
            policy_code.write_text("# scheduler policy changed\n")
            workflow = root / ".github/workflows/watch-chrome-stable.yml"
            workflow.write_text(workflow.read_text().replace("fetch-depth: 0", "fetch-depth: 1")
                                .replace("'17 */6 * * *'", "'18 */6 * * *'"))
            (root / "README.md").write_text("documentation changed\n")
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "scheduler-only changes"], check=True)
            self.assertTrue(monitor_policy.effective_inputs_unchanged_since(
                root, VERSION, prior_revision, previous, pins))

            other_recipe = root / "catalog/recipes/macos-x64-metal-v1.json"
            other_recipe_data = json.loads(other_recipe.read_text())
            other_recipe_data["gn_args"]["symbol_level"] = 1
            other_recipe.write_text(json.dumps(other_recipe_data, sort_keys=True) + "\n")
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "unselected recipe changed"], check=True)
            self.assertTrue(monitor_policy.effective_inputs_unchanged_since(
                root, VERSION, prior_revision, previous, pins))

            recipe_path = root / "catalog/recipes/macos-x64-metal-158-v1.json"
            recipe_data = json.loads(recipe_path.read_text())
            recipe_data["gn_args"]["symbol_level"] = 1
            recipe_path.write_text(json.dumps(recipe_data, sort_keys=True) + "\n")
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "selected recipe changed"], check=True)
            self.assertFalse(monitor_policy.effective_inputs_unchanged_since(
                root, VERSION, prior_revision, previous, pins))


if __name__ == "__main__":
    unittest.main()
