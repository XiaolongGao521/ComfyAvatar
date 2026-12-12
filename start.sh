#!/usr/bin/env bash
# The first time: fetch uv and a Python of ComfyAvatar's own (both into .tools here), then open
# the ComfyAvatar page, which sets up ComfyUI and the models. After that: just open the page.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS="$ROOT/.tools"
PY_VERSION=3.12
export UV_PYTHON_INSTALL_DIR="$TOOLS/python" UV_CACHE_DIR="$TOOLS/uv-cache" UV_PYTHON_PREFERENCE=only-managed

fail() { echo; echo "Problem: $*" >&2; exit 1; }

fetch() {  # fetch URL FILE
  if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then wget -q -O "$2" "$1"
  else fail "neither curl nor wget is installed; install one of them and start again"; fi
}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

UV="$TOOLS/uv/uv"
if [ ! -x "$UV" ]; then
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) asset=uv-x86_64-unknown-linux-gnu ;;
    Linux-aarch64|Linux-arm64) asset=uv-aarch64-unknown-linux-gnu ;;
    Darwin-arm64) asset=uv-aarch64-apple-darwin ;;
    Darwin-x86_64) asset=uv-x86_64-apple-darwin ;;
    *) fail "this system ($(uname -s) $(uname -m)) is not supported" ;;
  esac
  echo "First start: getting the installer tool (uv, about 20 MB)..."
  base=https://github.com/astral-sh/uv/releases/latest/download
  mkdir -p "$TOOLS/download" "$TOOLS/uv"
  archive="$TOOLS/download/$asset.tar.gz"
  fetch "$base/$asset.tar.gz" "$archive"
  fetch "$base/$asset.tar.gz.sha256" "$archive.sha256"
  [ "$(sha256 "$archive")" = "$(cut -d' ' -f1 < "$archive.sha256")" ] || { rm -f "$archive"*; fail "the download of uv was damaged; start again"; }
  tar -xzf "$archive" -C "$TOOLS/download"
  mv "$TOOLS/download/$asset/uv" "$TOOLS/download/$asset/uvx" "$TOOLS/uv/"
  rm -rf "$archive" "$archive.sha256" "$TOOLS/download/$asset"
fi

PY="$("$UV" python find "$PY_VERSION" 2>/dev/null || true)"
if [ -z "$PY" ]; then
  echo "First start: getting Python $PY_VERSION for ComfyAvatar (about 30 MB)..."
  "$UV" python install "$PY_VERSION" || fail "could not get Python; check the internet connection and start again"
  PY="$("$UV" python find "$PY_VERSION")"
fi

export COMFYAVATAR_UV="$UV"
exec "$PY" "$ROOT/avatar.py" app "$@"
