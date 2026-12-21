#!/usr/bin/env bash
# Install AIMessBot into an isolated virtualenv and put `aimess` on PATH.
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AIMESS_HOME="${AIMESS_HOME:-$HOME/.aimessbot}"
PYTHON="${PYTHON:-python3}"

if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "error: Python 3.10+ is required" >&2
  exit 1
fi

if ! "$PYTHON" -c 'import ensurepip' >/dev/null 2>&1; then
  echo "error: Python's venv/ensurepip module is missing." >&2
  echo "On Debian/Ubuntu: sudo apt install python3-venv" >&2
  exit 1
fi

mkdir -p "$AIMESS_HOME"
"$PYTHON" -m venv "$AIMESS_HOME/venv"
"$AIMESS_HOME/venv/bin/pip" install --upgrade pip
"$AIMESS_HOME/venv/bin/pip" install "$SOURCE_DIR"

mkdir -p "$HOME/.local/bin" "$AIMESS_HOME/bin"
ln -sfn "$AIMESS_HOME/venv/bin/aimess" "$AIMESS_HOME/bin/aimess"
ln -sfn "$AIMESS_HOME/venv/bin/aimess" "$HOME/.local/bin/aimess"

echo "AIMessBot installed."
echo "Binary: $HOME/.local/bin/aimess"
echo "Install home: $AIMESS_HOME"
echo "Node data defaults to the same directory (override with AIMESS_HOME before aimess init)."
echo "If your shell cannot find aimess, add:"
echo '  export PATH="$HOME/.local/bin:$PATH"'

"$HOME/.local/bin/aimess" --help >/dev/null
echo "Verified: aimess --help"
