"""Small shared GUI helpers."""

from __future__ import annotations


from typing import TYPE_CHECKING, Any


def _mib_label(size: str) -> str:
    """Return a compact MiB label for sizes emitted by `paths.format_size`."""
    text = str(size or "").strip()
    match = _SIZE_RE.match(text)
    if match is None:
        return text
    try:
        value = float(match.group(1))
    except ValueError:
        return text
    mib = value * _SIZE_TO_MIB.get(match.group(2).lower(), 1.0)
    return f"{mib:.1f} MiB{match.group(3) or ''}"


def _purge_tree_obj(row):
    """Unwrap Gtk.TreeListRow -> model object (PurgeGroup / PurgeRowItem)."""
    if row is None:
        return None
    if isinstance(row, Gtk.TreeListRow):
        return row.get_item()
    return row


def _parse_size_bytes(label) -> float:
    s = str(label or "").strip().rstrip("+").strip()
    if not s:
        return 0.0
    m = re.match(r"^([\d,]*\.?\d+)\s*([A-Za-z]+)?$", s)
    if not m:
        return 0.0
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0.0
    unit = (m.group(2) or "B").upper()
    return num * _SIZE_UNITS.get(unit, 1)


def _open_uri(url, parent=None) -> bool:
    """Open a URI; return True if a launcher was invoked, False if none.

    Prefer `xdg-open` FIRST. Fallbacks GTK->GIO->UriLauncher. xdg-open
    Popen success cannot prove a handler exists; returns True when spawned.
    """
    # 1. xdg-open (no gio-launch-desktop needed).
    try:
        subprocess.Popen(["xdg-open", url])
        return True
    except (OSError, ValueError):
        pass
    # 2. GTK: open in default browser.
    try:
        Gtk.show_uri(parent, url, Gdk.CURRENT_TIME)
        return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_open_uri", _exc)
    # 3. GIO: launch default handler for the URI scheme.
    try:
        if Gio.AppInfo.launch_default_for_uri(url, None):
            return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_open_uri", _exc)
    # 4. GTK async URI launcher.
    try:
        launcher = Gtk.UriLauncher.new(url)
        launcher.launch(parent, None, None)
        return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_open_uri", _exc)
    return False


def _open_first_existing(candidates) -> bool:
    """xdg-open first existing; fall back to first; return True if spawned."""
    for c in candidates:
        try:
            if Path(str(c)).exists():
                subprocess.Popen(["xdg-open", str(c)])
                return True
        except (OSError, ValueError):
            continue
    try:
        subprocess.Popen(["xdg-open", str(candidates[0])])
        return True
    except (OSError, ValueError, IndexError):
        return False


if TYPE_CHECKING:
    Gdk: Any = None
    Gio: Any = None
    Gtk: Any = None
    Path: Any = None
    _SIZE_RE: Any = None
    _SIZE_TO_MIB: Any = None
    _SIZE_UNITS: Any = None
    get_logger: Any = None
    re: Any = None
    subprocess: Any = None
