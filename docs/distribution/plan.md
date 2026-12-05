# Distribution Plan: Package Purger

Native packages distributed via GitHub Releases.

## Scope

- **Target release:** **v1.0.0** first release (Phase 0 decision; `vX.Y.Z` tags drive later releases).
- App: Python 3.10+ CLI + GTK4/libadwaita GUI.
- Source: `pyproject.toml`, `package_purger/`, bundled `.desktop` + hicolor icons.
- Runtime deps: `python`, `python-gobject`/PyGObject, `gtk4`, `libadwaita`; optional `flatpak`.
- CLI can run without GTK; GUI carries GTK deps.
- **AppImage is input-only for purging, and output-supported for Package Purger itself.** Package Purger can scan/purge AppImage apps and leftovers, and ships a **self-contained GUI AppImage** (`scripts/build-appimage.sh`). The image bundles Package Purger, its CLI backend, Python, PyGObject, GTK4, libadwaita, GI typelibs, GSettings, GTK/GdkPixbuf modules, icons, and assets. No separate Python/PyGObject/GTK4/libadwaita installation is needed. This is an app-runtime guarantee, not a sandbox: package purge still uses the host package manager/database and host privilege backend.

## Package strategy

- **Decision (Phase 0): split.**
  - `package-purger`: CLI/core.
  - `package-purger-gui`: GUI, desktop entry, icons, GTK deps.
- CLI-only installs must not require GTK4/libadwaita/PyGObject.
- **Version source:** git tag `vX.Y.Z` -> `pyproject.toml` `version` -> installed package metadata -> `package_purger.__version__`; native packages read the same version for `Version`/`pkgver`/`version`. Current in-repo source version is `1.0.0` (Phase 4 stamps; `scripts/set-version.sh` stamps everywhere; git tag `vX.Y.Z` → `scripts/set-version.sh` at release, Phase 5).
- Build from sdist/wheel in clean chroots/containers.
- Validate desktop file and icons; update icon caches in package hooks.

## AppImage plan (self-contained app runtime)

