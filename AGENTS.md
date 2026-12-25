# qutebrowser userscripts

- Keep userscripts generic. Accept save directories as arguments and default to `QUTE_DOWNLOAD_DIR`; personal paths belong in the user's qutebrowser `config.py`.
- Userscripts live in `userscripts/` as extensionless Python files using Python 3.12+ and PEP 723 metadata. Start with `#!/usr/bin/env -S uv run --script`, followed by `# /// script`.
- Use `os.environ`, `pathlib`, and `sys.platform` for portable behavior. Unix permissions are not required.
- Keep code, comments, documentation, and UI text concise and in English. Comment only behavior that is not obvious from the code.
- Keep PR descriptions brief: include the changes, usage or config changes, checks run, and relevant limitations.
- For background WebUIs, follow `image_catch`/`read_later`: detach the service, track tab connections with a disconnect watchdog (`beforeunload` alone is insufficient), stop child processes on the last disconnect and signals, and test tab/browser closure.
- Keep FIFO commands platform-safe: do not single-quote `open` URLs. A detached service cannot rely on the launcher userscript's FIFO; show asynchronous status in the WebUI and verify start, success, and error feedback.
- On Windows, `install.py` creates a `.cmd` shim using `uv run --script`; qutebrowser does not read the shebang there.
- Run `just check` before committing. Use `just lint` and `just fmt` to apply fixes and formatting.
