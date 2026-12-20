import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "screenshot"


class ScreenshotTest(unittest.TestCase):
    def run_script(self, arguments, directory, viewer=None):
        fifo = Path(directory) / "fifo"
        with (
            mock.patch.object(sys, "argv", [str(SCRIPT), *arguments]),
            mock.patch.dict(
                os.environ,
                {"QUTE_DOWNLOAD_DIR": directory, "QUTE_FIFO": str(fifo)},
            ),
            mock.patch("shutil.which", return_value=viewer),
        ):
            runpy.run_path(str(SCRIPT))
        return fifo.read_text("utf-8")

    def test_auto_save_writes_to_download_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            command = self.run_script(["--auto-save"], directory)
            self.assertIn("screenshot --force", command)
            self.assertIn(directory, command)
            self.assertNotIn("spawn --detach", command)
            self.assertNotIn("download file:", command)

    def test_save_as_uses_native_download_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            command = self.run_script(["--save-as"], directory)
            self.assertIn("download file:", command)
            self.assertNotIn("open -t", command)
            self.assertIn("choose where to save", command)

    def test_open_with_spawns_resolved_viewer_after_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            command = self.run_script(
                ["--open-with", "viewer"], directory, viewer="viewer-path"
            )
            self.assertIn(" ;; spawn --detach viewer-path ", command)
            self.assertLess(command.index("screenshot --force"), command.index("spawn"))


if __name__ == "__main__":
    unittest.main()
