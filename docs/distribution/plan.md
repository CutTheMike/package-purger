# Distribution Plan: Package Purger (v1.0.0) — GUI-only, self-contained, native + AppImage, no sandbox, no Flatpak

**Current release status (2026-12-19):** v1.0.2 built, signed, tagged, and
published from clean checkout `ce93054`. All 9 artifacts built with zero skips;
full signed single-command run rc=0 (11 built, 7 native-signed); final full gate
`dist/test-runs/20261219T193025Z/summary.txt` 22 checks, 0 failed. AppImage
audit 2484 entries. RPMs carry v4+v6 OpenPGP signatures. arm64 runtime test
recorded `SKIPPED` (no aarch64 host or qemu binfmt); no arm64 claim.

**Decision (agreed): GUI-only self-contained rework.** No "working split" CLI+GUI. Native packages + **Option B full self-contained AppImage** (`appimage` kind). **Not sandboxed; host package manager + root still required.**

Native packages + **Option B AppImage**. **Not sandboxed.** **Not Flatpak-packaged.** App is **not** sandboxed.

## App intent (non-negotiable)

- **GUI-only `package-purger-gui`.** `package-purger-gui` = `package_purger.gui:main`, `Adw.Application`, `Adw.ApplicationWindow`, `Adw.StyleManager`, built-in light/dark + custom CSS themes, `com.packagepurger.Gui`. **Single self-contained package; no separate `package-purger` CLI-only package.** Full pure-Python `package_purger` module shipped inside.
- **Native packages + Option B AppImage.** `appimage` kind = `scripts/build-appimage.sh`. AppImage **not sandboxed**; bundles Python+PyGObject+GTK4+libadwaita+glibc; still needs host package manager + db + privileges + `/usr` `/etc` `/var` + `xdg-open`; purging packages needs host PM + root. Build needs `appimagetool`+`linuxdeploy`+`linuxdeploy-plugin-gtk`+`patchelf`.
- **Not sandboxed.** Removes **distro packages + leftovers + orphaned deps + AppImages + snapshots + recovery + trash**. Needs **target host package manager + database + hooks + privileges (`sudo`/`pkexec`/polkit) + writable root** + `/usr`/`/etc`/`/var` + `xdg-open` + optional `flatpak`/`btrfs`/`snapper`/`timeshift`. (`package_purger/flatpak.py` = app *purges* Flatpak apps; **not** packaging; no Flatpak packaging emitted; no Flatpak runtime dependency.)
- **CLI in module** (`python3 -m package_purger`; repo-root `package-purger` source-checkout wrapper; `[project.gui-scripts] package-purger-gui` + cache-refresh helper in pyproject) but **no CLI-only artifact**; no standalone `package-purger` console script; native GUI-only packages ship no `package-purger` binary; **CLI users clone repo / use pipx-from-source.**
- **Pure Python 3.10+.** System GUI runtime required (**not bundled for native**, **not self-contained GTK**): `python3>=3.10`, `python3-gobject`, `gtk4>=4.10`, `libadwaita>=1.5`, `gobject-introspection`. Per-distro names below.
- **v1.0.0.** `scripts/set-version.sh`; pyproject + `__version__` + packaging + AppStream `<release>`. native upstream `1.0.0`. **not** `python(abi)`. RPM `Release: 1`, noarch, `package-purger-gui-1.0.0-1.noarch.rpm`. Debian `1.0.0-1` Debian revision separate from upstream `1.0.0`. Alpine `-r0`, Arch `-1`.
- **"Self-contained"** = full app inside one package; **no** separate `package-purger` package dependency; **no** PyPI fetch at runtime; `AutoReqProv no`; `Requires`/`Depends` only on **system runtime** (`python3>=3.10` + GTK4 + libadwaita + PyGObject + gobject-introspection); **no** `postinst` self-`dnf`. Native: system GTK **is** required (not bundled). **AppImage kind** is the exception: full GTK4+libadwaita+Python+PyGObject+glibc bundled inside image.

## ready-to-ship policy

`scripts/ready-to-ship.sh` builds **GUI-only self-contained `package-purger-gui`.**

