"""Extracted Package Purger GUI tab."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any


def _build_recovery_page(self):
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    page.set_margin_top(12)
    page.set_margin_bottom(12)
    page.set_margin_start(12)
    page.set_margin_end(12)

    title = Gtk.Label(label="Recovery")
    title.add_css_class("title-1")
    title.set_halign(Gtk.Align.START)
    page.append(title)

    desc = Gtk.Label(
        label="Restore files deleted by Package Purger, either from the deletion journal or from a system snapshot."
    )
    desc.set_halign(Gtk.Align.START)
    desc.set_wrap(True)
    page.append(desc)

    # Buttons at top, same layout logic as other tabs
    top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    self.recovery_refresh_btn = Gtk.Button(label="Refresh")
    self.recovery_refresh_btn.connect("clicked", self._on_recovery_refresh)
    top.append(self.recovery_refresh_btn)

    self.recovery_restore_btn = Gtk.Button(label="Restore selected")
    self.recovery_restore_btn.set_sensitive(False)
    self.recovery_restore_btn.connect("clicked", self._on_recovery_restore_selected)
    top.append(self.recovery_restore_btn)

    self.recovery_restore_all_btn = Gtk.Button(label="Restore all")
    self.recovery_restore_all_btn.set_sensitive(False)
    self.recovery_restore_all_btn.connect("clicked", self._on_recovery_restore_all)
    top.append(self.recovery_restore_all_btn)

    self.recovery_preview_btn = Gtk.Button(label="Dry-run preview")
    self.recovery_preview_btn.set_sensitive(False)
    self.recovery_preview_btn.connect("clicked", self._on_recovery_preview_selected)
    top.append(self.recovery_preview_btn)

    self.recovery_capability = Gtk.Label(label="")
    self.recovery_capability.set_halign(Gtk.Align.START)
    self.recovery_capability.set_wrap(True)
    self.recovery_capability.add_css_class("caption")

    self.recovery_cancel_btn = Gtk.Button(label="Cancel")
    self.recovery_cancel_btn.set_sensitive(False)
    self.recovery_cancel_btn.connect("clicked", self._on_recovery_cancel)
    top.append(self.recovery_cancel_btn)

    self.recovery_copy_btn = Gtk.Button(label="Copy paths")
    self.recovery_copy_btn.set_sensitive(False)
    self.recovery_copy_btn.connect("clicked", self._on_recovery_copy_paths)
    top.append(self.recovery_copy_btn)

    page.append(top)
    page.append(self.recovery_capability)

    # search/filter
    recovery_search = Gtk.SearchEntry(placeholder_text="Filter recovery")
    recovery_search.connect("search-changed", self._on_recovery_filter_changed)
    page.append(recovery_search)

    # Journal entries list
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
    cb_col = Gtk.ColumnViewColumn.new("Entry", cb_factory)
    cb_col.set_expand(True)
    self.recovery_entries.append_column(cb_col)
    self.recovery_selection = Gtk.SingleSelection.new(self.recovery_sort_model)
    self.recovery_selection.connect("notify::selected", self._on_recovery_entry_selected)
    self.recovery_entries.set_model(self.recovery_selection)
    page.append(entries_scroll)

    # Paths for selected entry
    self.recovery_paths_store = Gio.ListStore.new(RecoveryPathItem)
    self.recovery_paths_list = Gtk.ColumnView()
    paths_scroll = Gtk.ScrolledWindow()
    paths_scroll.set_vexpand(True)
    paths_scroll.set_min_content_height(150)
    paths_scroll.set_child(self.recovery_paths_list)

    p_factory = Gtk.SignalListItemFactory()
    p_factory.connect("setup", self._recovery_paths_cb_setup)
    p_factory.connect("bind", self._recovery_paths_cb_bind)
    p_col = Gtk.ColumnViewColumn.new("Path", p_factory)
    p_col.set_expand(True)
    self.recovery_paths_list.append_column(p_col)
    r_factory = Gtk.SignalListItemFactory()
    r_factory.connect("setup", self._recovery_restorable_cb_setup)
    r_factory.connect("bind", self._recovery_restorable_cb_bind)
    r_col = Gtk.ColumnViewColumn.new("Restorable", r_factory)
    self.recovery_paths_list.append_column(r_col)
    self.recovery_paths_list.set_model(Gtk.NoSelection.new(self.recovery_paths_store))
    page.append(paths_scroll)

    self.recovery_progress_bar = Gtk.ProgressBar()
    self.recovery_progress_bar.set_visible(False)
    self.recovery_progress_bar.set_show_text(False)
    page.append(self.recovery_progress_bar)

    self.recovery_status = Gtk.Label(label="No deletion history.")
    self.recovery_status.set_halign(Gtk.Align.START)
    page.append(self.recovery_status)

    self.recovery_empty = Adw.StatusPage(
        title="No deletion history",
        description="Delete files first, then restore them here.",
    )
    self.recovery_stack = Gtk.Stack()
    self.recovery_stack.add_named(page, "list")
    self.recovery_stack.add_named(self.recovery_empty, "empty")
    self.recovery_stack.set_visible_child_name("empty")

    self.stack.add_titled_with_icon(
        self._scrolled_page(self.recovery_stack), "recovery", "Recovery", "document-revert-symbolic"
    )

    self._recovery_selected_entry = None
    self._refresh_recovery()


def _entry_item_from_journal(self, e: dict) -> RecoveryEntryItem:
    item = RecoveryEntryItem()
    item.timestamp = e.get("timestamp", "")
    item.mode = e.get("mode", "permanent")
    item.packages = ", ".join(e.get("packages", [])) or "-"
    snapshot = e.get("snapshot") or {}
    if snapshot.get("id"):
        item.snapshot = f"{snapshot.get('manager', '')} {snapshot.get('id', '')}"
    else:
        item.snapshot = "No snapshot"
    item.path_count = len(e.get("paths", []))
    item.entry_data = e
    return item


def _path_item_from_info(self, info: dict, e: dict | None = None) -> RecoveryPathItem:
    item = RecoveryPathItem()
    item.path = info.get("path", "")
    item.kind = info.get("kind", "file")
    item.size = info.get("size", 0)
    item.selected = True
    item.restorable = self._restorable(e or {}, info)
    return item


def _refresh_recovery(self):
    # only deletion entries are recoverable; skip restore / remove-package
    # journal records (they carry no paths and render as empty rows)
    entries = [e for e in journal.read_entries() if e.get("action", "delete") == "delete"]
    self.recovery_store.remove_all()
    for e in entries:
        self.recovery_store.append(self._entry_item_from_journal(e))
    n = len(entries)
    if n == 0:
        self.recovery_stack.set_visible_child_name("empty")
        self.recovery_status.set_text("No deletion history.")
    else:
        self.recovery_stack.set_visible_child_name("list")
        self.recovery_status.set_text(ui_text.sentence(ui_text.count(n, "deletion entry")))
    self.recovery_paths_store.remove_all()
    self._apply_recovery_sensitivity(self._recovery_selected_entry)
    self._update_recovery_capability()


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
            ]
        ).lower()
        return q in hay
    except Exception:
        return True


def _recovery_cb_setup(self, factory, list_item):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    box.set_margin_top(6)
    box.set_margin_bottom(6)
    box.set_margin_start(8)
    box.set_margin_end(8)
    list_item.set_child(box)
    list_item.box = box


def _recovery_cb_bind(self, factory, list_item):
    item = list_item.get_item()
    box = list_item.box
    # GTK4: no Gtk.Box.get_children(); clear via get_first_child
    while box.get_first_child() is not None:
        box.remove(box.get_first_child())
    top = Gtk.Label(label=f"{item.timestamp}  [{item.mode}]  {item.packages}")
    top.set_halign(Gtk.Align.START)
    top.set_xalign(0.0)
    bottom = Gtk.Label(label=f"snapshot: {item.snapshot}   paths: {item.path_count}")
    bottom.set_halign(Gtk.Align.START)
    bottom.set_xalign(0.0)
    bottom.add_css_class("caption")
    box.append(top)
    box.append(bottom)


def _recovery_paths_cb_setup(self, factory, list_item):
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    cb = Gtk.CheckButton()
    cb.connect("toggled", self._on_recovery_path_toggled)
    label = Gtk.Label()
    label.set_halign(Gtk.Align.START)
    label.set_xalign(0.0)
    label.set_hexpand(True)
    box.append(cb)
    box.append(label)
    list_item.set_child(box)
    self._add_path_menu(label, lambda li=list_item: getattr(li.get_item(), "path", None))


def _recovery_paths_cb_bind(self, factory, list_item):
    item = list_item.get_item()
    box = list_item.get_child()
    cb = box.get_first_child()
    label = cb.get_next_sibling()
    if cb is not None:
        cb.set_active(bool(item.selected))
        cb._item = item
    if label is not None:
        label.set_text(f"{item.path}  ({item.kind}, {item.size} B)")


def _on_recovery_path_toggled(self, cb):
    try:
        cb.get_parent().get_parent()  # noop
        item = getattr(cb, "_item", None)
        if item is not None:
            item.selected = bool(cb.get_active())
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_on_recovery_path_toggled", _exc)


def _recovery_restorable_cb_setup(self, factory, list_item):
    label = Gtk.Label()
    label.set_halign(Gtk.Align.START)
    list_item.set_child(label)


def _recovery_restorable_cb_bind(self, factory, list_item):
    item = list_item.get_item()
    list_item.get_child().set_text(item.restorable or "")


def _on_recovery_refresh(self, *_args):
    self._refresh_recovery()


def _restorable(self, e: dict, info: dict) -> str:
    """Per-path restorability preview. No-raise; informational."""
    p = info.get("path", "")
    try:
        tp = Path(p)
        if paths.is_protected(tp):
            return "protected"
        if not paths.is_within_allowed(tp, paths.all_roots(True)):
            return "outside-allowed"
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


def _restore_paths_for_entry(self, e) -> list[str]:
    paths = [p["path"] for p in e.get("paths", [])]
    # per-path selection in recovery_paths_store (for the selected entry)
    try:
        if self._recovery_selected_entry is not None and self._recovery_selected_entry.entry_data is e:
            chosen = {it.path for it in self.recovery_paths_store if it.selected}
            # P1-G1: empty per-path selection restores NOTHING, not everything.
            paths = [p for p in paths if p in chosen]
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_restore_paths_for_entry", _exc)
    # C20: honor persisted restore_system_paths; default user-paths only.
    if not app_config.gui_settings().get("restore_system_paths", False):
        paths = [p for p in paths if self._is_user_path(p)]
    return paths


def _restore_entry(self, e, dry_run: bool = False) -> None:
    snapshot = e.get("snapshot") or {}
    paths = self._restore_paths_for_entry(e)
    policy = self._restore_overwrite_policy()
    replace = policy == "always"
    mode = e.get("mode", "permanent")
    if not paths:
        self._append("Nothing to restore (no paths in scope).\n")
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
                replace_p = self._confirm_threadsafe(f"Overwrite existing {p}?")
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
                replace_p = self._confirm_threadsafe(f"Overwrite existing {p}?")
            else:
                replace_p = replace
            ok, msg = trash.restore_trashed(
                p, replace=replace_p, dry_run=dry_run,
                should_stop=lambda: (
                    (getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set())
                    or (getattr(self, "_stop_event", None) is not None and self._stop_event.is_set())
                ),
            )
            results.append((p, ok, msg))
    else:
        results = [(p, False, "No snapshot recorded.") for p in paths]
    for p, ok, msg in results:
        self._append(f"Restore {p}: {msg}\n")
        if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
            break
    if not dry_run:
        try:
            src = (
                f"snapshot {snapshot.get('manager', '')} {snapshot.get('id', '')}"
                if snapshot.get("id")
                else (mode if mode == "trash" else "none")
            )
            journal.record_restore(
                src, [p for p, _, _ in results], mode, all(ok for _, ok, _ in results), "gui restore"
            )
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
    if not dry_run:
        try:
            self._toast(
                "Restore complete." if (results and all(ok for _, ok, _ in results)) else "Restore had failures."
            )
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
    try:
        GLib.idle_add(self.recovery_progress_bar.set_visible, False)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)


def _on_recovery_restore_selected(self, *_args):
    item = self._recovery_selected_entry
    if item is None:
        return
    e = item.entry_data
    n = len(self._restore_paths_for_entry(e))
    msg = f"Restore {ui_text.count(n, ui_text.PATH)} from this deletion entry?\n" + (
        "Snapshot-linked."
        if (e.get("snapshot") or {}).get("id")
        else ("From trash." if e.get("mode") == "trash" else "No snapshot; cannot restore.")
    )
    self._confirm_restore(msg, lambda: self._restore_entry(e))


def _confirm_restore(self, msg: str, callback):
    # never restore without explicit confirmation; restore on a worker thread
    self._confirm(msg, lambda ok: ok and self._restore_async(callback))


def _restore_async(self, callback):
    if getattr(self, "_restore_thread", None) and self._restore_thread.is_alive():
        self._toast("Restore already running.")
        return
    self._restore_cancel = threading.Event()
    try:
        self._stop_event.clear()
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_restore_async", _exc)
    try:
        self.recovery_progress_bar.set_visible(True)
        self.recovery_cancel_btn.set_sensitive(True)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_restore_async", _exc)
    def worker():
        try:
            callback()
        except Exception as exc:
            self._append(f"Restore failed: {exc}\n")
        finally:

            def done():
                try:
                    self.recovery_progress_bar.set_visible(False)
                    self.recovery_cancel_btn.set_sensitive(False)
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
        self._toast("Cancelling restore…")
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_on_recovery_cancel", _exc)


def _on_recovery_restore_all(self, *_args):
    # C20 + UX: restore every (filtered) entry, after confirmation + preview.
    items = [self.recovery_store.get_item(i) for i in range(self.recovery_store.get_n_items())]
    items = [it for it in items if it is not None and self._recovery_filter_func(it)]
    n = sum(len(self._restore_paths_for_entry(it.entry_data)) for it in items)
    if not items:
        self._toast("Nothing to restore.")
        return
    msg = f"Restore all {ui_text.count(len(items), ui_text.ENTRY)} ({ui_text.count(n, ui_text.PATH)})?"
    self._confirm_restore(msg, lambda: self._restore_all(items))


def _restore_all(self, items):
    for it in items:
        if getattr(self, "_restore_cancel", None) and self._restore_cancel.is_set():
            self._append("Restore cancelled.\n")
            break
        self._restore_entry(it.entry_data)


def _on_recovery_preview_selected(self, *_args):
    item = self._recovery_selected_entry
    if item is None:
        return
    self._append("--- dry-run preview ---\n")
    self._restore_entry(item.entry_data, dry_run=True)
    self._append("--- end preview (no changes made) ---\n")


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
            txt = (
                f"Snapshot: {cap.manager}; fs={cap.fs_type or '?'}; "
                f"configured={cap.configured}; privileged={cap.privileged}; "
                f"create={'ready' if cap.create_would_succeed else 'not ready'}; "
                f"restore={'ready' if cap.restore_ready else 'not ready'}"
            )
        else:
            txt = "No snapshot manager found (timeshift/snapper); trash + journal still recoverable."
        self.recovery_capability.set_text(txt)
    except Exception as exc:
        self.recovery_capability.set_text(f"Snapshot capability unknown: {exc}")
        self._apply_snapshot_sensitivity()
    else:
        self._apply_snapshot_sensitivity()


def _on_recovery_copy_paths(self, *_args):
    item = self._recovery_selected_entry
    if item is None:
        return
    e = item.entry_data
    paths = [p["path"] for p in e.get("paths", [])]
    clipboard = self.get_clipboard()
    clipboard.set_text("\n".join(paths), -1)
    self._toast(ui_text.sentence(f"Copied {ui_text.count(len(paths), ui_text.PATH)}"))


def _apply_recovery_sensitivity(self, item):
    has_entry = item is not None
    # Restore-all operates on every filtered entry, not just selection.
    try:
        any_entries = self.recovery_store.get_n_items() > 0
    except Exception:
        any_entries = has_entry
    self.recovery_restore_btn.set_sensitive(has_entry)
    self.recovery_restore_all_btn.set_sensitive(any_entries)
    self.recovery_copy_btn.set_sensitive(has_entry)
    self.recovery_preview_btn.set_sensitive(has_entry)


def _on_recovery_entry_selected(self, selection, *args):
    model = selection.get_model()
    pos = selection.get_selected()  # Gtk.SingleSelection: no get_position()
    item = model.get_item(pos) if pos != Gtk.INVALID_LIST_POSITION and pos >= 0 else None
    self._recovery_selected_entry = item
    if item is None:
        self._apply_recovery_sensitivity(None)
        self.recovery_paths_store.remove_all()
        return
    self._apply_recovery_sensitivity(item)
    self.recovery_paths_store.remove_all()
    e = item.entry_data
    for p in e.get("paths", []):
        self.recovery_paths_store.append(self._path_item_from_info(p, e))


if TYPE_CHECKING:
    Adw: Any = None
    GLib: Any = None
    Gio: Any = None
    Gtk: Any = None
    Path: Any = None
    RecoveryEntryItem: Any = None
    RecoveryPathItem: Any = None
    app_config: Any = None
    get_logger: Any = None
    journal: Any = None
    os: Any = None
    paths: Any = None
    snapshots: Any = None
    threading: Any = None
    trash: Any = None
    ui_text: Any = None
