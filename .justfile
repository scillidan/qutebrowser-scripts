_default:
    @just --list

sync:
    sh user.sh install --all

install *args:
    sh user.sh install {{args}}

uninstall *args:
    sh user.sh uninstall {{args}}
