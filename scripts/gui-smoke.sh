#!/usr/bin/env bash
# Run the GUI headless through GTK's Broadway backend for manual checks.
# Open the printed URL in a browser. Screenshots work; clicks do not.
set -euo pipefail

PORT="${PORT:-8099}"
DISPLAY_NUM="${BROADWAY_DISPLAY:-:5}"

cd "$(dirname "$0")/.."

if ! command -v gtk4-broadwayd >/dev/null 2>&1; then
    echo "gtk4-broadwayd not found. Install gtk4 or use Xvfb." >&2
    exit 1
fi

gtk4-broadwayd -p "$PORT" "$DISPLAY_NUM" &
daemon=$!
trap 'kill "$daemon" 2>/dev/null || true' EXIT
sleep 1

echo "Open http://127.0.0.1:$PORT/ in a browser."
GDK_BACKEND=broadway BROADWAY_DISPLAY="$DISPLAY_NUM" python -m package_purger.gui