- **No split** `package-purger` CLI-only package. **No Flatpak.** AppImage kind included. `ALL_KINDS="arch debian fedora suse alpine appimage source"`. `GUI_ONLY` removed (always GUI-only).
- **CLI in module.** not sandboxed.
- **No redundant versions:** RPM **`.noarch.rpm` only**, no `.x86_64`/`.aarch64` renames; Debian `_all`; `arch=('any')`; Alpine `noarch`; pure-Python noarch. `AutoReqProv no`. no `python(abi)`. Fedora `Release: 1` (no `.fcXX`).
- **No false claims:** `SKIPPED` nonzero; **not arm-tested unless arm-tested**; **not signed unless signed**; native **not self-contained GTK** (system GTK required); AppImage kind self-contained GTK but **not sandboxed**; **not Flatpak**.
- **Order:** `bash -n`, tests, stamp `v1.0.0`, build per-distro in **clean target container**, verify `SKIPPED=0`, install + smoke **on intended distro**, AppStream `appstreamcli validate`, `SHA256SUMS`. CLI-in-module smoke. `appstreamcli` + `desktop-file-validate`.
- **Artifact self-check:** package name `package-purger-gui`; `package-purger-gui` entry; full `package_purger` module + `gui/`; `com.packagepurger.Gui.desktop`; `com.packagepurger.Gui.metainfo.xml`; **no** standalone `package-purger`; **no compiled `.so`**; no junk; no tests in binary.

## Formats (GUI-only self-contained; noarch pure-Python; 5 native + source `.zip`)

- **Arch** `package-purger-gui-1.0.0-1-any.pkg.tar.zst` (pacman; `arch=('any')` noarch; `python-gobject`,`gtk4>=4.10`,`libadwaita>=1.5`,`python>=3.10`,`gobject-introspection`; AUR; **no arm rebuild + tested on aarch64**; not noarch-renamed).
- **Debian/Ubuntu** `package-purger-gui_1.0.0-1_all.deb` `Architecture:all` (`python3-gi`,`gir1.2-gtk-4.0>=4.10`,`gir1.2-adw-1>=1.5`,`libgtk-4-1>=4.10`,`libadwaita-1-0>=1.5`,`gobject-introspection`,`python3>=3.10`; apt repo for GNOME Software; **no arm rebuild + tested on arm64**; Debian source package `package-purger-gui`; no `package-purger` CLI).
- **Fedora/RHEL** `package-purger-gui-1.0.0-1.fedora.noarch.rpm` (noarch; `python3>=3.10`,`python3-gobject`,`gtk4>=4.10`,`libadwaita>=1.5`,`gobject-introspection`; `AutoReqProv no`; **no `python(abi)`**; `rpm -i --nosignature` **or** signed; **COPR**; **AppStream `com.packagepurger.Gui.metainfo.xml`**; **signed repo** for GNOME Software; `Release: 1` no `.fcXX`; **no arm rebuild + tested on aarch64**).
- **openSUSE** `package-purger-gui-1.0.0-1.suse.noarch.rpm` (separate `packaging/suse`, `zypper`,`opensuse/tumbleweed`, openSUSE names `libadwaita-1-0>=1.5`,`typelib-1_0-Gtk-4_0`,`typelib-1_0-Adw-1`,`python3-gobject`,`gobject-introspection`,`python3>=3.10`; **not Fedora `.fcXX`**; OBS; noarch).
- **Alpine** `package-purger-gui-1.0.0-r0-noarch.apk` (musl; `python3>=3.10`,`py3-gobject3`,`gtk4.0>=4.10`,`libadwaita>=1.5`,`gobject-introspection`; `arch="noarch"`; abuild key `*.rsa.pub`; `apk add` + key or `--allow-untrusted`; **no `package-purger` CLI base**; **self-contained**; `--prefix=/usr`).
- **Source code on `.zip`** `package-purger-gui-1.0.0-source.zip` (reproducible; full pure-Python source + packaging + docs + tests + AppStream; pipx/venv; NOT sandboxed; NOT Flatpak).

## Install methods

- **pipx:** `pipx install --system-site-packages ./package-purger-gui-X.Y.Z-source.zip` (or `pipx install --system-site-packages package-purger-gui`); needs system `python3-gobject`+gtk4+libadwaita; command `package-purger-gui`; **CLI in module** (`python3 -m package_purger`); **not sandboxed**.
- **venv:** `python3 -m venv --system-site-packages venv && venv/bin/pip install ./package-purger-gui-X.Y.Z-source.zip && venv/bin/package-purger-gui`; needs system `python3-gobject`+gtk4+libadwaita; Python ≥3.10; CLI in module; NOT a sandbox for the app's system-package purging.
- **dnf** (Fedora/RHEL + **COPR**): `dnf install ./package-purger-gui-*.fedora.noarch.rpm` or `dnf copr enable … && dnf install package-purger-gui`; `dnf install --nogpgcheck`/`rpm -i --nosignature` if unsigned.
- **zypper** (openSUSE + OBS): `zypper install <opensuse>.noarch.rpm`.
- **apt** (Debian/Ubuntu + apt repo): `apt install ./package-purger-gui_*_all.deb`.
- **pacman** (Arch + AUR): `pacman -U package-purger-gui-*-any.pkg.tar.zst`.
- **apk** (Alpine): `apk add --repository … package-purger-gui` + key, or `apk add --allow-untrusted ./package-purger-gui-*-noarch.apk`.
- **CLI users clone repo** (`python -m package_purger`, `./package-purger`).

