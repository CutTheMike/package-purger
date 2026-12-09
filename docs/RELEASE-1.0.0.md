# Package Purger v1.0.0 Release Notes

**Status:** v1.0.0 first release (Phase 5 release engineering; tag `v1.0.0`).
**Repo:** https://github.com/CutTheMike/package-purger
**License:** GPL-2.0-only (`Copyright (c) 2026 cutthemike`)
**Python:** `requires-python >= 3.10`; GTK4 ≥ 4.10 + libadwaita ≥ 1.5 + PyGObject (`python3-gobject`/`python3-gi`/`python-gobject`/`py3-gobject3`) + gobject-introspection for the GUI; Linux (pacman/apt/dnf/zypper/apk); **not sandboxed**; **no AppImage packaging**; **no Flatpak packaging**.

## GUI-only, self-contained `package-purger-gui`

Single pure-Python native package `package-purger-gui`. **No separate `package-purger` CLI-only package.** Full `package_purger` module shipped inside. **CLI in module** (`python3 -m package_purger`; `package-purger-gui` app launcher + cache-refresh helper); no CLI-only artifact. System GTK runtime required (not bundled): `python3>=3.10`, `python3-gobject`, `gtk4>=4.10`, `libadwaita>=1.5`, `gobject-introspection`. Install via **pipx/venv** OR **dnf/zypper/apt/pacman/apk**. Not sandboxed. **No AppImage. No Flatpak.** AppStream `com.packagepurger.Gui.metainfo.xml`. Signed + signed repo for GNOME Software. Fedora COPR `.noarch.rpm`. `AutoReqProv no`.

**noarch pure-Python: no arm64 rebuild; arm-tested on aarch64 when arm test runs.** 5 distros: Arch, Debian/Ubuntu, Fedora/RHEL, openSUSE, Alpine (musl).

## Artifacts (GitHub Releases)

- `package-purger-gui-1.0.0-1-any.pkg.tar.zst` (Arch, `arch=('any')`, noarch)
- `package-purger-gui_1.0.0-1_all.deb` (Debian/Ubuntu, `Architecture:all`)
- `package-purger-gui-1.0.0-1.fedora.noarch.rpm` (Fedora; COPR; signed; `Release: 1`; no `.fcXX`)
- `package-purger-gui-1.0.0-1.suse.noarch.rpm` (openSUSE; OBS; noarch; not `.fcXX`)
- `package-purger-gui-1.0.0-r0-noarch.apk` (Alpine musl; `noarch`; abuild key `*.rsa.pub`)
- `package-purger-gui-1.0.0-source.zip` (reproducible source `.zip`; pipx/venv)
- **`SHA256SUMS`** + **`SHA256SUMS.sig`** (gpg detached armor; key owner CutTheMike; never committed; `sha256sum -c SHA256SUMS`; `gpg --verify SHA256SUMS.sig SHA256SUMS`)

## Version source

git tag `vX.Y.Z` → `pyproject.toml` `version` → installed metadata → `package_purger.__version__`. `scripts/set-version.sh X.Y.Z` stamps everywhere (+AppStream `<release>`); v1.0.0 everywhere; `__version__==1.0.0`.

## Safety

dry-run; protected/allowed roots + symlink/owner checks; `force_system` + confirm; `mtp_allow_destructive` + `yes`; trash no-silent-permanent-delete; snapshot `abort` default + snapshot↔journal; journal; `recover`; `child_env` strip `SUDO_ASKPASS`; askpass scrub; `0600`. Not sandboxed. See `docs/distribution/v1-release-audit.md` §10.

## Build

`scripts/ready-to-ship.sh` — GUI-only self-contained, `bash -n`, tests, stamp `v1.0.0`, per-distro clean target container, `SKIPPED=0`, AppStream validate, install + smoke on intended distro, `SHA256SUMS`, signing, arm64 noarch no-rebuild + arm test. No AppImage. No Flatpak.

## Docs

README per-distro install; `docs/distribution/plan.md`; `docs/gui-settings-draft.md`.
