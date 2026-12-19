# Getting started

Package Purger is a GTK4 / libadwaita desktop app that removes a package and
everything it leaves behind. This page gets you from install to your first
clean removal. Linux only.

## Requirements

The GUI needs these Python packages / runtime libraries, installed from your
distro (not pip-installed):

- **PyGObject** (`python3-gobject` / `python3-gi` / `python-gobject` /
  `py3-gobject3`)
- **GTK4** (`gtk4` >= 4.10) with `gobject-introspection`
- **libadwaita** (>= 1.5)

Per-distro install examples:

```bash
# Arch (pacman)
sudo pacman -S python-gobject gtk4 libadwaita gobject-introspection

# Debian / Ubuntu (apt)
sudo apt install python3-gi gir1.2-gtk-4.0 libadwaita-1-0 libgtk-4-1

# Fedora (dnf)
sudo dnf install python3-gobject gtk4 libadwaita

# openSUSE (zypper)
sudo zypper install python3-gobject gtk4 libadwaita

# Alpine (apk)
sudo apk add py3-gobject3 gtk4.0 libadwaita gobject-introspection
```


- **GUI**: GTK4 ≥ 4.10, libadwaita ≥ 1.5, PyGObject (`python3-gobject`/`python3-gi`/`python-gobject`/`py3-gobject3`), gobject-introspection, Python ≥ 3.10. System GTK runtime; not sandboxed.
- **Package manager**: pacman (Arch), apt (Debian/Ubuntu), dnf (Fedora/RHEL),
  zypper (openSUSE), or apk (Alpine). Flatpak apps need `flatpak`.
- **Root**: system package changes need `sudo` / root. The GUI asks for a
  password when it needs one. User-only cleanup needs no root.
- **Optional**: timeshift or snapper for system snapshots.

## Install

The simplest path is a native package for your distro. Download the single
GUI-only `package-purger-gui` artifact from
[GitHub Releases](https://github.com/CutTheMike/package-purger/releases).
**No separate `package-purger` CLI-only package**; CLI in module
(`python3 -m package_purger`). Also **pipx/venv** (`--system-site-packages`, system `python3-gobject`) from `package-purger-gui-X.Y.Z-source.zip`.
See [README → Installation](../README.md#installation) for commands per distro
(dnf/zypper/apt/pacman/apk + pipx/venv), and running from a source checkout.

## Launch

```bash
package-purger-gui
```

or pick **Package Purger** in your application menu. From a source checkout:
`./package-purger-gui`.

## Your first purge

1. Open the **Purge** tab.
2. Type a package name in **Package names** (comma or space separated).
3. Turn on **Dry run** (Options → Dry run) and press **Scan**.
4. Review the list: packages and leftover files, with estimated sizes.
5. Untick anything you want to keep.
6. Press **Purge selected**. Nothing runs yet while Dry run is on.
7. Turn **Dry run** off and purge again. A confirmation dialog appears;
   Cancel is the default. With **Create snapshot before deleting** you can
   snapshot first; with **Move leftovers + AppImages to trash** (on by
   default) leftovers go to trash instead of being deleted permanently.

Not sure what a scan will find? Try **Dry run** first. Nothing is changed.

## Find leftovers of removed packages

Open the **Leftovers** tab, press **Scan leftovers**, review, and press
**Add selected to Purge**. Clean up orphaned dependencies with
**Remove orphans** on Purge, or the **Scan orphans** option on Leftovers.

## Changed your mind?

Open the **Recovery** tab and press **Restore selected** or **Restore all**.
Use **Dry-run preview** first. See [Safety](safety.md).

## Next

- [GUI guide](gui-guide.md) — every tab and setting.
- [Safety](safety.md) — what is protected and what can't be undone.
- [Themes](themes.md) — light/dark and custom themes.
