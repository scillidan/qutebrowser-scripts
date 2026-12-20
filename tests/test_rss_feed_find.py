import contextlib
import importlib.machinery
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "rss_feed_find"
loader = importlib.machinery.SourceFileLoader("rss_feed_find", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
rss_feed_find = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = rss_feed_find
loader.exec_module(rss_feed_find)


def feed(url="https://example.test/feed", title="Example"):
    return types.SimpleNamespace(url=url, title=title)


class FeedDownloadTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.rss = b"<rss><channel><title>Example</title></channel></rss>"
        self.json = json.dumps(
            {"version": "https://jsonfeed.org/version/1.1", "title": "JSON"}
        ).encode()

    def test_single_feed_saves_original_content(self):
        output = rss_feed_find.save_feeds(
            [(feed(), self.rss)], "Page", str(self.directory)
        )
        self.assertEqual("Example.xml", output.name)
        self.assertEqual(self.rss, output.read_bytes())

    def test_multiple_feeds_are_packed_as_zip(self):
        output = rss_feed_find.save_feeds(
            [
                (feed("https://example.test/rss"), self.rss),
                (feed("https://example.test/json", "JSON"), self.json),
            ],
            "Page",
            str(self.directory),
        )
        self.assertEqual("Page.zip", output.name)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(["01-Example.xml", "02-JSON.json"], archive.namelist())
            self.assertEqual(self.rss, archive.read("01-Example.xml"))
            self.assertEqual(self.json, archive.read("02-JSON.json"))

    def test_discovery_uses_feedsearch_crawler(self):
        result = types.SimpleNamespace(root_error=None, feeds=[feed()])
        search = mock.Mock(return_value=result)
        library = types.SimpleNamespace(search_with_info=search)
        with mock.patch.dict(sys.modules, {"feedsearch_crawler": library}):
            self.assertEqual(result.feeds, rss_feed_find.find_feeds("example.test"))
        search.assert_called_once_with(
            "example.test",
            try_urls=True,
            user_agent=rss_feed_find.USER_AGENT,
            favicon_data_uri=False,
        )

    def test_command_yanks_all_urls_as_one_newline_separated_entry(self):
        feeds = [feed(), feed("https://example.test/atom", "Atom")]
        with (
            mock.patch.object(rss_feed_find, "find_feeds", return_value=feeds),
            mock.patch.object(rss_feed_find.os, "name", "nt"),
            mock.patch.object(rss_feed_find.subprocess, "run") as copy,
            mock.patch.object(rss_feed_find, "qute_command") as command,
            mock.patch.object(rss_feed_find, "qute_message") as message,
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(0, rss_feed_find.main(["https://example.test"]))
        text = "https://example.test/feed\nhttps://example.test/atom"
        self.assertEqual(text + "\n", stdout.getvalue())
        command.assert_not_called()
        self.assertEqual(text, copy.call_args.kwargs["input"])
        copy.assert_called_once()
        self.assertIn("正在运行", message.call_args_list[0].args[0])
        source = SCRIPT.read_text("utf-8")
        self.assertNotIn("<html", source)
        self.assertNotIn("QUTE_HTML", source)
        self.assertNotIn("render_report", source)

    def test_auto_save_uses_the_download_directory(self):
        with (
            mock.patch.object(rss_feed_find, "find_feeds", return_value=[feed()]),
            mock.patch.object(rss_feed_find, "yank_urls"),
            mock.patch.object(
                rss_feed_find,
                "try_download",
                return_value=(feed(), self.rss, ""),
            ),
            mock.patch.dict(
                "os.environ", {"QUTE_DOWNLOAD_DIR": str(self.directory)}, clear=True
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, rss_feed_find.main(["--auto-save", "example.test"]))
        self.assertEqual(self.rss, (self.directory / "Example.xml").read_bytes())

    def test_save_as_uses_the_native_download_prompt(self):
        with (
            mock.patch.object(rss_feed_find, "find_feeds", return_value=[feed()]),
            mock.patch.object(rss_feed_find, "yank_urls"),
            mock.patch.object(
                rss_feed_find,
                "try_download",
                return_value=(feed(), self.rss, ""),
            ),
            mock.patch.object(rss_feed_find, "qute_command") as command,
            mock.patch.dict("os.environ", {"QUTE_FIFO": "fifo"}, clear=True),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, rss_feed_find.main(["--save-as", "example.test"]))
        download = next(
            call.args[0]
            for call in command.call_args_list
            if call.args[0].startswith("download ")
        )
        self.assertTrue(download.startswith("download file:"))


if __name__ == "__main__":
    unittest.main()
