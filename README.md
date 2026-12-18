# qutebrowser-scripts

## Installation example

```sh
# just
just install yank_sel_md
```

Add the following to `config.py` of qutebrowser:

```py
config.bind(",ys", "spawn --userscript yank_sel_md")
```