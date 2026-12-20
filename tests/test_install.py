import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class InstallUninstallTest(unittest.TestCase):
    def test_uninstall_renamed_shim(self):
        for args in (["uninstall", "renamed_old"], ["uninstall"]):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "userscripts"
                target.mkdir()
                name = "renamed_old"
                stub = target / name
                stub.write_text(
                    f"@rem qutebrowser userscript shim; run {name}.cmd\n",
                    encoding="ascii",
                )
                cmd = target / f"{name}.cmd"
                cmd.write_text(
                    f'@echo off\nuv run --script "{ROOT / "userscripts" / name}" %*\n',
                    encoding="ascii",
                )
                env = {**os.environ, "QUTE_CONFIG_DIR": tmp}
                result = subprocess.run(
                    [sys.executable, str(ROOT / "install.py"), *args],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(stub.exists())
                if sys.platform == "win32":
                    self.assertFalse(cmd.exists())


if __name__ == "__main__":
    unittest.main()
