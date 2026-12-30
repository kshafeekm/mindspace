#!/bin/sh
# Start Mindspace on this Mac only: http://127.0.0.1:8790
#   ./start.sh --demo     plays a scripted task at http://127.0.0.1:8791 (no model, no permissions)
set -e
cd "$(dirname "$0")"
if ! command -v uv >/dev/null 2>&1; then
  echo "Mindspace needs uv (https://docs.astral.sh/uv/): brew install uv" >&2
  exit 1
fi
uv sync --quiet
# The AIs' own browser: about 150 MB, once. Playwright knows which build it needs and does nothing if
# that one is already here, so this also fetches the right one after an update. The demo needs none.
case " $* " in
  *" --demo "*) ;;
  *) .venv/bin/python -m playwright install chromium || echo "Couldn't get the AIs' browser. Web tasks won't work until ./start.sh can download it." >&2 ;;
esac
# Run Python directly (not through uv) so Ctrl-C, or quitting Mindspace.app, reaches the server.
exec "$PWD/.venv/bin/python" -m mindspace "$@"
