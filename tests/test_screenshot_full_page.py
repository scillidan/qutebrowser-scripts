import argparse
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "screenshot_full_page"
loader = importlib.machinery.SourceFileLoader("screenshot_full_page", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
screenshot_full_page = importlib.util.module_from_spec(spec)
loader.exec_module(screenshot_full_page)


class ContentSizeTest(unittest.TestCase):
    def test_horizontal_overflow_does_not_widen_capture(self):
        class CDP:
            def call(self, method):
                assert method == "Page.getLayoutMetrics"
                return {
                    "cssContentSize": {"width": 2300, "height": 3010},
                    "cssLayoutViewport": {"clientWidth": 1200, "clientHeight": 800},
                }

            def evaluate(self, expression):
                assert expression == "devicePixelRatio"
                return 1

        self.assertEqual((1200.0, 3010.0), screenshot_full_page.content_size(CDP()))

    def test_content_width_is_fallback_without_layout_viewport(self):
        class CDP:
            def call(self, method):
                return {
                    "cssContentSize": {"width": 2300, "height": 3010},
                    "cssLayoutViewport": {},
                }

            def evaluate(self, expression):
                return 1

        self.assertEqual((2300.0, 3010.0), screenshot_full_page.content_size(CDP()))

    def test_qutebrowser_zoom_does_not_extend_beyond_physical_surface(self):
        class CDP:
            def call(self, method):
                return {
                    "cssContentSize": {"width": 1197, "height": 3000},
                    "cssLayoutViewport": {"clientWidth": 1197, "clientHeight": 800},
                }

            def evaluate(self, expression):
                return 0.8

        self.assertEqual((1197 * 0.8, 3000.0), screenshot_full_page.content_size(CDP()))


class OutputPathTest(unittest.TestCase):
    def test_default_output_is_saved_in_the_download_directory(self):
        args = argparse.Namespace(
            save_dir=None, format="png", preview_in_tab=False, save_as=False
        )
        with (
            tempfile.TemporaryDirectory() as downloads,
            mock.patch.dict("os.environ", {"QUTE_DOWNLOAD_DIR": downloads}),
        ):
            output = screenshot_full_page.output_path(args, "Example")
        self.assertEqual(Path(downloads), output.parent)

    def test_preview_uses_a_temporary_file(self):
        args = argparse.Namespace(
            save_dir=None, format="png", preview_in_tab=True, save_as=False
        )
        with (
            tempfile.TemporaryDirectory() as temporary,
            tempfile.TemporaryDirectory() as downloads,
            mock.patch.dict("os.environ", {"QUTE_DOWNLOAD_DIR": downloads}),
            mock.patch.object(
                screenshot_full_page.tempfile, "mkdtemp", return_value=temporary
            ) as make_temporary,
        ):
            output = screenshot_full_page.output_path(args, "Example")
        self.assertEqual(Path(temporary), output.parent)
        self.assertNotEqual(Path(downloads), output.parent)
        make_temporary.assert_called_once_with(prefix="qutebrowser-full-page-")

    def test_save_as_uses_a_temporary_file(self):
        args = argparse.Namespace(
            save_dir=None, format="png", preview_in_tab=False, save_as=True
        )
        with (
            tempfile.TemporaryDirectory() as temporary,
            mock.patch.object(
                screenshot_full_page.tempfile, "mkdtemp", return_value=temporary
            ),
        ):
            output = screenshot_full_page.output_path(args, "Example")
        self.assertEqual(Path(temporary), output.parent)

    def test_open_with_resolves_a_viewer_from_path(self):
        with mock.patch.object(
            screenshot_full_page.shutil, "which", return_value="viewer-path"
        ) as which:
            args = screenshot_full_page.parse_args(["--open-with", "viewer"])
        self.assertEqual("viewer-path", args.open_with)
        which.assert_called_once_with("viewer")


if __name__ == "__main__":
    unittest.main()