- **Artifact:** `package-purger-gui-X.Y.Z-{x86_64,aarch64}.AppImage`, AppImage type 2, built per architecture on a native matching runner. The current local x86_64 artifact is `dist/package-purger-gui-1.0.0-x86_64.AppImage`; `dist/` is generated output, not source. No separate app installation or runtime download is required.
- **Entry point:** `package_purger.gui:main`, wrapped by AppImage `AppRun`; the GUI can invoke its own `sys.executable -m package_purger` helper without finding another `python3` on `PATH`. CLI sources remain included. AppRun sets `PYTHONHOME`, `PYTHONPATH`, `PYTHONDONTWRITEBYTECODE`, `PYTHONNOUSERSITE`, GTK/GI/GSettings/pixbuf paths inside `$APPDIR`, uses bundled `ld-linux`/`--library-path`, and prepends `$APPDIR/usr/bin` to `PATH`; it does not prepend app libraries to child `LD_LIBRARY_PATH`.
- **Bundled runtime:** Python matching the build runtime (>=3.10), complete stdlib needed by the app, `package_purger`, package data/themes/icons, `gi`/PyGObject, Cairo bindings, GTK >=4.10, libadwaita >=1.5, `Gtk-4.0`/`Adw-1` typelibs and other GI typelibs, compiled GSettings schemas, GTK4 modules, GdkPixbuf loaders, fonts/icon support supplied by GTK, shared-library closure, and a **glibc dynamic-loader/libc/libm bundle**. Every Python launch, including `sys.executable -m package_purger`, uses `$APPDIR/usr/lib/ld-linux-*` + `--library-path`, not host `/lib64/ld-linux` or host `libpython`. Bundled `libnss_files`, `libnss_dns`, `libnss_compat`, and `libresolv` are included when present; target-host NSS modules/system data remain available. The app-owned library directory is not prepended to `LD_LIBRARY_PATH` for child processes, preventing host package-manager executables from loading the bundled newer libc. The app is immutable; user config, cache, logs, trash/journal, and snapshots stay outside the image under normal XDG/host locations.
- **Build:** `scripts/build-appimage.sh`. Build host needs Python >=3.10 + pip + setuptools/wheel, system PyGObject, GTK4 + libadwaita development files, `pkg-config`, `glib-compile-schemas`, `appimagetool`, `linuxdeploy`, `linuxdeploy-plugin-gtk`, and base build utilities. The script builds/installs the project wheel with `--no-deps --no-index`, copies system `gi`/PyGObject + Cairo, deploys shared libraries with `DEPLOY_GTK_VERSION=4`, generates AppRun hooks/resources, and emits the type-2 image. Environment: `PYTHON`, `LINUXDEPLOY`, `LINUXDEPLOY_PLUGIN_GTK`, `APPIMAGETOOL`, `OUT_DIR`, `OUTPUT`. `APPIMAGE_EXTRACT_AND_RUN=1` is used for nested AppImage tools. Do not copy `PYTHONPATH`, `PYTHONHOME`, `GTK_PATH`, `GI_TYPELIB_PATH`, `LD_LIBRARY_PATH`, `XDG_DATA_DIRS`, `GSETTINGS_SCHEMA_DIR`, or `GDK_PIXBUF_MODULE_FILE` from the build host; set only bundled paths at runtime. Package manager scanning reads host systems by design.
- **Run:** `chmod +x package-purger-gui-X.Y.Z-x86_64.AppImage && ./package-purger-gui-X.Y.Z-x86_64.AppImage`. AppImage needs a Linux kernel, supported CPU, working temporary directory, and AppImage type-2 runtime integration. FUSE/`fusermount` is needed for direct mounting; `APPIMAGE_EXTRACT_AND_RUN=1 ./….AppImage` or `--appimage-extract-and-run` is the no-FUSE fallback. GUI needs a Wayland compositor or X11/XWayland display. AppImage sets `GDK_BACKEND=wayland,x11` after `linuxdeploy-plugin-gtk`, preferring native GTK4 Wayland and falling back to X11; `PACKAGE_PURGER_GDK_BACKEND=x11` forces X11 and `=wayland` forces Wayland. `libwayland-client` is bundled when available. Xvfb is used for headless smoke tests. Base system utilities and normal display/D-Bus services remain host services; base C library, Python runtime, and GTK4 stack are bundled. `Gtk-3.0.typelib` is removed; there is no GTK3 fallback. **Strict full-purge semantics still require the target host package manager/database, its package scripts/hooks, privilege escalation (`sudo`/`pkexec`/polkit as configured), writable system locations/root, and optional `flatpak`, `btrfs`, `snapper`, `timeshift`, or other backend tools for those features.** Package Purger manages the host system and is not sandboxed; it cannot create packages to remove on a bare host, and it cannot remove host dependencies while itself running without host support. `Package Purger` itself needs no separate installation or external Python/GTK runtime.
- **Release order:** tag/version stamp → build wheel and AppImage from the same source → verify no host-runtime dependency → Xvfb GUI smoke → inspect desktop/icon metadata → collect `SHA256SUMS` → sign checksums → publish AppImage with native packages + sdist/wheel. Preserve executable mode. Pin `appimagetool`, type-2 runtime, `linuxdeploy`, and `linuxdeploy-plugin-gtk` in release CI (including checksums/digests); do not use mutable `continuous` inputs for a reproducible release. Build needs network only to fetch pinned build tools/runtime; generated AppImage does not.
- **Validation:** `desktop-file-validate`; `appimagetool`; `--appimage-extract`; confirm `usr/bin/pythonX.Y`, `usr/lib/libpythonX.Y.so.1.0`, `gi`, `_gi`, `libgtk-4.so.1`, `libadwaita-1.so.0`, `Gtk-4.0.typelib`, `Adw-1.typelib`, `gschemas.compiled`, pixbuf cache, and app data in `$APPDIR`; `ldd` bundled Python/GTK/gi resolves bundled `$APPDIR` libraries before host; launch with `APPIMAGE_EXTRACT_AND_RUN=1`, sanitized `PYTHON*`/`GTK*`/`GI*`/`LD_LIBRARY_PATH`, and no host `python3`, PyGObject, GTK4, or libadwaita on `PATH`; `xvfb-run -a timeout N …`; GUI smoke scans for `Traceback`, `ModuleNotFoundError`, `ImportError`, `NameError`, `AttributeError`; test read-only `scan` on a fixture; verify checksums and reproducible rebuild for the release. The current local smoke launched successfully under Xvfb and stayed alive until `timeout` (`rc=124`), with no app traceback; this is not a replacement for clean-room dependency verification. **CLI-only smoke cannot prove GTK runtime self-containment.**
- **Release CI (remaining wiring):** add `build-appimage-{x86_64,aarch64}` jobs, install pinned build tools + GTK/PyGObject build deps, call `scripts/build-appimage.sh`, run clean-room/Xvfb tests, upload artifacts, and include AppImages in release checksums/upload. Until those jobs are added, AppImage output is available locally via the script, not automatically published by `.github/workflows/release.yml`. Add AppStream metainfo in a follow-up. Do not promise one cross-distro image works on every glibc/architecture; build per arch and test minimum baseline.
- **AppImage purge semantics remain unchanged.** Shipping Package Purger as AppImage does not make other AppImages self-contained; existing `appimage.py` scan/purge behavior, protected roots, dry-run/confirmation, `.home`/`.config`, trash/journal, and `app-manager`/`appman` hints still apply.

