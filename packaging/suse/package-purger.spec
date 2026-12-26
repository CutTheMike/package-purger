# openSUSE OBS RPM spec (zypper). GUI-only self-contained `package-purger-gui`.
#   osc build / rpmbuild -ba package-purger.spec
#   Source0: python -m build --sdist -> package_purger-X.Y.Z.tar.gz
# noarch pure-Python; system GTK4/libadwaita; NOT sandboxed; no AppImage; no Flatpak.
# Not a separate CLI package; CLI in module (`python3 -m package_purger`).
Name:           package-purger-gui
Version:        1.0.3
Release:        1
Summary:        GTK4/libadwaita GUI for Package Purger (GUI-only)
License:        GPL-2.0-only
URL:            https://github.com/CutTheMike/package-purger
Source0:        package_purger-%{version}.tar.gz
BuildArch:      noarch
# pip console-scripts shebang; require `python3`, not a symlink path
%define __requires_exclude ^/usr/(sbin|bin)/python3$
# noarch pure-Python: do NOT emit `python(abi)`; explicit Requires only
AutoReqProv:    no

# ---- build deps ----
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-pip
BuildRequires:  python3-wheel

# ---- runtime (system GTK4/libadwaita; openSUSE native names) ----
Requires:       python3 >= 3.10
Requires:       python3-gobject
Requires:       gtk4 >= 4.10
Requires:       typelib-1_0-Gtk-4_0
Requires:       typelib-1_0-Adw-1
Requires:       libadwaita-1-0 >= 1.5
Requires:       gobject-introspection

%description
GTK4/libadwaita GUI (package-purger-gui), desktop entry, hicolor icons, AppStream metainfo.
Remove packages and all leftover files; scans for leftovers of uninstalled packages.
Self-contained pure-Python; full `package_purger` module shipped; system GTK runtime.
CLI included in module (`python3 -m package_purger`); no CLI-only artifact.
Not sandboxed; no Flatpak; no AppImage.

%prep
%autosetup -n package_purger-%{version}

%build
python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w dist .

%install
python3 -m pip install --no-deps --no-cache-dir --no-compile --ignore-installed --prefix="%{buildroot}%{_prefix}" dist/*.whl
# GUI-only: drop standalone CLI entry; `package-purger-gui` + module remain.
rm -f "%{buildroot}%{_bindir}/package-purger"
find "%{buildroot}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
find "%{buildroot}" -name '*.py[co]' -delete 2>/dev/null || true

%files
%license LICENSE
%doc README.md
%{_bindir}/package-purger-gui
%{_bindir}/package-purger-gui-refresh-desktop-caches
%{_bindir}/package-purger-mcp
%{_prefix}/lib*/python3*/site-packages/package_purger/
%{_prefix}/lib*/python3*/site-packages/package_purger-*.dist-info
%{_datadir}/applications/com.packagepurger.Gui.desktop
%{_datadir}/icons/hicolor/
%{_datadir}/metainfo/com.packagepurger.Gui.metainfo.xml

%post
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q %{_datadir}/applications || :
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :
command -v appstreamcli >/dev/null 2>&1 && appstreamcli refresh-cache --force || :

%postun
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q %{_datadir}/applications || :
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :
command -v appstreamcli >/dev/null 2>&1 && appstreamcli refresh-cache --force || :

%changelog
* Sat Dec 05 2026 Package Purger - 1.0.0-1
- v1.0.0; GUI-only self-contained package-purger-gui; noarch; openSUSE names; AppStream metainfo; no AppImage; no Flatpak
