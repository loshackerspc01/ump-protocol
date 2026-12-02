"""Verify local CLI ownership and profile flags without an engine socket."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess
import unittest


class LocalCLITest(unittest.TestCase):
    def run_cli(self, *args, mode=None, foreign=None):
        with TemporaryDirectory() as checkout:
            root = Path(checkout)
            (root / "ump").write_bytes(Path("/ump").read_bytes())
            state = root / ".ump-local"
            state.mkdir()
            (state / "engine").write_text("engine-under-test\n")
            if mode:
                (state / "profile").write_text(mode)
            env = os.environ | {
                "PATH": "/tests/fixtures:" + os.environ["PATH"],
                "DOCKER_CONTEXT": "",
                "DOCKER_HOST": "",
                "UMP_LOCAL_PROJECT": "ump-local",
                "UMP_TEST_WORKDIR": foreign or checkout,
            }
            return subprocess.run(["sh", root / "ump", *args], env=env, capture_output=True, text=True, check=False)

    def test_status_uses_a_label_snapshot_without_inspect(self):
        result = self.run_cli("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Profile: full", result.stdout)
        self.assertIn("features 1/1/1", result.stdout)

    def test_missing_and_foreign_labels_are_rejected(self):
        for label in ("<missing>", "/foreign"):
            with self.subTest(label=label):
                result = self.run_cli("status", foreign=label)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("belongs to another checkout", result.stderr)

    def test_studio_and_ai_select_their_overlays(self):
        for mode, flags in (("studio", "0/0/0"), ("ai", "0/1/0")):
            with self.subTest(mode=mode):
                result = self.run_cli("status", mode=mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("features " + flags, result.stdout)
                self.assertNotIn("compose.factory.yaml", result.stdout)
                self.assertEqual("compose.cognitive.yaml" in result.stdout, mode == "ai")

    def test_cleanup_is_a_dry_run(self):
        result = self.run_cli("cleanup", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run for ump-local", result.stdout)


if __name__ == "__main__":
    unittest.main()
