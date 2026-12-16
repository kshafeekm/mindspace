#!/bin/sh
# Start Mindspace on this Mac only: http://127.0.0.1:8790
set -e
cd "$(dirname "$0")"
if ! command -v uv >/dev/null 2>&1; then
  echo "Mindspace needs uv (https://docs.astral.sh/uv/): brew install uv" >&2
  exit 1
fi
uv sync --quiet
if [ ! -d "$HOME/Library/Caches/ms-playwright" ]; then
  echo "Getting the AIs' own browser (Chromium, about 150 MB, once)…"
  uv run playwright install chromium
fi
# Run Python directly (not through uv) so Ctrl-C, or quitting Mindspace.app, reaches the server.
exec "$PWD/.venv/bin/python" -m mindspace
