_default:
    @just --list

[doc('''
just install <filename1> [<filename2> ...]
just uninstall <filename1> [<filename2> ...]
''')]
install *args:
    uv run install.py install {{args}}

[doc('''
just uninstall <filename1> [<filename2> ...]
just uninstall
''')]
uninstall *args:
    uv run install.py uninstall {{args}}

[doc('''
just list
''')]
list:
    uv run install.py list
