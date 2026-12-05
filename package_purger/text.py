"""Shared user-visible text helpers.

Keep labels, status messages, counts, punctuation and capitalization
consistent across the GUI and CLI. No runtime behavior changes.
"""

from __future__ import annotations

# Proper nouns / app terms that must not be lowercased or pluralized oddly.
APP_NAME = "Package Purger"
APPIMAGE = "AppImage"
FLATPAK = "Flatpak"
PURGE_TAB = "Purge"
ORPHAN = "Orphan"
ORPHANED = "Orphaned"
SYSTEM_PACKAGE = "System Package"
LEFTOVER = "Leftover"
LEFTOVERS = "Leftovers"
PACKAGE = "package"
ORPHAN_WORD = "orphan"
DEPENDENCY = "dependency"
PATH = "path"
ENTRY = "entry"
BACKUP_RECOVERY = "Backup & Recovery"
# Markup boundary for Pango/libadwaita titles (renders as `&`).
BACKUP_RECOVERY_MARKUP = "Backup &amp; Recovery"
MAX_RESULTS = "Maximum results"
MAX_DEPTH = "Maximum depth"

# Type tags used in purge rows.
TAG_PACKAGE = "[package]"
TAG_ORPHAN = "[orphan]"
TAG_LEFTOVER = "[leftover]"
TAG_DEPENDENCY = "[dependency]"
TAG_APPIMAGE = "[AppImage]"
TAG_FLATPAK = "[Flatpak]"

_IRREGULARS = {
    "entry": "entries",
    "entr(y/ies)": "entries",
}


def plural(singular: str, n: int) -> str:
    """Return singular for n==1, plural otherwise.

    Conservative English pluralization for short app nouns. Keeps verbatim
    command names and proper nouns intact when callers pass them through.
    """
    if n == 1:
        return singular
    low = singular.lower()
    if low in _IRREGULARS:
        return _IRREGULARS[low]
    if singular.endswith("(s)"):
        return singular[:-3]
    if singular.endswith("ies"):
        return singular
    if singular.endswith("y") and len(singular) >= 2 and singular[-2].lower() not in "aeiou":
        return singular[:-1] + "ies"
    if singular.endswith(("s", "x", "z", "ch", "sh")):
        return singular + "es"
    return singular + "s"


def count(n: int, singular: str, plural_form: str | None = None) -> str:
    """Format `n` + noun with proper pluralization: `1 package` / `N packages`."""
    n = int(n)
    word = singular if n == 1 else (plural_form if plural_form is not None else plural(singular, n))
    return f"{n} {word}"


def count_parenthesized(n: int, singular: str) -> str:
    """Backwards-compatible `(s)` form. Prefer `count` for cleaner text."""
    return f"{n} {singular}(s)"


def sentence(text: str) -> str:
    """Ensure single trailing period; collapse whitespace. Does not recase."""
    s = " ".join(str(text).split())
    if not s:
        return s
    if s[-1] in ".!?…":
        return s
    return s + "."


def scan_cancelled(n: int, singular: str = PACKAGE, plural_form: str | None = None) -> str:
    return sentence(f"Scan cancelled: {count(n, singular, plural_form)} found")


def purge_summary(packages: int, leftovers: int) -> str:
    """Clean delete confirmation prefix."""
    return f"Delete {count(packages, PACKAGE)} and {count(leftovers, 'leftover path')}?"


def found_line(
    n: int,
    singular: str = PACKAGE,
    extra: str | None = None,
    extra_singular: str = ORPHAN_WORD,
    shown_of_total: tuple[int, int] | None = None,
    verb: str = "found",
) -> str:
    """Status line.

    `1549 packages found. | 3 orphans.` style. Keeps orphan clutter out of
    nested parens; `shown_of_total` yields `X of Y packages shown. | N orphans.`.
    """
    if shown_of_total is not None:
        shown, total = shown_of_total
        base = sentence(f"{shown} of {total} {plural(singular, total)} shown")
    else:
        base = sentence(f"{count(n, singular)} {verb}")
    if extra is not None:
        return f"{base} | {sentence(count(extra, extra_singular))}"
    return base
