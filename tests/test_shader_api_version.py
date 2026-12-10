import importlib.util
from pathlib import Path
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/update-angle-shader-version.py"
SPEC = importlib.util.spec_from_file_location("update_angle_shader_version", SCRIPT)
update = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update)


class ShaderApiVersionTests(unittest.TestCase):
    def run_update(self, source, patch="diff --git a/file b/file\n"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        header = root / "ShaderLang.h"
        compatibility_patch = root / "compatibility.patch"
        header.write_text(source, encoding="utf-8")
        compatibility_patch.write_text(patch, encoding="utf-8")
        result = update.increment_shader_api_version(header, compatibility_patch)
        return result, source, header.read_text(encoding="utf-8")

    def test_increments_distinct_integer_values_and_changes_only_one_line(self):
        for old, new in ((1, 2), (426, 427), (428, 429), (2147483647, 2147483648)):
            with self.subTest(old=old):
                source = f"// header\n#define ANGLE_SH_VERSION {old}\nenum X {{}};\n"
                result, before, after = self.run_update(source)
                self.assertEqual(result, (old, new))
                before_lines, after_lines = before.splitlines(), after.splitlines()
                self.assertEqual(len(before_lines), len(after_lines))
                self.assertEqual([(a, b) for a, b in zip(before_lines, after_lines) if a != b],
                                 [(f"#define ANGLE_SH_VERSION {old}",
                                   f"#define ANGLE_SH_VERSION {new}")])

    def test_missing_definition_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            header, patch = root / "ShaderLang.h", root / "patch"
            header.write_text("#define OTHER 1\n")
            patch.write_text("patch\n")
            with self.assertRaisesRegex(update.VersionUpdateError, "missing"):
                update.increment_shader_api_version(header, patch)

    def test_duplicate_definitions_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            header, patch = root / "ShaderLang.h", root / "patch"
            header.write_text("#define ANGLE_SH_VERSION 428\n#define ANGLE_SH_VERSION 429\n")
            patch.write_text("patch\n")
            with self.assertRaisesRegex(update.VersionUpdateError, "duplicated"):
                update.increment_shader_api_version(header, patch)

    def test_unexpected_definition_formats_are_rejected(self):
        for definition in ("#define ANGLE_SH_VERSION 0x1", "#define ANGLE_SH_VERSION 428 // comment",
                           "#define ANGLE_SH_VERSION", "# define ANGLE_SH_VERSION 428"):
            with self.subTest(definition=definition), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                header, patch = root / "ShaderLang.h", root / "patch"
                header.write_text(definition + "\n")
                patch.write_text("patch\n")
                with self.assertRaisesRegex(update.VersionUpdateError, "unexpected format"):
                    update.increment_shader_api_version(header, patch)

    def test_compatibility_patch_version_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            header, patch = root / "ShaderLang.h", root / "patch"
            header.write_text("#define ANGLE_SH_VERSION 428\n")
            patch.write_text("+#define ANGLE_SH_VERSION 429\n")
            with self.assertRaisesRegex(update.VersionUpdateError, "duplicate version update"):
                update.increment_shader_api_version(header, patch)


if __name__ == "__main__":
    unittest.main()
