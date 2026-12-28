![Package Purger](assets/package-purger-logo.png)

<p align="center">
  <a href="https://ko-fi.com/V4A12BRKW3"><img src="assets/ko-fi-button.svg" alt="Support me on Ko-fi" width="223" height="30" /></a>
</p>

# Package Purger

**Remove Linux packages and everything they leave behind.** Package Purger is a
GTK4/libadwaita desktop app with a matching CLI. It removes packages, leftover
config and cache files, AppImages, Flatpak apps, and orphaned dependencies.

> **Warning:** Package Purger can delete system and user files. Use dry-run
> first, prefer trash or snapshots, and review protected paths before deleting.
> Use at your own risk.

![Purge tab](assets/screenshots/purge.png)

## Features

- **Remove packages and leftovers**: purge package data, caches, and config
  files left after uninstalling.
- **Clean up AppImages**: find AppImages and remove them with sidecar data.
- **Remove Flatpak apps and unused runtimes**.
- **Find orphaned packages and dead desktop files**.
- **Recover deleted files** with the built-in trash journal and system snapshots.
- **Safe by default**: dry-run, confirmation prompts, trash, snapshots, and
  protected paths.
- **Built-in themes and translations** for English, German, French, Portuguese,
  Brazilian Portuguese, Russian, and Chinese.
- **MCP server** for agent workflows, dry-run by default.

## Screenshots

| Installed | AppImages |
| --- | --- |
| ![Installed packages tab](assets/screenshots/installed.png) | ![AppImages tab](assets/screenshots/appimages.png) |
| **Leftovers** | **Recovery** |
| ![Leftovers tab](assets/screenshots/leftovers.png) | ![Recovery tab](assets/screenshots/recovery.png) |
| **Settings: Appearance** | **Settings: Behavior** |
| ![Appearance settings](assets/screenshots/settings-appearance.png) | ![Behavior settings](assets/screenshots/settings-behavior.png) |
| **Settings: Safety** | **Settings: Backup & Recovery** |
| ![Safety settings](assets/screenshots/settings-safety.png) | ![Backup and recovery settings](assets/screenshots/settings-backup.png) |
| **Settings: Agent Integration** | **Theme overview** |
| ![Agent integration settings](assets/screenshots/settings-agent.png) | ![Theme overview](assets/screenshots/themes.png) |

## Themes

Package Purger ships 28 built-in color schemes, each with dark and light
variants, plus custom CSS themes. Pick one in **Settings → Appearance → Theme**;
see [Themes](docs/themes.md).

| Catppuccin Dark | Gruvbox Hard Dark | Nord Dark | Rosé Pine Dark |
| --- | --- | --- | --- |
| ![Catppuccin Dark theme](assets/screenshots/themes/catppuccin-dark.png) | ![Gruvbox Hard Dark theme](assets/screenshots/themes/gruvbox-hard-dark.png) | ![Nord Dark theme](assets/screenshots/themes/nord-dark.png) | ![Rosé Pine Dark theme](assets/screenshots/themes/rose-pine-dark.png) |
| **Tokyonight Dark** | **Adwaita Light** | **Catppuccin Light** | **Everforest Light** |
| ![Tokyonight Dark theme](assets/screenshots/themes/tokyonight-dark.png) | ![Adwaita Light theme](assets/screenshots/themes/adwaita-light.png) | ![Catppuccin Light theme](assets/screenshots/themes/catppuccin-light.png) | ![Everforest Light theme](assets/screenshots/themes/everforest-light.png) |

## Installation

Package Purger supports **Arch Linux, Debian/Ubuntu, Fedora/RHEL, openSUSE, and
Alpine Linux**.

Native packages need Python 3.10+, GTK 4.10+, libadwaita 1.5+, PyGObject, and
gobject-introspection. The AppImage bundles its runtime.

