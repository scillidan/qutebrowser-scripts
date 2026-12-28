import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from test_webui import load


class FakeProcess:
    def __init__(self, output="", returncode=0):
        self.stdout = io.StringIO(output)
        self.returncode = returncode if returncode else None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def wait(self, timeout=None):
        if self.returncode is None and self.terminated:
            self.returncode = 0
        return self.returncode or 0

    def kill(self):
        self.returncode = -9


class MonolithArchiverTest(unittest.TestCase):
    def fake_monolith(
        self, html_text="<title>Saved</title>", code=0, log="fetching..."
    ):
        module = load("monolith_archiver")
        calls = []

        def spawn(arguments):
            calls.append(list(arguments))
            out = Path(arguments[arguments.index("-o") + 1])
            if html_text is not None:
                out.write_text(html_text, encoding="utf-8")
            proc = FakeProcess(output=log, returncode=code)
            if code == 0:
                proc.returncode = 0
            return proc

        return module, spawn, calls

    def test_default_root_and_cli_clone_output(self):
        module, spawn, calls = self.fake_monolith()
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "fifo"
            with (
                mock.patch.dict(
                    os.environ,
                    {"QUTE_DOWNLOAD_DIR": directory, "QUTE_FIFO": str(fifo)},
                ),
                mock.patch.object(module, "spawn_monolith", side_effect=spawn),
                mock.patch.object(module, "qute_ipc", return_value=False),
            ):
                self.assertEqual(0, module.main(["add", "example.com/post"]))
            root = Path(directory).resolve() / "monolith_archiver"
            files = list(root.glob("*.html"))
            self.assertEqual(1, len(files))
            self.assertFalse(list(root.glob(".tmp-*")), "temp files must be cleaned up")
            self.assertEqual("Saved", module.html_title(files[0]))
            self.assertEqual(1, len(module.archive_items(root)))
            args = calls[0]
            for flag in ("-j", "-I", "-n", "-t", "30"):
                self.assertIn(flag, args)
            self.assertNotIn("-k", args)
            self.assertEqual(args[-1], "https://example.com/post")
            lines = fifo.read_text("utf-8").splitlines()
            self.assertEqual(2, len(lines))
            self.assertIn("saved 1 of 1", lines[1])

    def test_add_command_and_recommended_binding(self):
        module = load("monolith_archiver")
        self.assertIn(
            'config.bind(",ma", "spawn --userscript monolith_archiver add")',
            module.__doc__,
        )
        with tempfile.TemporaryDirectory() as directory:
            with (
                mock.patch.object(module, "clone_one", return_value=True) as clone,
                mock.patch.object(module, "info"),
            ):
                self.assertEqual(
                    0,
                    module.main(
                        ["add", "https://example.com", "--save-dir", directory]
                    ),
                )
            clone.assert_called_once_with(
                "https://example.com",
                Path(directory).resolve(),
                name=None,
                insecure=False,
            )

    def test_clone_start_notice_uses_ipc_immediately(self):
        module, spawn, _ = self.fake_monolith()
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "fifo"
            ipc = mock.Mock(return_value=True)
            with (
                mock.patch.dict(os.environ, {"QUTE_FIFO": str(fifo)}),
                mock.patch.object(module, "spawn_monolith", side_effect=spawn),
                mock.patch.object(module, "qute_ipc", ipc),
            ):
                self.assertEqual(
                    0, module.main(["add", "https://a.test", "--save-dir", directory])
                )
            self.assertEqual(1, ipc.call_count)
            self.assertIn("Monolith: archiving 1 URL(s)", ipc.call_args.args[0])
            self.assertNotIn("started", ipc.call_args.args[0].lower())

    def test_stem_rules(self):
        module = load("monolith_archiver")
        self.assertEqual("Post", module.archive_stem("Post.html"))
        for bad in ("", "..", "../x", "a/b", "con", "trailing.", "bad?.html"):
            with self.assertRaises(ValueError, msg=bad):
                module.archive_stem(bad)
        a = module.default_stem("https://example.com/a/post.html?p=1")
        b = module.default_stem("https://example.com/a/post.html?p=2")
        self.assertNotEqual(a, b)
        self.assertIn("post", a)
        self.assertEqual(a, module.default_stem("https://example.com/a/post.html?p=1"))

    def test_custom_name_conflict_and_failed_clone_preserves_old_file(self):
        module = load("monolith_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "mine.html"
            target.write_text("<title>Old</title>", encoding="utf-8")

            fail_spawn = mock.Mock(
                side_effect=lambda args: (
                    Path(args[args.index("-o") + 1]).write_text("partial"),
                    FakeProcess(output="network boom", returncode=1),
                )[1]
            )
            with mock.patch.object(module, "spawn_monolith", side_effect=fail_spawn):
                with self.assertRaises(ValueError):
                    module.run_clone("https://a.test", root, entry="mine.html")
                with self.assertRaises(RuntimeError):
                    module.run_clone(
                        "https://a.test", root, entry="mine.html", overwrite=True
                    )
            self.assertEqual("<title>Old</title>", target.read_text("utf-8"))
            self.assertFalse(list(root.glob(".tmp-*")))
            self.assertEqual([], module.load_metadata(root))

    def test_insecure_flag_and_custom_entry(self):
        module, spawn, calls = self.fake_monolith()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(module, "spawn_monolith", side_effect=spawn):
                entry = module.run_clone(
                    "https://a.test", root, entry="custom.html", insecure=True
                )
            self.assertEqual("custom.html", entry)
            self.assertTrue((root / "custom.html").is_file())
            self.assertIn("-k", calls[0])
            self.assertEqual(entry, module.archive_items(root)[0]["entry"])

    def test_untracked_html_reads_saved_from_comment_and_date(self):
        module = load("monolith_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            markup = (
                "<!-- Saved from https://t.test at "
                "2026-12-01T00:00:00Z using monolith -->"
                '<meta name="date" content="2025-03-04"><title>Dropped</title>'
            )
            (root / "dropped.html").write_text(markup, encoding="utf-8")
            (root / ".tmp-hidden.html").write_text(
                "<title>Tmp</title>", encoding="utf-8"
            )
            items = module.archive_items(root)
            self.assertEqual(1, len(items))
            self.assertEqual("https://t.test", items[0]["url"])
            self.assertEqual("Dropped", items[0]["title"])
            self.assertEqual("2025-03-04", items[0]["date"])

    def test_remove_clear_and_traversal_guard(self):
        module, spawn, _ = self.fake_monolith()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(module, "spawn_monolith", side_effect=spawn):
                module.run_clone("https://a.test/1", root)
                module.run_clone("https://a.test/2", root)
            app = module.App(root)
            items = app.items()
            self.assertEqual(2, len(items))
            with self.assertRaises(ValueError):
                app.remove("../outside.html")
            with self.assertRaises(ValueError):
                app.remove("../" + items[0]["entry"])
            app.remove(items[0]["entry"])
            remaining = app.items()
            self.assertEqual(1, len(remaining))
            self.assertNotIn(items[0]["entry"], [i["entry"] for i in remaining])
            app.clear()
            self.assertEqual([], app.items())
            self.assertFalse((root / module.METADATA_NAME).exists())

    def test_list_and_webui_launch_unquoted_open(self):
        module = load("monolith_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            root.mkdir(exist_ok=True)
            (root / "a.html").write_text("<title>A title</title>", encoding="utf-8")
            module.write_metadata(root, "https://a.test", "A title", "a.html")
            fifo = root / "fifo"
            with mock.patch.dict(os.environ, {"QUTE_FIFO": str(fifo)}):
                self.assertEqual(0, module.main(["list", "--save-dir", str(root)]))
            self.assertEqual(
                "message-info " + json.dumps("a.html - A title"),
                fifo.read_text("utf-8").splitlines()[0],
            )

            fifo.unlink()
            process = FakeProcess()
            process.returncode = None
            with (
                mock.patch.dict(os.environ, {"QUTE_FIFO": str(fifo)}),
                mock.patch.object(
                    module.subprocess, "Popen", return_value=process
                ) as launch,
                mock.patch.object(module, "free_port", return_value=45679),
                mock.patch.object(module, "port_open", return_value=True),
            ):
                self.assertEqual(
                    0, module.main(["webui", "--save-dir", str(root), "--insecure"])
                )
            command = launch.call_args.args[0]
            self.assertEqual(["__webui__", str(root), "45679"], command[2:5])
            self.assertEqual("1", command[6])
            opened = fifo.read_text("utf-8").strip()
            self.assertTrue(opened.startswith("open -t http://127.0.0.1:45679/?token="))
            self.assertNotIn("'", opened)
            self.assertFalse(process.terminated)

    def test_webui_server_auth_page_serving_and_api(self):
        module = load("monolith_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "one.html").write_text(
                "<title>One</title><p>Body</p>", encoding="utf-8"
            )
            module.write_metadata(root, "https://one.test", "One", "one.html")
            app = module.App(root)
            server = module.AppServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + "/", timeout=2)
                self.assertEqual(403, ctx.exception.code)

                with urllib.request.urlopen(
                    f"{base}/?token={server.token}", timeout=2
                ) as resp:
                    page = resp.read().decode()
                self.assertIn("Monolith Archiver", page)
                self.assertNotIn("__TOKEN__", page)
                self.assertIn('id="close"', page)
                self.assertIn("::-webkit-scrollbar-thumb:hover", page)
                self.assertIn("$('update-all').disabled=", page)
                self.assertIn("[Archive]", page)
                self.assertIn("[Archive As]", page)
                self.assertIn("#activity::-webkit-scrollbar", page)
                self.assertIn("scrollbar-width: none", page)
                self.assertIn("$('activity').onkeydown=", page)
                self.assertNotIn("/preview", page)

                with urllib.request.urlopen(
                    f"{base}/page?entry=one.html&token={server.token}", timeout=2
                ) as resp:
                    self.assertEqual(
                        "<title>One</title><p>Body</p>", resp.read().decode()
                    )
                    self.assertIsNone(resp.headers.get("Content-Security-Policy"))

                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(
                        f"{base}/page?entry=..%2Fone.html&token={server.token}",
                        timeout=2,
                    )
                self.assertEqual(404, ctx.exception.code)

                request = urllib.request.Request(
                    base + "/api/state", headers={"X-Archiver-Token": server.token}
                )
                with urllib.request.urlopen(request, timeout=2) as resp:
                    state = json.load(resp)
                self.assertEqual(1, len(state["pages"]))

                request = urllib.request.Request(
                    base + "/api/remove",
                    data=json.dumps({"entry": "one.html"}).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-Archiver-Token": server.token,
                    },
                )
                with urllib.request.urlopen(request, timeout=2) as resp:
                    self.assertTrue(json.load(resp)["ok"])
                self.assertFalse((root / "one.html").exists())
            finally:
                server.shutdown()
                thread.join(2)
                app.stop_all()
                server.server_close()

    def test_sse_disconnect_watchdog_and_stop_all(self):
        module = load("monolith_archiver")
        with tempfile.TemporaryDirectory() as directory:
            app = module.App(Path(directory))
            server = module.AppServer(("127.0.0.1", 0), app)
            server.disconnect_timeout = 0.05
            server.tab_timeout = 0.05
            serving = threading.Thread(target=server.serve_forever, daemon=True)
            serving.start()
            watchdog = threading.Thread(target=module.watch_webui, args=(server,))
            watchdog.start()
            raw = socket.create_connection(("127.0.0.1", server.server_port), timeout=2)
            req = f"GET /api/events?token={server.token} HTTP/1.1\r\nHost: x\r\n\r\n"
            raw.sendall(req.encode())
            self.assertIn(b"200", raw.recv(1024))
            time.sleep(0.15)
            self.assertTrue(watchdog.is_alive())
            self.assertEqual(1, server.webui_connections)
            raw.close()
            watchdog.join(2)
            serving.join(2)
            self.assertFalse(watchdog.is_alive())
            self.assertFalse(serving.is_alive())
            self.assertTrue(app.stopping)
            server.server_close()

            app2 = module.App(Path(directory))
            job = app2.create_job("https://a.test")
            job.status = "running"
            proc = FakeProcess()
            proc.pid = None
            job.process = proc
            app2.stop_all()
            self.assertTrue(proc.terminated)

    def test_quit_timer_cancels_on_touch_and_shuts_down(self):
        module = load("monolith_archiver")
        with tempfile.TemporaryDirectory() as directory:
            app = module.App(Path(directory))
            server = module.AppServer(("127.0.0.1", 0), app)
            serving = threading.Thread(target=server.serve_forever, daemon=True)
            serving.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def post(path):
                request = urllib.request.Request(
                    base + path,
                    data=b"{}",
                    headers={
                        "Content-Type": "application/json",
                        "X-Archiver-Token": server.token,
                    },
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    return json.load(response)

            self.assertTrue(post("/api/quit")["ok"])
            self.assertIsNotNone(server.quit_timer)
            post("/api/clear")
            self.assertIsNone(server.quit_timer)
            self.assertTrue(serving.is_alive())

            self.assertTrue(post("/api/quit")["ok"])
            serving.join(3)
            self.assertFalse(serving.is_alive())
            self.assertTrue(app.stopping)
            server.server_close()

    def test_batch_update_all_and_job_feedback(self):
        module = load("monolith_archiver")

        def fake_run_clone(
            url, root, job=None, entry=None, overwrite=False, insecure=False
        ):
            entry = entry or module.target_entry(url, None)
            (root / entry).write_text(f"<title>New {entry}</title>", encoding="utf-8")
            module.write_metadata(root, url, f"New {entry}", entry)
            if job:
                job.detail = entry
            return entry

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = module.App(root, insecure=True)
            with mock.patch.object(
                module, "run_clone", side_effect=fake_run_clone
            ) as rc:
                self.assertEqual(
                    3,
                    app.start_batch(
                        "https://same.test/p1\nhttps://same.test/p2\nhttps://same.test/p1"
                    ),
                )
                deadline = time.monotonic() + 3
                while app.active() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertFalse(app.active())
                self.assertEqual(
                    2, len(app.items()), "same URL overwrites its default file"
                )
                self.assertEqual(3, rc.call_count)
                self.assertTrue(
                    all(call.kwargs["insecure"] for call in rc.call_args_list)
                )

                self.assertEqual(2, app.start_update_all())
                deadline = time.monotonic() + 3
                while app.active() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertFalse(app.active())
                self.assertEqual(2, len(app.items()))
                for job in list(app.jobs.values())[-2:]:
                    self.assertEqual("done", job.status)

                job = app.create_job("https://dup.test", entry=app.items()[0]["entry"])
                job.status = "running"
                with self.assertRaises(ValueError):
                    app.create_job("https://dup.test", entry=job.entry)

    def test_cli_batch_import_and_clipboard(self):
        module, spawn, _ = self.fake_monolith()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "out"
            source = Path(directory) / "urls.txt"
            source.write_text("https://a.test/1\nhttps://a.test/2\n", encoding="utf-8")
            fifo = Path(directory) / "fifo"
            with (
                mock.patch.dict(os.environ, {"QUTE_FIFO": str(fifo)}),
                mock.patch.object(module, "spawn_monolith", side_effect=spawn),
                mock.patch.object(module, "qute_ipc", return_value=False),
            ):
                self.assertEqual(
                    0,
                    module.main(
                        ["add", "--import-file", str(source), "--save-dir", str(root)]
                    ),
                )
                with mock.patch.object(
                    module, "clipboard_text", return_value="https://a.test/3"
                ):
                    self.assertEqual(
                        0,
                        module.main(
                            ["add", "--from-clipboard", "--save-dir", str(root)]
                        ),
                    )
            self.assertEqual(3, len(module.archive_items(root)))


if __name__ == "__main__":
    unittest.main()
