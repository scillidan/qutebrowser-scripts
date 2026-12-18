#!/usr/bin/env python3

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IS_WIN = sys.platform == "win32"


def target_dir():
    # qutebrowser on Windows uses AppData\Roaming for config/data (not LocalAppData)
    if IS_WIN:
        base = os.environ.get("APPDATA")
        if not base:
            sys.exit("install: APPDATA is not set")
        return Path(base) / "qutebrowser" / "config" / "userscripts"
    return Path("~/.config/qutebrowser/userscripts").expanduser()


def is_ours(link):
    """True if `link` (after following symlinks) points into this repo."""
    try:
        return link.resolve().is_relative_to(ROOT)
    except OSError:  # broken link
        return False


def resolve(name):
    """Repo file for a given name (also `name.py`), else None."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    for cand in (ROOT / name, ROOT / f"{name}.py"):
        if (
            cand.is_file()
            and cand.name != "install.py"
            and cand.resolve().parent == ROOT
        ):
            return cand
    return None


def cmd_path(script):
    """Windows .cmd shim placed next to a script (None on other OSes)."""
    return script.with_suffix(script.suffix + ".cmd") if IS_WIN else None


def cmd_content(script):
    return f'@echo off\npython "%~dp0{script.name}" %*\n'


def write_cmd(src, target):
    cmd = cmd_path(target / src.name)
    if cmd is None or cmd.exists() or cmd.is_symlink():
        return
    cmd.write_text(cmd_content(src), encoding="ascii")
    print(f"write: {cmd}")


def remove_cmd(name, target):
    """Remove our own .cmd shim, verified by content; never touch user files."""
    cmd = cmd_path(target / name)
    if cmd is None or not cmd.is_file() or cmd.is_symlink():
        return
    if cmd.read_text(encoding="ascii", errors="ignore") == cmd_content(Path(name)):
        cmd.unlink()
        print(f"remove: {cmd}")
    else:
        print(f"skip (cmd modified): {cmd}")


def main():
    p = argparse.ArgumentParser(prog="install.py")
    p.add_argument(
        "action", nargs="?", default="install", choices=("install", "uninstall", "list")
    )
    p.add_argument("names", nargs="*", metavar="NAME")
    a = p.parse_args()

    files = []
    for name in dict.fromkeys(a.names):
        src = resolve(name)
        if src is None:
            p.error(f"no such script: {name}")
        files.append(src)

    target = target_dir()
    if a.action == "list":
        if not target.is_dir():
            return
        for f in sorted(target.iterdir(), key=lambda f: f.name.lower()):
            if f.is_symlink() and is_ours(f):
                print(f.name)
        return

    if a.action == "install":
        if not files:
            p.error("specify at least one file: just install yank_sel_md")
        target.mkdir(parents=True, exist_ok=True)
        for src in files:
            dst = target / src.name
            if dst.is_symlink():
                if not is_ours(dst):
                    print(f"skip (links elsewhere): {dst}")
                    continue
                dst.unlink()  # refresh stale link
            elif dst.exists():
                print(f"skip (not a link): {dst}")
                continue
            try:
                os.symlink(src, dst)
            except OSError as e:
                if getattr(e, "winerror", None) == 1314:
                    sys.exit(
                        "install: symlinks need Developer Mode or admin on Windows"
                    )
                raise
            print(f"link: {dst} -> {src}")
            write_cmd(src, target)
        return

    if not target.is_dir():
        print(f"uninstall: target dir does not exist: {target}")
        return
    # explicit names: just those entries; no names: every link of ours (plus their shims)
    if files:
        entries = [target / s.name for s in files]
    else:
        entries = [f for f in target.iterdir() if is_ours(f)]
    for f in sorted(set(entries)):
        if f.is_symlink() and is_ours(f):
            f.unlink()
            print(f"unlink: {f}")
            remove_cmd(f.name, target)
        elif f.exists() and f.suffix != ".cmd":
            print(f"skip (not a link): {f}")


if __name__ == "__main__":
    main()
