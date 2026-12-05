# openSUSE OBS RPM spec (zypper). Phase 4. No `%dist`; `%python_sitelib`.
#   osc build / rpmbuild -ba package-purger.spec
Name:           package-purger
Version:        1.0.0
Release:        1
Summary:        Remove packages and their leftover files
License:        GPL-2.0-only
URL:            https://github.com/CutTheMike/package-purger
Source0:        package_purger-%{version}.tar.gz
BuildArch:      noarch
# pip console-scripts shebang; require `python3`, not a symlink path
%define __requires_exclude ^/usr/(sbin|bin)/python3$

BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-pip
BuildRequires:  python3-wheel

Requires:       python3 >= 3.10

%package gui
Summary:        GTK4/libadwaita GUI for Package Purger
Requires:       %{name} = %{version}-%{release}
# openSUSE native names
Requires:       python3-gobject
Requires:       gtk4 >= 4.10
Requires:       typelib-1_0-Gtk-4_0
Requires:       typelib-1_0-Adw-1
Requires:       libadwaita-1-0 >= 1.5
Recommends:     flatpak

%description
Remove packages and all leftover files.

%description gui
GTK4/libadwaita GUI (package-purger-gui), desktop entry, icons.

%prep
%autosetup -n package_purger-%{version}

%build
python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w dist .

%install
python3 -m pip install --no-deps --no-cache-dir --prefix="%{buildroot}%{_prefix}" dist/*.whl
find "%{buildroot}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

%files
%license LICENSE
%doc README.md
%{_bindir}/package-purger
%{python_sitelib}/package_purger/
%{python_sitelib}/package_purger-*.dist-info

%files gui
%license LICENSE
%{_bindir}/package-purger-gui
%{_datadir}/applications/com.packagepurger.Gui.desktop
%{_datadir}/icons/hicolor/

%post gui
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q %{_datadir}/applications || :

%postun gui
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor || :
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q %{_datadir}/applications || :

%changelog
* Thu Dec 03 2026 Package Purger - 1.0.0-1
- v1.0.0; openSUSE names; split; %python_sitelib; no %dist
