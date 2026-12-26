#!/bin/sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"
SCRIPTS="$ROOT/userscripts"
GREASE_SRC="$ROOT/greasemonkey"
cd "$ROOT"

case "$(uname -s)" in
MINGW* | MSYS* | CYGWIN*) IS_WIN=1 ;;
*) IS_WIN="" ;;
esac

die() {
	echo "$*" >&2
	exit 1
}

entries() {
	awk '{ sub(/\r$/, ""); gsub(/^[ \t]+|[ \t]+$/, "") }
		$0 != "" && $0 !~ /^#/ { print }' user.txt | awk '!seen[$0]++'
}

valid_name() {
	case "$1" in
	'' | . | .. | */* | *\\* | *[!A-Za-z0-9_.-]*) return 1 ;;
	esac
	return 0
}

is_gm() {
	case "$1" in
	*.js) return 0 ;;
	esac
	return 1
}

resolve_name() {
	name="$1"
	if [ ! -f "$SCRIPTS/$name" ] && [ -f "$GREASE_SRC/$name.js" ]; then
		name="$name.js"
	fi
	printf '%s\n' "$name"
}

target_dir() {
	if [ -n "${QUTE_CONFIG_DIR:-}" ]; then
		base="$QUTE_CONFIG_DIR"
	elif [ -n "$IS_WIN" ]; then
		[ -n "${APPDATA:-}" ] || die 'APPDATA is not set'
		base="$APPDATA/qutebrowser/config"
	else
		base="$HOME/.config/qutebrowser"
	fi
	if [ -n "$IS_WIN" ]; then
		base="$(cygpath -u "$base")"
	fi
	TARGET="$base/userscripts"
	GREASE_TARGET="$base/greasemonkey"
}

is_ours() {
	[ -L "$1" ] && [ -e "$1" ] || return 1
	resolved="$(readlink -f "$1" 2>/dev/null)" || return 1
	case "$resolved" in
	"$ROOT"/*) return 0 ;;
	esac
	return 1
}

hex() {
	od -An -tx1 | tr -d ' \n'
}

stub_content() {
	printf '@rem qutebrowser userscript shim; run %s.cmd\n' "${1##*/}"
}

is_stub() {
	[ -f "$1" ] && [ ! -L "$1" ] || return 1
	[ "$(sed 's/\r$//' "$1" | hex)" = "$(stub_content "$1" | hex)" ]
}

cmd_content() {
	printf '@echo off\nuv run --script "%s" %%*\n' "$1"
}

cmd_matches() {
	[ "$(sed 's/\r$//' "$1" | hex)" = "$(cmd_content "$2" | hex)" ]
}

write_cmd() {
	[ -n "$IS_WIN" ] || return 0
	src="$1"
	direct="$2"
	cmd="$TARGET/${src##*/}.cmd"
	[ ! -L "$cmd" ] || return 0
	if [ -n "$direct" ]; then
		cmd_src="$(cygpath -w "$src")"
	else
		cmd_src="%~dp0${src##*/}"
	fi
	if [ -e "$cmd" ]; then
		if cmd_matches "$cmd" "$cmd_src"; then
			return 0
		fi
		echo "skip (cmd modified): $cmd" >&2
		return 1
	fi
	cmd_content "$cmd_src" >"$cmd"
	echo "write: $cmd"
}

remove_cmd() {
	[ -n "$IS_WIN" ] || return 0
	name="$1"
	cmd="$TARGET/$name.cmd"
	[ -f "$cmd" ] && [ ! -L "$cmd" ] || return 0
	relative="%~dp0$name"
	direct="$(cygpath -w "$SCRIPTS/$name")"
	if cmd_matches "$cmd" "$relative" || cmd_matches "$cmd" "$direct"; then
		rm -f "$cmd"
		echo "remove: $cmd"
	else
		echo "skip (cmd modified): $cmd" >&2
		return 1
	fi
}

make_link() {
	if [ -n "$IS_WIN" ]; then
		MSYS=winsymlinks:nativestrict ln -s "$1" "$2"
	else
		ln -s "$1" "$2"
	fi
}

manifest_remove() {
	manifest="$GREASE_TARGET/.managed"
	[ -f "$manifest" ] || return 0
	grep -vxF "$1" "$manifest" >"$manifest.tmp" || true
	mv "$manifest.tmp" "$manifest"
	[ -s "$manifest" ] || rm -f "$manifest"
}

install_gm() {
	name="$1"
	src="$GREASE_SRC/$name"
	dst="$GREASE_TARGET/$name"
	manifest="$GREASE_TARGET/.managed"
	mkdir -p "$GREASE_TARGET"
	if [ -L "$dst" ]; then
		if is_ours "$dst"; then
			rm -f "$dst"
		else
			echo "skip (links elsewhere): $dst" >&2
			return 1
		fi
	elif [ -e "$dst" ]; then
		if ! grep -qxF "$name" "$manifest" 2>/dev/null; then
			echo "skip (not managed): $dst" >&2
			return 1
		fi
		rm -f "$dst"
	fi
	if make_link "$src" "$dst" 2>/dev/null; then
		manifest_remove "$name"
		echo "installed: $name -> $dst"
	elif cp "$src" "$dst"; then
		grep -qxF "$name" "$manifest" 2>/dev/null || printf '%s\n' "$name" >>"$manifest"
		echo "installed: $name -> $dst"
	else
		echo "FAILED: cannot install $dst" >&2
		return 1
	fi
}

