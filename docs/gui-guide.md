# GUI guide

Package Purger has six tabs: **Purge**, **Installed**, **AppImages**,
**Leftovers**, **Recovery**, **Settings**. Launch with `package-purger-gui`.
Every scan button becomes **Cancel** while scanning; Cancel stops at the next
checkpoint. Right-click a path to **Open in file manager**. Toasts confirm
actions.

## Purge

![Purge tab](../assets/screenshots/purge.png)

Type package names (comma or space separated), **Scan**, review, **Purge
selected**. Packages and leftover files are grouped; checkboxes select
individual items or whole groups. Buttons: **Select all**, **Clear results**.

Options (collapsible):

- **Dry run** — print actions without changing anything.
- **User only** — limit to user roots.
- **Deep search** — search home directories more thoroughly (shows a warning).
- **Force system** — allow purging critical system packages.
- **Move leftovers + AppImages to trash** — recoverable; on by default.
  Package uninstall itself is permanent.
- **Remove orphans + unused runtimes** — remove orphaned distro packages;
  Flatpak runs `flatpak uninstall -y --unused`. On by default.
- **Create snapshot before deleting** — timeshift/snapper snapshot first;
  if it fails, nothing is deleted unless you choose "Delete without snapshot".

A real delete shows a summary dialog; **Cancel is the default**. Flatpak apps
are removed with `flatpak uninstall -y --delete-data`, which is permanent.
Root-owned work asks for your password when needed.

## Installed

![Installed tab](../assets/screenshots/installed.png)

**Scan installed** lists installed distro packages (pacman, apt, dnf, yum,
zypper, apk) and Flatpak apps. Filter by name, **Select all**,
**Add selected to Purge**, **Clear results**. Flatpak rows are marked
`[Flatpak]`. No direct Flatpak uninstall — purging goes through the same
Purge flow.

## AppImages

![AppImages tab](../assets/screenshots/appimages.png)

**Scan AppImages** finds AppImage files in common places (`~/Applications`,
`~/Downloads`, `~/AppImages`, `/opt`, `~/.local/bin`). Filter, **Select all**,
**Add selected to Purge**. Purging an AppImage removes its sidecar `.home`
and `.config` directories and Flatpak data under `~/.var/app/<app-id>`;
the AppImage itself goes to trash when trash is on.

## Leftovers

![Leftovers tab](../assets/screenshots/leftovers.png)

**Scan leftovers** finds config/data/cache files of packages or AppImages no
longer installed. Filter by source or path, **Select all**,
**Add selected to Purge** — leftovers are cleaned from the Purge tab, not
deleted here.

Options:

- **User only** — limit to user roots.
- **Deep search** — search home directories more thoroughly (shows a warning).
- **Show unknown** — also show unmatched entries.
- **Find dead .desktop files** — launchers with unavailable executables or
  broken symlinks.
- **Scan orphans** — also list orphaned packages. On by default.

## Recovery

![Recovery tab](../assets/screenshots/recovery.png)

Restore files deleted by Package Purger from its **deletion journal**, or
restore from a **system snapshot**. Buttons: **Refresh**, **Restore selected**,
**Restore all**, **Dry-run preview**, **Cancel**, **Copy paths**. Filter with
the search box; each path shows whether it is **Restorable**. Snapshot
restores use the system snapshot tool. Package uninstall cannot be undone by
restore.

## Settings

Left sidebar with **Search settings**. Subtabs:

- **Appearance** — color mode **Auto (System) / Light / Dark**, **Theme** (see
  [themes.md](themes.md)), **Language**, custom accent color, window and
  accessibility options. Screenshot: `assets/screenshots/themes.png`.
- **Behavior** — move leftovers + AppImages to trash (default on), create
  snapshot before deleting, **Ask before deleting** (default on), include
  system roots, default deep search, show unknown, preselect scan results,
  auto-refresh after delete.
- **Scanning** — max results per package, max depth for deep search.
- **Safety** — snapshot failure policy (**Abort** / **Continue**), journal
  retention, warn about critical packages, relax systemd unit cleanup,
  **Your protected paths**, built-in **Protected paths**.
- **Backup & Recovery** — snapshot manager, create snapshot now, restore
  overwrite policy (**Ask** / **Never** / **Always**), show system paths in
  restore, auto-empty trash, open trash/journal, clear journal.
- **Remote Control** — local HTTP API for scripts; see below.
- **Notifications**, **Diagnostics**, **System Info**.
- **About** — app info, environment, **Updates** (automatic check switch,
  **Check now**, status, download/verify/install actions), **Danger zone →
  Uninstall Package Purger…**. Update checks contact `api.github.com`; see
  [Safety](safety.md#network-access-update-checks).

## Remote Control (MTP)

**Settings → Remote Control → Remote Control (MTP)**: a small local HTTP
server for local scripts and tools. **Off by default.** Set username, password,
port; listens on `127.0.0.1` only. Credentials are stored as a PBKDF2 hash in
`~/.config/package-purger/config.json` (mode `0600`); the password is never
written in plain text. Every request needs HTTP basic auth. Tasks
(`scan_leftovers`, `purge_orphans`, `purge_leftovers`, `purge_appimage`,
`remove_packages`) map to a fixed whitelist; **dry run defaults to true**; a
real run must send `"dry_run": false` and `"yes": true`.

## Language

**Settings → Appearance → Language** defaults to **Auto (System)**. Auto
reads `LANGUAGE`, `LC_ALL`, `LC_MESSAGES`, and `LANG`, strips encoding and
modifier suffixes (`de_DE.UTF-8` → `de_DE`), matches an available catalog by
exact code or language prefix, and falls back to English.

The list always includes **Auto (System)** and **English**, plus each
installed catalog by its endonym (`Deutsch`, `Español`, ...). Package Purger
1.0.3 ships English source text only, so no translated catalog is listed by
default. Changing the language saves the setting and shows
`Language changed. Restart to apply.` with a **Restart now** action; the new
language applies after restart.

The CLI resolves the language the same way. Set `PACKAGE_PURGER_LANG` to force
a language code for tests or debugging. Set `PACKAGE_PURGER_LOCALE_DIR` to
point the loader at a different catalog directory. Logs, journal entries,
exception messages, and `--json` output stay in English.

## Themes

![Themes](../assets/screenshots/themes.png)

Built-in light + dark schemes plus custom CSS themes. **Settings → Appearance
→ Theme**. See [themes.md](themes.md).

## Logging

All actions and errors go to a rotating log
(`~/.local/share/package-purger/logs/package-purger.log` by default). CLI:
`package-purger logs`, `package-purger logs --path`, `package-purger logs
--clear`. **Settings → Diagnostics** has related tools.

## Uninstalling Package Purger

**Settings → About → Danger zone → Uninstall Package Purger…**. Confirmation
explains it is irreversible; app-owned data is removed; optional app-owned scanner
leftovers can be removed separately; AppImage installs keep the `.AppImage` unless you opt in.
CLI equivalent: `python3 -m package_purger self-uninstall`; `--leftovers` opts in.
