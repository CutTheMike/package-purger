# Distribution Plan: Package Purger (v1.0.0) — GUI-only, native, no sandbox, no AppImage

Native packages. **Not Flatpak.** App is **not** sandboxed.

## App intent (non-negotiable)

- **GUI-focus app.** `package-purger-gui` = `package_purger.gui:main`, `Adw.Application`, `Adw.ApplicationWindow`, `Adw.StyleManager`, built-in light/dark + custom CSS themes, `com.packagepurger.Gui`. 
- **No AppImage.** Native packages only.
- **Not sandboxed.** Removes **distro packages + leftovers + orphaned deps + AppImages + snapshots + recovery + trash**. Needs **target host package manager + database + hooks + privileges (`sudo`/`pkexec`/polkit) + writable root** + `/usr`/`/etc`/`/var` + `xdg-open` + optional `flatpak`/`btrfs`/`snapper`/`timeshift`. 
- **NOT Flatpak-packaged** (sandbox blocks purge). `package_purger/flatpak.py` = app *purges* Flatpak apps; not packaging. 
- **CLI included** in module (`package-purger`, `python -m package_purger`) but **no CLI-only artifact**; **CLI users clone repo.** 
- **Pure Python 3.10+.** System GUI runtime required (**not bundled for native**): `python3>=3.10`, `python3-gobject`, `gtk4>=4.10`, `libadwaita>=1.5`, `gobject-introspection`. 
- **v1.0.0.** `scripts/set-version.sh`; pyproject + `__version__` + packaging; native `1.0.0`. **Not** Debian-native `1.0.0-1`; **not** `python(abi)`. 

## ready-to-ship policy

`scripts/ready-to-ship.sh` builds **GUI-only** `package-purger-gui`. 

- **No split** `package-purger` CLI-only package. **No Flatpak.** 
- **No redundant versions:** RPM **`.noarch.rpm` only**, no `.x86_64`/`.aarch64` renames; Debian `_all`; noarch pure-Python. `AutoReqProv no`. 
- **No false claims:** `SKIPPED` nonzero; **not tested on real arm unless tested**; **not signed unless signed**; **not self-contained for native**. 
- **Order:** `bash -n`, tests, stamp `v1.0.0`, build per-distro in **clean target container**, verify `SKIPPED=0`, install + smoke **on intended distro**, `SHA256SUMS`. 

## Formats (x86_64 + aarch64 where real)

- **Arch** `package-purger-gui-1.0.0-1-{x86_64,aarch64}.pkg.tar.zst` (pacman; `python-gobject`,`gtk4`,`libadwaita`,`python>=3.10`; AUR; **not** noarch-renamed-arm-tested). 
- **Debian/Ubuntu** `package-purger-gui_1.0.0_all.deb` `Architecture:all` (`python3-gi`,`gir1.2-gtk-4.0`,`gir1.2-adw-1`,`libgtk-4-1`,`libadwaita-1-0`,`python3>=3.10`; apt repo for GNOME Software). 
- **Fedora/RHEL** `package-purger-gui-1.0.0-1.noarch.rpm` (noarch; `python3`,`python3-gobject`,`gtk4`,`libadwaita`,`gobject-introspection`; `AutoReqProv no`; **no `python(abi)`**; `rpm -i --nosignature` **or** signed; **COPR**; **AppStream `com.packagepurger.Gui.metainfo.xml`** for GNOME Software). 
- **openSUSE** separate `packaging/suse` RPM (`zypper`,`opensuse/tumbleweed`, openSUSE names `libadwaita-1-0`,`typelib-1_0-*`,`python3*-gobject`); **not Fedora `.fcXX`.** 
- **Alpine** `package-purger-gui-1.0.0-r0-{x86_64,aarch64}.apk` (musl; `python3`,`py3-gobject3`,`gtk4`,`libadwaita`; abuild key `*.rsa.pub`; `apk add` + key or `--allow-untrusted`). 


- 
- **Runtime env fixes (applied):** `unset LD_LIBRARY_PATH`, `unset GTK_EXE_PREFIX`, `unset GTK_THEME`; `XDG_DATA_DIRS`,`GI_TYPELIB_PATH`,`GTK_*`,`GSETTINGS_SCHEMA_DIR`,`GDK_BACKEND=wayland,x11`,`PACKAGE_PURGER_GDK_BACKEND`, source `apprun-hooks`; bundled `ld-linux`+`--library-path` for `pythonX.Y.elf` (not global `LD_LIBRARY_PATH`); `PYTHONHOME`,`PYTHONPATH`,`PYTHONDONTWRITEBYTECODE`,`PYTHONNOUSERSITE`,`PATH`. 
- **`gio-launch-desktop`:** app `_open_uri` **`xdg-open` first** (Gtk.show_uri/Gio warn not raise; `gio-launch-desktop` may be absent); then GTK/GIO/`Gtk.UriLauncher`. 

## Signing + repo (for GNOME Software / dnf etc.)

Native `Requires` auto-pulls package deps **only if repo+names+network+root+trust**; **not** root, display, or target package manager. 

- **Not auto-install everything.** No `postinst` self-`dnf`. 
- **RPM:** `rpmsign`+GPG; **noarch**; **AppStream metainfo**; **COPR**/`createrepo_c`; `dnf copr enable`. Unsigned→`rpm -i --nosignature`. 
- **Debian:** `dpkg-sig`, `apt` repo. **Alpine:** abuild key. **Arch:** AUR. **openSUSE:** OBS + `zypper`. 
- `SHA256SUMS`; `SHA256SUMS.sig` **only if signed**. 

## Architectures

- **noarch** pure-Python native = no rebuild on arm64; **NOT arm-tested** unless tested; `python(abi)` removed. 
- We currently ship **x86_64**; `--arches x86_64 aarch64`. 

## Native install (CLI uses cloned repo, not shipped CLI pkg)

- Arch `pacman -U package-purger-gui-*.pkg.tar.zst`
- Debian `apt install ./package-purger-gui_*.deb`
- Fedora `dnf install ./package-purger-gui-*.noarch.rpm` or `sudo rpm -i --nosignature` or **COPR**
- openSUSE `zypper install` openSUSE RPM
- Alpine `apk add` key / `--allow-untrusted`

## Not Flatpak

`packaging/flatpak` removed; Flatpak not emitted; not sandbox. 

## Status vs ready-to-ship (honest)

Already applied: **AppImage dropped**; `xdg-open`-first; RPM noarch-only + `AutoReqProv no`; `bash -n`; 575 tests; Flatpak removed. 

**Not fully implemented in ready-to-ship yet:** hard GUI-only removal of `package-purger` core output **for ALL formats** + self-contained GUI pkg on **Debian/Alpine** (RPM + Arch GUI-only self-contained done); signed repo + **AppStream metainfo** + COPR/apt/OBS; `aarch64`; CI. `docs/distribution/plan.md` = target, not all wired. 

`.github/workflows` removed. `scripts/build-rpm.sh`+`nfpm` kept. `packaging/suse` kept. `package_purger/flatpak.py` kept. 

## History

See `/tmp` backup not needed; prior plan replaced per replan. v1.0.0.
