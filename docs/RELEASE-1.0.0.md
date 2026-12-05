# Package Purger v1.0.0 Release Notes

**Status:** v1.0.0 first release (Phase 5 release engineering; tag `v1.0.0`).
**Repo:** https://github.com/CutTheMike/package-purger
**License:** GPL-2.0-only (`Copyright (c) 2026 cutthemike`)
**Python:** `requires-python >= 3.10`; GTK4 ≥ 4.10 + libadwaita ≥ 1.5 + PyGObject ≥ 3.42 for the GUI; Flatpak optional; Linux (pacman/apt/dnf/yum/zypper/apk).

## Split packages

- `package-purger` — CLI/core, pure-Python noarch, **no GTK/PyGObject required**.
- `package-purger-gui` — GTK4/libadwaita GUI + `package-purger-gui`, `.desktop`, hicolor icons; icon-cache hooks; depends on `package-purger`.

Both arches `x86_64`/`aarch64` (`_amd64`/`_arm64`, `noarch`, `all`). 5 distros: Arch, Debian/Ubuntu, Fedora/RHEL, openSUSE, Alpine (musl).

## Artifacts (GitHub Releases)

- `package_purger-1.0.0.tar.gz` (sdist)
- `package_purger-1.0.0-py3-none-any.whl`
- Arch `package-purger-1.0.0-1-{x86_64,aarch64}.pkg.tar.zst` + `package-purger-gui-…`
- Debian `package-purger_1.0.0-1_all.deb` (`_amd64`/`_arm64`) + `package-purger-gui_…`
- RPM `package-purger-1.0.0-1.{x86_64,aarch64}.noarch.rpm` (Fedora `.fc*`) + `package-purger-gui-…`; openSUSE `…-1.noarch.rpm`
- Alpine `package-purger-1.0.0-r0.apk` + `package-purger-gui-…` (`-x86_64`/`-aarch64`)
- **`SHA256SUMS`** + **`SHA256SUMS.sig`** (gpg detached, armor; signing key owner CutTheMike; key in CI secrets, never committed; `sha256sum -c SHA256SUMS`; `gpg --verify SHA256SUMS.sig SHA256SUMS`)

## Version source

git tag `vX.Y.Z` → `pyproject.toml` `version` → installed metadata → `package_purger.__version__`. `scripts/set-version.sh X.Y.Z` stamps everywhere; CI `release` on `vX.Y.Z` uses `${GITHUB_REF_NAME#v}`. v1.0.0 everywhere; `__version__==1.0.0`.

## Safety

dry-run; protected/allowed roots + symlink/owner checks; `force_system` + confirm; `mtp_allow_destructive` + `yes`; trash no-silent-permanent-delete; snapshot `abort` default + snapshot↔journal; journal; `recover`; `child_env` strip `SUDO_ASKPASS`; askpass scrub; `0600`. See `docs/distribution/v1-release-audit.md` §10.

## CI (`.github/workflows`)

`build-python` (3.10/3.12/3.14, sdist+wheel, full GTK+xvfb tests + pytest, compileall, pyflakes, desktop-file-validate, xvfb smoke, `SHA256SUMS`); `build-arch`, `build-debian`, `build-fedora`, `build-opensuse`, `build-alpine` (native + aarch64 QEMU); `release` on `vX.Y.Z` (stamp version, build, collect, `SHA256SUMS`, sign, publish).

## Docs

README per-distro install; `docs/distribution/plan.md` finalized; `docs/gui-settings-draft.md`; `docs/distribution/v1-release-audit.md` Phase 0-5.