remove_gm() {
	name="$1"
	dst="$GREASE_TARGET/$name"
	if [ -L "$dst" ]; then
		if is_ours "$dst"; then
			rm -f "$dst"
			echo "remove: $dst"
		else
			echo "skip (links elsewhere): $dst" >&2
			return 1
		fi
	elif [ -e "$dst" ]; then
		if grep -qxF "$name" "$GREASE_TARGET/.managed" 2>/dev/null; then
			rm -f "$dst"
			manifest_remove "$name"
			echo "remove: $dst"
		else
			echo "skip (not managed): $dst" >&2
			return 1
		fi
	else
		echo "not installed: $name"
	fi
}

[ -f user.txt ] || die 'user.txt not found'

action="${1:-}"
shift || true
case "$action" in
install)
	if [ "$#" -eq 0 ] || { [ "$#" -eq 1 ] && [ "$1" = "--all" ]; }; then
		names="$(entries)"
		[ -n "$names" ] || die 'user.txt lists no scripts'
	else
		names=""
		for arg in "$@"; do
			[ "$arg" != "--all" ] || die '--all cannot be combined with names'
			names="$names $(resolve_name "$arg")"
		done
	fi
	for name in $names; do
		valid_name "$name" || die "invalid script name: $name"
		if is_gm "$name"; then
			[ -f "$GREASE_SRC/$name" ] || die "no such greasemonkey script: $name"
		else
			case "$name" in
			*.*) die "declaration must be extensionless: $name" ;;
			esac
			[ -f "$SCRIPTS/$name" ] || die "no such userscript: $name"
		fi
	done
	target_dir
	mkdir -p "$TARGET"
	failed=""
	for name in $names; do
		if is_gm "$name"; then
			install_gm "$name" || failed=1
			continue
		fi
		src="$SCRIPTS/$name"
		dst="$TARGET/$name"
		direct=""
		if [ -L "$dst" ]; then
			if is_ours "$dst"; then
				rm -f "$dst"
			else
				echo "skip (links elsewhere): $dst" >&2
				failed=1
				continue
			fi
		elif [ -e "$dst" ]; then
			if is_stub "$dst"; then
				direct=1
			else
				echo "skip (not a managed link): $dst" >&2
				failed=1
				continue
			fi
		fi
		if [ -z "$direct" ]; then
			if make_link "$src" "$dst"; then
				:
			elif [ -n "$IS_WIN" ]; then
				stub_content "$src" >"$dst"
				direct=1
			else
				echo "FAILED: cannot link $dst" >&2
				failed=1
				continue
			fi
		fi
		if write_cmd "$src" "$direct"; then
			echo "installed: $name -> $dst"
		else
			failed=1
		fi
	done
	[ -z "$failed" ] || exit 1
	;;
uninstall)
	target_dir
	failed=""
	if [ "$#" -eq 0 ] || { [ "$#" -eq 1 ] && [ "$1" = "--all" ]; }; then
		if [ -d "$TARGET" ]; then
			for path in "$TARGET"/*; do
				[ -e "$path" ] || [ -L "$path" ] || continue
				name="${path##*/}"
				case "$name" in *.cmd) continue ;; esac
				if { [ -L "$path" ] && is_ours "$path"; } || is_stub "$path"; then
					rm -f "$path"
					echo "remove: $path"
					remove_cmd "$name" || failed=1
				fi
			done
		fi
		if [ -d "$GREASE_TARGET" ]; then
			for path in "$GREASE_TARGET"/*.js; do
				[ -e "$path" ] || [ -L "$path" ] || continue
				name="${path##*/}"
				if [ -L "$path" ]; then
					if is_ours "$path"; then
						rm -f "$path"
						echo "remove: $path"
					fi
				elif grep -qxF "$name" "$GREASE_TARGET/.managed" 2>/dev/null; then
					rm -f "$path"
					manifest_remove "$name"
					echo "remove: $path"
				fi
			done
		fi
	else
		for arg in "$@"; do
			[ "$arg" != "--all" ] || die '--all cannot be combined with names'
			name="$(resolve_name "$arg")"
			valid_name "$name" || die "invalid script name: $name"
			if is_gm "$name"; then
				remove_gm "$name" || failed=1
				continue
			fi
			dst="$TARGET/$name"
			if { [ -e "$dst" ] || [ -L "$dst" ]; } &&
				! { { [ -L "$dst" ] && is_ours "$dst"; } || is_stub "$dst"; }; then
				echo "skip (not managed): $dst" >&2
				failed=1
				continue
			fi
			if [ -L "$dst" ] || is_stub "$dst"; then
				rm -f "$dst"
				echo "remove: $dst"
				remove_cmd "$name" || failed=1
			else
				echo "not installed: $name"
			fi
		done
	fi
	[ -z "$failed" ] || exit 1
	;;
*) die 'usage: user.sh install [--all|<name>...] | uninstall [--all|<name>...]' ;;
esac
