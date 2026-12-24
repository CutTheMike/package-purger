"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ... import appimage, candidates, flatpak, operations, pacman, paths, scanner, snapshots
from ... import config as app_config
from ... import text as ui_text
from ...i18n import _
from typing import Any
from ...log_setup import get_logger
from ...privilege import child_env, privileged
from ..constants import _UNSET
from ..gtk import Adw, Gio, GLib, GObject, Gtk, Pango
from ..helpers import _parse_size_bytes, _purge_tree_obj
from ..widgets import PurgeGroup, PurgeRowItem

def _purge_group_selected(group):
    kids = group.children
    return bool(kids) and all(bool(c.selected) for c in kids)


def _group_selected_size(group):
    """Aggregate size = sum of sizes of SELECTED sub-items (kind=package +
    kind=dependency + kind=leftover), recomputed on any toggle.

    Phase 3: single pass; `_parse_size_bytes` once per child; no re-scan.
    """
    children = [c for c in group.children if getattr(c, "selected", False)]
    total = sum(_parse_size_bytes(getattr(c, "size", "") or "") for c in children)
    return paths.format_size(int(round(total)))


















def _purge_package_item(pkg, prev_selected, prev_tags, prov_packages, preselect=False):
    """kind=package row tagged with Stage 0 provenance (size + system-crucial)."""
    prov = prov_packages.get(pkg, {})
    prev = prev_tags.get(("package", pkg))
    it = PurgeRowItem()
    it.selected = prev_selected.get(("package", pkg), preselect)
    it.kind = "package"
    it.value = pkg
    it.size = prov.get("size") or getattr(prev, "size", "") or ""
    if "system_crucial" in prov:
        it.system_crucial = bool(prov.get("system_crucial"))
    else:
        it.system_crucial = bool(getattr(prev, "system_crucial", False))
    # subtype: appimage / orphan vs system package; preserve prev + provenance
    if "package_type" in prov:
        it.package_type = str(prov.get("package_type") or "")
    else:
        it.package_type = getattr(prev, "package_type", "") or ""
    # AppImages marked "AppImage", not System Package / [package]; orphans extra-labeled;
    # preserve icon discovery hints across rescans
    it.source_path = prov.get("source_path") or getattr(prev, "source_path", "") or ""
    it.icon = prov.get("icon") or getattr(prev, "icon", "") or ""
    # Flatpak apps marked [Flatpak] and routed to `flatpak uninstall`, not pacman.
    if it.package_type == "appimage":
        it.label = f"{ui_text.TAG_APPIMAGE} {pkg}"
        it.tooltip = _("AppImage to remove.")
    elif it.package_type == "orphan":
        it.label = f"{ui_text.TAG_ORPHAN} {pkg}"
        it.tooltip = _("Orphaned package to remove: %(package)s") % {"package": pkg}
    elif it.package_type == "flatpak":
        it.label = f"{ui_text.TAG_FLATPAK} {pkg}"
        it.tooltip = _("Flatpak app to remove: flatpak uninstall -y --delete-data %(package)s") % {"package": pkg}
    else:
        it.label = f"{ui_text.TAG_PACKAGE} {pkg}"
        it.tooltip = _("Selected package to remove.")
    return it




















def _ordered_remove_pkgs(pkgs, kind_of=None, remove_orphans=False):
    """Stage 4 safety: order-preserving dedup + explicit kind=package
    before kind=dependency; `-Rns` (remove_orphans) vs `-Rn`.
    `pacman.is_installed` filtering + per-pkg recheck + final
    `pacman.orphans()` handled in operations.remove_packages; `kind=
    dependency` orphan + `-Rns`/`pacman.orphans()` re-query avoids `-Rns`
    double-remove."""
    kind_of = kind_of or {}
    seen = set()
    explicit = []
    auto = []
    for p in pkgs:
        if p in seen:
            continue
        seen.add(p)
        (auto if kind_of.get(p) == "dependency" else explicit).append(p)
    return explicit + auto


class PurgeTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.purge`."""

    PKG_ICON_SIZE_PURGE: int
    _set_image_icon: Any

    def _build_purge_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label=_("Purge"))
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(label=_("Type package names (comma or space separated), scan, review what will be deleted."))
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        # Buttons at top, same layout logic as other tabs
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button(_("Scan"), self._on_purge_scan)
        self.purge_scan_btn = scan_btn
        top.append(scan_btn)

        self.purge_select_all_btn = Gtk.Button(label=_("Select all"))
        self.purge_select_all_btn.connect("clicked", self._purge_select_toggle)
        top.append(self.purge_select_all_btn)

        clear_purge_btn = Gtk.Button(label=_("Clear results"))
        clear_purge_btn.connect("clicked", self._clear_purge_results)
        top.append(clear_purge_btn)

        self.purge_delete_btn = Gtk.Button(label=_("Purge selected"))
        self.purge_delete_btn.add_css_class("destructive-action")
        self.purge_delete_btn.connect("clicked", self._on_purge_delete_selected)
        self.purge_delete_btn.set_sensitive(False)
        self._set_button_icon(self.purge_delete_btn, "user-trash-symbolic")
        top.append(self.purge_delete_btn)

        page.append(top)

        entry_group = Adw.PreferencesGroup(title=_("Packages"))
        self.purge_entry = Adw.EntryRow(title=_("Package names"))
        entry_group.add(self.purge_entry)
        page.append(entry_group)

        # Collapsible Options (Adwaita ExpanderRow)
        options = Adw.ExpanderRow(title=_("Options"))
        self._add_switch(options, "purge_dry", _("Dry run"), _("Print actions without changing anything"))
        self._add_switch(options, "purge_user", _("User only"), _("Limit to user roots"))
        self._add_switch(options, "purge_deep", _("Deep search"), _("Search more thoroughly"))
        self._wire_deep_switch(self.purge_deep, "purge")
        self._add_switch(options, "purge_force", _("Force system"), _("Allow critical system packages"))
        self._wire_force_switch(self.purge_force)
        self._add_switch(
            options,
            "purge_trash",
            _("Move leftovers + AppImages to trash"),
            _("Recoverable leftovers + .AppImage only; package uninstall permanent; "
            "Flatpak `flatpak uninstall -y --delete-data` permanent"),
            active=True,
        )
        self._add_switch(
            options,
            "purge_orphans",
            _("Remove orphans + unused runtimes"),
            _("Also remove unchecked orphans; pacman uses -Rns; Flatpak runs flatpak uninstall -y --unused"),
            active=True,
        )
        manager = snapshots.default_manager()
        snap_sub = _("Using %(manager)s") % {"manager": manager} if manager else _("No snapshot manager found (timeshift/snapper).")
        self._add_switch(options, "purge_snapshot", _("Create snapshot before deleting"), snap_sub)
        self._apply_snapshot_sensitivity()
        options_group = Adw.PreferencesGroup()
        options_group.add(options)
        self._set_expander_arrow(options)
        page.append(options_group)

        # Advanced scan limits live in Settings > Scanning.
        self.purge_progress_bar = Gtk.ProgressBar()
        self.purge_progress_bar.set_visible(False)
        self.purge_progress_bar.set_show_text(False)
        page.append(self.purge_progress_bar)

        self.purge_status = Gtk.Label(label="")
        self.purge_status.set_halign(Gtk.Align.START)
        page.append(self.purge_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.purge_list = Gtk.ListView()
        scroll.set_child(self.purge_list)

        self.purge_empty = Adw.StatusPage(
            title=_("No items to review"),
            description=_("Run a scan to populate the review list."),
        )
        self.purge_empty_page = self.purge_empty
        self.purge_empty_state = self.purge_empty
        self.purge_stack = Gtk.Stack()
        self.purge_stack.add_named(scroll, "list")
        self.purge_stack.add_named(self.purge_empty, "empty")
        self.purge_stack.set_visible_child_name("empty")
        page.append(self.purge_stack)

        self.stack.add_titled_with_icon(self._scrolled_page(page), "purge", _("Purge"), "user-trash-symbolic")

    def _setup_purge_list(self):
        # Stage 2: grouped tree (Gtk.TreeListModel) over PurgeGroup; per-group
        # header check + per-child check; dropdown expand/collapse.
        # flat purge_store kept synced (unchanged _selected_purge_items).
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._purge_setup)
        factory.connect("bind", self._purge_bind)
        factory.connect("unbind", self._purge_unbind)
        self.purge_list.set_factory(factory)
        self._rebuild_purge_tree()

    def _tree_create_children(self, item, _data=None):
        kids = item.children if isinstance(item, PurgeGroup) else None
        if not kids:
            return None
        store = Gio.ListStore.new(GObject.Object)
        for k in kids:
            store.append(k)
        return store

    def _rebuild_purge_tree(self, deleted=None):
        # Phase 3: coalesce bursts of toggles into one idle rebuild.
        if getattr(self, "_rebuilding_tree", False):
            return False
        """(Re)build Gtk.TreeListModel root from purge_groups.

        ``deleted`` (set of values) filters out removed kind=package /
        kind=leftover / kind=dependency children; empty groups dropped; also
        pruned from source ``purge_groups`` so selection stays consistent.

        Re-entrancy guard: ``set_model`` re-binds checks -> ``toggled`` ->
        ``_purge_toggle``; must not rebuild recursively (would loop/OOM).
        """
        deleted = set(deleted or [])
        self._rebuilding_tree = True
        try:
            root = Gio.ListStore.new(PurgeGroup)
            kept_groups = []
            for g in getattr(self, "purge_groups", None) or []:
                package_item = g.package_item
                if package_item is not None and package_item.value in deleted:
                    package_item = None
                deps = [d for d in g.dependencies if d.value not in deleted]
                leftovers = [lft for lft in g.leftovers if lft.value not in deleted]
                # prune source group in place when items were deleted/cleared
                if deleted:
                    g.package_item = package_item
                    g.dependencies = deps
                    g.leftovers = leftovers
                node = PurgeGroup(
                    package=g.package,
                    package_item=package_item,
                    dependencies=deps,
                    leftovers=leftovers,
                    icon=getattr(g, "icon", "") or "",
                )
                if not node.children:
                    continue  # drop empty groups
                kept_groups.append(g)
                root.append(node)
            if deleted:
                self.purge_groups = kept_groups
            tree = Gtk.TreeListModel.new(root, False, True, self._tree_create_children)
            self.purge_list.set_model(Gtk.NoSelection.new(tree))
        finally:
            self._rebuilding_tree = False
        return False

    def _schedule_purge_rebuild(self):
        """Coalesce bursts of toggles into one idle rebuild."""
        if getattr(self, "_rebuild_scheduled", False):
            return
        self._rebuild_scheduled = True
        GLib.idle_add(self._rebuild_purge_tree_scheduled)

    def _rebuild_purge_tree_scheduled(self):
        self._rebuild_scheduled = False
        return self._rebuild_purge_tree()

    def _purge_setup(self, factory, list_item):
        expander = Gtk.TreeExpander()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        check = Gtk.CheckButton()
        box.append(check)
        px = self.PKG_ICON_SIZE_PURGE
        img = Gtk.Image()
        img.set_pixel_size(px)
        img.set_size_request(px, px)
        img.set_hexpand(False)
        img.set_vexpand(False)
        img.set_halign(Gtk.Align.CENTER)
        img.set_valign(Gtk.Align.CENTER)
        box.append(img)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_hexpand(True)
        label.set_xalign(0.0)
        box.append(label)
        expander.set_child(box)
        list_item.set_child(expander)
        list_item.expander = expander
        list_item.check = check
        list_item.label = label
        list_item.pkg_icon = img

        def _purge_path_getter(li=list_item):
            obj = _purge_tree_obj(li.get_item())
            if obj is None or isinstance(obj, PurgeGroup):
                return None
            v = getattr(obj, "value", "") or ""
            if not v:
                return None
            if getattr(obj, "kind", "") == "leftover" or Path(v).is_absolute():
                return v
            return None

        self._add_path_menu(label, _purge_path_getter)
        check.connect("toggled", self._purge_toggle, list_item)

    def _purge_bind(self, factory, list_item):
        row = list_item.get_item()  # Gtk.TreeListRow
        obj = _purge_tree_obj(row)
        check = list_item.check
        label = list_item.label
        img = list_item.pkg_icon
        list_item.expander.set_list_row(row if isinstance(row, Gtk.TreeListRow) else None)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_selectable(True)
        if obj is None:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_purge_bind", _exc)
            return
        if isinstance(obj, PurgeGroup):
            # per-group header check + dropdown header
            # Name (System Package - N dependency - M leftover - <aggregate size>)
            title = self._purge_group_header(obj)
            label.set_text(title)
            label.set_tooltip_text(title)
            check.set_active(self._purge_group_selected(obj))
            check.update_property([Gtk.AccessibleProperty.LABEL], [_("Select group %(name)s") % {"name": title}])
            self._set_purge_row_icon(img, obj)
        else:
            check.set_active(bool(obj.selected))
            # no icon on rows under the expander; header carries it
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_purge_bind", _exc)
            label.set_text(obj.label)
            label.set_tooltip_text(getattr(obj, "tooltip", "") or obj.label)
            check.update_property([Gtk.AccessibleProperty.LABEL], [_("Select %(name)s") % {"name": obj.label}])
            # keep check in sync with selected on external changes (select-all etc.)
            list_item.binding = obj.bind_property(
                "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
            )

    def _set_purge_row_icon(self, img, obj) -> None:
        """Set per-row app icon; empty (nothing shown) when nothing resolves. Never raises."""
        if img is None:
            return
        px = self.PKG_ICON_SIZE_PURGE
        try:
            img.set_pixel_size(px)
            img.set_size_request(px, px)
            try:
                img.set_from_paintable(None)  # clear recycled cell
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_set_purge_row_icon", _exc)
            resolved = self._purge_row_icon(obj)
            if resolved:
                self._set_image_icon(img, resolved, px)
        except Exception:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_set_purge_row_icon", _exc)

    def _purge_row_icon(self, obj):
        """Resolve icon for a PurgeGroup header or PurgeRowItem. Never raises."""
        try:
            if isinstance(obj, PurgeGroup):
                explicit = getattr(obj, "icon", "") or ""
                if explicit:
                    return explicit
                pkg = obj.package_item
                if pkg is not None:
                    return self._purge_row_icon(pkg)
                # ungrouped leftovers group: nothing app-specific
                if obj.package and obj.package_item is None:
                    return None
                if obj.package:
                    return self._resolve_package_icon(obj.package, "", None)
                return None
            kind = getattr(obj, "kind", "") or ""
            ptype = getattr(obj, "package_type", "") or ""
            explicit = getattr(obj, "icon", "") or ""
            src = getattr(obj, "source_path", "") or ""
            if explicit:
                return explicit
            if kind != "package":
                # leftovers / dependencies: no app icon -> nothing shown
                return None
            name = getattr(obj, "value", "") or getattr(obj, "label", "") or ""
            if ptype == "appimage":
                # value is name/stem; source_path (AppImage file) preferred
                return self._resolve_package_icon(name, "appimage", src or None)
            return self._resolve_package_icon(name, ptype, src or None)
        except Exception:
            return None

    def _purge_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None
        list_item.expander.set_list_row(None)

    def _purge_group_header(self, group):
        """Name (System Package - N dependency - M leftover - <aggregate size>)."""
        name = group.package or _("Leftovers")
        bits = []
        if group.package_item is not None and group.package_item.kind == "package":
            ptype = getattr(group.package_item, "package_type", "") or ""
            if ptype == "appimage":
                bits.append(_(ui_text.APPIMAGE))  # AppImage, not "System Package"
            elif ptype == "orphan":
                bits.append(_(ui_text.ORPHAN))  # orphan extra labeling (+ kind=package)
            elif ptype == "flatpak":
                bits.append(_(ui_text.FLATPAK))
            else:
                bits.append(_(ui_text.SYSTEM_PACKAGE))  # kind=package -> "System Package"
        n_dep = len(group.dependencies)
        n_left = len(group.leftovers)
        bits.append(ui_text.count(n_dep, ui_text.DEPENDENCY))
        bits.append(ui_text.count(n_left, "leftover"))
        bits.append(self._group_selected_size(group))
        return f"{name} ({' - '.join(bits)})"

    def _purge_toggle(self, check, list_item):
        if getattr(self, "_rebuilding_tree", False):
            return  # re-entrant toggle during tree rebuild; ignore
        obj = _purge_tree_obj(list_item.get_item())
        if obj is None:
            return
        active = check.get_active()
        if isinstance(obj, PurgeGroup):
            # per-group header check toggles all children
            for child in obj.children:
                child.selected = active
        else:
            obj.selected = active
        self._purge_update_select_button()
        # aggregate size recomputed on any toggle -> rebuild headers (deferred;
        # can't reset model inside the toggled handler); coalesced.
        self._schedule_purge_rebuild()
        try:
            self.purge_list.queue_draw()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_toggle", _exc)

    def _purge_complete_message(self) -> str:
        message = _("Purge complete")
        space_summary = getattr(self, "_purge_space_summary", "")
        if space_summary:
            message += f" - {space_summary}"
        return message

    def _purge_clear_deleted(self, deleted):
        # Flatpak install state may have changed; drop cached `flatpak info`
        self._clear_flatpak_cache()
        if not app_config.gui_settings().get("auto_refresh_after_delete", True):
            summary = self._purge_complete_message()
            self._toast(summary)
            self._notify_finished(summary)
            return False
        deleted_set = {str(value) for value in (deleted or [])}
        i = self.purge_store.get_n_items() - 1
        while i >= 0:
            it = self.purge_store.get_item(i)
            if getattr(it, "value", None) in deleted_set:
                self.purge_store.remove(i)
            i -= 1
        i = self.leftovers_store.get_n_items() - 1
        while i >= 0:
            it = self.leftovers_store.get_item(i)
            if getattr(it, "path", None) in deleted_set:
                self.leftovers_store.remove(i)
            i -= 1
        installed_store = getattr(self, "installed_store", None)
        if installed_store is not None:
            i = installed_store.get_n_items() - 1
            while i >= 0:
                it = installed_store.get_item(i)
                if str(getattr(it, "name", "")) in deleted_set:
                    installed_store.remove(i)
                i -= 1
        appimage_store = getattr(self, "appimage_store", None)
        if appimage_store is not None:
            i = appimage_store.get_n_items() - 1
            while i >= 0:
                it = appimage_store.get_item(i)
                name = str(getattr(it, "name", "") or "")
                path = str(getattr(it, "path", "") or getattr(it, "source_path", "") or "")
                source_path = str(getattr(it, "source_path", "") or "")
                name_stem = os.path.splitext(name)[0]
                path_stem = os.path.splitext(os.path.basename(path))[0] if path else ""
                if (
                    name in deleted_set
                    or name_stem in deleted_set
                    or path in deleted_set
                    or path_stem in deleted_set
                    or source_path in deleted_set
                ):
                    appimage_store.remove(i)
                i -= 1
        self._rebuild_purge_tree(deleted_set)
        self._purge_update_select_button()
        try:
            self._leftovers_update_select_button()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        try:
            self._installed_update_select_button()
            self._installed_filter_changed()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        try:
            self._appimage_update_select_button()
            self._appimage_filter_changed()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        try:
            if hasattr(self, "leftovers_status"):
                self.leftovers_status.set_text(ui_text.found_line(self.leftovers_store.get_n_items(), "leftover"))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        n = self.purge_store.get_n_items()
        self.purge_status.set_text(
                ui_text.sentence(_("%(count)s to review") % {"count": ui_text.count(n, "item")}) if n else ""
            )
        self._update_empty_state("purge")
        self._update_empty_state("installed")
        self._update_empty_state("appimage")
        self._update_empty_state("leftovers")
        summary = self._purge_complete_message()
        self._toast(summary)
        self._notify_finished(summary)
        return False

    def _purge_select_all(self, value):
        for i in range(self.purge_store.get_n_items()):
            self.purge_store.get_item(i).selected = value
        for g in getattr(self, "purge_groups", None) or []:
            for child in g.children:
                child.selected = value
        self.purge_list.queue_draw()
        self._purge_update_select_button()
        self._rebuild_purge_tree()

    def _purge_select_toggle(self, *_args):
        if self._purge_any_selected():
            self._purge_select_all(False)
        else:
            self._purge_select_all(True)

    def _purge_any_selected(self):
        pkgs, leftovers = self._selected_purge_items()
        return bool(pkgs or leftovers)

    def _purge_update_select_button(self):
        btn = getattr(self, "purge_select_all_btn", None)
        if btn is None:
            return
        btn.set_label(_("Deselect selected") if self._purge_any_selected() else _("Select all"))
        del_btn = getattr(self, "purge_delete_btn", None)
        if del_btn is not None:
            del_btn.set_sensitive(self._purge_any_selected())

    def _purge_populate(
        self, packages, leftovers, cancelled=False, truncated=False, extra_leftovers=None, provenance=None
    ):
        # non-destructive merge: snapshot current state before rebuilding
        n0 = self.purge_store.get_n_items()
        prev_selected: dict = {}
        prev_leftovers: list = []
        prev_packages: list = []
        prev_dependencies: list = []
        prev_tags: dict = {}
        prev_leftover_source: dict = {}
        scanned_pkgs = set(packages)
        for i in range(n0):
            cur = self.purge_store.get_item(i)
            prev_selected[(cur.kind, cur.value)] = cur.selected
            prev_tags[(cur.kind, cur.value)] = cur
            if cur.kind == "leftover":
                prev_leftovers.append(cur.value)
                prev_leftover_source[cur.value] = getattr(cur, "source_pkg", "") or ""
            elif cur.kind == "package" and cur.value not in scanned_pkgs:
                prev_packages.append(cur.value)
            elif cur.kind == "dependency":
                prev_dependencies.append(cur)
        # kind=dependency now lives in the grouped model, not flat purge_store;
        # reconcile selection + templates from previous groups too.
        for g in getattr(self, "purge_groups", None) or []:
            for d in g.dependencies:
                prev_dependencies.append(d)
                prev_selected.setdefault(("dependency", d.value), d.selected)

        # Stage 0 provenance (optional; flat fallback when None)
        if provenance is not None:
            self.purge_provenance = provenance
        prov_packages = (provenance or {}).get("packages", {})
        prov_leftover_source = (provenance or {}).get("leftover_source", {})

        # ---- Stage 1 grouped model ----
        # kind=package groups; kind=dependency + kind=leftover children attached.
        # Flat `_items` (kind=package + kind=leftover only) still feeds the
        # untouched widget + `_selected_purge_items` (output identical).
        _items = []
        groups: list = []
        groups_by_pkg: dict = {}
        _ungrouped: list = [None]  # lazily created "" leftovers group

        def _new_group(pkg):
            g = PurgeGroup(package=pkg)
            groups.append(g)
            groups_by_pkg[pkg] = g
            return g

        def _ungrouped_group():
            if _ungrouped[0] is None:
                _ungrouped[0] = _new_group("")
            return _ungrouped[0]

        def _group_for(pkg):
            return groups_by_pkg.get(pkg) or _ungrouped_group()

        # P1-G4: honor persisted `preselect_packages` instead of hardcoded selection.
        try:
            preselect = bool(app_config.gui_settings().get("preselect_packages", False))
        except Exception:
            preselect = False
        # kind=package groups (scanned + kept)
        pkg_items = [
            self._purge_package_item(pkg, prev_selected, prev_tags, prov_packages, preselect) for pkg in packages
        ]
        # kind=package present before but not in this scan's result: keep
        pkg_items += [
            self._purge_package_item(pkg, prev_selected, prev_tags, prov_packages, preselect)
            for pkg in prev_packages
            if pkg not in scanned_pkgs
        ]
        for it in pkg_items:
            if it.value in groups_by_pkg:
                groups_by_pkg[it.value].package_item = it
                continue
            _items.append(it)
            _new_group(it.value).package_item = it

        # kind=dependency children (pacman-only; [] elsewhere) + reconcile prev
        seen_dep = set()  # (source_pkg, value)
        prev_dep_templates = {}
        for prev in prev_dependencies:
            src = getattr(prev, "source_pkg", "") or ""
            prev_dep_templates[(src, prev.value)] = prev

        def _add_dependency(source, value, template=None):
            source = source or ""
            value = str(value or "").strip()
            if not value:
                return
            key = (source, value)
            if key in seen_dep:
                return
            seen_dep.add(key)
            it = PurgeRowItem()
            it.kind = "dependency"
            it.value = value
            it.source_pkg = source
            it.label = f"{ui_text.TAG_DEPENDENCY} {value}"
            it.tooltip = (
                _("Orphaned dependency to remove with %(package)s.") % {"package": source or _("package")}
                if source
                else _("Orphaned dependency to remove.")
            )
            tmpl = template if template is not None else prev_dep_templates.get(key)
            if tmpl is not None:
                it.size = tmpl.size
                it.owner = tmpl.owner
                if tmpl.tooltip:
                    it.tooltip = tmpl.tooltip
                if tmpl.label:
                    it.label = tmpl.label
            # kind=dependency size (pacman -Qi Installed Size; "" elsewhere)
            if not it.size:
                try:
                    it.size = (pacman.package_info(value) or {}).get("Installed Size", "") or ""
                except Exception:
                    it.size = ""
            it.selected = prev_selected.get(("dependency", value), tmpl.selected if tmpl is not None else True)
            _group_for(source).dependencies.append(it)

        for pkg in list(scanned_pkgs):
            for dep in prov_packages.get(pkg, {}).get("dependencies", []) or []:
                _add_dependency(pkg, dep)
        for prev in prev_dependencies:
            src = getattr(prev, "source_pkg", "") or ""
            _add_dependency(src, prev.value, template=prev)

        seen_leftovers = {it.value for it in _items if it.kind == "leftover"}
        # scanned leftovers
        leftover_sources = list(leftovers) + list(extra_leftovers or []) + prev_leftovers
        for p in leftover_sources:
            p = str(p)
            if p in seen_leftovers:
                continue
            seen_leftovers.add(p)
            it = PurgeRowItem()
            it.selected = prev_selected.get(("leftover", p), preselect)
            it.kind = "leftover"
            size = paths.size_label(Path(p))
            owner = pacman.other_owner(str(p)) or "none"
            it.size = size
            it.owner = owner
            it.label = _("%(tag)s %(path)s  (%(size)s, owner: %(owner)s)") % {
                "tag": ui_text.TAG_LEFTOVER,
                "path": p,
                "size": size,
                "owner": owner,
            }
            it.value = p
            it.tooltip = _("Matched because %(path)s is a leftover (owner: %(owner)s, size: %(size)s).") % {"path": p, "owner": owner, "size": size}
            # group leftover under its package (source_pkg); "" = ungrouped
            source = prov_leftover_source.get(p)
            if source is None:
                source = prev_leftover_source.get(p, "")
            it.source_pkg = source or ""
            _items.append(it)
            _group_for(it.source_pkg).leftovers.append(it)

        self.purge_store.splice(0, self.purge_store.get_n_items(), _items)
        self.purge_groups = groups
        self._rebuild_purge_tree()
        n = self.purge_store.get_n_items()
        if cancelled:
            self.purge_status.set_text(ui_text.scan_cancelled(n, "item"))
        elif truncated:
            self.purge_status.set_text(
                ui_text.sentence(
                    _("%(count)s to review (limit reached)") % {"count": ui_text.count(n, "item")}
                )
            )
        else:
            self.purge_status.set_text(
                ui_text.sentence(_("%(count)s to review") % {"count": ui_text.count(n, "item")})
            )
        self._purge_update_select_button()
        self._update_empty_state("purge")

    def _package_exists(self, name):
        """Always True: purge accepts installed, AppImage, or uninstalled-leftover names.

        Kept for call-site compatibility; rejection is intentionally not performed.
        """
        try:
            if pacman.is_installed(name):
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_package_exists", _exc)
        try:
            if self._flatpak_installed(name):
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_package_exists", _exc)
        # `purge` supports uninstalled packages (leftovers) + AppImages.
        try:
            if appimage.find_appimages(name):
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_package_exists", _exc)
        # not rejected: purge can target uninstalled names for leftover cleanup
        return True

    def _on_purge_scan(self, *_args):
        if self.running:
            return
        # re-query `flatpak info` live; don't reuse stale cached results
        self._clear_flatpak_cache()
        # single source of truth: purge_store kind=package.
        # typed entry names are ADDED to the store (deduped); nonexistent
        # names are still allowed for leftover cleanup; scan reports nothing.
        typed = self._split(self._entry_text(self.purge_entry))
        existing = {
            self.purge_store.get_item(i).value
            for i in range(self.purge_store.get_n_items())
            if self.purge_store.get_item(i).kind == "package"
        }
        for name in typed:
            if name in existing:
                continue
            # _package_exists never rejects: purge can target uninstalled
            # names for leftover cleanup. Accept any non-empty token; scan
            # reports if nothing is found.
            pr = PurgeRowItem()
            pr.selected = True
            pr.kind = "package"
            pr.label = f"{ui_text.TAG_PACKAGE} {name}"
            pr.value = name
            pr.tooltip = _("Selected package to remove.")
            self.purge_store.append(pr)
            existing.add(name)
            self._toast(_("Package '%(name)s' added to review list.") % {"name": name})
        pkgs = sorted(existing)
        if not pkgs:
            self._append(_("No package names provided.\n"))
            self._toast(_("No package names provided."))
            return
        if self.purge_deep.get_active() and not self._deep_ack["purge"]:
            self._deep_warning(lambda ok: ok and self._start_purge_scan(pkgs))
            return
        self._start_purge_scan(pkgs)

    def _start_purge_scan(self, pkgs, extra_leftovers=None):
        # `_package_exists` caches per name; reset so scan re-queries live
        self._clear_flatpak_cache()
        deep = self.purge_deep.get_active()
        user_only = self.purge_user.get_active()
        force = self.purge_force.get_active()
        scan_settings = app_config.gui_settings()
        max_results = int(scan_settings.get("max_results", 200))
        max_depth = int(scan_settings.get("max_depth", 3))
        extra_leftovers = list(extra_leftovers or [])

        def target():
            stop = self._stop_event.is_set
            roots = paths.all_roots(not user_only)
            packages = []
            leftovers = []
            truncated = False
            # Stage 0 per-package provenance:
            #   name -> {found, dependencies, size, system_crucial}
            # plus leftover_source: str(path) -> source package name.
            prov_packages: dict = {}
            leftover_source: dict = {}

            def prov_entry(name):
                return prov_packages.setdefault(
                    name, {"found": [], "dependencies": [], "size": "", "system_crucial": False}
                )

            def record_package_meta(entry, name):
                # kind=package tagging: pacman -Qi installed size + system-crucial;
                # would-be orphan dependency children (kind=dependency), pacman-only [] elsewhere.
                try:
                    entry["system_crucial"] = name in pacman.CRITICAL_PACKAGES
                except Exception:
                    entry["system_crucial"] = False
                if entry.get("package_type") == "flatpak":
                    # pacman size/orphan queries don't apply to Flatpak apps
                    entry["size"] = ""
                    entry["dependencies"] = []
                    return
                try:
                    info = pacman.package_info(name) or {}
                    entry["size"] = info.get("Installed Size", "") or ""
                except Exception:
                    entry["size"] = ""
                try:
                    entry["dependencies"] = list(pacman.orphaned_by_removing(name))
                except Exception:
                    entry["dependencies"] = []

            for name in pkgs:
                if stop():
                    break
                if name in pacman.CRITICAL_PACKAGES and not force and pacman.is_installed(name):
                    self._append(
                        _("Refusing to purge critical package %(name)s; enable Force system to override\n")
                        % {"name": repr(name)}
                    )
                    continue
                entry = prov_entry(name)
                # appimage?
                p = Path(name)
                appimage_found = (
                    not pacman.is_installed(name)
                    and not self._flatpak_installed(name)
                    and (appimage.is_appimage_file(p) if p.exists() else bool(appimage.find_appimages(name)))
                )
                if appimage_found:
                    stem = p.stem if p.exists() and p.is_file() else name
                    cands = appimage.find_candidates(stem, deep=deep)
                    leftovers.extend(cands)
                    for c in cands:
                        leftover_source.setdefault(str(c), name)
                    entry["package_type"] = "appimage"  # AppImage, not System Package / [package]
                    continue
                if pacman.is_installed(name) or self._flatpak_installed(name):
                    packages.append(name)
                    if pacman.is_installed(name):
                        cands = candidates.candidates_for_package(name)
                    else:
                        # Flatpak app (not a distro package); mark for UI + routing
                        cands = candidates.simple_candidates(name) | {name}
                        entry["package_type"] = "flatpak"
                    found = scanner.find_leftovers(
                        cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=stop
                    )
                    truncated = truncated or len(found) >= max_results
                    leftovers.extend(found)
                else:
                    cands = candidates.candidates_for_removed(name) | candidates.simple_candidates(name)
                    found = scanner.find_leftovers(
                        cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=stop
                    )
                    truncated = truncated or len(found) >= max_results
                    leftovers.extend(found)
                for pth in found:
                    leftover_source.setdefault(str(pth), name)
                record_package_meta(entry, name)

            # filter leftovers by owners
            installed = pacman.installed_packages()
            filtered = []
            seen = set()
            for pth in leftovers:
                if stop():
                    break
                if str(pth) in seen:
                    continue
                seen.add(str(pth))
                owner = pacman.other_owner(str(pth))
                if owner is not None and owner in installed and owner not in pkgs:
                    continue
                filtered.append(pth)

            # provenance recorded post-filter so `found` matches what is shown
            for entry in prov_packages.values():
                entry["found"] = []
            filtered_source = {}
            for pth in filtered:
                key = str(pth)
                src = leftover_source.get(key, "")
                filtered_source[key] = src
                if src in prov_packages:
                    prov_packages[src]["found"].append(key)
            provenance = {"packages": prov_packages, "leftover_source": filtered_source}

            GLib.idle_add(
                self._purge_populate,
                packages,
                [str(x) for x in filtered],
                stop(),
                truncated,
                extra_leftovers,
                provenance,
            )

        self._launch(target, self.purge_scan_btn)

    def _auto_scan_purge(self):
        """Automatically (re)scan Purge after items are added from other tabs."""
        if self.running:
            # scan in progress; defer re-scan until it finishes
            self._rescan_pending = True
            return
        pkgs = []
        extra_leftovers = []
        n = self.purge_store.get_n_items()
        for i in range(n):
            it = self.purge_store.get_item(i)
            if it.kind == "package":
                pkgs.append(it.value)
            elif it.kind == "leftover":
                extra_leftovers.append(it.value)
        if not pkgs and not extra_leftovers:
            return
        self._start_purge_scan(pkgs, extra_leftovers=extra_leftovers)

    def _flatpak_installed(self, app_id):
        cache = getattr(self, "_flatpak_info_cache", None)
        if cache is None:
            cache = {}
            self._flatpak_info_cache = cache
        if app_id in cache:
            return cache[app_id]
        try:
            cp = subprocess.run(
                ["flatpak", "info", "--show-ref", app_id],
                check=False,
                capture_output=True,
                text=True,
                env=child_env(),
                timeout=flatpak.FLATPAK_QUERY_TIMEOUT,
            )
            ref = (cp.stdout or "").strip().splitlines()[0].strip() if (cp.stdout or "").strip() else ""
            result = cp.returncode == 0 and ref.startswith("app/")
        except (FileNotFoundError, subprocess.TimeoutExpired):
            result = False
        # only cache positive results; re-query live when not installed
        if result:
            cache[app_id] = result
        return result

    def _clear_flatpak_cache(self):
        """Drop cached `flatpak info` results; re-query live next time."""
        self._flatpak_info_cache = {}

    def _selected_purge_items(self):
        """Stage 3: walk purge_groups emitting kind=package/kind=dependency ->
        pkgs, kind=leftover -> leftover paths; dedup. Flat fallback when no
        groups. kind=dependency->pkgs (pacman -Rns double-remove risk: Stage 4)."""
        pkgs = []
        leftovers = []
        seen_pkg = set()
        seen_leftover = set()

        def add_pkg(v):
            if v not in seen_pkg:
                seen_pkg.add(v)
                pkgs.append(v)

        def add_leftover(v):
            if v not in seen_leftover:
                seen_leftover.add(v)
                leftovers.append(Path(v))

        groups = getattr(self, "purge_groups", None) or []
        if groups:
            for g in groups:
                for it in g.children:
                    if not it.selected:
                        continue
                    if it.kind in ("package", "dependency"):
                        add_pkg(it.value)
                    elif it.kind == "leftover":
                        add_leftover(it.value)
        else:
            for i in range(self.purge_store.get_n_items()):
                it = self.purge_store.get_item(i)
                if not it.selected:
                    continue
                if it.kind in ("package", "dependency"):
                    add_pkg(it.value)
                elif it.kind == "leftover":
                    add_leftover(it.value)
        return pkgs, leftovers

    def _selected_purge_pkgs_kinds(self):
        """kind=package (explicit) vs kind=dependency (auto-orphan); order-preserving dedup."""
        out = []
        seen = set()
        for g in getattr(self, "purge_groups", None) or []:
            for it in g.children:
                if not it.selected or it.kind not in ("package", "dependency"):
                    continue
                if it.value in seen:
                    continue
                seen.add(it.value)
                out.append((it.value, it.kind))
        return out

    def _purge_options(self):
        scan_settings = app_config.gui_settings()
        # read persisted safety keys (synced with purge-page widgets); fall
        # back to widgets when unset. Single persisted source of truth.
        def saved(key, widget_value, default):
            val = scan_settings.get(key, _UNSET)
            if val is _UNSET:
                return widget_value
            return val
        return {
            "dry": saved("purge_dry", self.purge_dry.get_active(), False),
            "include_system": saved("include_system_roots", not self.purge_user.get_active(), True),
            "deep": saved("deep_search", self.purge_deep.get_active(), False),
            "force": saved("purge_force", self.purge_force.get_active(), False),
            "trash": saved("trash_mode", self.purge_trash.get_active(), True),
            "orphans": saved("purge_orphans", self.purge_orphans.get_active(), True),
            "max_results": int(scan_settings.get("max_results", 200)),
            "max_depth": int(scan_settings.get("max_depth", 3)),
        }

    def _on_purge_delete_selected(self, *_args):
        if self.running:
            return
        pkgs, leftovers = self._selected_purge_items()
        if not pkgs and not leftovers:
            self._toast(_("Nothing selected."))
            return
        opts = self._purge_options()
        # Stage 4 safety: dedup + explicit kind=package before kind=dependency
        kind_of = dict(self._selected_purge_pkgs_kinds())
        pkgs = self._ordered_remove_pkgs(pkgs, kind_of, remove_orphans=opts["orphans"])
        if opts["dry"]:
            self._start_purge_delete(pkgs, leftovers, opts, None, snapshot=False)
            return
        # `ask_before_delete` no longer skips confirmation/snapshot choice;
        # always `_confirm` + `_snapshot_choice` before destructive delete.
        if not pkgs and opts["trash"]:
            # Trash is recoverable; no snapshot prompt needed.
            self._confirm_delete(pkgs, leftovers, opts, snapshot=False)
            return
        if self._snapshot_requested():
            self._confirm_delete(pkgs, leftovers, opts, snapshot=True)
            return

        def choice(response):
            if response == "snapshot" and self._snapshot_capable():
                self._confirm_delete(pkgs, leftovers, opts, snapshot=True)
            elif response == "delete":
                self._confirm_delete(pkgs, leftovers, opts, snapshot=False)

        self._snapshot_choice(choice)

    def _confirm_delete(self, pkgs, leftovers, opts, snapshot):
        msg = ui_text.purge_summary(len(pkgs), len(leftovers))
        if opts["trash"] and leftovers:
            msg += "\n" + _("Leftover files + AppImages move to trash.")
        if snapshot:
            msg += "\n" + _("A system snapshot is created first.")
        if opts.get("orphans"):
            msg += "\n" + _(
                "Remove orphaned distro packages + Flatpak unused runtimes (flatpak uninstall -y --unused)."
            )
        try:
            flatpak_names = sorted(name for name in pkgs if self._flatpak_installed(name))
        except Exception:
            flatpak_names = []
        if flatpak_names:
            msg += "\n" + _(
                "Flatpak apps: flatpak uninstall -y --delete-data %(names)s; app data removed by Flatpak."
            ) % {"names": ", ".join(flatpak_names)}
            if opts.get("trash"):
                msg += "\n" + _("Flatpak uninstall is permanent; trash applies to leftovers only.")
            if snapshot:
                msg += "\n" + _("System snapshot does not restore `flatpak uninstall --delete-data`.")
        try:
            if app_config.gui_settings().get("warn_critical_packages", True):
                critical = sorted(name for name in pkgs if name in pacman.CRITICAL_PACKAGES)
                if critical:
                    msg += "\n" + _("Critical packages selected: %(names)s") % {"names": ", ".join(critical)}
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_confirm_delete", _exc)
        def start(password):
            self._start_purge_delete(pkgs, leftovers, opts, password, snapshot)

        self._confirm(msg, lambda ok: ok and self._run_privileged(start, opts["dry"]))

    def _start_purge_delete(self, pkgs, leftovers, opts, password, snapshot):
        dry = opts["dry"]

        def target():
            rc = 0
            snapshot_journal = None
            self._purge_space_summary = ""
            if snapshot:
                with privileged(password):
                    snap_result = snapshots.create_snapshot(
                        ", ".join(pkgs) or "leftovers", manager=self._selected_snapshot_manager()
                    )
                if not snap_result:
                    self._append(_("Snapshot failed; nothing deleted.\n"))
                    if not dry:
                        # Do not capture `password`; re-collect it for retry.
                        GLib.idle_add(
                            self._snapshot_failed,
                            lambda: self._run_privileged(
                                lambda pwd: self._start_purge_delete(pkgs, leftovers, opts, pwd, False), False
                            ),
                        )
                    return
                self._toast(_("Snapshot created."))
                snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))

            def progress(current, total, label=None):
                if total:
                    GLib.idle_add(self._set_progress, current / total, label)

            if pkgs:
                rc = operations.remove_packages(
                    pkgs,
                    include_system=opts["include_system"],
                    dry_run=dry,
                    yes=True,
                    remove_orphans=opts["orphans"],
                    deep=opts["deep"],
                    force_system=opts["force"],
                    sudo_password=password,
                    confirm=self._confirm_threadsafe,
                    log=self._append,
                    trash=opts["trash"],
                    should_stop=self._stop_event.is_set,
                    max_results=opts["max_results"],
                    max_depth=opts["max_depth"],
                    leftover_paths=leftovers,
                    progress=progress,
                    snapshot=snapshot_journal,
                )
            elif leftovers:
                rc = operations.delete_paths(
                    leftovers,
                    dry_run=dry,
                    trash=opts["trash"],
                    sudo_password=password,
                    owner_pkg=None,
                    confirm=self._confirm_threadsafe,
                    yes=True,
                    log=self._append,
                    progress=progress,
                    snapshot=snapshot_journal,
                )
            self._append(f"\n[exit {rc}]\n")
            if dry:
                summary = _("Dry run complete") if rc == 0 else _("Dry run complete (exit %(code)s)") % {"code": rc}
                try:
                    self._toast(summary)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "progress", _exc)
                try:
                    self._notify_finished(summary)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "progress", _exc)
            if not dry and rc == 0:
                deleted = [str(p) for p in leftovers] + list(pkgs)
                GLib.idle_add(self._purge_clear_deleted, deleted)

        self._launch(target)

    _purge_group_selected = staticmethod(_purge_group_selected)
    _group_selected_size = staticmethod(_group_selected_size)
    _purge_package_item = staticmethod(_purge_package_item)
    _ordered_remove_pkgs = staticmethod(_ordered_remove_pkgs)
