# Changelog

All notable changes to Package Purger are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Codebase Structure
- Consolidate byte-identical `assets/` + `package_purger/data/` + scalable icon sources into one canonical source per asset with relative symlinks; retain public paths + packaged outputs.
- Remove stale `docs/gui-settings-draft.md`; preserve current Settings + recovery + restore-policy guidance in `docs/gui-guide.md`; update packaging + code references.
- Correct + complete release checklist for `set-version`, `sha256sums`, `sign-release`, checksum + GPG verification, artifact builds, smoke tests, tagging + publication; document actual side effects.
- Add release-tag version consistency checks (`RELEASE_TAG`, v-prefixed `GITHUB_REF_NAME`) against `pyproject.toml`, `__version__`, + installed metadata when present.

### Type Safety
- Fully type-check `package_purger`, apply strict-ish mypy checks to `operations`, `pkgman`, and `gui._compat`, and add complete annotations + shared types in `operations` + `pkgman`. Add `mypy` to development extras. Fix type-discovered runtime defects in scanning, config normalization, desktop discovery, trash privilege setup, self-uninstall, and split-GUI imports.

### Refactor
- Split monolithic `package_purger.gui` into `gui/` app, tab, widget, theme, icon, and helper modules while preserving the `package_purger.gui` facade, public names, runtime behavior, and legacy patch targets.

### Packaging
- Register `package-purger-gui` as a GUI script and add `package-purger-gui-refresh-desktop-caches` for Freedesktop icon and launcher cache refreshes. Verify package discovery, license/desktop data, sdist/wheel contents, and native cache hooks.

### Chore
- GitHub Actions workflows removed (maintainer decision, 2026-12-08) — CI was never exercised on a runner and the release pipeline is local via `scripts/ready-to-ship.sh`. Tests/lint run locally (`python3 -m pytest`, `pyflakes`); releases stay local/scripted. See `docs/distribution/plan.md`.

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