## Architectures

- Primary: `x86_64`
- Secondary: `aarch64` / `arm64`
- Assets use arch suffixes:
  - Arch: `...-x86_64.pkg.tar.zst`, `...-aarch64.pkg.tar.zst`
  - Debian: `_all.deb` (Architecture: all; `_amd64`/`_arm64` buildinfo)
  - RPM: `.x86_64.rpm`, `.aarch64.rpm`
  - Alpine: `-x86_64.apk`, `-aarch64.apk`

## GitHub release layout

Tag `vX.Y.Z` triggers CI. Native assets are emitted today; the AppImage entries are target outputs until the remaining AppImage CI wiring below is added:

- `package_purger-X.Y.Z.tar.gz` (sdist)
- `package_purger-X.Y.Z-py3-none-any.whl`
- `package-purger-X.Y.Z-1-x86_64.pkg.tar.zst`
- `package-purger-X.Y.Z-1-aarch64.pkg.tar.zst`
- `package-purger_X.Y.Z-1_all.deb` (Architecture: all; `_amd64`/`_arm64` buildinfo) — `_amd64.deb`/`_arm64.deb` are not emitted; see packaging/debian.
- `package-purger-X.Y.Z-1.x86_64.rpm`
- `package-purger-X.Y.Z-1.aarch64.rpm`
- `package-purger-X.Y.Z-r0-x86_64.apk` (abuild appends `-x86_64`/`-aarch64`)
- `package-purger-X.Y.Z-r0-aarch64.apk`
- `package-purger-gui-X.Y.Z-x86_64.AppImage`
- `package-purger-gui-X.Y.Z-aarch64.AppImage`
- `SHA256SUMS` + signature

## Per-distro plan

### Arch-based

- Artifact: PKGBUILD + `.SRCINFO`, AUR source package.
- Build deps: `python-setuptools` (or `python-build`, `python-installer`).
- Depends: `python>=3.10`, `python-gobject`, `gtk4`, `libadwaita`; optdepends `flatpak`.
- Install: build wheel then install into `$pkgdir`.
- Validate: `namcap`, `makepkg --check`, clean chroot via `devtools`.
- Publish: AUR git push; optional own pacman repo.

### Debian-based

