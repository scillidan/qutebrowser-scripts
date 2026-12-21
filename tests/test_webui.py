import http.client
import importlib.machinery
import importlib.util
import json
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parents[1]


def load(name):
    loader = importlib.machinery.SourceFileLoader(
        name, str(ROOT / "userscripts" / name)
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    loader.exec_module(module)
    return module


class NativeWebUITest(unittest.TestCase):
    def test_native_controls_follow_task_flow(self):
        html = load("image_catch").UI_HTML
        self.assertIn('id="close"', html)
        self.assertNotIn('id="theme-menu"', html)
        self.assertEqual(3, html.count("data-theme-choice="))
        self.assertIn('data-control-row="capture"', html)
        self.assertNotIn("Search image", html)
        close_handler = html.split("$('close').onclick=", 1)[1].split("\n", 1)[0]
        self.assertNotIn("confirm(", close_handler)
        self.assertIn("events.onerror=backendLost", html)
        self.assertIn("background process has stopped", html)

    def test_close_stops_service_and_closes_calling_tab(self):
        module = load("image_catch")
        store = module.Store()
        context = module.Context("https://example.test", "", "Example", str(ROOT))
        store.add_context(context)
        server = module.ImageHTTPServer(("127.0.0.1", 0), store, "secret")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/shutdown",
            data=json.dumps({"ctx": context.id, "close": True}).encode(),
            headers={
                "Content-Type": "application/json",
                "X-Image-Catch-Token": "secret",
            },
        )
        with mock.patch.object(module, "qute_command") as command:
            with urllib.request.urlopen(request, timeout=2) as response:
                self.assertEqual(200, response.status)
            deadline = time.monotonic() + 2
            while not command.called and time.monotonic() < deadline:
                time.sleep(0.01)
            command.assert_called_once_with("tab-close")
        thread.join(2)
        self.assertFalse(thread.is_alive())


class WebUIHeartbeatTest(unittest.TestCase):
    def test_service_stops_after_webui_heartbeat_expires(self):
        module = load("image_catch")
        server = module.ImageHTTPServer(("127.0.0.1", 0), module.Store(), "secret")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.tab_timeout = 0.05
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        watchdog = threading.Thread(target=module.watch_webui_tabs, args=(server,))
        watchdog.start()
        watchdog.join(2)
        thread.join(2)
        self.assertFalse(watchdog.is_alive())
        self.assertFalse(thread.is_alive())

    def test_service_stops_soon_after_last_webui_disconnects(self):
        module = load("image_catch")
        store = module.Store()
        context = module.Context("https://example.test", "", "Example", str(ROOT))
        store.add_context(context)
        server = module.ImageHTTPServer(("127.0.0.1", 0), store, "secret")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.tab_timeout = 60
        server.disconnect_timeout = 0.05
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        watchdog = threading.Thread(
            target=module.watch_webui_tabs, args=(server,), daemon=True
        )
        watchdog.start()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
        self.addCleanup(connection.close)
        connection.request("GET", f"/api/events?ctx={context.id}&token=secret")
        response = connection.getresponse()
        self.assertEqual(200, response.status)
        self.assertEqual(b": keepalive\n", response.readline())
        response.close()
        connection.close()
        watchdog.join(3)
        thread.join(2)
        self.assertFalse(watchdog.is_alive())
        self.assertFalse(thread.is_alive())
        self.assertEqual(0, server.webui_connections)


if __name__ == "__main__":
    unittest.main()
