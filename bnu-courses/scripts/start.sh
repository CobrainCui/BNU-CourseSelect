#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
base="$HOME/.bnu-courses/runtime-v4"
host=generic
if [ "${1:-}" = --host ]; then host=${2:?missing host}; fi
runpy(){
  if [ -x "$1" ] && "$1" -I -c 'import sys,pip;sys.exit(not (3,10)<=sys.version_info[:2]<=(3,14))'; then
    py=$1; shift
    exec "$py" -B -E -s -X utf8 "$here/start.py" "$@"
  fi
}
case "$host:$here" in
  workbuddy:*|*:*/.workbuddy/*) runpy "$HOME/.workbuddy/binaries/python/envs/default/bin/python" "$@" ;;
  dsh:*|*:*/.dsh/*) runpy "$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" "$@" ;;
esac
runpy "$base/py/bin/python" "$@"
for py in "$(command -v python3 || true)" /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if [ "$py" != /usr/bin/python3 ] || xcode-select -p >/dev/null 2>&1; then runpy "$py" "$@"; fi
done
[ "$(uname -s)" = Darwin ] || exit 1
arch=x64
if [ "$(uname -m)" = arm64 ]; then arch=arm64; fi
umask 077
mkdir -p "$base"
tmp=$(mktemp -d "$base/tmp.XXXXXXXX")
trap 'rm -f "$tmp/uv.zip" "$tmp/uv"; rmdir "$tmp"' EXIT
url=$(awk -v key="uv-mac-$arch" '$1==key{print $2}' "$here/runtime.lock")
sha=$(awk -v key="uv-mac-$arch" '$1==key{print $3}' "$here/runtime.lock")
curl -fsSL --proto '=https' --max-time 120 "$url" -o "$tmp/uv.zip"
[ "$(shasum -a 256 "$tmp/uv.zip"|awk '{print $1}')" = "$sha" ]
unzip -p "$tmp/uv.zip" '*/scripts/uv' > "$tmp/uv"
chmod 700 "$tmp/uv"
UV_PYTHON_INSTALL_DIR="$base/managed" "$tmp/uv" --no-config venv --managed-python --python 3.12 --seed "$base/py"
rm -f "$tmp/uv.zip" "$tmp/uv"
rmdir "$tmp"
trap - EXIT
runpy "$base/py/bin/python" "$@"
exit 1
