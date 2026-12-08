# Safety

Package Purger **can delete system and user files**. Use at your own risk.
Read this page before purging anything. Also see
[docs/distribution/v1-release-audit.md](distribution/v1-release-audit.md) §10.

## Dry run first

**Dry run** prints every action with estimated size and changes nothing. On
the Purge tab, scan, review, then purge. `Total estimated space` shows what a
real run would free. Estimates do not follow symlinks. The CLI equivalent is
`--dry-run`; nothing is modified.

## Confirmation

A real delete shows a summary; **Cancel is the default**. Critical system
packages are listed; purging them needs **Force system** (and confirmation).
Flatpak purges warn that `flatpak uninstall -y --delete-data` is permanent.
Turn off **Ask before deleting** in Settings → Behavior only if you accept
real runs without the dialog. Scan + review still happens.

## What can't be undone

- **Package uninstall is permanent.** Trash applies to leftover files (and
  AppImages when enabled), not to `pacman -R`, `apt remove`, `dnf remove`,
  `zypper remove`, `apk del`, or `flatpak uninstall`.
- **Flatpak `--delete-data`** removes app data permanently; a snapshot does
  not restore it. Unused-runtime cleanup (`flatpak uninstall -y --unused`)
  does not remove app data.
- **Permanent mode** (`--permanent`) deletes leftovers outright. **Trash is
  the default** for `remove`/`purge`/`orphans`/`self`/`appimage purge` — the
  CLI never deletes leftovers permanently without the explicit flag. There is
  no silent permanent delete: if trash can't be used, nothing is silently
  deleted; you choose trash or permanent.
- **Clearing the recovery journal** destroys restore info.

## Trash (recoverable)

With trash on, leftovers + AppImages move to trash instead of being deleted:

- **User paths** on the home filesystem → `~/.local/share/Trash`.
- **Other filesystems** → that filesystem's topdir trash (`$topdir/.Trash/$uid`)
  when usable; never a cross-device copy into home trash.
- **System paths** → quarantine `/var/lib/package-purger/trash/<operation-id>/`
  with `manifest.json` (original path, mode, owner, size, time).
- Symlinks move as links. If a move fails, the file stays in place.
- Trashed items are reported as **Moved to trash**, not counted as freed
  space. Auto-empty trash is optional in Settings → Backup & Recovery.

## Snapshots

Before destructive operations, Package Purger can create a **timeshift** or
**snapper** snapshot when one is installed. Enable **Create snapshot before
deleting**; or answer the snapshot prompt. **Snapshot failure policy**:
**abort** (default; nothing deleted) or **continue**. **Create snapshot now**
in Settings → Backup & Recovery. System snapshots can't restore Flatpak
app-data deletion. Trash-only deletes skip the snapshot prompt.

## Protected paths

Deletion only happens inside known user and system roots, e.g. `~/.config`,
`~/.local`, `~/.cache`, `~/.var`, `/etc`, `/var/lib`, `/var/cache`, `/opt`,
`/usr/share`, and `~`. Never deleted:

- a root directory itself;
- system roots, your home directory, direct children of `/etc`, and critical
  package-manager subtrees;
- anything **symlinked** outside allowed roots (symlink escapes rejected);
- anything owned by **another package**;
- live Flatpak data under `~/.var/app/<app-id>`;
- **Protected paths** (Settings → Safety → Protected paths, always on) and
  **Your protected paths** (paths you add; nothing inside them is deleted);
- deep scans don't enter live Flatpak app data.

Candidate names come from package name, aliases, installed executables, and
desktop entries; generic entries (`include`, `licenses`, locales, `extensions`)
are never used.

## Deep search

**Deep search** recursively searches home directories. It can match folders
belonging to other apps. The GUI warns; choose **Cancel** to turn it off or
**I understand** to keep it on. Limits: Settings → Scanning (max results,
max depth).

## Recovery

Package Purger keeps a **deletion journal** (`deletions.jsonl` in
`~/.local/share/package-purger`) recording what was deleted, where, mode,
owner, size, time, snapshot, and restorable paths. The **Recovery** tab
restores selected/all entries or a snapshot; **Dry-run preview** first.
Restore overwrite policy: ask / never / always. Journal retention is
configurable; app-owned data is removed on self-uninstall last.

## Logging & privileges

All actions and errors go to a rotating log (default
`~/.local/share/package-purger/logs/package-purger.log`). System changes use
`sudo` / root; `SUDO_ASKPASS` is scrubbed from child processes; no shell is
used for Flatpak calls. Remote Control (MTP) is off by default, local-only,
authenticated, dry-run by default.

## Uninstalling Package Purger itself

**Settings → About → Danger zone → Uninstall Package Purger…** or
`python3 -m package_purger self-uninstall`. Removes app-owned data created by
Package Purger itself; optional app-owned scanner leftovers are opt-in
(`--leftovers` / separate GUI choice); protected
paths and files owned by other packages are never touched; a source checkout
is never deleted. AppImage installs keep the
`.AppImage` file unless you opt in. Preview with `--dry-run`.