- Artifact: Debian source package.
- Build-Depends: `debhelper-compat (=13)`, `dh-python`, `python3-all`, `python3-setuptools`.
- Depends: `python3 (>=3.10)`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`; Recommends `flatpak`.
- Build: `dh $@ --with python3`.
- Validate: `dpkg-buildpackage`, `lintian`, `piuparts`, autopkgtest.
- Publish: Launchpad PPA or Debian sponsor; `.deb` in GitHub releases.

### Fedora/RHEL-based

- Artifact: RPM spec. **Implemented** at `packaging/rpm/package-purger.spec`.
- BuildRequires: `python3-devel`, `python3-setuptools`, `python3-pip`, `python3-wheel`
  (portable pip build; `%pyproject_wheel`/`%pyproject_install` macros also fine on Fedora).
- Requires: `python3 >= 3.10`, `python3-gobject`, `gtk4`, `libadwaita`, `gobject-introspection`; weak dep `flatpak`.
- Build: `rpmbuild -ba package-purger.spec` (sdist `python_purger-X.Y.Z.tar.gz`; `%autosetup -n package_purger-%{version}`).
- Validate: `rpmbuild`, `mock` clean chroot, `rpmlint`.
- Publish: Copr first, then Fedora/EPEL; RHEL only recent releases due GTK4/libadwaita availability.
- **No rpmbuild available?** `scripts/build-rpm.sh` uses `nfpm` (single static binary) to emit a
  **version-agnostic pure-Python `.rpm`**: app copied to `/usr/share/package-purger`, `sh` wrappers
  `PYTHONPATH=... exec python3 -m package_purger[.gui]`, no `pythonX.Y/site-packages` hardcoding.
  Works on any `python3` version on target. Same runtime `Requires`. Artifact `dist/package-purger-X.Y.Z-1.x86_64.rpm`.
  `packaging/rpm/nfpm.yaml`.
- sdist/wheel artifact names are `package_purger-*`, not `package-purger-*` (setuptools normalization).

### openSUSE

- Artifact: RPM spec for OBS.
- BuildRequires: `python3-devel`, `python3-setuptools`.
- Requires: `python3`, `python3-gobject`, `gtk4`, `libadwaita`.
- Build: OBS `osc build`.
- Validate: `osc build`, `rpmlint`.
- Publish: OBS home project -> official submission after review.

### Alpine (apk)

- Artifact: `APKBUILD`.
- makedepends: `python3`, `py3-setuptools`.
- depends: `python3`, `py3-gobject`, `gtk4`, `libadwaita` (verify exact names).
- Build: `abuild -r`.
- Validate: Alpine container/chroot; GUI smoke tests under `xvfb-run`.
- Publish: Alpine aports PR or private apk repo; sign with abuild key.

## Native package install (GitHub downloads)

Users install downloaded artifact with their package manager:

- Arch: `sudo pacman -U package-purger-*.pkg.tar.zst`
- Debian: `sudo apt install ./package-purger_*.deb`
- Fedora: `sudo dnf install ./package-purger-*.rpm`
- openSUSE: `sudo zypper install ./package-purger-*.rpm`
- Alpine: `sudo apk add --allow-untrusted ./package-purger-*.apk`

Pick asset matching `uname -m` (`x86_64` or `aarch64`/`arm64`).

## CI/CD

Workflow matrix:

1. `build-python`: sdist/wheel + tests.
2. `build-arch`, `build-debian`, `build-fedora`, `build-opensuse`, `build-alpine`: package builds.
3. `build-appimage-{x86_64,aarch64}` (target, see AppImage remaining wiring): self-contained GUI runtime + Xvfb smoke.
4. `release`: create GitHub Release, upload all assets + checksums/signature.

Additional validation before upload:

- `desktop-file-validate`
- package lint (`namcap`, `lintian`, `rpmlint`)
- unit tests
- GUI smoke tests under `xvfb-run`

For ARM64, use native runners or QEMU/binfmt and test in arch-matching containers.

## Resolved decisions (Phase 0 baseline freeze)

- **Target release:** **v1.0.0**.
- **Split vs single package:** **split** `package-purger` (CLI/core) + `package-purger-gui` (GUI + GTK + desktop + icons); CLI-only users install no GTK. (Currently-provisional single-package artifacts are converted in Phase 4.)
- **Distros:** all **5** named distros (Arch-based, Debian-based, Fedora/RHEL-based, openSUSE, Alpine/apk); **RHEL only recent releases** (GTK4/libadwaita availability).
- **Architectures:** **x86_64 + aarch64** (`amd64`/`arm64` native suffixes where a distro uses them); app itself is pure-Python `noarch`.
- **Distribution channel:** **GitHub-only for v1.0.0** — all artifacts on GitHub Releases + `SHA256SUMS` + signature. Native-repo submission (AUR, PPA/Debian sponsor, Copr→Fedora/EPEL, OBS→official, Alpine aports/repo) is **post-v1**, not a v1.0.0 blocker.
- **AppImage:** **input-only for purging + output-supported self-contained GUI distribution**; `scripts/build-appimage.sh` emits `package-purger-gui-X.Y.Z-ARCH.AppImage` with no separate app-runtime installation. AppImage purge behavior remains unchanged.
- **Minimums:** **GTK4 >= 4.10** (`Gtk.FileDialog`), **libadwaita >= 1.5** (`Adw.AlertDialog`), **PyGObject >= 3.42** (`gi.require_version("Adw","1")`); **Python floor 3.10** for the app. GUI minimums are system packages, not pip-declared. Build host for packaging: Python >= 3.10 (`scripts/build-rpm.sh` version read uses `tomllib` → `tomli` → regex → `__version__`; no hard Python >= 3.11 build-host requirement; Phase 4 dropped it).
- **Version source:** git tag `vX.Y.Z` -> `pyproject.toml` -> installed metadata -> `__version__` -> native `Version`/`pkgver`/`version`. v1.0.0 stamped everywhere; in-repo `1.0.0`; release `v1.0.0` tag re-stamps via `scripts/set-version.sh` (Phase 4/5).
- **Signing key owner:** project maintainer **CutTheMike** (repo `github.com/CutTheMike/package-purger`, LICENSE `Copyright (c) 2026 cutthemike`, GPL-2.0-only); release signing key held in CI secrets, never committed; `SHA256SUMS` + signature on every release (implementation Phase 5). Key generation/rotation owned by the maintainer.
- **Alpine musl:** **must be tested** in Alpine containers (Phase 4/6); not assumed.
- **Repo URL:** `https://github.com/CutTheMike/package-purger` (`your-org` placeholder removed; repo URL finalized Phase 4, plan finalized Phase 5).

