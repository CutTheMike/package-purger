#!/usr/bin/env bash
# install-git-hooks.sh — install Package Purger local git hooks and optional
# nightly systemd user timer.
#
# Hooks call the repo entry point:
#   pre-commit -> scripts/test-all.sh --fast
#   pre-push   -> scripts/test-all.sh --distro
#
# Options:
#   --force      Replace existing non-managed hooks (default: refuse)
#   --uninstall  Remove managed hooks (and the installed timer if present)
#   --timer      Render + enable the nightly systemd user timer (--full)
#   --dry-run    Show what would change
#   -h, --help   This help
set -euo pipefail

bash -n "${BASH_SOURCE[0]}" || exit 1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MARKER="# package-purger managed hook"
FORCE=0
UNINSTALL=0
TIMER=0
DRY_RUN=0

usage() {
    sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --force) FORCE=1; shift;;
        --uninstall) UNINSTALL=1; shift;;
        --timer) TIMER=1; shift;;
        --dry-run) DRY_RUN=1; shift;;
        -h|--help) usage; exit 0;;
        *) echo "install-git-hooks.sh: unknown option: $1 (see --help)" >&2; exit 2;;
    esac
done

command -v git >/dev/null 2>&1 || { echo "install-git-hooks.sh: git not found" >&2; exit 2; }
HOOKS_DIR="$(git -C "$ROOT" rev-parse --git-path hooks)"
case "$HOOKS_DIR" in
    /*) ;;
    *) HOOKS_DIR="$ROOT/$HOOKS_DIR";;
esac

SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

do_run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '[dry-run] %s\n' "$*" >&2
        return 0
    fi
    "$@"
}

install_hook() { # name command
    local name="$1"
    local cmd="$2"
    local target="$HOOKS_DIR/$name"
    if [ "$UNINSTALL" -eq 1 ]; then
        if [ -f "$target" ] && grep -qF "$MARKER" "$target"; then
            do_run rm -f "$target"
            echo "removed managed hook: $target" >&2
        fi
        return 0
    fi
    if [ -e "$target" ] && ! grep -qF "$MARKER" "$target"; then
        if [ "$FORCE" -ne 1 ]; then
            echo "refusing to overwrite non-managed hook: $target (use --force)" >&2
            return 1
        fi
    fi
    do_run mkdir -p "$HOOKS_DIR"
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] write $target: $cmd" >&2
        return 0
    fi
    cat > "$target" <<EOF
#!/usr/bin/env bash
$MARKER
set -euo pipefail
exec "$ROOT/scripts/test-all.sh" $cmd
EOF
    chmod 755 "$target"
    echo "installed hook: $target -> test-all.sh $cmd" >&2
}

rc=0
install_hook pre-commit "--fast" || rc=1
install_hook pre-push "--distro" || rc=1

install_timer() { # enable|disable
    local action="$1" unit
    local src="$ROOT/scripts/systemd"
    [ -d "$src" ] || { echo "missing systemd templates: $src" >&2; return 1; }
    if [ "$action" = "disable" ]; then
        if command -v systemctl >/dev/null 2>&1; then
            do_run systemctl --user disable --now package-purger-test.timer 2>/dev/null || true
        fi
        for unit in package-purger-test.service package-purger-test.timer; do
            if [ -f "$SYSTEMD_USER_DIR/$unit" ]; then
                do_run rm -f "$SYSTEMD_USER_DIR/$unit"
                echo "removed timer unit: $SYSTEMD_USER_DIR/$unit" >&2
            fi
        done
        if command -v systemctl >/dev/null 2>&1; then
            do_run systemctl --user daemon-reload 2>/dev/null || true
        fi
        return 0
    fi
    command -v systemctl >/dev/null 2>&1 || { echo "systemctl not found; skipping timer" >&2; return 0; }
    do_run mkdir -p "$SYSTEMD_USER_DIR"
    for unit in package-purger-test.service package-purger-test.timer; do
        [ -f "$src/$unit" ] || { echo "missing template: $src/$unit" >&2; return 1; }
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] render $SYSTEMD_USER_DIR/$unit from $src/$unit" >&2
        else
            sed "s|@REPO@|$ROOT|g" "$src/$unit" > "$SYSTEMD_USER_DIR/$unit"
            echo "installed timer unit: $SYSTEMD_USER_DIR/$unit" >&2
        fi
    done
    do_run systemctl --user daemon-reload
    do_run systemctl --user enable --now package-purger-test.timer
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] nightly timer would be enabled (package-purger-test.timer)" >&2
    else
        echo "nightly timer enabled (package-purger-test.timer)" >&2
    fi
}

if [ "$UNINSTALL" -eq 1 ]; then
    [ "$TIMER" -eq 1 ] && install_timer disable
    # Always remove a previously installed managed timer on --uninstall.
    [ "$TIMER" -eq 0 ] && [ -f "$SYSTEMD_USER_DIR/package-purger-test.timer" ] && install_timer disable
elif [ "$TIMER" -eq 1 ]; then
    install_timer enable || rc=1
fi

exit "$rc"
