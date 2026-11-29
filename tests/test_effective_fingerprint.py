import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.maintenance_angle import monitor_policy


ROOT = Path(__file__).resolve().parents[1]
VERSION = "158.0.8127.37"


class EffectiveFingerprintTests(unittest.TestCase):
    def make_tree(self, root: Path) -> list[str]:
        names = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"]).split(b"\0")
        tracked = [name.decode() for name in names if name]
        selected = [path for path in tracked if (
            path in {".gitattributes", "LICENSE", ".github/workflows/watch-chrome-stable.yml"} or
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
                initial = monitor_policy.effective_input_fingerprint(root, VERSION)

                (root / "README.md").write_text("documentation-only change")
                (root / "catalog/README.md").write_text("catalog prose only")
                after_docs = monitor_policy.effective_input_fingerprint(root, VERSION)

                other_recipe = root / "catalog/recipes/macos-x64-metal-v1.json"
                recipe_data = json.loads(other_recipe.read_text())
                recipe_data["gn_args"]["symbol_level"] = 1
                other_recipe.write_text(json.dumps(recipe_data))
                other_patch = root / "patches/metal-family1-v1/runtime.patch"
                other_patch.write_text(other_patch.read_text() + "\n# unrelated baseline patch change\n")
                after_other_version = monitor_policy.effective_input_fingerprint(root, VERSION)

                selected_recipe = root / "catalog/recipes/macos-x64-metal-158-v1.json"
                recipe_data = json.loads(selected_recipe.read_text())
                recipe_data["gn_args"]["symbol_level"] = 1
                selected_recipe.write_text(json.dumps(recipe_data))
                after_selected_recipe = monitor_policy.effective_input_fingerprint(root, VERSION)

                patch_catalog = root / "catalog/patchsets/metal-family1-158-v1.json"
                patch_data = json.loads(patch_catalog.read_text())
                patch_path = root / patch_data["patch_path"]
                patch_path.write_text(patch_path.read_text() + "\n# selected patch change\n")
                import hashlib
                patch_data["patch_sha256"] = hashlib.sha256(patch_path.read_bytes()).hexdigest()
                patch_catalog.write_text(json.dumps(patch_data))
                after_selected_patch = monitor_policy.effective_input_fingerprint(root, VERSION)

                bootstrap = root / "scripts/bootstrap-depot-tools.sh"
                bootstrap.write_text(bootstrap.read_text() + "\n# dependency initialization changed\n")
                after_dependency_init = monitor_policy.effective_input_fingerprint(root, VERSION)

                build_script = root / "scripts/build-angle-candidate.sh"
                build_script.write_text(build_script.read_text() + "\n# build behavior changed\n")
                after_build_code = monitor_policy.effective_input_fingerprint(root, VERSION)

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
                    monitor_policy.effective_input_fingerprint(root, VERSION)


if __name__ == "__main__":
    unittest.main()
