# qutebrowser-scripts

## Installation

Declare extensionless userscript names or greasemonkey `<name>.js` files in `user.txt` (`#` comments and blank lines are ignored), then run:

```sh
just sync
just install [--all | <name> ...]
just uninstall [--all | <name> ...]
```

The installer creates links where possible. On Windows, when native symlinks are unavailable, userscripts get the extensionless stub and `.cmd` shim, and greasemonkey scripts are copied. Greasemonkey entries install into `<config>/greasemonkey`.

Add bindings to qutebrowser's `config.py`, for example:

```py
config.bind(",rff", "spawn --userscript rss_feed_find")
config.bind(",wpz", "spawn --userscript wappalyzer")
# HLS/DASH playlist URLs (.m3u8/.mpd); network capture needs CDP:
c.qt.args.append("remote-debugging-port=9222")
config.bind(",slf", "spawn --userscript stream_link_find")
```

`stream_link_find` only finds playlists (plus `--auto-save` / `--save-as` to save the `.m3u8`/`.mpd` text), never media segments. Use `--reload` to reload the page and capture playlists loaded on startup.

## Notes

qutebrowser sets `QUTE_CONFIG_DIR` itself when it launches a userscript, pointing at its active config directory. It does **not** read `QUTE_CONFIG_DIR` on startup, so setting it as an environment variable does not move the config directory and does not load a `config.py` from another location.

`user.sh` uses it as the userscript target when present; make sure it points at the real config directory (or unset it and rely on the default path).
