# Package Purger v1.0.1 Release Notes

**Status:** released (tag `v1.0.1`).
**Repo:** https://github.com/CutTheMike/package-purger
**License:** GPL-2.0-only (`Copyright (c) 2026 cutthemike`)
**Python:** `requires-python >= 3.10`; GTK4 >= 4.10 + libadwaita >= 1.5 + PyGObject + gobject-introspection for the GUI; Linux (pacman/apt/dnf/zypper/apk); **not sandboxed**.

## GUI-only, self-contained `package-purger-gui`

Single pure-Python native package `package-purger-gui`. **No separate CLI-only package.** Full `package_purger` module is shipped inside; CLI remains available as `python3 -m package_purger`. System GTK runtime is required (not bundled). Install via **pipx/venv** OR **dnf/zypper/apt/pacman/apk**.

## Highlights

### Built-in themes
- Added 38 new built-in themes from editor color schemes (19 light + 19 dark), bringing the total to **56 themes**.
- New paired themes: Ayu, Catppuccin, GitHub, GitHub Default, GitHub High Contrast, Horizon, Material Theme, Min, Night Owl, One, Pierre, Pierre Protanopia & Deuteranopia, Pierre Soft, Pierre Tritanopia, Pierre Vibrant, Plus, Rosé Pine, Slack, and Vitesse.
- Added `scripts/generate_editor_themes.py` and updated theme notices/docs.

### Settings and UX consistency
- Settings that follow the system now use **Auto (System)** consistently: color mode, theme, reduce motion, and text scale.
- Option labels now use consistent sentence/title casing: `Abort` / `Continue`, `Ask` / `Never` / `Always`, `Short` / `Long`, `Debug` / `Info` / `Warning` / `Error`, `Timeshift` / `Snapper`.
- Removed duplicate **Warn about critical packages** row from Behavior; Safety is the single location.
- Confirmation-opening buttons use ellipsis (`Clear…`, `Reset…`); error toasts have consistent punctuation.
- Removed the Settings sidebar side border.

### Safety and CLI
- `trash` is now the default for mutating CLI commands; `--permanent` opts out explicitly.
- Self-uninstall restricts native package removal to the explicit removable-package list, avoiding removal of unexpected packages.
- Replaced remaining pass-only exception handlers with debug logging.

### Desktop integration and packaging
- Added `package-purger-gui-refresh-desktop-caches` helper and package install hooks for Freedesktop icon/launcher cache refresh.
- `package-purger-gui` launcher now uses `#!/usr/bin/env python3`.
- Version 1.0.1 stamped across `pyproject.toml`, package metadata, AppStream metainfo, and distro packaging files.
- Updated Arch, Fedora, Debian, openSUSE, and Alpine packaging metadata.

### Maintainability, tests, and docs
- Split the monolithic GUI module into `gui/` app, tab, widget, theme, icon, and helper modules while preserving the `package_purger.gui` facade.
- Added/strictly applied mypy checks and fixed type-discovered defects.
- Consolidated duplicate assets into canonical sources with symlinks; cleaned release docs and checklist.
- Added GUI structure/smoke tests, theme isolation, UX consistency tests, packaging metadata tests, and version-consistency tests.
- Removed unused GitHub Actions workflows; release pipeline remains local via `scripts/ready-to-ship.sh`.

## Upgrade notes

- Existing config files remain compatible. Stored enum values are unchanged (for example `theme_mode: "auto"`, `reduce_motion: "system"`); only their display labels changed.
- CLI users relying on permanent deletion must now pass `--permanent`; default behavior moves leftover files to trash.

## Artifacts

Built for v1.0.1:

- `package-purger-gui-1.0.1-1-any.pkg.tar.zst` (+ detached `.sig`)
- `package-purger-gui-1.0.1-1.fedora.noarch.rpm` (+ native signature)
- `package-purger-gui-1.0.1-x86_64.AppImage`
- `package-purger-gui-1.0.1-source.zip`
- `RELEASE-NOTES.md`
- `SHA256SUMS` + `SHA256SUMS.sig`

Verify:

```bash
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.sig SHA256SUMS
```

## Known limitations

- Debian, openSUSE, and Alpine artifacts were not built in the local v1.0.1 release run (container build failures); build/upload them separately if needed.
- arm64 artifacts/tests were not produced (no native aarch64 host or podman+qemu binfmt); noarch packages do not require rebuilds.
- AppImage contents audit returned an empty listing in the local release run; smoke-test the AppImage before publishing.
