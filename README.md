# qutebrowser-scripts

## Installation example

```sh
# just
just install yank_select_as_markdown
```

Add the following to `config.py` of qutebrowser:

```py
config.bind(",ys", "spawn --userscript yank_select_as_markdown")
```

## `QUTE_CONFIG_DIR` is not a qutebrowser override

qutebrowser sets `QUTE_CONFIG_DIR` itself when it launches a userscript, pointing at its active config directory. It does **not** read `QUTE_CONFIG_DIR` on startup, so setting it as an environment variable does not move the config directory and does not load a `config.py` from another location.

On Windows the config directory is `%APPDATA%\qutebrowser\config` (Qt's `AppDataLocation`). To use a config stored elsewhere, pick one of:

- Run qutebrowser with `-C path\to\config.py` (only `config.py` is redirected) or `-B basedir` (redirects `config`, `data`, `cache`, and more).
- Point the default directory at your config with a directory junction: `mklink /J "%APPDATA%\qutebrowser\config" path\to\your\qutebrowser\config`.

Because `QUTE_CONFIG_DIR` is often exported for other reasons, `install.py` uses it as the userscript target when present; make sure it points at the real config directory (or unset it and rely on the platform default).
