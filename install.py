#!/usr/bin/env python3

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "userscripts"
IS_WIN = sys.platform == "win32"


def target_dir():
    # qutebrowser sets this for userscripts and honors it for its own config dir
    if base := os.environ.get("QUTE_CONFIG_DIR"):
        return (Path(base) / "userscripts").resolve()
    # qutebrowser on Windows uses AppData\Roaming for config/data (not LocalAppData)
    if IS_WIN:
        base = os.environ.get("APPDATA")
        if not base:
            sys.exit("install: APPDATA is not set")
        return (Path(base) / "qutebrowser" / "config" / "userscripts").resolve()
    return Path("~/.config/qutebrowser/userscripts").expanduser().resolve()


def is_ours(link):
    """True if `link` points into this repo, including pre-reorganization links."""
    try:
        return link.resolve().is_relative_to(ROOT)
    except OSError:  # broken link
        return False


def resolve(name):
    """Userscript for a given name (also `name.py`), else None."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    for cand in (SCRIPTS / name, SCRIPTS / f"{name}.py"):
        if cand.is_file() and cand.resolve().parent == SCRIPTS:
            return cand
    return None


def cmd_path(script):
    """Windows .cmd shim placed next to a script (None on other OSes)."""
    return script.with_suffix(script.suffix + ".cmd") if IS_WIN else None


def cmd_content(script, direct=False):
    path = str(script) if direct else f"%~dp0{script.name}"
    return f'@echo off\nuv run --script "{path}" %*\n'


def stub_content(script):
    return f"@rem qutebrowser userscript shim; run {script.name}.cmd\n"


def is_stub(path):
    if path.is_symlink() or not path.is_file():
        return False
    try:
        return path.read_text(encoding="ascii", errors="ignore") == stub_content(
            Path(path.name)
        )
    except OSError:
        return False


def write_cmd(src, target, direct=False):
    cmd = cmd_path(target / src.name)
    if cmd is None or cmd.is_symlink():
        return
    content = cmd_content(src, direct=direct)
    if cmd.exists():
        old_content = cmd.read_text(encoding="ascii", errors="ignore")
        if old_content == content:
            return
        if old_content != content.replace("uv run --script ", "python "):
            return
    cmd.write_text(content, encoding="ascii")
    print(f"write: {cmd}")


def remove_cmd(name, target):
    """Remove our own .cmd shim, verified by content; never touch user files."""
    cmd = cmd_path(target / name)
    if cmd is None or not cmd.is_file() or cmd.is_symlink():
        return
    content = cmd.read_text(encoding="ascii", errors="ignore")
    expected = {cmd_content(Path(name)), cmd_content(SCRIPTS / name, direct=True)}
    script = resolve(name)
    if script is not None:
        expected.add(cmd_content(script, direct=True))
    expected |= {item.replace("uv run --script ", "python ") for item in expected}
    if content in expected:
        cmd.unlink()
        print(f"remove: {cmd}")
    else:
        print(f"skip (cmd modified): {cmd}")


def check_headers():
    expected = ("#!/usr/bin/env -S uv run --script", "# /// script")
    errors = []
    for path in SCRIPTS.iterdir():
        if not path.is_file() or path.suffix:
            continue
        with path.open(encoding="utf-8", errors="ignore") as f:
            lines = tuple(f.readline().rstrip("\r\n") for _ in range(2))
        if not lines[0].startswith("#!"):
            continue
        if lines != expected:
            print(
                f"{path.name}: expected first lines: {expected[0]!r}, {expected[1]!r}"
            )
            errors.append(path)
    return errors


def main():
    p = argparse.ArgumentParser(prog="install.py")
    p.add_argument(
        "action",
        nargs="?",
        default="install",
        choices=("install", "uninstall", "list", "check"),
    )
    p.add_argument("names", nargs="*", metavar="NAME")
    a = p.parse_args()

    if a.action == "check":
        sys.exit(bool(check_headers()))

    files = []
    for name in dict.fromkeys(a.names):
        src = resolve(name)
        if src is None:
            if (
                a.action == "uninstall"
                and name
                and "/" not in name
                and "\\" not in name
                and name not in (".", "..")
            ):
                src = Path(name)
            else:
                p.error(f"no such script: {name}")
        files.append(src)

    target = target_dir()
    if a.action == "list":
        if not target.is_dir():
            return
        for f in sorted(target.iterdir(), key=lambda f: f.name.lower()):
            if (f.is_symlink() and is_ours(f)) or is_stub(f):
                print(f"{f.name} -> {f}")
        return

    if a.action == "install":
        if not files:
            p.error("specify at least one file: just install yank_select_as_markdown")
        target.mkdir(parents=True, exist_ok=True)
        for src in files:
            dst = target / src.name
            direct = is_stub(dst)
            if dst.is_symlink():
                if not is_ours(dst):
                    print(f"skip (links elsewhere): {dst}")
                    continue
                dst.unlink()  # refresh stale link
            elif dst.exists() and not direct:
                print(f"skip (not a link): {dst}")
                continue
            if not direct:
                try:
                    os.symlink(src, dst)
                except OSError as e:
                    if not (IS_WIN and getattr(e, "winerror", None) == 1314):
                        raise
                    # qutebrowser needs the extensionless name to look up the
                    # script; shutil.which then resolves the .cmd shim.
                    dst.write_text(stub_content(src), encoding="ascii")
                    direct = True
            write_cmd(src, target, direct=direct)
            print(f"install: {dst.name} -> {dst}")
        return

    if not target.is_dir():
        print(f"uninstall: target dir does not exist: {target}")
        return
    # Explicit names select those entries; no names select all our links and shims.
    if files:
        entries = [target / s.name for s in files]
    else:
        entries = [
            f for f in target.iterdir() if (f.is_symlink() and is_ours(f)) or is_stub(f)
        ]
    for f in sorted(set(entries)):
        if (f.is_symlink() and is_ours(f)) or is_stub(f):
            f.unlink()
            print(f"unlink: {f}")
            remove_cmd(f.name, target)
        elif f.exists() and f.suffix != ".cmd":
            print(f"skip (not a link): {f}")


if __name__ == "__main__":
    main()
