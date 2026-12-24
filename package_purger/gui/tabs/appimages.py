"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import os
from pathlib import Path

from ... import appimage, pkg_icons
from ... import text as ui_text
from ...i18n import _
from ...log_setup import get_logger
from ..gtk import Adw, GLib, GObject, Gtk, Pango
from ..icons import _is_supported_image_file
from ..widgets import AppImageRowItem, PurgeRowItem


class AppImageTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.appimages`."""

    def _build_appimage_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label=_("AppImages"))
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(label=_("Scan for AppImage files. Select and add to Purge tab."))
        desc.set_halign(Gtk.Align.START)
        page.append(desc)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button(_("Scan AppImages"), self._on_appimage_scan)
        self.appimage_scan_btn = scan_btn
        top.append(scan_btn)

        self.appimage_search = Gtk.SearchEntry()
        self.appimage_search.set_placeholder_text(_("Filter by name"))
        self.appimage_search.connect("changed", lambda *_: self._appimage_filter_changed())
        top.append(self.appimage_search)

        add_btn = Gtk.Button(label=_("Add selected to Purge"))
        add_btn.connect("clicked", self._on_appimage_add_selected)
        self._set_button_icon(add_btn, "list-add-symbolic")
        top.append(add_btn)

        clear_appimage_btn = Gtk.Button(label=_("Clear results"))
        clear_appimage_btn.connect("clicked", self._clear_appimage_results)
        top.append(clear_appimage_btn)

        self.appimage_select_all_btn = Gtk.Button(label=_("Select all"))
        self.appimage_select_all_btn.connect("clicked", self._appimage_select_toggle)
        top.append(self.appimage_select_all_btn)
        page.append(top)

        self.appimage_progress_bar = Gtk.ProgressBar()
        self.appimage_progress_bar.set_visible(False)
        self.appimage_progress_bar.set_show_text(False)
        page.append(self.appimage_progress_bar)

        self.appimage_status = Gtk.Label(label="")
        self.appimage_status.set_halign(Gtk.Align.START)
        page.append(self.appimage_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.appimage_scroll = scroll
        self.appimage_list = Gtk.ColumnView()
        scroll.set_child(self.appimage_list)

        self.appimage_empty = Adw.StatusPage(
            title=_("No AppImages found"),
            description=_("Scan for AppImage files to review them."),
        )
        self.appimage_empty_page = self.appimage_empty
        self.appimage_empty_state = self.appimage_empty
        self.appimage_stack = Gtk.Stack()
        self.appimage_stack.add_named(scroll, "list")
        self.appimage_stack.add_named(self.appimage_empty, "empty")
        self.appimage_stack.set_visible_child_name("empty")
        page.append(self.appimage_stack)

        self.stack.add_titled_with_icon(
            self._scrolled_page(page), "appimage", _("AppImages"), "application-x-executable-symbolic"
        )

    def _setup_appimage_list(self):
        # filter + sort
        self.appimage_filter = Gtk.CustomFilter.new(self._appimage_filter_func)
        self.appimage_sorter = self.appimage_list.get_sorter()

        def _save_appimage_scroll(*_a):
            adj = self.appimage_scroll.get_vadjustment()
            self._appimage_scroll_pos = adj.get_value()
            GLib.idle_add(self._restore_appimage_scroll)

        self.appimage_sorter.connect("changed", _save_appimage_scroll)

        self.appimage_filter_model = Gtk.FilterListModel.new(self.appimage_store, self.appimage_filter)
        self.appimage_sort_model = Gtk.SortListModel.new(self.appimage_filter_model, self.appimage_sorter)
        self.appimage_list.set_model(Gtk.NoSelection.new(self.appimage_sort_model))

        # checkbox column (sortable by selected)
        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._appimage_cb_setup)
        cb_factory.connect("bind", self._appimage_cb_bind)
        cb_factory.connect("unbind", self._appimage_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new(_("Selected"), cb_factory)

        def _sel_cmp(a, b, _=None):
            ka = 0 if getattr(a, "selected", False) else 1
            kb = 0 if getattr(b, "selected", False) else 1
            return (ka > kb) - (ka < kb)

        cb_col.set_sorter(Gtk.CustomSorter.new(_sel_cmp))
        cb_col.set_resizable(True)
        self.appimage_list.append_column(cb_col)

        def make_col(title, prop):
            f = Gtk.SignalListItemFactory()
            f.connect("setup", self._appimage_text_setup)
            f.connect("bind", lambda factory, li, p=prop: self._appimage_text_bind(factory, li, p))
            col = Gtk.ColumnViewColumn.new(title, f)
            col.set_resizable(True)
            e = Gtk.PropertyExpression.new(AppImageRowItem, None, prop)
            s = Gtk.StringSorter.new(e)
            col.set_sorter(s)
            return col

        # Name column: app icon + name
        name_factory = Gtk.SignalListItemFactory()
        name_factory.connect("setup", self._appimage_name_setup)
        name_factory.connect("bind", self._appimage_name_bind)
        name_col = Gtk.ColumnViewColumn.new(_("Name"), name_factory)
        name_col.set_resizable(True)
        name_col.set_sorter(Gtk.StringSorter.new(Gtk.PropertyExpression.new(AppImageRowItem, None, "name")))
        self.appimage_list.append_column(name_col)

        for title, prop in [(_("Version"), "version"), (_("Install Date"), "install_date"), (_("Path"), "path")]:
            self.appimage_list.append_column(make_col(title, prop))

        for col in self.appimage_list.get_columns():
            title = col.get_title()
            if title in (_("Name"), _("Path"), _("Source")):
                col.set_expand(True)
            else:
                col.set_expand(False)
            if title == _("Selected"):
                col.set_resizable(True)
            if title == _("Name"):
                self.appimage_list.sort_by_column(col, Gtk.SortType.ASCENDING)

    def _appimage_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        check = Gtk.CheckButton()
        box.append(check)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_hexpand(True)
        label.set_xalign(0.0)
        box.append(label)
        list_item.set_child(box)
        list_item.check = check
        list_item.label = label

    def _appimage_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        label = list_item.label
        check.set_active(item.selected)
        label.set_text(f"{item.name}  —  {item.path}")
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._appimage_toggle, list_item)
            list_item._connected = True

    def _appimage_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _appimage_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(item.selected)
        check.update_property([Gtk.AccessibleProperty.LABEL], [_("Select %(name)s") % {"name": item.name}])
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._appimage_toggle, list_item)
            list_item._connected = True

    def _appimage_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _appimage_name_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        img = Gtk.Image()
        px = self.PKG_ICON_SIZE
        img.set_pixel_size(px)
        img.set_size_request(px, px)
        img.set_hexpand(False)
        img.set_vexpand(False)
        img.set_halign(Gtk.Align.CENTER)
        img.set_valign(Gtk.Align.CENTER)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        label.set_hexpand(True)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(img)
        box.append(label)
        list_item.set_child(box)
        list_item.pkg_icon = img
        list_item.pkg_label = label

    def _appimage_name_bind(self, factory, list_item):
        item = list_item.get_item()
        label = list_item.pkg_label
        img = list_item.pkg_icon
        name = "" if item is None else str(getattr(item, "name", "") or "")
        label.set_text(name)
        label.set_tooltip_text(name)
        src = "" if item is None else str(getattr(item, "path", "") or getattr(item, "source_path", "") or "")
        explicit = "" if item is None else str(getattr(item, "icon", "") or "")
        try:
            px = self.PKG_ICON_SIZE
            img.set_pixel_size(px)
            img.set_size_request(px, px)
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_appimage_name_bind", _exc)
            resolved = explicit or self._resolve_package_icon(name, "appimage", src or None, include_owned=False)
            if not resolved and src:
                resolved = src if _is_supported_image_file(src) else resolved
            if resolved:
                self._set_image_icon(img, resolved, px)
        except Exception:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_appimage_name_bind", _exc)

    def _appimage_text_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _appimage_text_bind(self, factory, list_item, prop):
        item = list_item.get_item()
        label = list_item.get_child()
        label.set_text(getattr(item, prop))
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(str(getattr(item, prop)))
        if prop == "path" and not getattr(label, "_path_menu_attached", False):
            label._path_menu_attached = True
            self._add_path_menu(label, lambda li=list_item: getattr(li.get_item(), "path", None))

    def _appimage_filter_func(self, item):
        q = self.appimage_search.get_text().strip().lower() if hasattr(self, "appimage_search") else ""
        if not q:
            return True
        return q in item.name.lower()

    def _appimage_filter_changed(self):
        if hasattr(self, "appimage_filter"):
            self.appimage_filter.changed(Gtk.FilterChange.DIFFERENT)
        if hasattr(self, "appimage_status"):
            total = self.appimage_store.get_n_items()
            filtered = self.appimage_sort_model.get_n_items() if hasattr(self, "appimage_sort_model") else total
            query = self.appimage_search.get_text().strip() if hasattr(self, "appimage_search") else ""
            if query:
                self.appimage_status.set_text(
                    ui_text.found_line(filtered, ui_text.APPIMAGE, shown_of_total=(filtered, total), verb="shown")
                )
            else:
                self.appimage_status.set_text(ui_text.found_line(total, ui_text.APPIMAGE))

    def _appimage_toggle(self, check, list_item):
        item = list_item.get_item()
        if item is not None:
            item.selected = check.get_active()
        self._appimage_update_select_button()

    def _appimage_select_all(self, value):
        for i in range(self.appimage_store.get_n_items()):
            self.appimage_store.get_item(i).selected = value
        self._appimage_update_select_button()

    def _appimage_select_toggle(self, *_args):
        if self._appimage_any_selected():
            self._appimage_select_all(False)
        else:
            self._appimage_select_all(True)

    def _appimage_any_selected(self):
        return any(self.appimage_store.get_item(i).selected for i in range(self.appimage_store.get_n_items()))

    def _appimage_update_select_button(self):
        btn = getattr(self, "appimage_select_all_btn", None)
        if btn is None:
            return
        btn.set_label(_("Deselect selected") if self._appimage_any_selected() else _("Select all"))

    def _on_appimage_scan(self, *_args):
        if self.running:
            return

        def target():
            apps = appimage.scan_all_appimages(should_stop=self._stop_event.is_set)
            # pure icon discovery off the main thread (sibling files, .DirIcon extraction, ...)
            try:
                pkg_icons.appimage_icon_candidates.cache_clear()
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "target", _exc)
            icons = {}
            for p in apps:
                try:
                    cands = pkg_icons.appimage_icon_candidates(str(p))
                    icons[str(p)] = cands
                except Exception:
                    icons[str(p)] = []
            GLib.idle_add(self._appimage_populate, apps, {}, self._stop_event.is_set(), icons)

        self._launch(target, self.appimage_scan_btn)

    def _appimage_populate(self, apps, versions=None, cancelled=False, icons=None):
        versions = versions or {}
        icons = icons or {}
        _items = []
        for p in apps:
            it = AppImageRowItem()
            it.selected = False
            it.name = p.name
            try:
                import re

                m = re.search(r"v?(\d+(?:\.\d+){1,3})", p.stem)
                if m:
                    it.version = m.group(1)
                elif p in versions:
                    it.version = versions[p]
                else:
                    it.version = _("Unknown")
            except Exception:
                it.version = _("Unknown")
            try:
                from datetime import datetime

                it.install_date = datetime.fromtimestamp(p.stat().st_mtime).strftime("%d %b %Y")
            except Exception:
                it.install_date = _("Unknown")
            it.path = str(p)
            it.source_path = str(p)
            cands = icons.get(str(p)) or []
            concrete = next((c for c in cands if os.path.isabs(c) and os.path.isfile(c)), "")
            it.icon = concrete or ""
            _items.append(it)
        self.appimage_store.splice(0, self.appimage_store.get_n_items(), _items)
        n = self.appimage_store.get_n_items()
        if cancelled:
            self.appimage_status.set_text(ui_text.scan_cancelled(n, ui_text.APPIMAGE))
        else:
            self.appimage_status.set_text(ui_text.found_line(n, ui_text.APPIMAGE))
        self._appimage_update_select_button()
        self._update_empty_state("appimage")

    def _on_appimage_add_selected(self, *_args):
        names = []
        for i in range(self.appimage_store.get_n_items()):
            it = self.appimage_store.get_item(i)
            if it.selected:
                names.append(Path(it.path).stem)
        if not names:
            self._toast(_("No AppImages selected."))
            return
        existing_values = {self.purge_store.get_item(i).value for i in range(self.purge_store.get_n_items())}
        existing_entry = set(self._split(self._entry_text(self.purge_entry)))
        added = []
        # name -> AppImage file path (for icon discovery + removal)
        paths_by_name = {}
        for i in range(self.appimage_store.get_n_items()):
            it = self.appimage_store.get_item(i)
            if it.selected:
                paths_by_name.setdefault(Path(it.path).stem, str(it.path))
        for name in names:
            if name in existing_values or name in existing_entry:
                continue
            pr = PurgeRowItem()
            pr.selected = True
            pr.kind = "package"
            pr.label = f"{ui_text.TAG_APPIMAGE} {name}"  # AppImage, not "System Package" / [package]
            pr.value = name
            pr.tooltip = _("Selected AppImage to remove.")
            pr.package_type = "appimage"
            src_path = paths_by_name.get(name, "")
            pr.source_path = src_path  # AppImage file path for icon + removal
            try:
                _cands = pkg_icons.appimage_icon_candidates(src_path) if src_path else ()
                pr.icon = next((c for c in _cands if os.path.isabs(c) and os.path.isfile(c)), "")
            except Exception:
                pr.icon = ""
            self.purge_store.append(pr)
            existing_values.add(name)
            existing_entry.add(name)
            added.append(name)
        if added:
            # purge_store is the single source; no purge_entry merge
            self.stack.set_visible_child_name("purge")
            self._toast(
                ui_text.sentence(
                    _("Added %(items)s to %(tab)s tab")
                    % {"items": ui_text.count(len(added), ui_text.APPIMAGE), "tab": _(ui_text.PURGE_TAB)}
                )
            )
        else:
            self._toast(_("Selected AppImages already in Purge tab."))
        for i in range(self.appimage_store.get_n_items()):
            self.appimage_store.get_item(i).selected = False
        self._appimage_update_select_button()
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._auto_scan_purge()

    def _clear_appimage_results(self, *_args):
        self.appimage_store.remove_all()
        self.appimage_status.set_text("")
        self._update_empty_state("appimage")
        self._toast(_("Cleared AppImage results."))
