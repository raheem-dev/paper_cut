#!/bin/sh
# Installs or updates paper_cut on a Mac or on Linux from the folder this file is in, adds an icon
# for it, and opens it.
# It needs no administrator rights. Papers and settings in ~/.paper_cut are kept.
#
#   sh install.sh
set -eu

SOURCE="$(cd "$(dirname "$0")" && pwd)"
export UV_SYSTEM_CERTS=1  # trust what this computer trusts, for company networks

main() {
  if [ "$(id -u)" = 0 ]; then
    echo "Run this without sudo, so that paper_cut is installed for you." >&2
    exit 1
  fi
  PATH="$HOME/.local/bin:$PATH"
  if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv, which paper_cut needs..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi
  # A running copy closes first.
  curl -s --noproxy '*' -m 5 -o /dev/null -X POST http://127.0.0.1:8321/api/quit 2>/dev/null || true
  echo "Installing paper_cut..."
  uv tool install --quiet --force --reinstall --python 3.12 "$SOURCE"
  program="$(uv tool dir --bin)/paper-cut"
  "$program" --add-icon
  if [ -z "${PAPER_CUT_NO_START:-}" ]; then
    nohup "$program" --open >/dev/null 2>&1 </dev/null &
    echo "paper_cut opens in your browser. The first start can take a minute."
  fi
}

main
