# RPM spec for Fedora/RHEL/openSUSE. GUI-only single package `package-purger-gui`.
#
#   rpmbuild -ba package-purger.spec   (Source0: python -m build --sdist -> package_purger-X.Y.Z.tar.gz)
#
# Self-contained: ships full `package_purger` module + `package-purger-gui`.
# No separate `package-purger` CLI package; CLI users can clone the repo.
Name:           package-purger-gui
Version:        1.0.0
Release:        1
Summary:        GTK4/libadwaita GUI for Package Purger
License:        GPL-2.0-only
URL:            https://github.com/CutTheMike/package-purger
Source0:        package_purger-%{version}.tar.gz
BuildArch:      noarch
# pip console-scripts shebang on Fedora is /usr/sbin/python3; require `python3`, not the symlink path
%define __requires_exclude ^/usr/sbin/python3$
# noarch pure-Python: do NOT emit `python(abi)=X.Y`; require only `python3`.
AutoReqProv:    no

# ---- build deps ----
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-pip
BuildRequires:  python3-wheel

# ---- runtime (GUI) ----
Requires:       python3 >= 3.10
Requires:       python3-gobject
Requires:       gtk4 >= 4.10
Requires:       libadwaita >= 1.5
Requires:       gobject-introspection
Requires(post): gtk4
Requires(postun): gtk4

%description
GTK4/libadwaita GUI (package-purger-gui), desktop entry, and icons.
Remove packages and all leftover files; scans for leftovers of uninstalled packages.
Self-contained; CLI-only `package-purger` not shipped (clone repo for CLI).

%prep
%autosetup -n package_purger-%{version}

%build
python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w dist .

%install
python3 -m pip install --no-deps --no-cache-dir --no-compile --ignore-installed --prefix="%{buildroot}%{_prefix}" dist/*.whl
# GUI-only: drop the standalone CLI entry; `package-purger-gui` + module remain.
rm -f "%{buildroot}%{_bindir}/package-purger"
# drop bytecode caches
find "%{buildroot}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
find "%{buildroot}" -name '*.py[co]' -delete 2>/dev/null || true

%files
%license LICENSE
%doc README.md
%doc docs/gui-settings-draft.md
%{_bindir}/package-purger-gui
%{_bindir}/package-purger-gui-refresh-desktop-caches
%{_prefix}/lib*/python3*/site-packages/package_purger/
%{_prefix}/lib*/python3*/site-packages/package_purger-*.dist-info
%{_datadir}/applications/com.packagepurger.Gui.desktop
%{_datadir}/icons/hicolor/
%{_datadir}/metainfo/com.packagepurger.Gui.metainfo.xml
%exclude %{_prefix}/lib*/python3*/site-packages/package_purger/__pycache__
%exclude %{_prefix}/lib*/python3*/site-packages/package_purger/__pycache__/*

%post
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q %{_datadir}/applications || :
fi
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :
command -v appstreamcli >/dev/null 2>&1 && appstreamcli refresh-cache --force || :

%postun
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q %{_datadir}/applications || :
fi
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :
command -v appstreamcli >/dev/null 2>&1 && appstreamcli refresh-cache --force || :

%changelog
* Thu Dec 03 2026 Package Purger - 1.0.0-1
- v1.0.0; GUI-only package-purger-gui; self-contained; icon-cache hooks; GTK4>=4.10/libadwaita>=1.5/PyGObject>=3.42