## Signing + repo (for GNOME Software / dnf etc.)

Native `Requires` auto-pulls package deps **only if repo+names+network+root+trust**; **not** root, display, or target package manager. **Not auto-install everything. No `postinst` self-`dnf`.**

- **Not auto-install everything.**
- **RPM:** `rpmsign`+GPG; **noarch**; **AppStream metainfo** (`com.packagepurger.Gui.metainfo.xml`); **COPR**/`createrepo_c` **signed repo**; `dnf copr enable`. Unsigned→`rpm -i --nosignature`. **Fedora COPR `.noarch.rpm`.**
- **Debian:** `dpkg-sig`, **apt repo** + signed `Release`. **Alpine:** abuild key. **Arch:** AUR + signed db. **openSUSE:** OBS + `zypper`.
- **SHA256SUMS**; **SHA256SUMS.sig only if signed**. GPG key owner project maintainer; never commit secret.

## Architectures

- **noarch** pure-Python native = **no rebuild on arm64**; **tested on aarch64/arm64** when arm test runs; **not arm-tested unless tested** (`SKIPPED` honest; `ARM_TEST`). `python(abi)` removed.
- **non-noarch needs aarch64**: nothing non-noarch shipped. **arm64 noarch no rebuild + test.**
- **We ship `package-purger-gui` noarch.** `--arches x86_64 aarch64` retained for arm test selection.

## Not sandboxed / AppImage / no Flatpak

**Not sandboxed.** **AppImage kind** (Option B, `scripts/build-appimage.sh`, not sandboxed; host PM + root still required; `unset GTK_THEME`/`GTK_EXE_PREFIX`; no global `LD_LIBRARY_PATH`; `patchelf` at build). **NOT Flatpak-packaged**; `packaging/flatpak` removed. `package_purger/flatpak.py` kept (purges Flatpak apps; not packaging). `_open_uri` **`xdg-open` first** (`Gtk.show_uri`/Gio warn not raise; `gio-launch-desktop` may be absent); then GTK/GIO/`Gtk.UriLauncher`. `package_purger/appimage.py` kept (purges AppImages; not packaging).

## Status vs ready-to-ship (honest)

Applied: **GUI-only self-contained rework**; **Option B AppImage `appimage` kind + `scripts/build-appimage.sh`**; `xdg-open`-first; RPM noarch-only + `AutoReqProv no`; no `Recommends flatpak`; `bash -n`; tests; Flatpak packaging removed; **source `.zip`**; **AppStream metainfo**; per-format GUI-only self-contained audit; `ARM_TEST`.

v1.0.2 (2026-12-19): local Podman matrix, dummy-package purge checks, and
runtime-floor guard are in place; all native/AppImage artifacts built and
signed; RPM v4+v6 signing and binary Arch `.sig` verified; Alpine abuild key
and output paths handled; existing release output dirs require interactive
overwrite confirmation. `docs/TEST-MATRIX.md` records the 22/0 final gate and
the exact arm64 skip.

Not automated here (documented; user-run, **no CI** — workflows removed by maintainer decision, 2026-12-08): actual GNOME Software repo hosting + signing infra; **Fedora COPR** upload; `createrepo_c` repo generation; OBS/AUR submission; apt repo signing; apk key generation (`abuild-keygen`); **real arm64 hardware test** (arm test runs only when native aarch64 or podman+qemu binfmt is available; otherwise `SKIPPED`); GitHub Actions CI (intentionally not wired). `docs/distribution/plan.md` = target.

`.github/workflows` removed (maintainer decision, 2026-12-08 — the release pipeline is local via `scripts/ready-to-ship.sh`; CI was intentionally not wired). `scripts/build-appimage.sh` restored. `scripts/build-rpm.sh`+`nfpm` kept (auxiliary, GUI-only noarch; canonical = rpmbuild). `packaging/suse` kept. `package_purger/flatpak.py` kept. `package_purger/appimage.py` kept.

## History

GUI-only self-contained rework + native + Option B AppImage. v1.0.0. Prior CLI/CLI-split removed. `python3-gobject`↔`python3-gi`↔`python-gobject`↔`py3-gobject3` per-distro names honest.

2026-12-08: `.github/workflows` deleted (maintainer decision) — no GitHub Actions workflow remains; tests/lint run via `python3 -m pytest` / `pyflakes` locally and releases stay local/scripted.
