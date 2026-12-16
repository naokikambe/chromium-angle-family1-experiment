import subprocess
import tempfile
import unittest
from pathlib import Path

from src.maintenance_angle.chromium import (
    SourceError, parse_angle_revision, parse_chrome_version, resolve_chromium_source,
)


class ChromiumSourceTests(unittest.TestCase):
    def test_exact_version_and_angle_pin(self):
        version = "MAJOR=156\nMINOR=0\nBUILD=8078\nPATCH=48\n"
        self.assertEqual(parse_chrome_version(version), "156.0.8078.48")
        revision = "a" * 40
        self.assertEqual(parse_angle_revision("vars = {'angle_revision': '" + revision + "'}"), revision)

    def test_duplicate_or_missing_version_fields_rejected(self):
        with self.assertRaises(SourceError):
            parse_chrome_version("MAJOR=1\nMAJOR=2\nMINOR=0\nBUILD=1\nPATCH=0\n")
        with self.assertRaises(SourceError):
            parse_chrome_version("MAJOR=1\nMINOR=0\nBUILD=1\n")

    def test_multiple_or_malformed_angle_pins_rejected(self):
        with self.assertRaises(SourceError):
            parse_angle_revision("angle_revision='" + "a" * 40 + "' angle_revision='" + "b" * 40 + "'")
        with self.assertRaises(SourceError):
            parse_angle_revision("angle_revision='not-a-pin'")

    def test_resolve_source_reads_exact_tag_commit_and_deps_pin(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp) / "chromium"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Synthetic Source"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "source@example.invalid"], check=True)
            (repo / "chrome").mkdir()
            (repo / "chrome/VERSION").write_text("MAJOR=159\nMINOR=0\nBUILD=8154\nPATCH=60\n")
            angle_revision = "c" * 40
            (repo / "DEPS").write_text("vars = {'angle_revision': '" + angle_revision + "'}\n")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "synthetic tag"], check=True)
            revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

            source = resolve_chromium_source(repo, "159.0.8154.60")
            with self.assertRaises(SourceError):
                resolve_chromium_source(repo, "159.0.8154.59")

        self.assertEqual(source, {"chrome_version": "159.0.8154.60",
                                  "chromium_revision": revision,
                                  "angle_revision": angle_revision})


if __name__ == "__main__":
    unittest.main()
