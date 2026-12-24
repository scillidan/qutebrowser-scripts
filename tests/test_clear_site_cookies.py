import importlib.machinery
import importlib.util
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "clear_site_cookies"


def load_module():
    loader = importlib.machinery.SourceFileLoader("clear_site_cookies", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ClearSiteCookiesTest(unittest.TestCase):
    def setUp(self):
        self.module = load_module()
        # Keep the tests away from a real browser or cookie DB on the machine.
        environment = {"QUTE_CDP_PORT": "1", "SITE_COOKIE_DB": "/nonexistent/Cookies"}
        patcher = mock.patch.dict(os.environ, environment)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_db(self, directory, rows):
        db = Path(directory) / "Cookies"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE cookies (host_key TEXT, path TEXT, name TEXT)")
        con.executemany("INSERT INTO cookies VALUES (?, ?, ?)", rows)
        con.commit()
        con.close()
        self.module.COOKIE_DB = db
        return db

    def run_main(self, url):
        output = io.StringIO()
        self.module.URL = url
        with redirect_stdout(output):
            self.module.main()
        return [
            json.loads(line.split(" ", 1)[1]) for line in output.getvalue().splitlines()
        ]

    def test_host_only_and_domain_cookies_removed_but_not_siblings(self):
        with tempfile.TemporaryDirectory() as directory:
            db = self.make_db(
                directory,
                [
                    ("www.example.com", "/", "own"),
                    (".example.com", "/", "domain"),
                    (".other.com", "/", "other"),
                    (".example.com", "/admin", "subpath"),
                ],
            )
            messages = self.run_main("https://www.example.com/shop?a=1#x")
            self.assertTrue(any("2 cookie(s)" in m for m in messages))
            con = sqlite3.connect(db)
            left = {row[0] for row in con.execute("SELECT name FROM cookies")}
            con.close()
            self.assertEqual({"other", "subpath"}, left)

    def test_whitelisted_host_keeps_its_cookies(self):
        with tempfile.TemporaryDirectory() as directory:
            db = self.make_db(directory, [("example.com", "/", "own")])
            whitelist = Path(directory) / "whitelist.txt"
            whitelist.write_text("*.example.com\n", encoding="utf-8")
            self.module.WHITELIST = whitelist
            messages = self.run_main("https://example.com/")
            self.assertIn("whitelisted", messages[-1])
            con = sqlite3.connect(db)
            self.assertEqual(
                1, con.execute("SELECT count(*) FROM cookies").fetchone()[0]
            )
            con.close()

    def test_cdp_deletes_cookies_with_dotted_url(self):
        cookies = [
            {"name": "a", "domain": ".example.com", "path": "/", "secure": True},
            {"name": "b", "domain": ".example.com", "path": "/"},
            {"name": "c", "domain": ".other.com", "path": "/"},
        ]
        calls = []

        def fake_cdp(port, method, params=None):
            calls.append(params)
            if method == "Network.getAllCookies":
                return {"cookies": [c.copy() for c in cookies]}
            if method == "Network.deleteCookies":
                cookies[:] = [c for c in cookies if c["name"] != params["name"]]
                return {}
            raise AssertionError(method)

        self.module.cdp = fake_cdp
        messages = self.run_main("https://www.example.com/")
        self.assertEqual(
            ["https://.example.com/", "http://.example.com/"],
            [params["url"] for params in calls if params],
        )
        self.assertEqual("Cleared 2 cookie(s) for www.example.com/", messages[-1])

    def test_cdp_skips_devtools_target(self):
        pages = [
            {
                "url": "devtools://devtools/bundled/inspector.html",
                "webSocketDebuggerUrl": "ws://bad",
            },
            {"url": "https://example.com/", "webSocketDebuggerUrl": "ws://ok"},
        ]
        ws = mock.Mock()
        ws.recv.return_value = json.dumps({"id": 1, "result": {"cookies": []}})
        response = io.BytesIO(json.dumps(pages).encode())
        fake_ws = mock.Mock()
        fake_ws.create_connection.return_value = ws
        urlopen = mock.MagicMock()
        urlopen.return_value.__enter__.return_value = response
        with (
            mock.patch.object(self.module.urllib.request, "urlopen", urlopen),
            mock.patch.dict("sys.modules", {"websocket": fake_ws}),
        ):
            self.module.cdp(9222, "Network.getAllCookies")
        fake_ws.create_connection.assert_called_once_with("ws://ok", timeout=10)

    def test_non_http_page_warns(self):
        messages = self.run_main("file:///tmp/x.html")
        self.assertEqual("No HTTP(S) page to clear cookies for", messages[-1])


if __name__ == "__main__":
    unittest.main()
