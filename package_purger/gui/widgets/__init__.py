"""Reusable GTK list-row and expander model widgets."""

from __future__ import annotations


from gi.repository import GObject


class PurgeRowItem(GObject.Object):
    __gtype_name__ = "PurgeRowItem"
    # kind ∈ {package, leftover, dependency}; kind=dependency is provenance-only
    # data recorded in Stage 0 (not emitted into purge_store until Stage 1).
    selected = GObject.Property(type=bool, default=True)
    kind = GObject.Property(type=str, default="")
    label = GObject.Property(type=str, default="")
    value = GObject.Property(type=str, default="")
    size = GObject.Property(type=str, default="")  # kind=package: pacman -Qi Installed Size
    owner = GObject.Property(type=str, default="")
    tooltip = GObject.Property(type=str, default="")
    system_crucial = GObject.Property(type=bool, default=False)  # kind=package
    source_pkg = GObject.Property(type=str, default="")  # kind=leftover/kind=dependency: parent package
    # kind=package subtype: "" = system package; "appimage"; "orphan"
    package_type = GObject.Property(type=str, default="")
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")
    # source file (e.g. AppImage path) for icon discovery; "" if none
    source_path = GObject.Property(type=str, default="")


class PurgeGroup(GObject.Object):
    """Grouped model (Stage 1) + Stage 2 tree node: a package +
    kind=package / kind=dependency / kind=leftover children.
    ``package==""`` is the ungrouped leftovers group.
    """

    __gtype_name__ = "PurgeGroup"
    package = GObject.Property(type=str, default="")
    package_item = GObject.Property(type=object, default=None)  # kind=package child
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")

    def __init__(self, package="", package_item=None, dependencies=None, leftovers=None, icon=""):
        super().__init__()
        self.package = package
        self.package_item = package_item
        self.dependencies = list(dependencies or [])  # kind=dependency children
        self.leftovers = list(leftovers or [])  # kind=leftover children
        self.icon = icon or ""

    @property
    def kind_package(self) -> PurgeRowItem | None:
        return self.package_item

    @property
    def children(self) -> list[PurgeRowItem]:
        kids: list[PurgeRowItem] = []
        if self.package_item is not None:
            kids.append(self.package_item)
        kids.extend(self.dependencies)
        kids.extend(self.leftovers)
        return kids


class InstalledRowItem(GObject.Object):
    __gtype_name__ = "InstalledRowItem"
    selected = GObject.Property(type=bool, default=False)
    name = GObject.Property(type=str, default="")
    version = GObject.Property(type=str, default="")
    install_date = GObject.Property(type=str, default="")
    reason = GObject.Property(type=str, default="")
    system = GObject.Property(type=str, default="")
    group = GObject.Property(type=str, default="")
    is_orphan = GObject.Property(type=bool, default=False)
    package_type = GObject.Property(type=str, default="")
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")
    source_path = GObject.Property(type=str, default="")


class AppImageRowItem(GObject.Object):
    __gtype_name__ = "AppImageRowItem"
    selected = GObject.Property(type=bool, default=False)
    name = GObject.Property(type=str, default="")
    version = GObject.Property(type=str, default="")
    install_date = GObject.Property(type=str, default="")
    path = GObject.Property(type=str, default="")
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")
    source_path = GObject.Property(type=str, default="")


class LeftoverRowItem(GObject.Object):
    __gtype_name__ = "LeftoverRowItem"
    selected = GObject.Property(type=bool, default=False)
    kind = GObject.Property(type=str, default="")
    source = GObject.Property(type=str, default="")
    path = GObject.Property(type=str, default="")
    size = GObject.Property(type=str, default="")
    owner = GObject.Property(type=str, default="")


class RecoveryEntryItem(GObject.Object):
    __gtype_name__ = "RecoveryEntryItem"
    timestamp = GObject.Property(type=str, default="")
    mode = GObject.Property(type=str, default="")
    packages = GObject.Property(type=str, default="")
    snapshot = GObject.Property(type=str, default="")
    path_count = GObject.Property(type=int, default=0)
    entry_data = GObject.Property(type=object, default=None)
    # WS-4: checkbox multi-select + in-memory entry identity/status.
    selected = GObject.Property(type=bool, default=False)
    status = GObject.Property(type=str, default="")
    recoverable_count = GObject.Property(type=int, default=0)
    entry_key = GObject.Property(type=str, default="")


class RecoveryPathItem(GObject.Object):
    __gtype_name__ = "RecoveryPathItem"
    path = GObject.Property(type=str, default="")
    kind = GObject.Property(type=str, default="")
    size = GObject.Property(type=int, default=0)
    selected = GObject.Property(type=bool, default=True)
    restorable = GObject.Property(type=str, default="")
    # WS-4: in-memory grouping/status; never persisted to the journal.
    entry_key = GObject.Property(type=str, default="")
    group = GObject.Property(type=str, default="")
    available = GObject.Property(type=bool, default=True)
    status = GObject.Property(type=str, default="")
    is_group_header = GObject.Property(type=bool, default=False)