## Remaining risks (not blocking decisions)

- GTK4/libadwaita availability on older RHEL/Debian LTS; mitigated by minimums + "recent RHEL".
- Native package names for GTK/GI differ by distro and need verification (Phase 4); openSUSE `typelib-1_0-Gtk-4_0`/`typelib-1_0-Adw-1`/`libadwaita-1-0`, Alpine `py3-gobject3`, etc.
- ARM64 runners/containers slower; CI time increases; native runners or QEMU/binfmt.
- Some GTK/PyGObject packages may lag on aarch64.
- Native-repo ownership/submission (post-v1) once GitHub-only v1.0.0 ships.

## App icon / OS-level logo (all distros + installs, GNOME/KDE/Cinnamon/XFCE, X11+Wayland)

- **Canonical artwork** `assets/package-purger-icon.svg` (`package-purger-icon.svg`), byte-identical copy in `package_purger/data/package-purger-icon.svg` + hicolor; generated PNGs 16/24/32/48/64/128/256/512/1024 + `scalable`. **Icon name canonical `com.packagepurger.Gui`** (== app id, Flatpak/GNOME); alias `package-purger`. Shipped both.
- **`.desktop` canonical `com.packagepurger.Gui.desktop`** only; legacy `package-purger.desktop` is not shipped but is still detected for cleanup/uninstall. `Icon=com.packagepurger.Gui`, `StartupWMClass=com.packagepurger.Gui`, `Exec=package-purger-gui`, `StartupNotify=true`. WM_CLASS class `com.packagepurger.Gui`, instance `package-purger`; `_GTK_APPLICATION_ID=com.packagepurger.Gui`.
- **Runtime no-write** `install_icons()` prepends bundled `package_purger/data/icons`; `set_default_icon_name` + per-window `set_icon_name`; applied on `startup`/`activate`; `_show_unsupported` (all non-Arch/Debian/Fedora/SUSE/Alpine distros) covered. `_NET_WM_ICON` + `_GTK_APPLICATION_ID` set (X11 verified).
- **Automatic self-install** `icons.ensure_user_install()` first-run into `$XDG_DATA_HOME` (~/.local/share): applications + hicolor (both names), refresh `gtk-update-icon-cache`/`update-desktop-database`/`kbuildsycoca6|5`. Skips when system-installed; `PACKAGE_PURGER_NO_ICON_INSTALL=1`; never raises. pip venv/pipx/repo-run get OS icons automatically.
- **Packaging**: setuptools package-data + data-files (share/applications + share/icons/hicolor); sdist `recursive-include package_purger/data *` + `assets/package-purger-icon.svg`; RPM (`package-purger-gui`, Fedora+SUSE, rpm+nfpm, staging); Debian `package-purger-gui` + `usr/share/{applications,icons}`; Alpine `-gui` move; Arch `package-purger-gui`; AppImage bundled hicolor + `com.packagepurger.Gui.desktop` + `Icon=com.packagepurger.Gui`; **Flatpak** `packaging/flatpak/com.packagepurger.Gui.yaml` + metainfo (`app-id=com.packagepurger.Gui`, `Icon=com.packagepurger.Gui`, `/app/share/icons/hicolor`, AppStream `launchable`). Cache refresh in every post-install/post-remove (`|| :`).
