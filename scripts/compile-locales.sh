#!/usr/bin/env bash
# compile-locales.sh — compile po/<lang>.po into the bundled package locale tree.
#
# Output: package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo
# 1.0.3 ships English source only (po/en.po); no .po files means nothing to compile.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
shopt -s nullglob
POS=("$ROOT"/po/*.po)

if [ "${#POS[@]}" -eq 0 ]; then
    echo "compile-locales.sh: no translation catalogs (po/*.po); nothing to compile"
    exit 0
fi

if ! command -v msgfmt >/dev/null 2>&1; then
    echo "compile-locales.sh: msgfmt not found (install gettext)" >&2
    exit 2
fi

count=0
for po in "${POS[@]}"; do
    lang="$(basename "$po" .po)"
    outdir="$ROOT/package_purger/locale/$lang/LC_MESSAGES"
    mkdir -p "$outdir"
    msgfmt --check --statistics -o "$outdir/package-purger.mo" "$po"
    count=$((count + 1))
done
echo "compile-locales.sh: compiled $count catalog(s)"
