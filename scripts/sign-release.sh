#!/usr/bin/env bash
# Phase 5: sign SHA256SUMS -> SHA256SUMS.sig (gpg detached signature).
# Signing key owner: CutTheMike. Private key in CI secrets, NEVER committed.
#   GPG_PRIVATE_KEY (armored) + GPG_PASSPHRASE env, or pre-imported keyring + GPG_KEY_ID.
#   scripts/sign-release.sh [artifact-dir]   (default: dist; expects SHA256SUMS present)
set -euo pipefail

DIR="${1:-dist}"
SUMS="$DIR/SHA256SUMS"

if [ ! -f "$SUMS" ]; then
    echo "error: $SUMS not found; run scripts/sha256sums.sh first" >&2
    exit 1
fi

if ! command -v gpg >/dev/null 2>&1; then
    echo "error: gpg not found" >&2
    exit 1
fi

# import key from secret env if provided (never written to repo)
if [ -n "${GPG_PRIVATE_KEY:-}" ]; then
    GNUPGHOME_TMP="$(mktemp -d)"
    chmod 700 "$GNUPGHOME_TMP"
    export GNUPGHOME="$GNUPGHOME_TMP"
    trap 'rm -rf "$GNUPGHOME_TMP"' EXIT
    printf '%s' "$GPG_PRIVATE_KEY" | gpg --batch --import 2>/dev/null
fi

KEY_ARGS=()
if [ -n "${GPG_KEY_ID:-}" ]; then
    KEY_ARGS=(--local-user "$GPG_KEY_ID")
fi

# P1-P5: passphrase via fd 3, not on argv (visible in process list).
if [ -n "${GPG_PASSPHRASE:-}" ]; then
    gpg --batch --yes --pinentry-mode loopback \
        "${KEY_ARGS[@]}" \
        --passphrase-fd 3 \
        --detach-sign --armor --output "$SUMS.sig" "$SUMS" 3<<<"$GPG_PASSPHRASE"
else
    gpg --batch --yes --pinentry-mode loopback \
        "${KEY_ARGS[@]}" \
        --detach-sign --armor --output "$SUMS.sig" "$SUMS"
fi

echo "wrote $SUMS.sig"