Download the latest package from
[GitHub Releases](https://github.com/CutTheMike/package-purger/releases).

### AppImage

No installation needed:

```bash
chmod +x package-purger-gui-*.AppImage
./package-purger-gui-*.AppImage
```

### Native packages

```bash
# Arch Linux
sudo pacman -U package-purger-gui-*-any.pkg.tar.zst

# Debian / Ubuntu
sudo apt install ./package-purger-gui_*_all.deb

# Fedora / RHEL
sudo dnf install ./package-purger-gui-*.fedora.noarch.rpm

# openSUSE
sudo zypper install ./package-purger-gui-*.suse.noarch.rpm

# Alpine
sudo apk add --allow-untrusted ./package-purger-gui-*-noarch.apk
```

### pipx or source

```bash
pipx install --system-site-packages ./package-purger-gui-*-source.zip
package-purger-gui

# Or run from a checkout
./package-purger-gui
python3 -m package_purger --help
```

See [Getting started](docs/getting-started.md) for full setup details.

## Supported systems

Package Purger runs on **Linux** and supports the **pacman, apt, dnf/yum,
zypper, and apk** package managers, plus **Flatpak** apps.

| System | Native package | AppImage |
| --- | --- | --- |
| Arch Linux | Yes (`pacman`) | Yes |
| Debian stable / Ubuntu 24.04 / Pop!_OS 24.04 | Yes (`apt`) | Yes |
| Fedora | Yes (`dnf`) | Yes |
| openSUSE Tumbleweed | Yes (`zypper`) | Yes |
| Alpine Linux | Yes (`apk`) | Not tested |
| Rocky Linux 10 | Yes (`dnf`) | Yes |
| Debian 12 / Ubuntu 22.04 / Pop!_OS 22.04 | - | Yes |
| openSUSE Leap 15.6 | - | Yes |
| Rocky Linux 9 | - | Yes |

The **AppImage** is a portable glibc build and can run on any glibc-based
system in the table, including systems with native packages. It needs FUSE, or
you can run it with `APPIMAGE_EXTRACT_AND_RUN=1`.

Older releases need the **AppImage** because they fall below the native
GTK/libadwaita requirement. Native packages are `noarch` pure Python; arm64
testing is not claimed for release 1.0.3. The AppImage smoke tests in the
1.0.3 matrix ran on the older releases listed above. See the
[1.0.3 release notes](docs/RELEASE-1.0.3.md) for the full test matrix.

## Safety

- **Dry-run** previews every action without changing files.
- Real deletions need **explicit confirmation**.
- Leftovers and AppImages can move to **trash**; package removal is permanent.
- Optional **system snapshots** with Timeshift or Snapper.
- **Protected paths** are blocked automatically.
- **Recovery** restores deleted files from the journal or snapshots.

See [Safety](docs/safety.md) for details.

## Command line

```bash
package-purger-gui                                # Launch the desktop app
python3 -m package_purger remove --dry-run --yes firefox
sudo python3 -m package_purger remove --yes firefox
python3 -m package_purger scan
python3 -m package_purger orphans --dry-run
python3 -m package_purger --help
```

## Agent integration

Package Purger includes a standalone stdio MCP server. It needs no GUI and
opens no network port.

```bash
package-purger-mcp
python3 -m package_purger.mcp
```

Destructive tools are dry-run by default and require explicit permission in
**Settings → Agent Integration → Allow destructive MCP tasks**.

## Documentation

- [Getting started](docs/getting-started.md)
- [GUI guide](docs/gui-guide.md)
- [Safety and recovery](docs/safety.md)
- [Themes](docs/themes.md)
- [Release notes](https://github.com/CutTheMike/package-purger/releases)

## Uninstall

Use **Settings → About → Danger zone → Uninstall Package Purger**.

```bash
python3 -m package_purger self-uninstall --dry-run
python3 -m package_purger self-uninstall
```

![](https://github-view-counter.vercel.app/api?username=package-purger-1)
