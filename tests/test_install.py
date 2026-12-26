import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


def run_user_sh(*args, env):
    return subprocess.run(
        ["sh", "user.sh", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


class InstallTest(unittest.TestCase):
    def test_install_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
            result = run_user_sh("install", "--all", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            deployed = Path(tmp) / "userscripts" / "clear_site_cookies"
            self.assertTrue(deployed.exists())
            self.assertIn("clear_site_cookies", (ROOT / "user.txt").read_text())

    def test_install_named_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
            result = run_user_sh("install", "clear_site_cookies", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            target = Path(tmp) / "userscripts"
            self.assertTrue((target / "clear_site_cookies").exists())
            self.assertFalse((target / "screenshot").exists())

    def test_uninstall_named_and_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
            result = run_user_sh("install", "--all", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            target = Path(tmp) / "userscripts"
            result = run_user_sh("uninstall", "clear_site_cookies", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((target / "clear_site_cookies").exists())
            self.assertTrue((target / "screenshot").exists())
            result = run_user_sh("uninstall", "--all", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((target / "screenshot").exists())
            self.assertFalse((Path(tmp) / "greasemonkey" / "page-toc.js").exists())

    def test_greasemonkey_install_and_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
            result = run_user_sh("install", "--all", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            deployed = Path(tmp) / "greasemonkey" / "page-toc.js"
            source = ROOT / "greasemonkey" / "page-toc.js"
            self.assertEqual(
                deployed.read_text(encoding="utf-8"), source.read_text(encoding="utf-8")
            )
            result = run_user_sh("uninstall", "page-toc.js", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(deployed.exists())
            result = run_user_sh("install", "page-toc", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(deployed.exists())

    def test_foreign_greasemonkey_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "greasemonkey"
            target.mkdir()
            deployed = target / "page-toc.js"
            deployed.write_text("user-owned", encoding="utf-8")
            env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
            for args in (
                ("install", "page-toc.js"),
                ("uninstall", "page-toc.js"),
            ):
                with self.subTest(args=args):
                    result = run_user_sh(*args, env=env)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(deployed.read_text(encoding="utf-8"), "user-owned")

    def test_foreign_destination_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "userscripts"
            target.mkdir()
            deployed = target / "clear_site_cookies"
            deployed.write_text("user-owned", encoding="ascii")
            env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
            for args in (
                ("install", "--all"),
                ("uninstall", "clear_site_cookies"),
            ):
                with self.subTest(args=args):
                    result = run_user_sh(*args, env=env)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(deployed.read_text(encoding="ascii"), "user-owned")
            self.assertIn("clear_site_cookies", (ROOT / "user.txt").read_text())


if __name__ == "__main__":
    unittest.main()
