"""Extracted Package Purger GUI tab."""
from __future__ import annotations

from pathlib import Path

from ... import pacman, paths, scanner
from ... import text as ui_text
from ...i18n import _
from ..gtk import Adw, GLib, GObject, Gtk, Pango
from ..widgets import LeftoverRowItem, PurgeRowItem


class LeftoversTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.leftovers`."""

    def _build_leftovers_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label=_("Leftovers"))
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(
            label=_("Scan for leftover files of packages or AppImages no longer installed. Select and add to Purge tab.")
        )
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        # Buttons at top, same layout logic as other tabs
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button(_("Scan leftovers"), self._on_leftovers_scan)
        self.leftovers_scan_btn = scan_btn
        top.append(scan_btn)

        self.leftovers_search = Gtk.SearchEntry()
        self.leftovers_search.set_placeholder_text(_("Filter by source or path"))
        self.leftovers_search.connect("changed", lambda *_: self._leftovers_filter_changed())
        top.append(self.leftovers_search)

        add_btn = Gtk.Button(label=_("Add selected to Purge"))
        add_btn.connect("clicked", self._on_leftovers_add_selected)
        self._set_button_icon(add_btn, "list-add-symbolic")
        top.append(add_btn)

        clear_leftovers_btn = Gtk.Button(label=_("Clear results"))
        clear_leftovers_btn.connect("clicked", self._clear_leftovers_results)
        top.append(clear_leftovers_btn)

        self.leftovers_select_all_btn = Gtk.Button(label=_("Select all"))
        self.leftovers_select_all_btn.connect("clicked", self._leftovers_select_toggle)
        top.append(self.leftovers_select_all_btn)
        page.append(top)

        # Collapsible Options (Adwaita ExpanderRow)
        options = Adw.ExpanderRow(title=_("Options"))
        self._add_switch(options, "leftovers_user_only", _("User only"), _("Limit to user roots"))
        self._add_switch(options, "leftovers_deep", _("Deep search"), _("Search more thoroughly"))
        self._wire_deep_switch(self.leftovers_deep, "leftovers")
        self._add_switch(options, "leftovers_unknown", _("Show unknown"), _("Also show unmatched entries"))
        self._add_switch(
            options,
            "leftovers_dead_desktop",
            _("Find dead .desktop files"),
            _("Find launchers with unavailable executables or broken symlinks"),
        )
        self._add_switch(
            options,
            "leftovers_orphans",
            _("Scan orphans"),
            _("Also list orphaned packages (installed as dependencies, nothing requires them)"),
            active=True,
        )
        options_group = Adw.PreferencesGroup()
        options_group.add(options)
        self._set_expander_arrow(options)
        page.append(options_group)

        self.leftovers_progress_bar = Gtk.ProgressBar()
        self.leftovers_progress_bar.set_visible(False)
        self.leftovers_progress_bar.set_show_text(False)
        page.append(self.leftovers_progress_bar)

        self.leftovers_status = Gtk.Label(label="")
        self.leftovers_status.set_halign(Gtk.Align.START)
        page.append(self.leftovers_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.leftovers_scroll = scroll
        self.leftovers_list = Gtk.ColumnView()
        scroll.set_child(self.leftovers_list)

        self.leftovers_empty = Adw.StatusPage(
            title=_("No leftovers found"),
            description=_("Scan for leftover files to review them."),
        )
        self.leftovers_empty_page = self.leftovers_empty
        self.leftovers_empty_state = self.leftovers_empty
        self.leftovers_stack = Gtk.Stack()
        self.leftovers_stack.add_named(scroll, "list")
        self.leftovers_stack.add_named(self.leftovers_empty, "empty")
        self.leftovers_stack.set_visible_child_name("empty")
        page.append(self.leftovers_stack)

        self.stack.add_titled_with_icon(self._scrolled_page(page), "leftovers", _("Leftovers"), "edit-find-symbolic")

    def _setup_leftovers_list(self):
        self.leftovers_filter = Gtk.CustomFilter.new(self._leftovers_filter_func)
        self.leftovers_sorter = self.leftovers_list.get_sorter()

        self.leftovers_filter_model = Gtk.FilterListModel.new(self.leftovers_store, self.leftovers_filter)
        self.leftovers_sort_model = Gtk.SortListModel.new(self.leftovers_filter_model, self.leftovers_sorter)
        self.leftovers_list.set_model(Gtk.NoSelection.new(self.leftovers_sort_model))

        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._leftovers_cb_setup)
        cb_factory.connect("bind", self._leftovers_cb_bind)
        cb_factory.connect("unbind", self._leftovers_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new(_("Selected"), cb_factory)

        def _sel_cmp(a, b, _=None):
            ka = 0 if getattr(a, "selected", False) else 1
            kb = 0 if getattr(b, "selected", False) else 1
            return (ka > kb) - (ka < kb)

        cb_col.set_sorter(Gtk.CustomSorter.new(_sel_cmp))
        cb_col.set_resizable(True)
        self.leftovers_list.append_column(cb_col)

        def make_col(title, prop):
            f = Gtk.SignalListItemFactory()
            f.connect("setup", self._leftovers_text_setup)
            f.connect("bind", lambda factory, li, p=prop: self._leftovers_text_bind(factory, li, p))
            col = Gtk.ColumnViewColumn.new(title, f)
            col.set_resizable(True)
            e = Gtk.PropertyExpression.new(LeftoverRowItem, None, prop)
            s = Gtk.StringSorter.new(e)
            col.set_sorter(s)
            return col

        for title, prop in [(_("Source"), "source"), (_("Path"), "path")]:
            self.leftovers_list.append_column(make_col(title, prop))

        for col in self.leftovers_list.get_columns():
            title = col.get_title()
            if title in (_("Name"), _("Path"), _("Source")):
                col.set_expand(True)
            else:
                col.set_expand(False)
            if title == _("Selected"):
                col.set_resizable(True)
            if title == _("Source"):
                self.leftovers_list.sort_by_column(col, Gtk.SortType.ASCENDING)

    def _leftovers_filter_func(self, item):
        q = self.leftovers_search.get_text().strip().lower() if hasattr(self, "leftovers_search") else ""
        if not q:
            return True
        return q in item.source.lower() or q in item.path.lower()

    def _leftovers_filter_changed(self):
        if hasattr(self, "leftovers_filter"):
            self.leftovers_filter.changed(Gtk.FilterChange.DIFFERENT)
        if hasattr(self, "leftovers_status"):
            total = self.leftovers_store.get_n_items()
            filtered = self.leftovers_sort_model.get_n_items() if hasattr(self, "leftovers_sort_model") else total
            query = self.leftovers_search.get_text().strip() if hasattr(self, "leftovers_search") else ""
            if query:
                self.leftovers_status.set_text(
                    ui_text.found_line(filtered, "leftover", shown_of_total=(filtered, total), verb="shown")
                )
            else:
                self.leftovers_status.set_text(ui_text.found_line(total, "leftover"))

    def _leftovers_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _leftovers_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(item.selected)
        check.update_property([Gtk.AccessibleProperty.LABEL], [_("Select %(name)s") % {"name": item.path}])
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._leftovers_toggle, list_item)
            list_item._connected = True

    def _leftovers_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _leftovers_text_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _leftovers_text_bind(self, factory, list_item, prop):
        item = list_item.get_item()
        label = list_item.get_child()
        label.set_text(getattr(item, prop))
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(str(getattr(item, prop)))
        if prop == "path":
            label.set_selectable(True)
            if not getattr(label, "_path_menu_attached", False):
                label._path_menu_attached = True
                self._add_path_menu(label, lambda li=list_item: getattr(li.get_item(), "path", None))

    def _leftovers_toggle(self, check, list_item):
        item = list_item.get_item()
        if item is not None:
            item.selected = check.get_active()
        self._leftovers_update_select_button()

    def _leftovers_select_all(self, value):
        for i in range(self.leftovers_store.get_n_items()):
            self.leftovers_store.get_item(i).selected = value
        self._leftovers_update_select_button()

    def _leftovers_select_toggle(self, *_args):
        if self._leftovers_any_selected():
            self._leftovers_select_all(False)
        else:
            self._leftovers_select_all(True)

    def _leftovers_any_selected(self):
        return any(self.leftovers_store.get_item(i).selected for i in range(self.leftovers_store.get_n_items()))

    def _leftovers_update_select_button(self):
        btn = getattr(self, "leftovers_select_all_btn", None)
        if btn is None:
            return
        btn.set_label(_("Deselect selected") if self._leftovers_any_selected() else _("Select all"))

    def _on_leftovers_scan(self, *_args):
        if self.running:
            return
        if self.leftovers_deep.get_active() and not self._deep_ack["leftovers"]:
            self._deep_warning(lambda ok: ok and self._start_leftovers_scan())
            return
        self._start_leftovers_scan()

    def _start_leftovers_scan(self):
        include_system = not self.leftovers_user_only.get_active()
        deep = self.leftovers_deep.get_active()
        show_unknown = self.leftovers_unknown.get_active()
        scan_dead_desktop = self.leftovers_dead_desktop.get_active()
        scan_orphans = self.leftovers_orphans.get_active()

        def target():
            stop = self._stop_event.is_set
            rows = []
            removed = scanner.scan_removed(include_system=include_system, deep=deep, should_stop=stop)
            for name, pths in removed.items():
                for p in pths:
                    rows.append(("package", str(name), str(p)))
            if not stop():
                try:
                    app_removed = scanner.scan_removed_appimages(include_system=include_system, should_stop=stop)
                    for name, pths in app_removed.items():
                        for p in pths:
                            rows.append(("appimage", str(name), str(p)))
                except Exception as e:
                    self._append(_("AppImage leftover scan failed: %(error)s\n") % {"error": e})
            if show_unknown and not stop():
                unknown = scanner.scan_unknown(include_system=include_system, should_stop=stop)
                for root, entries in unknown.items():
                    for entry in entries:
                        rows.append(("unknown", _("unknown (%(root)s)") % {"root": Path(root).name or root}, str(entry)))
            if scan_dead_desktop and not stop():
                try:
                    dead_desktop = scanner.scan_dead_desktop_files(include_system=include_system, should_stop=stop)
                    rows.extend(("dead-desktop", _("Dead"), str(path)) for path in dead_desktop)
                except Exception as e:
                    self._append(_("Dead .desktop scan failed: %(error)s\n") % {"error": e})
            if scan_orphans and not stop():
                try:
                    orphan_names = pacman.orphans()
                    for name in orphan_names:
                        if stop():
                            break
                        rows.append(("orphan", _("%(name)s (Orphan)") % {"name": name}, name))
                except Exception as e:
                    self._append(_("Orphan scan failed: %(error)s\n") % {"error": e})
            seen = set()
            uniq = []
            for kind, source, path in rows:
                if path in seen:
                    continue
                seen.add(path)
                uniq.append((kind, source, path))
            GLib.idle_add(self._leftovers_populate, uniq, stop())

        self._launch(target, self.leftovers_scan_btn)

    def _leftovers_populate(self, rows, cancelled=False):
        _items = []
        for kind, source, path in rows:
            it = LeftoverRowItem()
            it.selected = False
            it.kind = kind
            it.source = source
            it.path = path
            if kind != "orphan" and path.lower().endswith(".desktop"):
                it.source = _("%(name)s (.desktop)") % {"name": Path(path).stem}
            try:
                it.size = paths.size_label(Path(path))
            except Exception:
                it.size = ""
            try:
                it.owner = pacman.other_owner(str(path)) or ""
            except Exception:
                it.owner = ""
            _items.append(it)
        self.leftovers_store.splice(0, self.leftovers_store.get_n_items(), _items)
        n = self.leftovers_store.get_n_items()
        if cancelled:
            self.leftovers_status.set_text(ui_text.scan_cancelled(n, "leftover"))
        else:
            self.leftovers_status.set_text(ui_text.found_line(n, "leftover"))
        self._leftovers_update_select_button()
        self._update_empty_state("leftovers")

    def _clear_leftovers_results(self, *_args):
        self.leftovers_store.remove_all()
        self.leftovers_status.set_text("")
        self._update_empty_state("leftovers")
        self._toast(_("Cleared leftovers."))

    def _on_leftovers_add_selected(self, *_args):
        items = []
        for i in range(self.leftovers_store.get_n_items()):
            it = self.leftovers_store.get_item(i)
            if it.selected:
                items.append(it)
        if not items:
            self._toast(_("No leftovers selected."))
            return
        existing_values = {self.purge_store.get_item(i).value for i in range(self.purge_store.get_n_items())}
        added = []
        for it in items:
            if it.path in existing_values:
                continue
            pr = PurgeRowItem()
            pr.selected = True
            if it.kind == "orphan":
                # orphaned package - add as a package to remove, not a leftover path
                pr.kind = "package"
                pr.label = f"{ui_text.TAG_ORPHAN} {it.path}"
                pr.value = it.path
                pr.tooltip = _("Orphaned package to remove: %(package)s") % {"package": it.path}
                pr.package_type = "orphan"  # orphan extra labeling (kind=package)
            else:
                pr.kind = "leftover"
                pr.label = f"{ui_text.TAG_LEFTOVER} {it.path}"
                pr.value = it.path
                pr.tooltip = _("Leftover path to review: %(path)s") % {"path": it.path}
            self.purge_store.append(pr)
            existing_values.add(it.path)
            added.append(it)
        if added:
            self.stack.set_visible_child_name("purge")
            self._toast(
                ui_text.sentence(
                    _("Added %(items)s to %(tab)s tab")
                    % {"items": ui_text.count(len(added), "leftover"), "tab": _(ui_text.PURGE_TAB)}
                )
            )
        else:
            self._toast(_("Selected leftovers already in Purge tab."))
        for it in items:
            it.selected = False
        self._leftovers_update_select_button()
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._auto_scan_purge()
