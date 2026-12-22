"""Shared user-visible text helpers.

Keep labels, status messages, counts, punctuation and capitalization
consistent across the GUI and CLI. Plural forms and sentence order go
through the i18n helpers so catalogs can translate complete sentences.
"""

from __future__ import annotations

import html

from .i18n import N_, _, ngettext

# Proper nouns / app terms that must not be lowercased or pluralized oddly.
# Display constants use N_() and are translated where rendered.
APP_NAME = N_("Package Purger")
APPIMAGE = N_("AppImage")
FLATPAK = N_("Flatpak")
PURGE_TAB = N_("Purge")
ORPHAN = N_("Orphan")
ORPHANED = N_("Orphaned")
SYSTEM_PACKAGE = N_("System Package")
LEFTOVER = N_("Leftover")
LEFTOVERS = N_("Leftovers")
BACKUP_RECOVERY = N_("Backup & Recovery")
MAX_RESULTS = N_("Maximum results")
MAX_DEPTH = N_("Maximum depth")
AUTO_SYSTEM_LABEL = N_("Auto (System)")
# Kept for callers that need the static markup form.
BACKUP_RECOVERY_MARKUP = "Backup &amp; Recovery"
# Canonical singular nouns for count()/ngettext message keys (never translated
# before lookup; catalogs translate the complete count message).
PACKAGE = "package"
ORPHAN_WORD = "orphan"
DEPENDENCY = "dependency"
PATH = "path"
ENTRY = "entry"


def auto_system_label() -> str:
    """Shared display label for every system-following option row."""
    return _(AUTO_SYSTEM_LABEL)


def backup_recovery_markup() -> str:
    """Translated Pango markup title for the Backup & Recovery group."""
    return html.escape(_(BACKUP_RECOVERY), quote=False)

# Type tags used in purge rows.
TAG_PACKAGE = "[package]"
TAG_ORPHAN = "[orphan]"
TAG_LEFTOVER = "[leftover]"
TAG_DEPENDENCY = "[dependency]"
TAG_APPIMAGE = "[AppImage]"
TAG_FLATPAK = "[Flatpak]"

_IRREGULARS = {
    "entry": "entries",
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


def count_english(n: int, singular: str, plural_form: str | None = None) -> str:
    """English-only count for logs and other non-translated output (D4)."""
    n = int(n)
    plural_text = plural_form if plural_form is not None else plural(singular, n)
    return f"{n} {plural_text}"


def _count_template(n: int, singular: str, plural_text: str) -> str:
    """Call ngettext with literal msgids for known nouns so xgettext extracts them."""
    pair = (singular, plural_text)
    if pair == ("package", "packages"):
        return ngettext("%(n)s package", "%(n)s packages", n)
    if pair == ("orphan", "orphans"):
        return ngettext("%(n)s orphan", "%(n)s orphans", n)
    if pair == ("dependency", "dependencies"):
        return ngettext("%(n)s dependency", "%(n)s dependencies", n)
    if pair == ("path", "paths"):
        return ngettext("%(n)s path", "%(n)s paths", n)
    if pair == ("entry", "entries"):
        return ngettext("%(n)s entry", "%(n)s entries", n)
    if pair == ("leftover", "leftovers"):
        return ngettext("%(n)s leftover", "%(n)s leftovers", n)
    if pair == ("leftover path", "leftover paths"):
        return ngettext("%(n)s leftover path", "%(n)s leftover paths", n)
    if pair == ("item", "items"):
        return ngettext("%(n)s item", "%(n)s items", n)
    if pair == ("result", "results"):
        return ngettext("%(n)s result", "%(n)s results", n)
    if pair == ("expired trash entry", "expired trash entries"):
        return ngettext("%(n)s expired trash entry", "%(n)s expired trash entries", n)
    if pair == ("file", "files"):
        return ngettext("%(n)s file", "%(n)s files", n)
    if pair == ("AppImage", "AppImages"):
        return ngettext("%(n)s AppImage", "%(n)s AppImages", n)
    return ngettext("%(n)s " + singular, "%(n)s " + plural_text, n)


def count(n: int, singular: str, plural_form: str | None = None) -> str:
    """Format `n` + noun with proper pluralization: `1 package` / `N packages`."""
    n = int(n)
    plural_text = plural_form if plural_form is not None else plural(singular, n)
    # The noun is part of the message so catalogs can supply proper plural
    # forms for each language.
    template = _count_template(n, singular, plural_text)
    return template % {"n": n}


def sentence(text: str) -> str:
    """Ensure single trailing period; collapse whitespace. Does not recase."""
    s = " ".join(str(text).split())
    if not s:
        return s
    if s[-1] in ".!?…":
        return s
    return s + "."


def scan_cancelled(n: int, singular: str = PACKAGE, plural_form: str | None = None) -> str:
    return sentence(_("Scan cancelled: %(count)s found") % {"count": count(n, singular, plural_form)})


def purge_summary(packages: int, leftovers: int) -> str:
    """Clean delete confirmation prefix."""
    return _("Delete %(packages)s and %(leftovers)s?") % {
        "packages": count(packages, PACKAGE),
        "leftovers": count(leftovers, "leftover path"),
    }


FOUND = N_("found")
SHOWN = N_("shown")


def found_line(
    n: int,
    singular: str = PACKAGE,
    extra: int | None = None,
    extra_singular: str = ORPHAN_WORD,
    shown_of_total: tuple[int, int] | None = None,
    verb: str = FOUND,
) -> str:
    """Status line.

    `1549 packages found. | 3 orphans.` style. Keeps orphan clutter out of
    nested parens; `shown_of_total` yields `X of Y packages shown. | N orphans.`.
    """
    if shown_of_total is not None:
        shown, total = shown_of_total
        base = sentence(
            _("%(shown)s of %(total)s %(noun)s shown")
            % {"shown": shown, "total": total, "noun": plural(singular, total)}
        )
    else:
        base = sentence(_("%(count)s %(verb)s") % {"count": count(n, singular), "verb": _(verb)})
    if extra is not None:
        extra_line = sentence(count(extra, extra_singular))
        return _("%(base)s | %(extra)s") % {"base": base, "extra": extra_line}
    return base
