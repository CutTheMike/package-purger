# Changelog

All notable changes to Package Purger are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-12-08

First stable release.

### Features
- Purge tab: package scan + leftover file review + delete.
- Installed tab: list installed packages and Flatpak apps.
- AppImages tab: find and remove AppImages and their sidecar data.
- Leftovers tab: find files of packages no longer installed.
- Recovery tab: restore purged files from trash/journal/snapshots.
- Themes: built-in light + dark schemes and custom CSS themes.
- CLI equivalent: `python3 -m package_purger`.

### Safety
- Dry-run default, review step, trash default (no permanent deletion without `--permanent`), protected paths, snapshots.
- `package_purger` installs data files (desktop/metainfo/icons) plus bundled helper scripts.

### Packaging
- Arch/Debian/Fedora/openSUSE/Alpine package artifacts per `packaging/`.
- AppImage build via `scripts/build-appimage.sh`.
