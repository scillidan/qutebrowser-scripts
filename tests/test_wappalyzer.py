import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "userscripts" / "wappalyzer"
loader = importlib.machinery.SourceFileLoader("wappalyzer_script", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
wappalyzer = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = wappalyzer
loader.exec_module(wappalyzer)


class FormatTableTest(unittest.TestCase):
    def test_sort_columns_and_alignment(self):
        techs = {
            "Nginx": {
                "version": "1.25",
                "confidence": 95,
                "categories": ["Web servers"],
            },
            "Cloudflare": {"version": "", "confidence": 100, "categories": ["CDN"]},
            "Alpine.js": {
                "version": "",
                "confidence": 80,
                "categories": ["JavaScript"],
            },
            "Amazon CloudFront": {"confidence": 70, "categories": ["CDN"]},
        }
        lines = wappalyzer.format_table(techs).split("\n")
        self.assertEqual(5, len(lines))
        header = lines[0].split("\t")
        self.assertEqual(
            ["Categories", "Technology", "Version", "Confidence"],
            [c.strip() for c in header],
        )
        bodies = [line.split("\t") for line in lines[1:]]
        self.assertEqual(
            ["CDN", "CDN", "JavaScript", "Web servers"], [b[0].strip() for b in bodies]
        )
        self.assertEqual(
            ["Amazon CloudFront", "Cloudflare"],
            [bodies[0][1].strip(), bodies[1][1].strip()],
        )
        # Every non-last field is padded to equal width before its tab.
        for index in range(3):
            self.assertEqual(len(lines[0].split("\t")[index]), len(bodies[0][index]))


class NotifyAndScanTest(unittest.TestCase):
    def test_qute_message_uses_real_newlines_via_ipc(self):
        completed = subprocess.CompletedProcess([], 0)
        with (
            mock.patch.dict("os.environ", {"QUTE_FIFO": "unused"}),
            mock.patch.object(
                wappalyzer.subprocess, "run", return_value=completed
            ) as run,
        ):
            wappalyzer.qute_message('a\tb\nc "d"')
        cmd = run.call_args.args[0]
        self.assertEqual("qutebrowser", cmd[0])
        self.assertTrue(cmd[1].startswith(":message-info "))
        self.assertEqual(cmd[1], ':message-info "a\tb\nc \\"d\\""')
        self.assertNotIn("\\n", cmd[1])

    def test_scan_parses_stdout_and_handles_redirected_key(self):
        payload = {
            "https://example.com/": {"Nginx": {"version": "1.2", "confidence": 90}}
        }
        completed = subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(payload), stderr=""
        )
        with mock.patch.object(wappalyzer.subprocess, "run", return_value=completed):
            techs = wappalyzer.scan("https://example.com", "full")
        self.assertIn("Nginx", techs)

    def test_write_report_escapes_html_and_show_in_tab_uses_ipc(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict("os.environ", {"QUTE_DATA_DIR": tmp}),
        ):
            table = "Categories\tTechnology\nWeb & <X>\tNginx\n"
            path = wappalyzer.write_report(table, "https://example.com")
            text = Path(path).read_text(encoding="utf-8")
            self.assertIn("Web &amp; &lt;X&gt;\tNginx", text)
            self.assertNotIn("<X>", text)
            self.assertIn(":root{color-scheme:light", text)
            self.assertIn('classList.toggle("dark")', text)
            self.assertIn('e.key.toLowerCase() === "t"', text)
            # Toggle script sits outside #t so user selections stay clean.
            self.assertLess(text.index('<pre id="t">'), text.index("<script>"))

            calls = []

            def fake_ipc(cmd):
                calls.append(cmd)
                return True

            with mock.patch.object(wappalyzer, "qute_ipc", side_effect=fake_ipc):
                wappalyzer.show_in_tab(table, "https://example.com")
            self.assertEqual(1, len(calls))
            self.assertTrue(calls[0].startswith("open -t file:///"))


if __name__ == "__main__":
    unittest.main()
