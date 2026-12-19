# qutebrowser userscripts

- Keep userscripts generic. Accept save directories as arguments and default to `QUTE_DOWNLOAD_DIR`; personal paths belong in the user's qutebrowser `config.py`.
- Userscripts live in `userscripts/` as extensionless Python files using Python 3.12+ and PEP 723 metadata. Start with `#!/usr/bin/env -S uv run --script`, followed by `# /// script`.
- Use `os.environ`, `pathlib`, and `sys.platform` for portable behavior. Unix permissions are not required.
- On Windows, `install.py` creates a `.cmd` shim using `uv run --script`; qutebrowser does not read the shebang there.
- Run `just check` before committing. Use `just lint` and `just fmt` to apply fixes and formatting.
