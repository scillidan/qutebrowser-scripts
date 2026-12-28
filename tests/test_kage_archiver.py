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
    def __init__(self, output=""):
        self.stdout = io.StringIO(output)
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def kill(self):
        self.returncode = -9


class KageArchiverTest(unittest.TestCase):
    def test_default_root_prefers_new_and_falls_back_to_legacy(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            with mock.patch.dict(os.environ, {"QUTE_DOWNLOAD_DIR": directory}):
                self.assertEqual(base / "kage_archiver", module.save_root(None))
                legacy = base / "kage_webui"
                legacy.mkdir()
                self.assertEqual(legacy, module.save_root(None))
                (base / "kage_archiver").mkdir()
                self.assertEqual(base / "kage_archiver", module.save_root(None))

    def test_default_root_and_clone_messages(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "fifo"
            with (
                mock.patch.dict(
                    os.environ,
                    {"QUTE_DOWNLOAD_DIR": directory, "QUTE_FIFO": str(fifo)},
                ),
                mock.patch.object(
                    module, "run_clone", return_value="example.com"
                ) as run,
                mock.patch.object(module, "qute_ipc", return_value=False),
            ):
                result = module.main(["add", "https://example.com"])
            expected = Path(directory).resolve() / "kage_archiver"
            run.assert_called_once_with("https://example.com", expected, name=None)
            self.assertEqual(0, result)
            lines = fifo.read_text("utf-8").splitlines()
            self.assertEqual(2, len(lines))
            self.assertIn("https://example.com", json.loads(lines[0].split(" ", 1)[1]))
            result_message = json.loads(lines[1].split(" ", 1)[1])
            self.assertIn(str(expected), result_message)
            self.assertNotIn("started", result_message.lower())

    def test_add_archives_url(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            expected = Path(directory).resolve()
            with (
                mock.patch.object(
                    module, "run_clone", return_value="example.com"
                ) as run,
                mock.patch.object(module, "info"),
            ):
                self.assertEqual(
                    0,
                    module.main(
                        ["add", "https://example.com", "--save-dir", directory]
                    ),
                )
            run.assert_called_once_with("https://example.com", expected, name=None)

    def test_clone_start_notice_runs_via_ipc_without_config_message_info(self):
        module = load("kage_archiver")
        self.assertIn(
            'config.bind(",ka", "spawn --userscript kage_archiver add")',
            module.__doc__,
        )
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "fifo"
            ipc = mock.Mock(return_value=True)
            with (
                mock.patch.dict(
                    os.environ,
                    {"QUTE_DOWNLOAD_DIR": directory, "QUTE_FIFO": str(fifo)},
                ),
                mock.patch.object(module, "qute_ipc", ipc),
                mock.patch.object(module, "run_clone", return_value="example.com"),
            ):
                self.assertEqual(0, module.main(["add", "https://example.com"]))
            self.assertEqual(1, ipc.call_count)
            start_command = ipc.call_args.args[0]
            self.assertTrue(start_command.startswith("message-info "))
            self.assertIn("https://example.com", start_command)
            lines = fifo.read_text("utf-8").splitlines()
            self.assertEqual(1, len(lines))
            self.assertIn("saved 1 of 1", lines[0])

    def test_clone_limits_to_the_requested_page_and_handles_ports(self):
        module = load("kage_archiver")
        process = FakeProcess()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def spawn(arguments):
                out = Path(arguments[arguments.index("--out") + 1])
                # kage writes to <out>/<host without port>
                mirror = out / "127.0.0.1"
                (mirror / "sub").mkdir(parents=True)
                (mirror / "sub" / "index.html").write_text(
                    "<title>Example</title>", encoding="utf-8"
                )
                return process

            with mock.patch.object(module, "spawn_kage", side_effect=spawn) as mocked:
                name = module.run_clone("http://127.0.0.1:8080/sub", root)
            self.assertEqual("127.0.0.1", name)
            args = mocked.call_args.args[0]
            self.assertEqual(
                [
                    "clone",
                    "http://127.0.0.1:8080/sub",
                    "--max-pages",
                    "1",
                    "--no-resume",
                ],
                args[:5],
            )
            self.assertEqual("--out", args[5])
            item = module.App(root).items()[0]
            self.assertEqual("Example", item["title"])
            self.assertEqual("sub/index.html", item["entry"])
            self.assertEqual("127.0.0.1", item["name"])

    def test_clone_as_uses_custom_name_and_saves_title(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def clone(url, output, job=None):
                mirror = output / "example.com"
                mirror.mkdir()
                (mirror / "index.html").write_text(
                    "<html><head><title>Example &amp; Test</title></head></html>",
                    encoding="utf-8",
                )
                return mirror

            with mock.patch.object(module, "clone_process", side_effect=clone):
                name = module.run_clone("https://example.com", root, name="My Archive")
            self.assertEqual("My Archive", name)
            self.assertFalse((root / "example.com").exists())
            item = module.read_metadata(root / "My Archive")
            self.assertEqual("Example & Test", item["title"])
            self.assertEqual("https://example.com", item["url"])
            self.assertEqual("index.html", item["entry"])

    def test_from_clipboard_sends_one_start_message_with_all_urls(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            with (
                mock.patch.object(
                    module,
                    "clipboard_text",
                    return_value="https://one.example\n\nhttps://two.example",
                ),
                mock.patch.object(module, "clone_one", return_value=True) as clone,
                mock.patch.object(module, "info") as notify,
            ):
                result = module.main(
                    ["add", "--from-clipboard", "--save-dir", directory]
                )
            self.assertEqual(0, result)
            self.assertEqual(2, clone.call_count)
            self.assertEqual("https://one.example", clone.call_args_list[0].args[0])
            self.assertEqual("https://two.example", clone.call_args_list[1].args[0])
            messages = [call.args[0] for call in notify.call_args_list]
            self.assertEqual(2, len(messages))
            self.assertEqual(
                "Kage: cloning 2 URL(s): https://one.example, https://two.example",
                messages[0],
            )
            self.assertIn("saved 2 of 2", messages[1])
            self.assertNotIn("started", messages[1].lower())

    def test_same_host_archives_all_pages_with_legacy_metadata(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            mirror = Path(directory) / "example.com"
            for entry, title in (("one", "First"), ("two", "Second")):
                page = mirror / entry / "index.html"
                page.parent.mkdir(parents=True)
                page.write_text(f"<title>{title}</title>", encoding="utf-8")
            module.write_metadata(
                mirror, "https://example.com/two/", "Second", "two/index.html"
            )
            items = module.App(Path(directory)).items()
            self.assertEqual(2, len(items))
            self.assertEqual({"First", "Second"}, {item["title"] for item in items})
            self.assertEqual(
                {"one/index.html", "two/index.html"},
                {item["entry"] for item in items},
            )
            app = module.App(Path(directory))
            app.remove("example.com", "one/index.html")
            self.assertEqual(["Second"], [item["title"] for item in app.items()])
            self.assertTrue((mirror / "two" / "index.html").is_file())

    def test_import_file_clones_each_nonblank_line(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "urls.txt"
            source.write_text(
                "https://one.example\n\nhttps://two.example\n", encoding="utf-8"
            )
            with (
                mock.patch.object(module, "clone_one", return_value=True) as clone,
                mock.patch.object(module, "info"),
            ):
                result = module.main(
                    ["add", "--import-file", str(source), "--save-dir", directory]
                )
            self.assertEqual(0, result)
            self.assertEqual(2, clone.call_count)
            self.assertEqual("https://one.example", clone.call_args_list[0].args[0])
            self.assertEqual("https://two.example", clone.call_args_list[1].args[0])

    def test_list_prints_site_name_and_title(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mirror = root / "a.test"
            mirror.mkdir()
            module.write_metadata(mirror, "https://a.test", "A title")
            fifo = root / "fifo"
            with mock.patch.dict(os.environ, {"QUTE_FIFO": str(fifo)}):
                result = module.main(["list", "--save-dir", str(root)])
            self.assertEqual(0, result)
            self.assertEqual(
                "message-info " + json.dumps("a.test - A title"),
                fifo.read_text("utf-8").strip(),
            )

    def test_webui_launches_detached_server_with_unquoted_url(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fifo = root / "fifo"
            process = FakeProcess()
            with (
                mock.patch.dict(os.environ, {"QUTE_FIFO": str(fifo)}),
                mock.patch.object(
                    module.subprocess, "Popen", return_value=process
                ) as launch,
                mock.patch.object(module, "free_port", return_value=45678),
                mock.patch.object(module, "port_open", return_value=True),
            ):
                result = module.main(["webui", "--save-dir", str(root)])
            self.assertEqual(0, result)
            command = launch.call_args.args[0]
            self.assertEqual("__webui__", command[2])
            self.assertEqual(str(root), command[3])
            self.assertEqual("45678", command[4])
            command = fifo.read_text("utf-8").strip()
            self.assertTrue(
                command.startswith("open -t http://127.0.0.1:45678/?token=")
            )
            self.assertNotIn("'", command)
            self.assertFalse(process.terminated)

    def test_webui_clone_reports_status_and_completion(self):
        module = load("kage_archiver")

        def clone(url, root, job, name=None, update=False):
            (root / job.name).mkdir(parents=True)
            module.write_metadata(root / job.name, url, "Page title")
            return job.name

        with tempfile.TemporaryDirectory() as directory:
            app = module.App(Path(directory))
            with mock.patch.object(module, "run_clone", side_effect=clone):
                job = app.start_clone("example.com")
                self.assertTrue(job.detail.startswith("Cloning"))
                deadline = time.monotonic() + 2
                while job.status == "running" and time.monotonic() < deadline:
                    time.sleep(0.01)
            self.assertEqual("done", job.status)
            self.assertIn("Saved ", job.detail)
            self.assertEqual("Page title", app.items()[0]["title"])
            self.assertEqual("done", app.snapshot()["jobs"][0]["status"])

    def test_import_runs_sequentially_and_reports_failures(self):
        module = load("kage_archiver")
        active = []

        def clone(app, job):
            active.append(job.url)
            return job.url != "https://bad.example"

        with tempfile.TemporaryDirectory() as directory:
            app = module.App(Path(directory))
            with (
                mock.patch.object(
                    module.App, "_clone", autospec=True, side_effect=clone
                ),
                mock.patch.object(module, "info"),
            ):
                count = app.start_batch(
                    "https://one.example\nhttps://bad.example\nhttps://two.example"
                )
                deadline = time.monotonic() + 2
                while app.importing and time.monotonic() < deadline:
                    time.sleep(0.01)
            self.assertEqual(3, count)
            self.assertEqual(
                [
                    "https://one.example",
                    "https://bad.example",
                    "https://two.example",
                ],
                active,
            )

    def test_preview_opens_seed_entry_and_stops_process(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mirror = root / "example.com"
            (mirror / "sub").mkdir(parents=True)
            (mirror / "sub" / "index.html").write_text("page", encoding="utf-8")
            process = FakeProcess("serving\n")
            app = module.App(root)
            with (
                mock.patch.object(module, "spawn_kage", return_value=process) as spawn,
                mock.patch.object(module, "free_port", return_value=45678),
                mock.patch.object(module, "port_open", return_value=True),
            ):
                preview = app.start_preview("example.com", "sub/index.html")
            spawn.assert_called_once_with(
                ["serve", str(mirror), "--addr", "127.0.0.1:45678"]
            )
            self.assertEqual("http://127.0.0.1:45678/sub/index.html", preview.url)
            app.stop_preview(preview.id)
            self.assertTrue(process.terminated)
            self.assertEqual({}, app.previews)

    def test_remove_rejects_paths_outside_the_reading_list(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "mirrors"
            root.mkdir()
            outside = Path(directory) / "keep"
            outside.mkdir()
            app = module.App(root)
            with self.assertRaises(ValueError):
                app.remove("../keep")
            self.assertTrue(outside.exists())

    def test_http_ui_has_read_later_style_archived_controls(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            app = module.App(Path(directory))
            server = module.AppServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    urllib.request.urlopen(
                        f"http://127.0.0.1:{server.server_port}/", timeout=2
                    )
                self.assertEqual(403, denied.exception.code)
                with urllib.request.urlopen(server.base_url, timeout=2) as response:
                    page = response.read().decode("utf-8")
                for control in (
                    "Archived",
                    "Archive As",
                    "kage-archiver-dark",
                    'class="site"',
                    'class="title"',
                    '<textarea id="url" rows="2"',
                    "[Archive As]",
                    "[Archive]",
                    "Shift+Enter",
                    "Update All</button>",
                    'class="date"',
                    "::-webkit-scrollbar-thumb",
                    "::-webkit-scrollbar-thumb:hover",
                    "#activity::-webkit-scrollbar",
                    "scrollbar-width: none",
                    "$('activity').onkeydown=",
                    "$('update-all').disabled=",
                    "height: 7em",
                ):
                    self.assertIn(control, page)
                self.assertIn(">Update</button>", page)
                self.assertNotIn('id="clipboard"', page)
                self.assertNotIn('id="import"', page)
                self.assertNotIn('id="import-file"', page)
                self.assertNotIn('class="secondary"', page)
                self.assertNotIn('id="status"', page)
                self.assertNotIn("[Clone]", page)
                self.assertNotIn("[Clear]", page)
                self.assertNotIn('id="activity-section"', page)
                self.assertNotIn("<h2>Status</h2>", page)
                self.assertNotIn("Clone jobs", page)
                self.assertNotIn("Save as", page)
                self.assertNotIn("__URL__", page)
                self.assertIn(r"split(/\r?\n/)", page)
                self.assertIn('id="close"', page)
                self.assertNotIn("alert(", page)
                request = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}/api/state",
                    headers={"X-Kage-Token": server.token},
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    state = json.load(response)
                self.assertEqual(str(Path(directory)), state["save_dir"])
            finally:
                server.shutdown()
                thread.join(2)
                app.stop_all()
                server.server_close()

    def test_sse_disconnect_watchdog_stops_service(self):
        module = load("kage_archiver")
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
            request = (
                f"GET /api/events?token={server.token} HTTP/1.1\r\n"
                "Host: 127.0.0.1\r\nConnection: close\r\n\r\n"
            ).encode()
            raw.sendall(request)
            self.assertIn(b"200", raw.recv(1024))
            time.sleep(0.15)
            self.assertTrue(watchdog.is_alive())
            self.assertTrue(serving.is_alive())
            self.assertEqual(1, server.webui_connections)
            raw.close()
            watchdog.join(2)
            serving.join(2)
            self.assertFalse(watchdog.is_alive())
            self.assertFalse(serving.is_alive())
            server.server_close()

    def test_preview_entry_cannot_escape_mirror(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "example.com").mkdir()
            (root / "outside.html").write_text("outside", encoding="utf-8")
            app = module.App(root)
            with self.assertRaises(ValueError):
                app.start_preview("example.com", "../outside.html")

    def test_quit_timer_cancels_on_touch_and_shuts_down(self):
        module = load("kage_archiver")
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
                        "X-Kage-Token": server.token,
                    },
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    return json.load(response)

            self.assertTrue(post("/api/quit")["ok"])
            self.assertFalse(server.quit_timer is None)
            post("/api/clear")  # authorized requests touch and cancel a pending quit
            self.assertIsNone(server.quit_timer)
            self.assertTrue(serving.is_alive())

            self.assertTrue(post("/api/quit")["ok"])
            serving.join(3)
            self.assertFalse(serving.is_alive())
            self.assertTrue(app.stopping)
            server.server_close()

    def test_webui_batch_and_clipboard_support_multiple_urls_of_same_host(self):
        module = load("kage_archiver")
        cloned = []

        def fake_run_clone(url, root, job=None, name=None, update=False):
            url, _host = module.normalize_url(url)
            folder = name or module.default_site_name(url)
            mirror = root / folder
            entry = url.split("/")[-1] or "index"
            target = mirror / entry / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"<title>Title {entry}</title>", encoding="utf-8")
            module.write_metadata(mirror, url, f"Title {entry}", f"{entry}/index.html")
            cloned.append(url)
            return folder

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = module.App(root)
            with (
                mock.patch.object(module, "run_clone", side_effect=fake_run_clone),
                mock.patch.object(
                    module,
                    "clipboard_text",
                    return_value="https://same.test/a\nhttps://same.test/b",
                ),
            ):
                count = app.start_batch("https://same.test/a\nhttps://same.test/b")
                self.assertEqual(2, count)
                deadline = time.monotonic() + 3
                while app.importing and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertFalse(app.importing)
                self.assertEqual(
                    2, len([j for j in app.jobs.values() if j.status == "done"])
                )

                # Clipboard path through the real HTTP handler
                server = module.AppServer(("127.0.0.1", 0), app)
                serving = threading.Thread(target=server.serve_forever, daemon=True)
                serving.start()
                try:
                    request = urllib.request.Request(
                        f"http://127.0.0.1:{server.server_port}/api/clipboard",
                        data=b"{}",
                        headers={"X-Kage-Token": server.token},
                    )
                    with urllib.request.urlopen(request, timeout=2) as response:
                        payload = json.load(response)
                    self.assertTrue(payload["ok"])
                    deadline = time.monotonic() + 3
                    while app.importing and time.monotonic() < deadline:
                        time.sleep(0.01)
                finally:
                    server.shutdown()
                    serving.join(2)
                    server.server_close()
            self.assertEqual(4, len(cloned))

    def test_cli_import_file_and_clipboard_save_multiple_urls_of_same_host(self):
        module = load("kage_archiver")

        def fake_run_clone(url, root, name=None):
            folder = module.default_site_name(url)
            target = root / folder / url.rstrip("/").rsplit("/", 1)[-1] / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"<title>{url}</title>", encoding="utf-8")
            module.write_metadata(
                root / folder, url, url, target.relative_to(root / folder).as_posix()
            )
            return folder

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "mirrors"
            source = Path(directory) / "urls.txt"
            source.write_text(
                "https://same.test/p1\nhttps://same.test/p2\n", encoding="utf-8"
            )
            with mock.patch.object(module, "run_clone", side_effect=fake_run_clone):
                self.assertEqual(
                    0,
                    module.main(
                        ["add", "--import-file", str(source), "--save-dir", str(root)]
                    ),
                )
                with mock.patch.object(
                    module,
                    "clipboard_text",
                    return_value="https://same.test/p3\nhttps://same.test/p4",
                ):
                    self.assertEqual(
                        0,
                        module.main(
                            ["add", "--from-clipboard", "--save-dir", str(root)]
                        ),
                    )
            self.assertEqual(4, len(module.App(root).items()))

    def test_remove_deletes_page_assets_and_empty_dirs_but_keeps_shared_files(self):
        module = load("kage_archiver")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mirror = root / "example.com"
            assets = mirror / "_kage" / "example.com"
            (mirror / "one").mkdir(parents=True)
            (mirror / "two").mkdir(parents=True)
            assets.mkdir(parents=True)
            (assets / "shared.css").write_text("body {}", encoding="utf-8")
            (assets / "only-one.png").write_text("png", encoding="utf-8")
            (assets / "only-two.png").write_text("png", encoding="utf-8")
            (mirror / "one" / "index.html").write_text(
                '<link rel="stylesheet" href="../_kage/example.com/shared.css">'
                '<img src="../_kage/example.com/only-one.png">',
                encoding="utf-8",
            )
            (mirror / "two" / "index.html").write_text(
                '<link rel="stylesheet" href="../_kage/example.com/shared.css">'
                '<img src="../_kage/example.com/only-two.png">',
                encoding="utf-8",
            )
            module.write_metadata(
                mirror, "https://example.com/one", "One", "one/index.html"
            )
            module.write_metadata(
                mirror, "https://example.com/two", "Two", "two/index.html"
            )

            app = module.App(root)
            app.remove("example.com", "one/index.html")
            self.assertFalse(
                (mirror / "one").exists(), "empty page dir should be removed"
            )
            self.assertFalse(
                (assets / "only-one.png").exists(), "orphan asset should be removed"
            )
            self.assertTrue(
                (assets / "only-two.png").is_file(), "other page asset must survive"
            )
            self.assertTrue(
                (assets / "shared.css").is_file(), "shared asset must survive"
            )
            self.assertEqual(["two/index.html"], [i["entry"] for i in app.items()])

            app.remove("example.com", "two/index.html")
            self.assertFalse(
                mirror.exists(), "last item removal removes whole mirror folder"
            )

    def test_page_date_extracts_page_supplied_time_only(self):
        module = load("kage_archiver")
        cases = [
            (
                '<meta content="2025-03-04T10:20:00Z"'
                ' property="article:published_time">',
                "2025-03-04 10:20",
            ),
            ('<meta name="date" content="2024-07-01">', "2024-07-01"),
            (
                '<script type="application/ld+json">'
                '{"datePublished":"2023-05-06T08:00:00+08:00"}</script>',
                "2023-05-06 08:00",
            ),
            ('<time datetime="2022-01-02T03:04:05+00:00">x</time>', "2022-01-02 03:04"),
            ("<html><title>No date</title></html>", ""),
        ]
        for markup, expected in cases:
            self.assertEqual(expected, module.extract_page_date(markup), markup)

        with tempfile.TemporaryDirectory() as directory:
            mirror = Path(directory) / "example.com"
            (mirror / "a").mkdir(parents=True)
            html_path = mirror / "a" / "index.html"
            html_path.write_text(cases[0][0], encoding="utf-8")
            module.write_metadata(mirror, "https://example.com/a", "A", "a/index.html")
            items = module.archive_items(mirror)
            self.assertEqual("2025-03-04 10:20", items[0]["date"])

    def test_update_and_update_all_refresh_existing_mirror_entries(self):
        module = load("kage_archiver")
        calls = []

        def fake_run_clone(url, root, job=None, name=None, update=False):
            calls.append((url, name, update))
            self.assertTrue(update)
            folder = name
            entry = url.rstrip("/").rsplit("/", 1)[-1] + "/index.html"
            target = root / folder / entry
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                '<meta property="article:published_time" content="2026-02-03">'
                f"<title>Fresh {entry}</title>",
                encoding="utf-8",
            )
            module.write_metadata(root / folder, url, f"Fresh {entry}", entry)
            return folder

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for slug in ("one", "two"):
                target = root / "example.com" / slug / "index.html"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("<title>Old</title>", encoding="utf-8")
                module.write_metadata(
                    root / "example.com",
                    f"https://example.com/{slug}",
                    f"Old {slug}",
                    f"{slug}/index.html",
                )
            app = module.App(root)
            with mock.patch.object(module, "run_clone", side_effect=fake_run_clone):
                job = app.start_update("example.com", "one/index.html")
                deadline = time.monotonic() + 3
                while (
                    job.status not in ("done", "failed") and time.monotonic() < deadline
                ):
                    time.sleep(0.01)
                self.assertEqual("done", job.status, job.detail)
                count = app.start_update_all()
                self.assertEqual(2, count)
                deadline = time.monotonic() + 3
                while app.importing and time.monotonic() < deadline:
                    time.sleep(0.01)

            items = {i["entry"]: i for i in app.items()}
            self.assertEqual(2, len(items))
            self.assertEqual("Fresh one/index.html", items["one/index.html"]["title"])
            self.assertEqual("2026-02-03", items["two/index.html"]["date"])
            self.assertTrue(all(call[2] for call in calls))


if __name__ == "__main__":
    unittest.main()
