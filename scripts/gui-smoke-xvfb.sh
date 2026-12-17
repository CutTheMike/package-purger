#!/usr/bin/env bash
# Phase 4/5 GUI smoke under Xvfb: launch package-purger-gui, ensure it does not crash.
#   xvfb-run + timeout. Requires GTK4 + libadwaita + PyGObject + xvfb (xvfb-run).
#   scripts/gui-smoke-xvfb.sh [seconds]   (default: 8; success = starts, no traceback, killed by timeout)
set -euo pipefail

SECONDS_TO_RUN="${1:-8}"
PYTHON="${PYTHON:-python3}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v xvfb-run >/dev/null 2>&1; then
    echo "xvfb-run not found; install xvfb." >&2
    exit 1
fi

LAUNCHER="${PACKAGE_PURGER_GUI:-}"
if [ -z "$LAUNCHER" ]; then
    if command -v package-purger-gui >/dev/null 2>&1; then
        LAUNCHER="package-purger-gui"
    else
        LAUNCHER="$PYTHON -m package_purger.gui"
    fi
fi

LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT

cd "$HERE"
set +e
if [ "$LAUNCHER" = "package-purger-gui" ]; then
    xvfb-run -a timeout "$SECONDS_TO_RUN" package-purger-gui >"$LOG" 2>&1
else
    xvfb-run -a timeout "$SECONDS_TO_RUN" "$PYTHON" -m package_purger.gui >"$LOG" 2>&1
fi
rc=$?
set -e

if grep -Eiq "Traceback|ModuleNotFoundError|NameError|AttributeError|ImportError" "$LOG"; then
    echo "GUI smoke FAILED: crash detected" >&2
    cat "$LOG" >&2
    exit 1
fi

# timeout kills a still-running GUI => rc 124/143; any other nonzero without crash output is suspicious
case "$rc" in
    0|124|143) echo "GUI smoke OK (rc=$rc)";;
    *) echo "GUI smoke rc=$rc (no crash output); check log" >&2; cat "$LOG" >&2; exit 1;;
esac
