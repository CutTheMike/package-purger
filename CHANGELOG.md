# Changelog

All notable changes to Package Purger are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.3] - 2026-12-28

### Added
- Add standalone stdio MCP server (`package-purger-mcp` / `python3 -m package_purger.mcp`) with JSON-RPC 2.0 tools for whitelisted tasks, trash/recovery, snapshots, settings, and recent run logs. Mutating tools dry-run by default and require explicit destructive-run permission in Settings → Agent Integration; MCP cannot change that permission switch itself. Results include structured `actions` with app wording and an `applied` flag so agents can report exactly what changed.
- Add GUI-only gettext translations for Deutsch, Français, Português, Português (Brasil), Русский, and 简体中文 alongside the English identity catalog, with endonym labels, `Auto (System)` language detection, and a Language row in Settings. CLI output, logs, journal entries, exception messages, and `--json` output stay English.
- Add GitHub Releases update flow in the CLI (`package-purger update check`) and GUI, with release metadata, checksum verification, optional GPG signature checks, atomic AppImage replacement, and native package-manager guidance.
- Add `--version` CLI flag and stable indexed/plural text helpers.
- Add reproducible screenshot capture harness at `scripts/capture_screenshots.py`.

### Changed
- Replace the local HTTP control server with the standalone stdio MCP server; remove its credentials, ports, HTTP endpoints, and GUI start/stop controls.
- Redesign Settings option-row action buttons as compact buttons; fix Settings search to use visible stack pages and show a `No settings match` placeholder.
- Prune heavy and hidden directories from default AppImage scans; explicit paths still work.
- Release checklist now covers POT freshness, locale compilation, i18n lint, artifact audit, and `--version` smoke.
- Update AppStream metainfo during version stamping: take the release date from the matching changelog heading, accept a release description via `RELEASE_DESCRIPTION` or keep existing text, and validate the XML.
- Refresh README with supported distributions, AppImage portability clarification, and screenshot and theme galleries.

### Fixed
- Resolve user homes and XDG roots from the invoking user under `sudo` across AppImage scans, Flatpak data cleanup, dead-desktop scans, journal/log fallbacks, and trash fallbacks.
- Add bounded timeouts to Flatpak queries, cache refreshes, and uninstall calls so the GUI cannot hang indefinitely.
- Replace deprecated GTK `StyleContext` provider calls with display-level CSS and remove another silent exception handler.
- Normalize user-visible strings, placeholders, and plural forms for translation.
- Harden destructive confirmation gates: require confirmation for AppImage purges when `--yes` is absent, stop declined AppImage prompts from falling through to package removal, and require confirmation for orphan and unused Flatpak cleanup.
- Harden trash restore: reject forged normal trash entries outside allowed roots, preserve quarantine restores, abort when a replace backup fails, bound privileged ownership queries with a 15-second timeout, and restore the journaled trash location, kind, and op id from GUI recovery.
- Resolve APK file owners individually during owner-cache prefetch instead of caching unknown owners.

### Refactor
- Complete AUD-17: remove `package_purger/gui/_legacy.py` and `_compat.py` with the `rebind()` shim; extract explicit modules and mixins for constants, GTK imports, shared helpers, window state, tabs, themes, icons, menus, and output.
- Keep the `package_purger.gui` compatibility facade while using real imports and module state.

### Packaging
- Harden release artifact audits to require all seven compiled gettext catalogs, `package_purger/mcp.py`, and the MCP entry point where expected; reject removed legacy protocol files, test payloads in binary artifacts, and build junk.
- Stamp version 1.0.3 across `pyproject.toml`, package metadata, AppStream metainfo, and distro packaging files.
- Remaster `purge`, `installed`, `appimages`, `leftovers`, `recovery`, and `themes` screenshots; add five Settings screenshots, eight individual theme screenshots, and a 2×2 theme overview. Update README with feature/settings and theme galleries.

## [1.0.2] - 2026-12-19

### Added
- Add local Podman distro test automation (`scripts/test-all.sh`, `scripts/distro-test.sh`), git hook/timer installer, and expanded distro matrix.
- Automate destructive dummy-package purge checks for every native distro row.
- Add cross-distro os-release, package-manager output, locale, restore-guard, and NEVRA fixtures.
- Move the GTK/libadwaita runtime floor to `package_purger.runtime_guard` with a clear AppImage pointer.

### Changed
- Harden package-manager detection and output parsing for apt/dpkg, dnf4/dnf5, zypper, apk, and rpm across derivative distros.
- Run child commands with `LC_ALL=C` / `LANG=C`, and fix cross-distro path, privilege, and trash handling.
- Icon matching now prefers no icon over a wrong icon, with cached ownership checks and Exec/TryExec evidence.
- Recovery uses checkbox multi-select, hides empty/unrecoverable entries, preserves checked keys, and restores only checked paths.
- Bundle AppImage runtime libraries (`libfribidi`, `libharfbuzz`, `libfontconfig`, `libfreetype`, `libstdc++`, `libgcc_s`) and fix Alpine dependency to `gtk4.0>=4.10`.
- Release builder signs RPMs with v4+v6 OpenPGP tags, writes binary Arch `.sig`, supports newer abuild key/output paths, verifies signed artifacts in the distro matrix, and asks before overwriting an existing output directory.
- Stamp version 1.0.2 across `pyproject.toml`, package metadata, AppStream metainfo, and distro packaging files.

### Fixed
- Prevent wrong package icon matches, empty uncorrectable recovery entries, and stale release output directories.
- Fix Alpine and openSUSE RPM installation/signature verification in artifact tests.

## [1.0.1] - 2026-12-16

### Added
- Add 19 paired editor color-scheme themes (38 light/dark variants, 56 total): Ayu, Catppuccin, GitHub, GitHub Default, GitHub High Contrast, Horizon, Material Theme, Min, Night Owl, One, Pierre, Pierre Protanopia & Deuteranopia, Pierre Soft, Pierre Tritanopia, Pierre Vibrant, Plus, Rosé Pine, Slack, and Vitesse.
- Add `scripts/generate_editor_themes.py` for generating built-in editor themes.
- Add focused UX consistency tests and version-consistency tests.
- Add desktop cache refresh helper and native package install hooks.

### Changed
- Settings that follow the system now display **Auto (System)** consistently: color mode, theme, reduce motion, and text scale.
- Normalize Settings option labels to sentence/title casing (`Abort`/`Continue`, `Ask`/`Never`/`Always`, `Short`/`Long`, `Debug`/`Info`/`Warning`/`Error`, `Timeshift`/`Snapper`).
- Remove duplicate **Warn about critical packages** row from Behavior; Safety is the single location.
- Use ellipsis on confirmation-opening buttons (`Clear…`, `Reset…`); normalize error toast punctuation.
- Remove Settings sidebar side border.
- Make trash the default for mutating CLI commands; `--permanent` opts out explicitly.
- Restrict self-uninstall native package removal to the explicit removable-package allowlist.
- Replace remaining pass-only exception handlers with debug logging.
- Move `package-purger-gui` launcher to `#!/usr/bin/env python3`.
- Stamp version 1.0.1 across `pyproject.toml`, package metadata, AppStream metainfo, and distro packaging files.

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
