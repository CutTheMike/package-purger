#!/usr/bin/env bash
# update-pot.sh — extract translatable strings into po/package-purger.pot.
#
# Usage:
#   scripts/update-pot.sh          regenerate the POT template
#   scripts/update-pot.sh --check  fail when the POT is stale
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
POT="$ROOT/po/package-purger.pot"
CHECK=0
case "${1:-}" in
    "") ;;
    --check) CHECK=1;;
    -h|--help)
        sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
        exit 0;;
    *) echo "update-pot.sh: unknown option: $1" >&2; exit 2;;
esac

if ! command -v xgettext >/dev/null 2>&1; then
    echo "update-pot.sh: xgettext not found (install gettext)" >&2
    exit 2
fi

mkdir -p "$ROOT/po"
TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

VERSION="$(sed -n 's/^version = "\([^"]*\)"/\1/p' "$ROOT/pyproject.toml" | head -1)"
mapfile -t SOURCES < <(cd "$ROOT" && find package_purger -name '*.py' -not -path '*/__pycache__/*' | LC_ALL=C sort)

(cd "$ROOT" && xgettext \
    --language=Python \
    --from-code=UTF-8 \
    --add-comments=TRANSLATORS: \
    --keyword=_ \
    --keyword=N_ \
    --keyword=ngettext:1,2 \
    --keyword=pgettext:1c,2 \
    --package-name="Package Purger" \
    --package-version="${VERSION:-1.0.3}" \
    --output="$TMP" \
    "${SOURCES[@]}")

# Keep the POT reproducible: stable creation date so --check compares content.
sed -i 's/^"POT-Creation-Date: .*\\n"$/"POT-Creation-Date: 2026-12-21 00:00+0000\\n"/' "$TMP"

if [ "$CHECK" = 1 ]; then
    if [ ! -f "$POT" ]; then
        echo "update-pot.sh: missing $POT (run scripts/update-pot.sh)" >&2
        exit 1
    fi
    if [ "$(cat "$POT")" != "$(cat "$TMP")" ]; then
        echo "update-pot.sh: po/package-purger.pot is stale (run scripts/update-pot.sh)" >&2
        if command -v diff >/dev/null 2>&1; then
            diff -u "$POT" "$TMP" | head -60 >&2 || true
        fi
        exit 1
    fi
    echo "update-pot.sh: po/package-purger.pot is up to date"
    exit 0
fi

cp "$TMP" "$POT"
echo "update-pot.sh: wrote po/package-purger.pot ($(grep -c '^msgid "' "$POT") entries)"
