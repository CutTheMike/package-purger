"""Extracted Package Purger GUI tab."""
from __future__ import annotations

from ... import flatpak, pacman
from ... import text as ui_text
from ...i18n import _
from ...log_setup import get_logger
from ..gtk import Adw, Gio, GLib, GObject, Gtk, Pango
from ..widgets import InstalledRowItem, PurgeRowItem


class InstalledTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.installed`."""

    def _build_installed_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)
        try:
            from package_purger import os_detect as _os_detect

            pm = _os_detect.detect_package_manager()
        except Exception:
            pm = "unknown"
        try:
            flatpak_available = flatpak.available()
        except Exception:
            flatpak_available = False
        # C21: multi-distro Installed page (not pacman-only).
        native_supported = pm in ("pacman", "apt", "dnf", "yum", "zypper", "apk")
        self._installed_pacman_supported = native_supported
        if not native_supported and not flatpak_available:
            page.append(
                Adw.StatusPage(
                    title=_("Installed packages unavailable"),
                    description=_("The Installed page supports native package managers and/or Flatpak."),
                )
            )
            self.installed_list = Gtk.ColumnView()
            self.installed_store = Gio.ListStore.new(InstalledRowItem)
            self.installed_search = Gtk.SearchEntry()
            self._installed_supported = False
            self.stack.add_titled_with_icon(
                self._scrolled_page(page), "installed", _("Installed"), "system-software-install-symbolic"
            )
            return
        self._installed_supported = True

        title = Gtk.Label(label=_("Installed"))
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(label=_("Scan installed distro packages and Flatpak apps. Select and add to Purge tab."))
        desc.set_halign(Gtk.Align.START)
        page.append(desc)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button(_("Scan installed"), self._on_installed_scan)
        self.installed_scan_btn = scan_btn
        top.append(scan_btn)

        self.installed_search = Gtk.SearchEntry()
        self.installed_search.set_placeholder_text(_("Filter by name"))
        self.installed_search.connect("changed", lambda *_: self._installed_filter_changed())
        top.append(self.installed_search)

        add_btn = Gtk.Button(label=_("Add selected to Purge"))
        add_btn.connect("clicked", self._on_installed_add_selected)
        self._set_button_icon(add_btn, "list-add-symbolic")
        top.append(add_btn)

        clear_installed_btn = Gtk.Button(label=_("Clear results"))
        clear_installed_btn.connect("clicked", self._clear_installed_results)
        top.append(clear_installed_btn)

        self.installed_select_all_btn = Gtk.Button(label=_("Select all"))
        self.installed_select_all_btn.connect("clicked", self._installed_select_toggle)
        top.append(self.installed_select_all_btn)
        page.append(top)

        self.installed_progress_bar = Gtk.ProgressBar()
        self.installed_progress_bar.set_visible(False)
        self.installed_progress_bar.set_show_text(False)
        page.append(self.installed_progress_bar)

        self.installed_status = Gtk.Label(label="")
        self.installed_status.set_halign(Gtk.Align.START)
        page.append(self.installed_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.installed_scroll = scroll
        self.installed_list = Gtk.ColumnView()
        scroll.set_child(self.installed_list)
        self.installed_empty = Adw.StatusPage(
            title=_("No packages scanned"),
            description=_("Scan installed packages to review them here."),
        )
        self.installed_empty_page = self.installed_empty
        self.installed_empty_state = self.installed_empty
        self.installed_stack = Gtk.Stack()
        self.installed_stack.add_named(scroll, "list")
        self.installed_stack.add_named(self.installed_empty, "empty")
        self.installed_stack.set_visible_child_name("empty")
        page.append(self.installed_stack)

        self.stack.add_titled_with_icon(
            self._scrolled_page(page), "installed", _("Installed"), "system-software-install-symbolic"
        )

    def _setup_installed_list(self):
        # filter + sort
        self.installed_filter = Gtk.CustomFilter.new(self._installed_filter_func)
        self.installed_sorter = self.installed_list.get_sorter()

        def _save_installed_scroll(*_a):
            adj = self.installed_scroll.get_vadjustment()
            self._installed_scroll_pos = adj.get_value()
            GLib.idle_add(self._restore_installed_scroll)

        self.installed_sorter.connect("changed", _save_installed_scroll)
        self._reason_mode = "all"
        self._group_mode = "all"
        self._applying_installed_cycle = False
        self.installed_sorter.connect("changed", self._cycle_reason_group)

        self.installed_filter_model = Gtk.FilterListModel.new(self.installed_store, self.installed_filter)
        self.installed_sort_model = Gtk.SortListModel.new(self.installed_filter_model, self.installed_sorter)
        self.installed_list.set_model(Gtk.NoSelection.new(self.installed_sort_model))

        # columns
        # checkbox column (sortable by selected)
        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._installed_cb_setup)
        cb_factory.connect("bind", self._installed_cb_bind)
        cb_factory.connect("unbind", self._installed_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new(_("Selected"), cb_factory)

        def _sel_cmp(a, b, _=None):
            ka = 0 if getattr(a, "selected", False) else 1
            kb = 0 if getattr(b, "selected", False) else 1
            return (ka > kb) - (ka < kb)

        cb_col.set_sorter(Gtk.CustomSorter.new(_sel_cmp))
        cb_col.set_resizable(True)
        self.installed_list.append_column(cb_col)

        def make_col(title, prop, sortable=True):
            f = Gtk.SignalListItemFactory()
            f.connect("setup", self._installed_text_setup)
            f.connect("bind", lambda factory, li, p=prop: self._installed_text_bind(factory, li, p))
            col = Gtk.ColumnViewColumn.new(title, f)
            col.set_resizable(True)
            if sortable:
                e = Gtk.PropertyExpression.new(InstalledRowItem, None, prop)
                s = Gtk.StringSorter.new(e)
                col.set_sorter(s)
            return col

        # Name column: app icon + name
        name_factory = Gtk.SignalListItemFactory()
        name_factory.connect("setup", self._installed_name_setup)
        name_factory.connect("bind", self._installed_name_bind)
        name_col = Gtk.ColumnViewColumn.new(_("Name"), name_factory)
        name_col.set_resizable(True)
        name_col.set_sorter(Gtk.StringSorter.new(Gtk.PropertyExpression.new(InstalledRowItem, None, "name")))
        self.installed_list.append_column(name_col)

        for title, prop in [
            (_("Version"), "version"),
            (_("Install Date"), "install_date"),
            (_("Reason"), "reason"),
            (_("System crucial"), "system"),
            (_("Group"), "group"),
        ]:
            col = make_col(title, prop)
            if prop == "reason":
                self._reason_col = col
                self._reason_sorter = Gtk.CustomSorter.new(self._installed_reason_cmp)
                col.set_sorter(self._reason_sorter)
            elif prop == "group":
                self._group_col = col
                self._group_sorter = Gtk.CustomSorter.new(self._installed_group_cmp)
                col.set_sorter(self._group_sorter)
            self.installed_list.append_column(col)

        # Orphan column: show Yes/No, sort orphans first
        orphan_factory = Gtk.SignalListItemFactory()
        orphan_factory.connect("setup", self._installed_text_setup)
        orphan_factory.connect("bind", self._installed_orphan_bind)
        orphan_col = Gtk.ColumnViewColumn.new(_("Orphan"), orphan_factory)
        orphan_col.set_resizable(True)

        def _orphan_cmp(a, b, _=None):
            ka = 0 if getattr(a, "is_orphan", False) else 1
            kb = 0 if getattr(b, "is_orphan", False) else 1
            return (ka > kb) - (ka < kb)

        orphan_col.set_sorter(Gtk.CustomSorter.new(_orphan_cmp))
        self.installed_list.append_column(orphan_col)

        for col in self.installed_list.get_columns():
            title = col.get_title()
            if title in (_("Name"), _("Path"), _("Source")):
                col.set_expand(True)
            else:
                col.set_expand(False)
            if title == _("Selected"):
                col.set_resizable(True)
            if title == "Orphan":
                # original behavior: orphans first; click header to flip
                self.installed_list.sort_by_column(col, Gtk.SortType.ASCENDING)

        self.installed_list.connect("activate", lambda *a: None)

    def _installed_filter_func(self, item):
        q = self.installed_search.get_text().strip().lower() if hasattr(self, "installed_search") else ""
        if not q:
            return True
        return q in item.name.lower()

    def _installed_filter_changed(self):
        if hasattr(self, "installed_filter"):
            self.installed_filter.changed(Gtk.FilterChange.DIFFERENT)
        if hasattr(self, "installed_status"):
            total = self.installed_store.get_n_items()
            filtered = self.installed_sort_model.get_n_items() if hasattr(self, "installed_sort_model") else total
            orphans = sum(1 for i in range(total) if self.installed_store.get_item(i).is_orphan)
            query = self.installed_search.get_text().strip() if hasattr(self, "installed_search") else ""
            if query:
                self.installed_status.set_text(
                    ui_text.found_line(
                        filtered, ui_text.PACKAGE, extra=orphans, shown_of_total=(filtered, total), verb="shown"
                    )
                )
            else:
                self.installed_status.set_text(ui_text.found_line(total, ui_text.PACKAGE, extra=orphans))

    def _installed_setup(self, factory, list_item):
        # not used for text columns? We'll use per-column setups instead.
        pass

    def _installed_text_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _installed_name_setup(self, factory, list_item):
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

    def _installed_name_bind(self, factory, list_item):
        item = list_item.get_item()
        label = list_item.pkg_label
        img = list_item.pkg_icon
        name = "" if item is None else str(getattr(item, "name", "") or "")
        text = name
        label.set_text(text)
        label.set_tooltip_text(text)
        ptype = "" if item is None else str(getattr(item, "package_type", "") or "")
        explicit = "" if item is None else str(getattr(item, "icon", "") or "")
        src = "" if item is None else str(getattr(item, "source_path", "") or "")
        try:
            img.set_pixel_size(self.PKG_ICON_SIZE)
            img.set_size_request(self.PKG_ICON_SIZE, self.PKG_ICON_SIZE)
            resolved = explicit or self._resolve_package_icon(name, ptype, src or None, include_owned=False)
            # clear previous (cells are recycled)
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_installed_name_bind", _exc)
            if resolved:
                self._set_image_icon(img, resolved, self.PKG_ICON_SIZE)
        except Exception:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_installed_name_bind", _exc)

    def _installed_text_bind(self, factory, list_item, prop):
        item = list_item.get_item()
        label = list_item.get_child()
        raw = getattr(item, prop)
        raw_str = "" if raw is None else str(raw)
        if raw_str.strip():
            text = raw_str
        elif prop == "install_date":
            text = _("Not available")
        else:
            text = ""
        label.set_text(text)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(text)

    def _installed_reason_key(self, item):
        """Stable, useful Reason ordering (not just raw ascending/descending text)."""
        package_type = (getattr(item, "package_type", "") or "").strip().lower()
        reason = (getattr(item, "reason", "") or "").strip().lower()
        name = (getattr(item, "name", "") or "").lower()
        is_orphan = bool(getattr(item, "is_orphan", False))
        if package_type == "flatpak" or reason == "flatpak":
            category = 2
        elif is_orphan or "orphan" in reason:
            category = 4
        elif "explicit" in reason or reason in ("explicitly installed", "user", "manual"):
            category = 0
        elif "dependency" in reason or reason in ("installed as a dependency", "dependency"):
            category = 1
        elif not reason:
            category = 3
        else:
            category = 3
        return (category, reason, name)

    def _reason_label(self, item):
        reason = (getattr(item, "reason", "") or "").strip()
        if getattr(item, "package_type", "") == "flatpak":
            return _("Flatpak")
        if getattr(item, "is_orphan", False) or "orphan" in reason.lower():
            return _("Orphaned")
        return reason or _("Unknown")

    def _reason_modes(self):
        labels = sorted({self._reason_label(i) for i in self.installed_store}, key=str.casefold)
        return ["all", *labels]

    def _reason_order_key(self, item):
        base = self._installed_reason_key(item)
        name = (getattr(item, "name", "") or "").casefold()
        if self._reason_mode == "all":
            return (0, base, name)
        wanted = self._reason_mode.casefold()
        return (0 if self._reason_label(item).casefold() == wanted else 1, base, name)

    def _installed_reason_cmp(self, a, b, _=None):
        ka = self._reason_order_key(a)
        kb = self._reason_order_key(b)
        return (ka > kb) - (ka < kb)

    def _installed_group_key(self, item):
        """Group ordering: grouped values together, empties last; Reason/name tiebreak."""
        group = (getattr(item, "group", "") or "").strip()
        name = (getattr(item, "name", "") or "").casefold()
        return (not bool(group), group.casefold(), group, self._installed_reason_key(item), name)

    def _group_label(self, item):
        return (getattr(item, "group", "") or "").strip() or _("Ungrouped")

    def _group_modes(self):
        labels = sorted({self._group_label(i) for i in self.installed_store}, key=str.casefold)
        return ["all", *labels]

    def _group_order_key(self, item):
        base = self._installed_group_key(item)
        if self._group_mode == "all":
            return (0, base)
        wanted = self._group_mode.casefold()
        return (0 if self._group_label(item).casefold() == wanted else 1, base)

    def _installed_group_cmp(self, a, b, _=None):
        ka = self._group_order_key(a)
        kb = self._group_order_key(b)
        return (ka > kb) - (ka < kb)

    def _cycle_reason_group(self, sorter, *_args):
        if self._applying_installed_cycle:
            return
        col = sorter.get_primary_sort_column() if hasattr(sorter, "get_primary_sort_column") else None
        if col is None:
            return
        # Reason/Group cycling is label cycling, not Gtk.SortType ASCENDING/DESCENDING.
        # Reset native sort order so custom comparator fully controls ordering.
        self._applying_installed_cycle = True
        try:
            if col == getattr(self, "_reason_col", None):
                modes = self._reason_modes()
                idx = modes.index(self._reason_mode) if self._reason_mode in modes else -1
                self._reason_mode = modes[(idx + 1) % len(modes)]
                self.installed_list.sort_by_column(col, Gtk.SortType.ASCENDING)
                self._reason_sorter.changed(Gtk.SorterChange.DIFFERENT)
            elif col == getattr(self, "_group_col", None):
                modes = self._group_modes()
                idx = modes.index(self._group_mode) if self._group_mode in modes else -1
                self._group_mode = modes[(idx + 1) % len(modes)]
                self.installed_list.sort_by_column(col, Gtk.SortType.ASCENDING)
                self._group_sorter.changed(Gtk.SorterChange.DIFFERENT)
        finally:
            self._applying_installed_cycle = False

    def _installed_orphan_bind(self, factory, list_item):
        item = list_item.get_item()
        label = list_item.get_child()
        label.set_text(_("Yes") if item.is_orphan else _("No"))
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(
            _("Orphan: installed as a dependency, nothing requires it now")
            if item.is_orphan
            else _("Required by other packages or explicitly installed")
        )

    def _installed_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _installed_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(item.selected)
        check.update_property([Gtk.AccessibleProperty.LABEL], [_("Select %(name)s") % {"name": item.name}])
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._installed_toggle, list_item)
            list_item._connected = True

    def _installed_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _installed_toggle(self, check, list_item):
        item = list_item.get_item()
        if item is not None:
            item.selected = check.get_active()
        self._installed_update_select_button()

    def _installed_select_all(self, value):
        for i in range(self.installed_store.get_n_items()):
            self.installed_store.get_item(i).selected = value
        self._installed_update_select_button()

    def _installed_select_toggle(self, *_args):
        if self._installed_any_selected():
            self._installed_select_all(False)
        else:
            self._installed_select_all(True)

    def _installed_any_selected(self):
        return any(self.installed_store.get_item(i).selected for i in range(self.installed_store.get_n_items()))

    def _installed_update_select_button(self):
        btn = getattr(self, "installed_select_all_btn", None)
        if btn is None:
            return
        btn.set_label(_("Deselect selected") if self._installed_any_selected() else _("Select all"))

    def _on_installed_scan(self, *_args):
        if self.running:
            return
        # re-query `flatpak info`/`flatpak list` live
        self._clear_flatpak_cache()

        def target():
            details = []
            if getattr(self, "_installed_pacman_supported", False):
                try:
                    details.extend(pacman.installed_details(should_stop=self._stop_event.is_set))
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "target", _exc)
            # Flatpak apps reuse same Installed -> Purge workflow; app-id is name.
            try:
                details.extend(flatpak.installed_details(should_stop=self._stop_event.is_set))
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "target", _exc)
            try:
                orphans = set(pacman.orphans())
            except Exception:
                orphans = set()
            GLib.idle_add(self._installed_populate, details, self._stop_event.is_set(), orphans)

        self._launch(target, self.installed_scan_btn)

    def _installed_populate(self, details, cancelled=False, orphans=None):
        orphan_names = set(orphans or [])
        _items = []
        for d in details:
            it = InstalledRowItem()
            it.selected = False
            it.name = d["name"]
            it.version = d.get("version", "")
            raw_date = d.get("install_date", "")
            parts = raw_date.split()
            it.install_date = " ".join(parts[1:4]) if len(parts) >= 4 else raw_date
            it.reason = d.get("reason", "")
            it.system = _("Yes") if d.get("system_crucial") else _("No")
            it.group = d.get("groups", d.get("group", ""))
            it.is_orphan = d["name"] in orphan_names and d.get("package_type", "") != "flatpak"
            it.package_type = d.get("package_type", "")
            _items.append(it)
        self.installed_store.splice(0, self.installed_store.get_n_items(), _items)
        n = self.installed_store.get_n_items()
        if cancelled:
            self.installed_status.set_text(ui_text.scan_cancelled(n, ui_text.PACKAGE))
        else:
            self.installed_status.set_text(ui_text.found_line(n, ui_text.PACKAGE))
        self._installed_update_select_button()
        self._update_empty_state("installed")
        self._installed_filter_changed()

    def _on_installed_add_selected(self, *_args):
        names = []
        selected_types = {}
        for i in range(self.installed_store.get_n_items()):
            it = self.installed_store.get_item(i)
            if it.selected:
                names.append(it.name)
                selected_types[it.name] = getattr(it, "package_type", "")
        if not names:
            self._toast(_("No packages selected."))
            return
        existing_values = {self.purge_store.get_item(i).value for i in range(self.purge_store.get_n_items())}
        existing_entry = set(self._split(self._entry_text(self.purge_entry)))
        added = []
        for name in names:
            if name in existing_values or name in existing_entry:
                continue
            # Flatpak scanning reuses Purge scan/routing; no direct flatpak uninstall.
            try:
                is_flatpak = selected_types.get(name) == "flatpak" or self._flatpak_installed(name)
            except Exception:
                is_flatpak = selected_types.get(name) == "flatpak"
            pr = PurgeRowItem()
            pr.selected = True
            pr.kind = "package"
            pr.package_type = "flatpak" if is_flatpak else ""
            pr.label = f"{ui_text.TAG_FLATPAK} {name}" if is_flatpak else f"{ui_text.TAG_PACKAGE} {name}"
            pr.value = name
            pr.tooltip = (
                _("Flatpak app to remove: flatpak uninstall -y --delete-data %(package)s") % {"package": name}
                if is_flatpak
                else _("Selected package to remove.")
            )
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
                    % {"items": ui_text.count(len(added), ui_text.PACKAGE), "tab": _(ui_text.PURGE_TAB)}
                )
            )
        else:
            self._toast(_("Selected packages already in Purge tab."))
        for i in range(self.installed_store.get_n_items()):
            self.installed_store.get_item(i).selected = False
        self._installed_update_select_button()
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._auto_scan_purge()
