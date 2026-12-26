![Package Purger](assets/package-purger-logo.png)

<p align="center">
  <a href="https://ko-fi.com/V4A12BRKW3"><img src="assets/ko-fi-button.svg" alt="Support me on Ko-fi" width="223" height="30" /></a>
</p>

> **Disclaimer:** Package Purger **can delete system and user files**. Keep
> **dry-run** first, prefer **trash/snapshots**, and review protected paths.
> Use at your own risk; the author is not responsible for any damage to your
> system or data.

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
- **Localization**: GUI translations for English, Deutsch, Français, Português, Português (Brasil), Русский, and 简体中文 with **Auto (System)** language detection. CLI output, logs, journal entries, exceptions, and JSON stay English.
- **Updates**: optional GitHub Releases check with checksum-verified downloads
  for AppImage self-update and native install guidance.
- **Agent Integration**: standalone stdio MCP server (`package-purger-mcp`),
  no GUI or network port required, dry-run by default.

## Installation

**System GTK runtime required** (not bundled): `python3>=3.10`,
`python3-gobject`, `gtk4>=4.10`, `libadwaita>=1.5`, `gobject-introspection`.
(Per-distro names below; Debian uses `python3-gi`, Alpine `py3-gobject3`.)

Install via **pipx/venv** OR **dnf/zypper/apt/pacman/apk**.

### Native packages (recommended)

