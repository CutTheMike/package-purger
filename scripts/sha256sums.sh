#!/usr/bin/env bash
# Phase 4/5: emit SHA256SUMS for built release artifacts.
#   scripts/sha256sums.sh [artifact-dir]   (default: dist)
# Writes <dir>/SHA256SUMS (sha256sum format; verify with `sha256sum -c`).
set -euo pipefail

DIR="${1:-dist}"

if [ ! -d "$DIR" ]; then
    echo "error: artifact directory not found: $DIR" >&2
    exit 1
fi

cd "$DIR"

# collect native packages + python sdist/wheel; skip existing SHA256SUMS
files=()
while IFS= read -r -d '' f; do
    files+=("${f#./}")
done < <(find . -maxdepth 1 -type f ! -name 'SHA256SUMS' ! -name 'SHA256SUMS.sig' ! -name '.*' -print0 | sort -z)

if [ "${#files[@]}" -eq 0 ]; then
    echo "no artifacts found in $DIR" >&2
    exit 1
fi

sha256sum "${files[@]}" > SHA256SUMS
echo "wrote $DIR/SHA256SUMS (${#files[@]} artifacts)"
