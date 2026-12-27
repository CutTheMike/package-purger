"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from ... import config as app_config
from ... import journal, paths, snapshots, trash
from ... import text as ui_text
from ...i18n import N_, _
from typing import Any
from ...log_setup import get_logger
from ..gtk import Adw, Gio, GLib, GObject, Gtk, Pango
from ..widgets import RecoveryEntryItem, RecoveryPathItem

# Path states that cannot be recovered from this entry; an entry whose paths
# are all in this set is hidden (WS-4).
TERMINAL_RECOVERY_STATES = {
    "protected",
    "outside-allowed",
    "no-snapshot",
    "snapshot-root-unavailable",
    "not-in-snapshot",
    "trash-missing",
    "already-restored",
}

_RECOVERABLE_STATES = {"will-restore", "exists->overwrite"}


class RecoveryTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.recovery`."""

    _append: Any
    _confirm: Any
    _confirm_threadsafe: Any
    _stop_event: Any
    _toast: Any

    def _recovery_mode_label(self, mode: str) -> str:
        m = (mode or "").strip().lower()
        if m == "trash":
            return _("Trash")
        if m == "permanent":
            return _("Permanent")
        return m.title() or "-"

    def _recovery_status_label(self, status: str) -> str:
        labels = {
            "will-restore": _("Will restore"),
            "exists->overwrite": _("Overwrite existing"),
            "no-snapshot": _("No snapshot"),
            "trash-missing": _("Trash entry missing"),
            "already-restored": _("Already restored"),
            "protected": _("Protected path"),
            "outside-allowed": _("Outside allowed roots"),
            "snapshot-root-unavailable": _("Snapshot unavailable"),
            "not-in-snapshot": _("Not in snapshot"),
            "unknown": _("Unknown"),
        }
        if status.startswith("not-in-scope"):
            return _("System path - enable in Settings")
        return labels.get(status, status.replace("-", " ").capitalize() if status else "")

    def _recovery_package_label(self, e: dict) -> str:
        """Package(s) for an entry; derive from the path when the journal has none."""
        packages = [str(p) for p in (e.get("packages") or []) if str(p).strip()]
        if packages:
            return ", ".join(packages)
        for info in e.get("paths", []) or []:
            base = Path(str(info.get("path", ""))).name
            if base:
                return base
        return "-"

    def _recovery_entry_selectable(self, item) -> bool:
        """An entry is selectable only when at least one path can be restored."""
        return int(getattr(item, "recoverable_count", 0) or 0) > 0

    def _build_recovery_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label=_("Recovery"))
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(
            label=_("Restore files deleted by Package Purger, either from the deletion journal or from a system snapshot.")
        )
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        # Toolbar: Refresh icon, search, Select all, Preview, Restore, overflow.
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.recovery_refresh_btn = Gtk.Button()
        self.recovery_refresh_btn.set_icon_name("view-refresh-symbolic")
        self.recovery_refresh_btn.set_tooltip_text(_("Refresh"))
        self.recovery_refresh_btn.connect("clicked", self._on_recovery_refresh)
        top.append(self.recovery_refresh_btn)

        self.recovery_search = Gtk.SearchEntry(placeholder_text=_("Filter recovery"))
        self.recovery_search.set_hexpand(True)
        self.recovery_search.connect("search-changed", self._on_recovery_filter_changed)
        top.append(self.recovery_search)

        self.recovery_select_all_btn = Gtk.Button(label=_("Select all"))
        self.recovery_select_all_btn.connect("clicked", self._recovery_select_toggle)
        top.append(self.recovery_select_all_btn)

        self.recovery_restore_btn = Gtk.Button(label=_("Restore"))
        self.recovery_restore_btn.add_css_class("suggested-action")
        self.recovery_restore_btn.set_sensitive(False)
        self.recovery_restore_btn.connect("clicked", self._on_recovery_restore_selected)
        top.append(self.recovery_restore_btn)

        page.append(top)

        self.recovery_capability = Gtk.Label(label="")
        self.recovery_capability.set_halign(Gtk.Align.START)
        self.recovery_capability.set_wrap(True)
        self.recovery_capability.add_css_class("caption")
        page.append(self.recovery_capability)

        # Journal entries list (multi-select via checkboxes, no row selection).
        self.recovery_store = Gio.ListStore.new(RecoveryEntryItem)
        self.recovery_filter = Gtk.CustomFilter.new(self._recovery_filter_func)
        self.recovery_sort_model = Gtk.SortListModel.new(
            Gtk.FilterListModel.new(self.recovery_store, self.recovery_filter),
            None,
        )

        entries_scroll = Gtk.ScrolledWindow()
        entries_scroll.set_vexpand(True)
        entries_scroll.set_min_content_height(200)
        self.recovery_entries = Gtk.ColumnView()
        entries_scroll.set_child(self.recovery_entries)

        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._recovery_cb_setup)
        cb_factory.connect("bind", self._recovery_cb_bind)
        cb_factory.connect("unbind", self._recovery_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new(_("Selected"), cb_factory)
        self.recovery_entries.append_column(cb_col)

        entry_factory = Gtk.SignalListItemFactory()
        entry_factory.connect("setup", self._recovery_entry_cb_setup)
        entry_factory.connect("bind", self._recovery_entry_cb_bind)
        entry_factory.connect("unbind", self._recovery_entry_cb_unbind)
        entry_col = Gtk.ColumnViewColumn.new(_("Entry"), entry_factory)
        entry_col.set_expand(True)
        self.recovery_entries.append_column(entry_col)

        status_factory = Gtk.SignalListItemFactory()
        status_factory.connect("setup", self._recovery_status_cb_setup)
        status_factory.connect("bind", self._recovery_status_cb_bind)
        self.recovery_entries.append_column(Gtk.ColumnViewColumn.new(_("Status"), status_factory))

        self.recovery_selection = Gtk.NoSelection.new(self.recovery_sort_model)
        self.recovery_entries.set_model(self.recovery_selection)
        page.append(entries_scroll)

        # Paths are shown inline under each checked entry; this store stays as
        # the selection model used by restore/copy logic.
        self.recovery_paths_store = Gio.ListStore.new(RecoveryPathItem)

        progress_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.recovery_progress_bar = Gtk.ProgressBar()
        self.recovery_progress_bar.set_hexpand(True)
        self.recovery_progress_bar.set_visible(False)
        self.recovery_progress_bar.set_show_text(False)
        progress_row.append(self.recovery_progress_bar)
        self.recovery_cancel_btn = Gtk.Button(label=_("Cancel"))
        self.recovery_cancel_btn.set_sensitive(False)
        self.recovery_cancel_btn.set_visible(False)
        self.recovery_cancel_btn.connect("clicked", self._on_recovery_cancel)
        progress_row.append(self.recovery_cancel_btn)
        page.append(progress_row)

        self.recovery_status = Gtk.Label(label=_("No deletion history."))
        self.recovery_status.set_halign(Gtk.Align.START)
        page.append(self.recovery_status)

        self.recovery_empty = Adw.StatusPage(
            title=_("No deletion history"),
            description=_("Delete files first, then restore them here."),
        )
        self.recovery_stack = Gtk.Stack()
        self.recovery_stack.add_named(page, "list")
        self.recovery_stack.add_named(self.recovery_empty, "empty")
        self.recovery_stack.set_visible_child_name("empty")

        self.stack.add_titled_with_icon(
            self._scrolled_page(self.recovery_stack), "recovery", _("Recovery"), "document-revert-symbolic"
        )

        self._recovery_selected_entry = None
        self._recovery_checked_keys: set[str] = set()
        self._recovery_path_choice: dict[tuple[str, str], bool] = {}
        self._recovery_paths_by_key: dict[str, list[tuple[dict, str]]] = {}
        self._recovery_restored_paths: set[str] = set()
        self._recovery_hidden_count = 0
        self._refresh_recovery()

    def _recovery_entry_key(self, e: dict) -> str:
        """Stable in-memory key derived from entry content (never persisted)."""
        import hashlib
        import json

        raw = json.dumps(e, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _recovery_restore_index(self) -> set[str]:
        """Paths whose newest journal record is a successful restore.

        A later delete of the same path is newer than the old restore, so it is not
        hidden. No journal schema change is needed.
        """
        try:
            entries = list(reversed(journal.read_entries()))  # oldest first
        except Exception:
            return set()
        last_delete: dict[str, int] = {}
        restored: dict[str, int] = {}
        for seq, e in enumerate(entries):
            action = e.get("action", "delete")
            if action == "delete":
                for p in e.get("paths", []) or []:
                    target = str(p.get("path", ""))
                    if target:
                        last_delete[target] = seq
            elif action == "restore" and e.get("ok"):
                for target in e.get("targets", []) or []:
                    target = str(target)
                    if target:
                        restored[target] = seq
        return {p for p, seq in restored.items() if last_delete.get(p, -1) < seq}

    def _entry_item_from_journal(self, e: dict) -> RecoveryEntryItem:
        item = RecoveryEntryItem()
        item.timestamp = e.get("timestamp", "")
        item.mode = e.get("mode", "permanent")
        item.packages = self._recovery_package_label(e)
        snapshot = e.get("snapshot") or {}
        if snapshot.get("id"):
            item.snapshot = f"{snapshot.get('manager', '')} {snapshot.get('id', '')}"
        else:
            item.snapshot = _("No snapshot")
        item.entry_key = self._recovery_entry_key(e)
        item.path_count = len(e.get("paths", []))
        item.entry_data = e
        item.selected = item.entry_key in getattr(self, "_recovery_checked_keys", set())

        path_rows: list[tuple[dict, str]] = []
        statuses: list[str] = []
        for info in e.get("paths", []) or []:
            status = self._restorable(e, info)
            statuses.append(status)
            path_rows.append((info, status))
        self._recovery_paths_by_key[item.entry_key] = path_rows
        item.recoverable_count = sum(1 for s in statuses if s in _RECOVERABLE_STATES)
        if not path_rows:
            item.status = _("Unrecoverable: no paths")
        elif statuses and all(s in TERMINAL_RECOVERY_STATES for s in statuses):
            reasons = ", ".join(dict.fromkeys(self._recovery_status_label(s) for s in statuses))
            item.status = _("Unrecoverable: %(reasons)s") % {"reasons": reasons} if reasons else _("Unrecoverable")
        elif item.recoverable_count:
            item.status = _("%(count)s recoverable") % {"count": item.recoverable_count}
        elif any(s.startswith("not-in-scope") for s in statuses):
            item.status = _("System path - enable in Settings")
        else:
            item.status = self._recovery_status_label(statuses[0])
        return item

    def _entry_is_visible(self, item: RecoveryEntryItem) -> bool:
        rows = self._recovery_paths_by_key.get(item.entry_key, [])
        if not rows:
            return False
        for _info, status in rows:
            if status in _RECOVERABLE_STATES:
                return True
            # Kept with a Settings hint even though it is not restorable now.
            if status.startswith("not-in-scope"):
                return True
            if status not in TERMINAL_RECOVERY_STATES:
                return True
        return False

    def _path_item_from_info(
        self, info: dict, e: dict | None = None, entry_key: str = "", group: str = "", status: str | None = None
    ) -> RecoveryPathItem:
        item = RecoveryPathItem()
        item.path = info.get("path", "")
        item.kind = info.get("kind", "file")
        item.size = info.get("size", 0)
        item.entry_key = entry_key
        item.group = group
        st = status if status is not None else self._restorable(e or {}, info)
        item.status = st
        item.restorable = st
        item.available = st in _RECOVERABLE_STATES
        chosen = self._recovery_path_choice.get((entry_key, item.path))
        item.selected = bool(item.available and (True if chosen is None else chosen))
        return item

    def _refresh_recovery(self):
        was_checked = set(getattr(self, "_recovery_checked_keys", set()))
        self._recovery_paths_by_key = {}
        self._recovery_restored_paths = self._recovery_restore_index()
        # only deletion entries are recoverable; skip restore / remove-package
        # journal records (they carry no paths and render as empty rows)
        entries = [e for e in journal.read_entries() if e.get("action", "delete") == "delete"]
        self.recovery_store.remove_all()
        visible = 0
        hidden = 0
        keep_checked: set[str] = set()
        for e in entries:
            item = self._entry_item_from_journal(e)
            if self._entry_is_visible(item):
                selectable = self._recovery_entry_selectable(item)
                keep = selectable and item.entry_key in was_checked
                item.selected = keep
                if keep:
                    keep_checked.add(item.entry_key)
                self.recovery_store.append(item)
                visible += 1
            else:
                item.selected = False
                hidden += 1
        # Only still-visible, selectable entries stay checked; hidden or
        # disabled entries must not auto-check when they become visible later.
        self._recovery_checked_keys = keep_checked
        self._recovery_hidden_count = hidden
        n = visible
        if n == 0:
            # No journal entries -> empty state; entries that are all hidden keep
            # the list page instead of claiming there is no deletion history.
            self.recovery_stack.set_visible_child_name("list" if entries else "empty")
            self.recovery_status.set_text(self._recovery_status_text(0, hidden))
        else:
            self.recovery_stack.set_visible_child_name("list")
            self.recovery_status.set_text(self._recovery_status_text(n, hidden))
        self._rebuild_recovery_paths()
        self._apply_recovery_sensitivity()
        self._update_recovery_capability()

    def _recovery_status_text(self, visible: int, hidden: int = 0) -> str:
        # Hidden-entry counts are deliberately not shown (user request).
        return ui_text.count(visible, ui_text.ENTRY)

    def _recovery_filter_func(self, item):
        q = (getattr(self, "_recovery_filter_query", "") or "").strip().lower()
        if not q:
            return True
        try:
            hay = " ".join(
                [
                    getattr(item, "timestamp", ""),
                    getattr(item, "mode", ""),
                    getattr(item, "packages", ""),
                    getattr(item, "snapshot", ""),
                    getattr(item, "status", ""),
                ]
            ).lower()
            return q in hay
        except Exception:
            return True

    def _recovery_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _recovery_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(bool(item.selected))
        check.set_sensitive(self._recovery_entry_selectable(item))
        check.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Select entry %(name)s") % {"name": item.timestamp}]
        )
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._on_recovery_entry_toggled, list_item)
            list_item._connected = True

    def _recovery_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _on_recovery_entry_toggled(self, check, list_item):
        item = list_item.get_item()
        if item is None:
            return
        item.selected = bool(check.get_active())
        if item.selected:
            self._recovery_checked_keys.add(item.entry_key)
        else:
            self._recovery_checked_keys.discard(item.entry_key)
        self._rebuild_recovery_paths()
        self._recovery_update_select_button()
        self._apply_recovery_sensitivity()

    def _recovery_visible_entries(self) -> list:
        """Entries currently passing the recovery search filter."""
        try:
            model = self.recovery_sort_model
        except Exception:
            model = None
        if model is not None:
            try:
                return [model.get_item(i) for i in range(model.get_n_items())]
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_recovery_visible_entries", _exc)
        return [self.recovery_store.get_item(i) for i in range(self.recovery_store.get_n_items())]

    def _recovery_any_selected(self) -> bool:
        for item in self._recovery_visible_entries():
            if item.selected:
                return True
        return False

    def _recovery_select_all(self, value: bool) -> None:
        # Only affect entries visible under the current search filter.
        for item in self._recovery_visible_entries():
            if value and not self._recovery_entry_selectable(item):
                item.selected = False
                self._recovery_checked_keys.discard(item.entry_key)
                continue
            item.selected = value
            if value:
                self._recovery_checked_keys.add(item.entry_key)
            else:
                self._recovery_checked_keys.discard(item.entry_key)
        self._rebuild_recovery_paths()
        self._recovery_update_select_button()
        self._apply_recovery_sensitivity()

    def _recovery_select_toggle(self, *_args):
        self._recovery_select_all(not self._recovery_any_selected())

    def _recovery_update_select_button(self):
        btn = getattr(self, "recovery_select_all_btn", None)
        if btn is None:
            return
        btn.set_label(_("Deselect selected") if self._recovery_any_selected() else _("Select all"))

    def _recovery_entry_cb_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(8)
        box.set_margin_end(8)
        top = Gtk.Label()
        top.set_halign(Gtk.Align.START)
        top.set_xalign(0.0)
        bottom = Gtk.Label()
        bottom.set_halign(Gtk.Align.START)
        bottom.set_xalign(0.0)
        bottom.add_css_class("caption")
        paths_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        paths_box.set_margin_top(4)
        paths_box.set_margin_start(24)
        box.append(top)
        box.append(bottom)
        box.append(paths_box)
        list_item.set_child(box)
        list_item.top_label = top
        list_item.bottom_label = bottom
        list_item.paths_box = paths_box

    def _recovery_entry_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        mode = self._recovery_mode_label(item.mode)
        list_item.top_label.set_text(_("%(timestamp)s  [%(mode)s]  Package: %(packages)s") % {"timestamp": item.timestamp, "mode": mode, "packages": item.packages})
        list_item.bottom_label.set_text(_("Snapshot: %(snapshot)s   Paths: %(paths)s") % {"snapshot": item.snapshot, "paths": item.path_count})
        handler = item.connect("notify::selected", self._on_recovery_entry_selected_changed, list_item)
        list_item._selected_handler = (item, handler)
        self._recovery_fill_entry_paths(list_item, item)

    def _recovery_entry_cb_unbind(self, factory, list_item):
        handler = getattr(list_item, "_selected_handler", None)
        if handler is not None:
            item, hid = handler
            try:
                item.disconnect(hid)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_recovery_entry_cb_unbind", _exc)
            list_item._selected_handler = None

    def _on_recovery_entry_selected_changed(self, item, _pspec, list_item):
        # The checkbox binding changed `selected`: rebuild the inline path rows.
        self._rebuild_recovery_paths()
        self._recovery_fill_entry_paths(list_item, item)

    def _recovery_fill_entry_paths(self, list_item, entry):
        box = getattr(list_item, "paths_box", None)
        if box is None:
            return
        while box.get_first_child() is not None:
            box.remove(box.get_first_child())
        by_path = {}
        for i in range(self.recovery_paths_store.get_n_items()):
            it = self.recovery_paths_store.get_item(i)
            if not getattr(it, "is_group_header", False) and it.entry_key == entry.entry_key:
                by_path[it.path] = it
        for info, status in self._recovery_paths_by_key.get(entry.entry_key, []):
            it = by_path.get(info.get("path", ""))
            if it is None:
                # Entry not checked yet: show its paths from the journal data.
                it = self._path_item_from_info(info, entry.entry_data, entry.entry_key, "", status)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            label = Gtk.Label()
            label.set_halign(Gtk.Align.START)
            label.set_xalign(0.0)
            label.set_hexpand(True)
            label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            text = f"{it.path}  ({it.kind}, {it.size} B)"
            if it.status:
                text += f"  [{self._recovery_status_label(it.status)}]"
            label.set_text(text)
            label.set_tooltip_text(text)
            if not it.available:
                label.add_css_class("dim-label")
            self._add_path_menu(label, lambda it=it: it.path)
            row.append(label)
            box.append(row)

    def _recovery_status_cb_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _recovery_status_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        list_item.get_child().set_text(item.status or "")

    def _rebuild_recovery_paths(self):
        try:
            self.recovery_paths_store.remove_all()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_rebuild_recovery_paths", _exc)
            return
        for entry in self._recovery_visible_entries():
            if not entry.selected:
                continue
            rows = self._recovery_paths_by_key.get(entry.entry_key, [])
            group = f"{entry.timestamp} [{self._recovery_mode_label(entry.mode)}] {entry.packages}"
            header = RecoveryPathItem()
            header.path = group
            header.entry_key = entry.entry_key
            header.group = group
            header.is_group_header = True
            header.selected = False
            header.available = False
            header.status = ""
            self.recovery_paths_store.append(header)
            for info, status in rows:
                self.recovery_paths_store.append(
                    self._path_item_from_info(info, entry.entry_data, entry.entry_key, group, status)
                )

    def _on_recovery_refresh(self, *_args):
        self._refresh_recovery()

    def _restorable(self, e: dict, info: dict, already_restored: bool | None = None) -> str:
        """Per-path restorability preview. No-raise; informational."""
        p = info.get("path", "")
        try:
            if already_restored is None:
                already_restored = p in getattr(self, "_recovery_restored_paths", set())
            tp = Path(p)
            if paths.is_protected(tp):
                return "protected"
            if not paths.is_within_allowed(tp, paths.all_roots(True)):
                return "outside-allowed"
            if already_restored:
                return "already-restored"
            if not app_config.gui_settings().get("restore_system_paths", False) and not self._is_user_path(tp):
                return "not-in-scope(system)"
            exists = os.path.lexists(p)
            snap = e.get("snapshot") or {}
            if snap.get("id"):
                try:
                    snap_obj = snapshots.Snapshot(
                        manager=snap.get("manager", ""),
                        id=snap.get("id", ""),
                        timestamp=snap.get("timestamp", ""),
                        config=snap.get("config"),
                        root=snap.get("root"),
                        base=snap.get("base", "/"),
                        includes_home=bool(snap.get("includes_home", False)),
                    )
                    root = snapshots.snapshot_root(snap_obj)
                    if root is None:
                        return "snapshot-root-unavailable"
                    base = Path(snapshots.snapshot_base(snap_obj))
                    src = snapshots._locate_source(Path(root), base, tp.resolve())
                    if src is None:
                        return "not-in-snapshot"
                except Exception:
                    return "not-in-snapshot"
            elif e.get("mode") == "trash":
                try:
                    if (
                        trash.find_trashed(
                            p,
                            location=((e.get("trash") or {}).get("location")),
                            op_id=((e.get("trash") or {}).get("op_id")),
                            kind=((e.get("trash") or {}).get("kind")),
                        )
                        is None
                    ):
                        return "trash-missing"
                except Exception:
                    return "trash-missing"
            else:
                return "no-snapshot"
            return "exists->overwrite" if exists else "will-restore"
        except Exception:
            return "unknown"

    def _is_user_path(self, p) -> bool:
        try:
            return paths.is_user_root(Path(str(p)))
        except Exception:
            return False

    def _restore_overwrite_policy(self) -> str:
        try:
            v = app_config.gui_settings().get("restore_overwrite", "ask")
            return v if v in ("ask", "never", "always") else "ask"
        except Exception:
            return "ask"

    def _restore_replace_policy(self) -> bool:
        # C20 + UX: only `always` overwrites silently; `ask`/`never` no.
        return self._restore_overwrite_policy() == "always"

    def _recovery_checked_entries(self) -> list[RecoveryEntryItem]:
        out = []
        for item in self._recovery_visible_entries():
            if item.selected:
                out.append(item)
        return out

    def _recovery_checked_paths(self, entry: RecoveryEntryItem) -> set[str]:
        chosen: set[str] = set()
        for i in range(self.recovery_paths_store.get_n_items()):
            it = self.recovery_paths_store.get_item(i)
            if getattr(it, "is_group_header", False):
                continue
            if it.entry_key != entry.entry_key:
                continue
            if it.selected and it.available:
                chosen.add(it.path)
        return chosen

    def _restore_paths_for_entry(self, e, chosen: set[str] | None = None) -> list[str]:
        paths = [p["path"] for p in e.get("paths", [])]
        if chosen is None:
            entry_key = self._recovery_entry_key(e)
            entry_item = None
            for i in range(self.recovery_store.get_n_items()):
                it = self.recovery_store.get_item(i)
                if it.entry_key == entry_key:
                    entry_item = it
                    break
            if entry_item is not None:
                if not entry_item.selected:
                    return []
                chosen = self._recovery_checked_paths(entry_item)
            elif self._recovery_selected_entry is not None and self._recovery_selected_entry.entry_data is e:
                # Compatibility path used by direct callers/tests.
                chosen = {
                    it.path
                    for it in self.recovery_paths_store
                    if it.selected and not getattr(it, "is_group_header", False)
                }
            else:
                # Entry vanished from the store (refresh during restore): restore
                # nothing rather than silently restoring every path.
                return []
        # P1-G1: empty/unavailable path selection restores NOTHING, not everything.
        paths = [p for p in paths if p in chosen]
        # C20: honor persisted restore_system_paths; default user-paths only.
        if not app_config.gui_settings().get("restore_system_paths", False):
            paths = [p for p in paths if self._is_user_path(p)]
        return paths

    def _restore_entry(self, e, dry_run: bool = False, paths: list[str] | None = None) -> None:
        snapshot = e.get("snapshot") or {}
        if paths is None:
            paths = self._restore_paths_for_entry(e)
        policy = self._restore_overwrite_policy()
        replace = policy == "always"
        mode = e.get("mode", "permanent")
        if not paths:
            self._append(_("Nothing to restore (no paths in scope).\n"))
            return
        try:
            GLib.idle_add(self.recovery_progress_bar.set_visible, True)
            GLib.idle_add(self.recovery_progress_bar.pulse)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
        if snapshot and snapshot.get("id"):
            # snapshot restore takes precedence (C17/C20)
            snap_obj = snapshots.Snapshot(
                manager=snapshot.get("manager", ""),
                id=snapshot.get("id", ""),
                timestamp=snapshot.get("timestamp", ""),
                config=snapshot.get("config"),
                root=snapshot.get("root"),
                base=snapshot.get("base", "/") or "/",
                includes_home=bool(snapshot.get("includes_home", False)),
            )
            results = []
            for p in paths:
                if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
                    break
                if policy == "ask" and os.path.lexists(p) and not dry_run:
                    replace_p = self._confirm_threadsafe(_("Overwrite existing %(path)s?") % {"path": p})
                else:
                    replace_p = replace
                r = snapshots.restore_paths(
                    snap_obj, [p], dry_run=dry_run, replace=replace_p,
                    should_stop=lambda: (
                        (getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set())
                        or (getattr(self, "_stop_event", None) is not None and self._stop_event.is_set())
                    ),
                )
                results.extend(r)
        elif mode == "trash":
            # C20: restore from trash (journal trash entries, snapshot=null)
            results = []
            for p in paths:
                if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
                    break
                if policy == "ask" and os.path.lexists(p) and not dry_run:
                    replace_p = self._confirm_threadsafe(_("Overwrite existing %(path)s?") % {"path": p})
                else:
                    replace_p = replace
                tinfo = e.get("trash") or {}
                ok, msg = trash.restore_trashed(
                    p,
                    replace=replace_p,
                    dry_run=dry_run,
                    location=tinfo.get("location"),
                    op_id=tinfo.get("op_id"),
                    kind=tinfo.get("kind"),
                    should_stop=lambda: (
                        (getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set())
                        or (getattr(self, "_stop_event", None) is not None and self._stop_event.is_set())
                    ),
                )
                results.append((p, ok, msg))
        else:
            results = [(p, False, N_("No snapshot recorded.")) for p in paths]
        for p, ok, msg in results:
            self._append(_("Restore %(path)s: %(message)s\n") % {"path": p, "message": _(msg)})
            if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
                break
        if not dry_run:
            src = (
                f"snapshot {snapshot.get('manager', '')} {snapshot.get('id', '')}"
                if snapshot.get("id")
                else (mode if mode == "trash" else "none")
            )
            # Record at most two restore records per entry (successes grouped,
            # failures grouped) so per-path history cannot flood journal retention
            # and evict earlier delete entries.
            successes = [p for p, ok, _msg in results if ok]
            failures = [(p, msg) for p, ok, msg in results if not ok]
            try:
                if successes:
                    journal.record_restore(
                        src,
                        successes,
                        mode,
                        True,
                        f"Restored {len(successes)} path(s)",
                        operation_id=e.get("operation_id"),
                    )
                if failures:
                    journal.record_restore(
                        src,
                        [p for p, _msg in failures],
                        mode,
                        False,
                        "; ".join(f"{p}: {msg}" for p, msg in failures)[:500],
                        operation_id=e.get("operation_id"),
                    )
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
        if not dry_run:
            try:
                self._toast(
                    _("Restore complete.") if (results and all(ok for _, ok, _ in results)) else _("Restore had failures.")
                )
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
        try:
            GLib.idle_add(self.recovery_progress_bar.set_visible, False)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)

    def _on_recovery_restore_selected(self, *_args):
        entries = self._recovery_checked_entries()
        if not entries:
            self._toast(_("No entries selected."))
            return
        # Resolve checked paths on the main thread; the worker gets an immutable
        # plan so selection/refresh changes cannot alter what restore touches.
        plan = []
        for it in entries:
            paths = self._restore_paths_for_entry(it.entry_data)
            if paths:
                plan.append((it.entry_data, list(paths)))
        total = sum(len(paths) for _e, paths in plan)
        if total == 0:
            self._toast(_("Nothing to restore (no paths in scope)."))
            return
        msg = _("Restore %(paths)s from %(entries)s?") % {
            "paths": ui_text.count(total, ui_text.PATH),
            "entries": ui_text.count(len(plan), ui_text.ENTRY),
        }
        self._confirm_restore(msg, lambda: self._restore_checked(plan))

    def _restore_checked(self, entries):
        for item in entries:
            if isinstance(item, tuple):
                e, paths = item
            else:
                e, paths = item.entry_data, None
            if getattr(self, "_restore_cancel", None) and self._restore_cancel.is_set():
                self._append(_("Restore cancelled.\n"))
                break
            self._restore_entry(e, paths=list(paths) if paths is not None else None)

    def _confirm_restore(self, msg: str, callback):
        # never restore without explicit confirmation; restore on a worker thread
        self._confirm(msg, lambda ok: ok and self._restore_async(callback))

    def _restore_async(self, callback):
        if getattr(self, "_restore_thread", None) and self._restore_thread.is_alive():
            self._toast(_("Restore already running."))
            return
        self._restore_cancel = threading.Event()
        try:
            self._stop_event.clear()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_async", _exc)
        try:
            self.recovery_progress_bar.set_visible(True)
            self.recovery_cancel_btn.set_visible(True)
            self.recovery_cancel_btn.set_sensitive(True)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_async", _exc)

        def worker():
            try:
                callback()
            except Exception as exc:
                self._append(_("Restore failed: %(error)s\n") % {"error": exc})
            finally:

                def done():
                    try:
                        self.recovery_progress_bar.set_visible(False)
                        self.recovery_cancel_btn.set_sensitive(False)
                        self.recovery_cancel_btn.set_visible(False)
                        self._refresh_recovery()
                    except Exception as _exc:
                        get_logger(__name__).debug("%s: %s", "done", _exc)
                    return False

                GLib.idle_add(done)

        self._restore_thread = threading.Thread(target=worker, daemon=True)
        self._restore_thread.start()

    def _on_recovery_cancel(self, *_args):
        try:
            self._restore_cancel.set()
        except (AttributeError, RuntimeError):
            pass
        try:
            self._stop_event.set()  # honor stop in any in-step operations
        except (AttributeError, RuntimeError):
            pass
        try:
            self._toast(_("Cancelling restore…"))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_recovery_cancel", _exc)

    def _on_recovery_filter_changed(self, entry, *_args):
        try:
            self._recovery_filter_query = entry.get_text()
            self.recovery_filter.changed(Gtk.FilterChange.DIFFERENT)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_recovery_filter_changed", _exc)

    def _update_recovery_capability(self):
        try:
            cap = snapshots.snapshot_support()
            if cap.manager_available:
                ready = _("ready")
                not_ready = _("not ready")
                txt = _(
                    "Snapshot: %(manager)s; fs=%(fs)s; configured=%(configured)s; "
                    "privileged=%(privileged)s; create=%(create)s; restore=%(restore)s"
                ) % {
                    "manager": cap.manager,
                    "fs": cap.fs_type or "?",
                    "configured": cap.configured,
                    "privileged": cap.privileged,
                    "create": ready if cap.create_would_succeed else not_ready,
                    "restore": ready if cap.restore_ready else not_ready,
                }
            else:
                txt = _("No snapshot manager found (timeshift/snapper); trash + journal still recoverable.")
            self.recovery_capability.set_text(txt)
        except Exception as exc:
            self.recovery_capability.set_text(_("Snapshot capability unknown: %(error)s") % {"error": exc})
            self._apply_snapshot_sensitivity()
        else:
            self._apply_snapshot_sensitivity()

    def _apply_recovery_sensitivity(self, item=None):
        restore_count = 0
        path_count = 0
        for entry in self._recovery_visible_entries():
            if not entry.selected:
                continue
            chosen = self._recovery_checked_paths(entry)
            path_count += len(chosen)
            if chosen:
                restore_count += 1
        can_restore = restore_count > 0 and path_count > 0
        for name, value in (("recovery_restore_btn", can_restore),):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.set_sensitive(bool(value))
        self._recovery_update_select_button()

    def _on_recovery_entry_selected(self, selection, *args):
        # Kept for compatibility; the entry list is checkbox/multi-select now.
        try:
            model = selection.get_model()
            pos = selection.get_selected()
            item = model.get_item(pos) if pos != Gtk.INVALID_LIST_POSITION and pos >= 0 else None
        except Exception:
            item = None
        self._recovery_selected_entry = item
        if item is None:
            self._apply_recovery_sensitivity(None)
            return
        self._apply_recovery_sensitivity(item)
