import contextlib
import importlib.machinery
import importlib.util
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "stream_link_find"
loader = importlib.machinery.SourceFileLoader("stream_link_find", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
stream_link_find = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = stream_link_find
loader.exec_module(stream_link_find)


class FakeResponse:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.body[:limit]


class StreamLinkFindTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_scan_text_finds_playlists_and_ignores_segments(self):
        html = (
            r'{"src":"https:\/\/cdn.example.com\/live\/master.m3u8?token=a\u0026b=2"}'
            ' src="//cdn.example.com/dash/manifest.mpd?sig=1&amp;t=2" '
            ' src="https://cdn.example.com/seg-1.ts" '
            ' src="https://cdn.example.com/movie.mp4"'
        )
        self.assertEqual(
            [
                "https://cdn.example.com/live/master.m3u8?token=a&b=2",
                "https://cdn.example.com/dash/manifest.mpd?sig=1&t=2",
            ],
            stream_link_find.scan_text(html),
        )

    def test_collector_tracks_headers_and_mime_only_playlists(self):
        collector = stream_link_find.Collector()
        collector.handle(
            {
                "method": "Network.requestWillBeSent",
                "params": {
                    "requestId": "1",
                    "request": {
                        "url": "https://cdn.example.com/api/playlist?id=9",
                        "headers": {
                            "Referer": "https://video.example.com/",
                            "X-Custom": "drop-me",
                        },
                    },
                },
            }
        )
        collector.handle(
            {
                "method": "Network.requestWillBeSentExtraInfo",
                "params": {"requestId": "1", "headers": {"Cookie": "sid=secret"}},
            }
        )
        collector.handle(
            {
                "method": "Network.responseReceived",
                "params": {
                    "requestId": "1",
                    "response": {
                        "url": "https://cdn.example.com/api/playlist?id=9",
                        "mimeType": "application/vnd.apple.mpegurl",
                    },
                },
            }
        )
        collector.handle(
            {
                "method": "Network.requestWillBeSent",
                "params": {
                    "requestId": "2",
                    "request": {"url": "https://cdn.example.com/seg-0.ts"},
                },
            }
        )
        self.assertEqual(
            ["https://cdn.example.com/api/playlist?id=9"],
            list(collector.found),
        )
        self.assertEqual(
            {"referer": "https://video.example.com/", "cookie": "sid=secret"},
            collector.found["https://cdn.example.com/api/playlist?id=9"]["headers"],
        )

    def test_fetch_manifest_validates_playlist_content_and_sends_headers(self):
        item = {
            "url": "https://cdn.example.com/master.m3u8",
            "kind": "m3u8",
            "headers": {"cookie": "sid=1"},
        }
        body = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlow.m3u8\n"
        with mock.patch.object(
            stream_link_find.urllib.request,
            "urlopen",
            return_value=FakeResponse(body),
        ) as open_url:
            self.assertEqual(
                body, stream_link_find.fetch_manifest(item, "UA", "https://p/")
            )
        request = open_url.call_args.args[0]
        self.assertEqual("sid=1", request.get_header("Cookie"))
        self.assertEqual("https://p/", request.get_header("Referer"))
        self.assertEqual("UA", request.get_header("User-agent"))

        with (
            mock.patch.object(
                stream_link_find.urllib.request,
                "urlopen",
                return_value=FakeResponse(b"<html>challenge</html>"),
            ),
            self.assertRaises(ValueError),
        ):
            stream_link_find.fetch_manifest(item)

        dash = {
            "url": "https://cdn.example.com/manifest.mpd",
            "kind": "mpd",
            "headers": {},
        }
        with mock.patch.object(
            stream_link_find.urllib.request,
            "urlopen",
            return_value=FakeResponse(b'<?xml version="1.0"?><MPD type="static"/>'),
        ):
            self.assertIn(b"<MPD", stream_link_find.fetch_manifest(dash))

    def test_save_manifests_writes_text_zip_and_never_overwrites(self):
        a = {"url": "https://cdn.example.com/master.m3u8", "kind": "m3u8"}
        b = {"url": "https://cdn.example.com/manifest.mpd", "kind": "mpd"}
        first = stream_link_find.save_manifests(
            [(a, b"#EXTM3U\n")], "My Video", str(self.directory)
        )
        self.assertEqual("My Video.m3u8", first.name)
        second = stream_link_find.save_manifests(
            [(a, b"#EXTM3U\n")], "My Video", str(self.directory)
        )
        self.assertEqual("My Video-2.m3u8", second.name)
        packed = stream_link_find.save_manifests(
            [(a, b"#EXTM3U\n"), (b, b"<MPD/>")], "My Video", str(self.directory)
        )
        with zipfile.ZipFile(packed) as archive:
            self.assertEqual(["01-master.m3u8", "02-manifest.mpd"], archive.namelist())

    def test_main_yanks_urls_and_html_fallback(self):
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as handle:
            handle.write('<source src="https://cdn.example.com/a.m3u8?x=1">')
            html_path = handle.name
        self.addCleanup(lambda: Path(html_path).unlink(missing_ok=True))
        args = stream_link_find.parse_args(["https://example.com"])
        with (
            mock.patch.object(
                stream_link_find, "scan_cdp", side_effect=OSError("no cdp")
            ),
            mock.patch.dict("os.environ", {"QUTE_HTML": html_path}, clear=True),
        ):
            found, cdp_error, _ = stream_link_find.find_streams(
                "https://example.com", "T", args
            )
        self.assertTrue(cdp_error)
        self.assertEqual(
            ["https://cdn.example.com/a.m3u8?x=1"], [i["url"] for i in found]
        )

        with (
            mock.patch.object(
                stream_link_find, "find_streams", return_value=(found, "", "")
            ),
            mock.patch.object(stream_link_find, "yank_urls") as yank,
            mock.patch.object(stream_link_find, "qute_message"),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(0, stream_link_find.main(["https://example.com"]))
        self.assertEqual("https://cdn.example.com/a.m3u8?x=1\n", stdout.getvalue())
        yank.assert_called_once_with(["https://cdn.example.com/a.m3u8?x=1"])

        with self.assertRaises(SystemExit):
            stream_link_find.parse_args(["--save-dir", str(self.directory)])


if __name__ == "__main__":
    unittest.main()