Download the artifact for your distro from
[GitHub Releases](https://github.com/CutTheMike/package-purger/releases).

```bash
# Arch Linux (pacman)
sudo pacman -U package-purger-gui-*-any.pkg.tar.zst

# Debian / Ubuntu (apt)
sudo apt install ./package-purger-gui_*_all.deb

# Fedora / RHEL (dnf)  — or `sudo dnf copr enable … && sudo dnf install package-purger-gui`
sudo dnf install ./package-purger-gui-*.fedora.noarch.rpm

# openSUSE (zypper)
sudo zypper install ./package-purger-gui-*.suse.noarch.rpm

# Alpine (apk)
sudo apk add --allow-untrusted ./package-purger-gui-*-noarch.apk
```

System runtime (install once): `python3-gobject gtk4 libadwaita gobject-introspection`.
Packaging sources for every distro are in `packaging/`. `package-purger-gui`
removes system packages and needs the host package manager + privileges; it is
**not** sandboxed.

### AppImage

An AppImage version is also available to download. No installation needed;
make it executable:

```bash
chmod +x package-purger-gui-1.0.3-*.AppImage
```

### pipx / venv / source checkout

Needs Python ≥ 3.10 and system GTK4 ≥ 4.10, libadwaita ≥ 1.5, PyGObject,
gobject-introspection from your distro. Not a sandbox.

Install from the source `.zip` artifact:

```bash
# pipx (system site-packages so it can see system python3-gobject/gtk4/libadwaita)
pipx install --system-site-packages ./package-purger-gui-1.0.3-source.zip
package-purger-gui

# venv
python3 -m venv --system-site-packages venv
venv/bin/pip install ./package-purger-gui-1.0.3-source.zip
venv/bin/package-purger-gui
```

Or run from a source checkout (clone the repo; CLI users use `python3 -m package_purger`
or `./package-purger`; **CLI in module; no CLI-only artifact**):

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

### Release 1.0.3 support matrix

Native packages require Python >= 3.10, PyGObject, GTK >= 4.10,
libadwaita >= 1.5, and gobject-introspection. The AppImage bundles its runtime.

| System | Native package | AppImage | Notes |
| --- | --- | --- | --- |
| Arch Linux (latest) | yes | - | T1 container PASS |
| Debian stable / Ubuntu 24.04 | yes | - | T1 container PASS |
| Fedora latest | yes | - | T1 container PASS; `dnf` 5 |
| openSUSE Tumbleweed | yes | - | T1 container PASS; signed RPM v4+v6 |
| Alpine latest | yes | - | T1 container PASS; `gtk4.0` |
| Rocky Linux 10 | yes | - | RHEL 10 stand-in; non-GUI subset (no Xvfb) |
| Pop!_OS 24.04 | proxy | - | `ubuntu:24.04` library proxy only |
| Debian 12 / Ubuntu 22.04 | - | yes | Below GTK/libadwaita floor; AppImage PASS |
| openSUSE Leap 15.6 | - | yes | AppImage PASS |
| Pop!_OS 22.04 | - | yes | `ubuntu:22.04` library proxy only |
| Rocky Linux 9 | - | yes | RHEL 9 stand-in; AppImage PASS |

- **Architectures**: all native artifacts are `noarch` pure-Python; no arm64
  rebuild is needed. arm64 runtime testing is **not claimed** for 1.0.3 — the
  final gate recorded `SKIPPED` because no aarch64 host or qemu binfmt exists.
- **Real-VM skips**: SELinux-enforcing Rocky/RHEL and COSMIC/Wayland Pop!_OS
  smoke tests need real VMs; containers provide the documented proxy rows.

## Documentation

- [Getting started](docs/getting-started.md) — install, launch, first purge.
- [GUI guide](docs/gui-guide.md) — every tab, settings, screenshots.
- [Safety](docs/safety.md) — dry-run, trash, snapshots, protected paths, recovery.
- [Themes](docs/themes.md) — built-in and custom CSS themes.
- Release notes: [GitHub Releases](https://github.com/CutTheMike/package-purger/releases).

## Command line

The GUI is the focus, but everything works from the terminal:

```bash
package-purger-gui                                # launch GUI (`package-purger-gui` command)
python3 -m package_purger remove --dry-run --yes firefox   # CLI in module; preview
sudo python3 -m package_purger remove --yes firefox        # remove + leftovers
python3 -m package_purger scan                             # find leftovers
python3 -m package_purger orphans --dry-run                # orphaned packages
python3 -m package_purger --help                           # full help
```

## Agent integration (MCP)

Package Purger includes a standalone stdio Model Context Protocol server:

```bash
package-purger-mcp                         # installed console script
python3 -m package_purger.mcp              # module launch (no GUI needed)
./package-purger-gui-1.0.3-*.AppImage --mcp  # AppImage forwarder
```

It speaks newline-delimited JSON-RPC 2.0 on stdin/stdout; logs go to stderr.
Tools cover the app's main workflows:

- Cleanup tasks: `scan_leftovers`, `purge_orphans`, `purge_leftovers`,
  `purge_appimage`, `remove_packages`.
- Trash and recovery: `list_trash`, `restore_trash`, `empty_trash`,
  `list_recovery`, `recover`.
- Snapshots: `list_snapshots`, `snapshot_status`, `create_snapshot`.
- Settings and inspection: `get_settings`, `update_settings`, `list_tasks`,
  `get_logs`.

Operations that change files, packages, snapshots, or config dry-run by
default. A real run requires `dry_run=false`, `yes=true`, and
**Settings → Agent Integration → Allow destructive MCP tasks** enabled (off by
default). Real MCP runs escalate with `pkexec` (desktop polkit prompt).
`update_settings` accepts known GUI settings but cannot change
`mcp_allow_destructive`, so agents cannot grant themselves destructive
permission; `get_settings` omits secret-like fields. Each result includes an
`actions` list with the app wording per item; agents should relay those
wordings and honor `applied` (`false` = no change). No HTTP port, network
listener, or GUI process is required.

## Uninstalling Package Purger

**GUI:** Settings → **About** → **Danger zone → Uninstall Package Purger…**.
**CLI:** `python3 -m package_purger self-uninstall --dry-run` to preview,
`python3 -m package_purger self-uninstall` to run.

![](https://github-view-counter.vercel.app/api?username=package-purger-1)
