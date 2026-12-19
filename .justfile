_default:
    @just --list

[doc('just install <filename1> [<filename2> ...]')]
install *args:
    uv run install.py install {{args}}

[doc('just uninstall [<filename1> <filename2> ...]')]
uninstall *args:
    uv run install.py uninstall {{args}}

[doc('just list')]
list:
    uv run install.py list

[doc('Fix lint findings')]
lint:
    uvx ruff check --fix .

[doc('Format Python scripts')]
fmt:
    uvx ruff format .

[doc('Run lint, formatting, and userscript header checks')]
check:
    uvx ruff check .
    uvx ruff format --check .
    python install.py check
    python -m unittest discover -s tests
