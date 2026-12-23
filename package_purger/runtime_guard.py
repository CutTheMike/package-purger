"""GUI runtime floor guard (XD-8).

Checks GTK/libadwaita versions before the main GUI module is imported. On a
too-old (or missing) runtime, shows a clear dialog pointing at the AppImage and
exits without a traceback.
"""

from __future__ import annotations

import sys

from .log_setup import get_logger

_LOGGER = get_logger("runtime_guard")

MIN_GTK = (4, 10)
MIN_ADW = (1, 5)

_REQUIREMENTS_TEXT = (
    "Package Purger needs GTK 4.10 or newer and libadwaita 1.5 or newer.\n"
    "Install the package-matching runtime or use the self-contained AppImage "
    "from the Package Purger release page."
)


def parse_version(value: object) -> tuple[int, ...]:
    """Parse a dotted version string/tuple into an int tuple (never raises)."""
    if isinstance(value, (tuple, list)):
        parts = value
    else:
        text = str(value or "").strip()
        parts = text.split(".") if text else ()
    out: list[int] = []
    for part in parts:
        try:
            out.append(int(str(part).split("-", 1)[0]))
        except (TypeError, ValueError):
            break
    return tuple(out)


def version_at_least(have: tuple[int, ...], need: tuple[int, ...]) -> bool:
    width = max(len(have), len(need))
    padded_h = have + (0,) * (width - len(have))
    padded_n = need + (0,) * (width - len(need))
    return padded_h >= padded_n


def check_version_pair(
    gtk_version: object, adw_version: object, *, gtk_min: tuple[int, ...] = MIN_GTK, adw_min: tuple[int, ...] = MIN_ADW
) -> str | None:
    """Return a user-facing problem message, or None when versions are OK."""
    gtk = parse_version(gtk_version)
    adw = parse_version(adw_version)
    if version_at_least(gtk, gtk_min) and version_at_least(adw, adw_min):
        return None
    have_gtk = ".".join(str(x) for x in gtk) or "unknown"
    have_adw = ".".join(str(x) for x in adw) or "unknown"
    need_gtk = ".".join(str(x) for x in gtk_min)
    need_adw = ".".join(str(x) for x in adw_min)
    return (
        f"Unsupported GUI runtime: GTK {have_gtk}, libadwaita {have_adw}.\n"
        f"Required: GTK {need_gtk}+ and libadwaita {need_adw}+.\n"
        + _REQUIREMENTS_TEXT
    )


def detect_versions() -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Import Gtk/Adw and return their runtime versions. Raises on failure."""
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gtk

    gtk = (
        Gtk.get_major_version(),
        Gtk.get_minor_version(),
        Gtk.get_micro_version(),
    )
    adw = (
        Adw.get_major_version(),
        Adw.get_minor_version(),
        Adw.get_micro_version(),
    )
    return tuple(gtk), tuple(adw)


def check_runtime() -> tuple[bool, str]:
    """Return (ok, message). Never raises."""
    try:
        gtk, adw = detect_versions()
    except Exception as exc:
        return False, (
            "GTK 4 / libadwaita (PyGObject) is unavailable for Package Purger.\n"
            f"Details: {exc}\n" + _REQUIREMENTS_TEXT
        )
    problem = check_version_pair(gtk, adw)
    if problem is None:
        return True, ""
    return False, problem


def show_runtime_problem(message: str) -> None:
    """Best-effort native modal dialog; always also emits a clear stderr line."""
    print(f"package-purger: {message}", file=sys.stderr, flush=True)
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        Gtk.init()
        dialog = None
        if hasattr(Gtk, "MessageDialog"):
            dialog = Gtk.MessageDialog(
                modal=True,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.CLOSE,
                text="Package Purger cannot start on this runtime",
            )
            dialog.format_secondary_text(message)
        elif hasattr(Gtk, "AlertDialog"):
            dialog = Gtk.AlertDialog(
                modal=True,
                message="Package Purger cannot start on this runtime",
                detail=message,
            )
            dialog.show(None)
            return
        if dialog is not None:
            dialog.connect("response", lambda d, *_args: d.destroy())
            dialog.present()
            # Run a real main loop so the dialog is actually painted and the
            # user can dismiss it. `Gtk.Widget` has no main context accessor,
            # so use the default context; time out so a headless run cannot
            # hang forever.
            from gi.repository import GLib

            def _close():
                try:
                    dialog.destroy()
                except Exception as exc:
                    get_logger(__name__).debug("failed to destroy runtime guard dialog: %s", exc)
                return False

            GLib.timeout_add_seconds(60, _close)
            ctx = GLib.MainContext.default()
            while dialog.get_visible():
                ctx.iteration(True)
    except Exception as exc:
        get_logger(__name__).debug("runtime guard failed: %s", exc)
        # Headless / broken display: stderr message above is the fallback.
        return


def ensure_runtime() -> None:
    """Exit cleanly (no traceback) when the runtime floor is not met."""
    ok, message = check_runtime()
    if ok:
        return
    show_runtime_problem(message)
    raise SystemExit(1)
