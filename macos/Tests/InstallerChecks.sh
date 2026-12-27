#!/usr/bin/env bash
# 在临时目录模拟 postinstall，不查询或通知真实的输入法进程。
set -euo pipefail
script="$(cd "$(dirname "$0")" && pwd)/../scripts/stop_or_swap.sh"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/suzu-installer.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT
export HOME="$scratch"
support="$HOME/Library/Application Support/Suzu"
installed="$HOME/Library/Input Methods/Suzu.app"
build="$HOME/build dir/Suzu.app"
mkdir -p "$support" "$installed/Contents" "$build/Contents"
plutil -create xml1 "$installed/Contents/Info.plist"
plutil -insert CFBundleIdentifier -string local.test.inputmethod.Suzu "$installed/Contents/Info.plist"
cp "$installed/Contents/Info.plist" "$build/Contents/Info.plist"

# 用 bash 函数替代脚本中的进程查询和信号，两个副本都声称自己已是当前版本。
function /usr/bin/pgrep { echo 999999; }
function /bin/ps { echo "$app/Contents/MacOS/Suzu"; }
function /bin/kill {
  echo "$*" >> "$scratch/signals"
  if [[ "$1" == -USR1 ]]; then
    echo "$2 current" > "$support/suzu_swap_reply.txt"
  fi
}

check_install() {
  local app="$1" state_pid="$2" expected="$3" swap="${4:-1}" result
  printf 'pid=%s\nswap=%s\n' "$state_pid" "$swap" > "$support/suzu_runtime.txt"
  : > "$scratch/signals"
  result="$(source "$script")"
  if [[ "$(cat "$scratch/signals")" != "$expected" ]]; then
    echo "Unexpected installer action for $app: $result" >&2
    exit 1
  fi
}

check_install "$build" 999999 "-TERM 999999"
check_install "$installed" 999999 "-USR1 999999"
check_install "$installed" 999999 "-TERM 999999" 0
ln -s "$installed" "$HOME/Suzu.app"
check_install "$HOME/Suzu.app" 999999 "-USR1 999999"
check_install "$build" 54321 ""
check_install "$build" 999999 "" invalid
plutil -replace CFBundleIdentifier -string local.unrelated.Suzu "$build/Contents/Info.plist"
check_install "$build" 999999 ""
