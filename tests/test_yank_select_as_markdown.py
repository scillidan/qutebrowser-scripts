import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "yank_select_as_markdown"


class MarkdownOutputTest(unittest.TestCase):
    def run_script(self, arguments, environment):
        with (
            mock.patch.object(sys, "argv", [str(SCRIPT), *arguments]),
            mock.patch.dict(os.environ, environment, clear=True),
        ):
            return runpy.run_path(str(SCRIPT))

    def test_default_auto_save_uses_download_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_script(
                [],
                {
                    "QUTE_MODE": "hints",
                    "QUTE_SELECTED_TEXT": "selected text",
                    "QUTE_DOWNLOAD_DIR": directory,
                },
            )
            files = list(Path(directory).glob("selection-*.md"))
            self.assertEqual(1, len(files))
            self.assertEqual("selected text", files[0].read_text("utf-8"))

    def test_save_as_uses_native_download_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "fifo"
            downloads = Path(directory) / "downloads"
            self.run_script(
                ["--save-as"],
                {
                    "QUTE_MODE": "hints",
                    "QUTE_SELECTED_TEXT": "selected text",
                    "QUTE_DOWNLOAD_DIR": str(downloads),
                    "QUTE_FIFO": str(fifo),
                },
            )
            self.assertIn("download file:", fifo.read_text("utf-8"))
            self.assertFalse(downloads.exists())

    def test_yank_is_forwarded_to_hints(self):
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "fifo"
            with self.assertRaises(SystemExit) as exited:
                self.run_script(
                    ["--yank"],
                    {"QUTE_MODE": "command", "QUTE_FIFO": str(fifo)},
                )
            self.assertEqual(0, exited.exception.code)
            self.assertIn("yank_select_as_markdown --yank", fifo.read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
