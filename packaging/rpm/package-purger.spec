# RPM spec for Fedora/RHEL/openSUSE (rpmbuild). Phase 4: split package-purger + package-purger-gui.
#
#   spectool -g -R package-purger.spec        # or: cp package_purger-X.Y.Z.tar.gz SOURCES/
#   rpmbuild -ba package-purger.spec
#
# Source tarball: `python3 -m build --sdist` -> package_purger-X.Y.Z.tar.gz
# (setuptools normalizes the distribution name to `package_purger`).
Name:           package-purger
Version:        1.0.0
Release:        1%{?dist}
Summary:        Remove packages and their leftover files
License:        GPL-2.0-only
URL:            https://github.com/CutTheMike/package-purger
Source0:        package_purger-%{version}.tar.gz
BuildArch:      noarch
# pip console-scripts shebang on Fedora is /usr/sbin/python3; require `python3`, not the symlink path
%define __requires_exclude ^/usr/sbin/python3$

# ---- build deps ----
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-pip
BuildRequires:  python3-wheel
# Fedora portable pyproject macros also fine (pyproject_wheel / pyproject_install).

# ---- CLI core runtime ----
Requires:       python3 >= 3.10
# no GTK/PyGObject required for CLI-only install

%description
Remove packages and all leftover files.
Package Purger scans for and removes leftovers of uninstalled packages.

%package gui
Summary:        GTK4/libadwaita GUI for Package Purger
Requires:       %{name} = %{version}-%{release}
# GTK4 >= 4.10, libadwaita >= 1.5, PyGObject >= 3.42, GI
Requires:       python3-gobject
Requires:       gtk4 >= 4.10
Requires:       libadwaita >= 1.5
Requires:       gobject-introspection
Recommends:     flatpak
Requires(post): gtk4
Requires(postun): gtk4

%description gui
GTK4/libadwaita GUI (package-purger-gui), desktop entry, and icons.

%prep
%autosetup -n package_purger-%{version}

%build
python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w dist .

%install
python3 -m pip install --no-deps --no-cache-dir --no-compile --ignore-installed --prefix="%{buildroot}%{_prefix}" dist/*.whl
# drop bytecode caches
find "%{buildroot}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
find "%{buildroot}" -name '*.py[co]' -delete 2>/dev/null || true

%files
%license LICENSE
%doc README.md
%doc docs/gui-settings-draft.md
%{_bindir}/package-purger
%{_prefix}/lib*/python3*/site-packages/package_purger/
%{_prefix}/lib*/python3*/site-packages/package_purger-*.dist-info
%exclude %{_prefix}/lib*/python3*/site-packages/package_purger/__pycache__
%exclude %{_prefix}/lib*/python3*/site-packages/package_purger/__pycache__/*

%files gui
%license LICENSE
%{_bindir}/package-purger-gui
%{_datadir}/applications/com.packagepurger.Gui.desktop
%{_datadir}/icons/hicolor/
# CLI package ships full package_purger; gui adds entry + assets (rpm splits files by package ownership)

%post gui
# Phase 4: update icon cache + desktop database
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q %{_datadir}/applications || :
fi
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :

%postun gui
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q %{_datadir}/applications || :
fi
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :

%changelog
* Thu Dec 03 2026 Package Purger - 1.0.0-1
- v1.0.0; split package-purger + package-purger-gui; icon-cache hooks; real URL; GTK4>=4.10/libadwaita>=1.5/PyGObject>=3.42
