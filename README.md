![Package Purger](assets/package-purger-logo.png)

<p align="center">
  <a href="https://ko-fi.com/V4A12BRKW3"><img src="assets/ko-fi-button.svg" alt="Support me on Ko-fi" width="223" height="30" /></a>
</p>

> **Disclaimer:** Package Purger **can delete system and user files**. Keep
> **dry-run** first, prefer **trash/snapshots**, and review protected paths.
> Use at your own risk; the author is not responsible for any damage to your
> system or data. See safety invariants in `docs/distribution/v1-release-audit.md` §10.

# Package Purger

Package Purger removes a package **and everything it leaves behind**: config,
data, cache, leftovers of packages you already removed, orphaned dependencies,
and AppImages. It is a GTK4 / libadwaita desktop app for Linux, with a matching
command-line tool.

![Purge tab](assets/screenshots/purge.png)

## Features

- **Purge**: type package names, scan, review packages + leftovers, delete.
- **Installed**: list installed distro packages and Flatpak apps, send to Purge.
- **AppImages**: find AppImages, remove them and their sidecar data.
- **Leftovers**: find files of packages no longer installed, send to Purge.
- **Recovery**: restore anything Package Purger deleted, or roll back a snapshot.
- **Safe by default**: dry-run, confirmation, trash, snapshots, protected paths.
- **Themes**: built-in light + dark schemes and custom CSS themes.

## Installation

Package Purger v1.0.0. Linux. Two packages are shipped: `package-purger`
(app + CLI core, no GTK needed) and `package-purger-gui` (GTK4 GUI + icon +
`.desktop`, pulls in `package-purger`). x86_64 and aarch64.

### Native packages (recommended)

Download the artifacts for your distro from
[GitHub Releases](https://github.com/CutTheMike/package-purger/releases),
then install both packages. `SHA256SUMS` and `SHA256SUMS.sig` are included.

```bash
# Arch Linux (pacman)
sudo pacman -U package-purger-*.pkg.tar.zst package-purger-gui-*.pkg.tar.zst

# Debian / Ubuntu (apt)
sudo apt install ./package-purger_*.deb ./package-purger-gui_*.deb

# Fedora / RHEL (dnf)
sudo dnf install ./package-purger-*.rpm ./package-purger-gui-*.rpm

# openSUSE (zypper)
sudo zypper install ./package-purger-*.rpm ./package-purger-gui-*.rpm

# Alpine (apk)
sudo apk add --allow-untrusted ./package-purger-*.apk ./package-purger-gui-*.apk
```

Flatpak packaging is in `packaging/flatpak/` (app id `com.packagepurger.Gui`).
Packaging sources for every distro are in `packaging/`.

### pip (from source or release artifacts)

Needs Python ≥ 3.10. The GUI additionally needs GTK4 ≥ 4.10,
libadwaita ≥ 1.5 and PyGObject ≥ 3.42 from your distro; the native packages
above handle this for you.

```bash
pip install ".[gui]"        # from a source checkout
package-purger-gui
```

Release artifacts `package_purger-1.0.0.tar.gz` and
`package_purger-1.0.0-py3-none-any.whl` can be installed with pip directly.

### Run from a source checkout

```bash
./package-purger-gui                 # GUI
python -m package_purger --help      # CLI
```

## Screenshots

| | |
|---|---|
| ![Purge tab](assets/screenshots/purge.png) | ![Installed tab](assets/screenshots/installed.png) |
| ![AppImages tab](assets/screenshots/appimages.png) | ![Leftovers tab](assets/screenshots/leftovers.png) |
| ![Recovery tab](assets/screenshots/recovery.png) | ![Themes](assets/screenshots/themes.png) |

## Themes

Package Purger has built-in light + dark color schemes and can load custom CSS
themes. Pick one in **Settings → Appearance → Theme**; choose color mode
**Auto / Light / Dark**. See [docs/themes.md](docs/themes.md).

![Themes](assets/screenshots/themes.png)

## Safety

Nothing is deleted without a review step:

- **Dry run** prints every action without changing anything.
- A real delete asks for **confirmation**; Cancel is the default.
- **Leftovers** (and AppImages, when enabled) move to **trash**; package
  uninstall itself is permanent. Trash is recoverable.
- Optional **snapshot** (timeshift/snapper) before deleting; failure aborts.
- **Protected paths** are always kept; add your own in Settings → Safety.
- **Recovery** restores deleted files from the built-in journal.

See [docs/safety.md](docs/safety.md).

## Supported systems

- **Package managers**: Arch Linux (pacman), Debian/Ubuntu (apt),
  Fedora/RHEL (dnf), openSUSE (zypper), Alpine (apk).
- **Formats**: Flatpak apps, AppImages.
- System package changes need `sudo` / root; the GUI asks when needed.

## Documentation

- [Getting started](docs/getting-started.md) — install, launch, first purge.
- [GUI guide](docs/gui-guide.md) — every tab, settings, screenshots.
- [Safety](docs/safety.md) — dry-run, trash, snapshots, protected paths, recovery.
- [Themes](docs/themes.md) — built-in and custom CSS themes.
- Release notes: [docs/RELEASE-1.0.0.md](docs/RELEASE-1.0.0.md).

## Command line

The GUI is the focus, but everything works from the terminal:

```bash
package-purger-gui                                # launch GUI
package-purger remove --dry-run --yes firefox     # preview removal
sudo package-purger remove --yes firefox          # remove + leftovers
package-purger scan                               # find leftovers
package-purger orphans --dry-run                  # orphaned packages
package-purger --help                             # full help
```

## Uninstalling Package Purger

**GUI:** Settings → **About** → **Danger zone → Uninstall Package Purger…**.
**CLI:** `package-purger self-uninstall --dry-run` to preview,
`package-purger self-uninstall` to run.

## License

GPL-2.0-only. See [LICENSE](LICENSE).
