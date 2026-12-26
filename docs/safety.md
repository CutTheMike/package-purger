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
used for Flatpak calls. Agent integration uses a standalone stdio MCP server
(`package-purger-mcp` or `python3 -m package_purger.mcp`) with no network
listener. MCP covers cleanup tasks plus trash/recovery, snapshots, and
settings. Read-only list/status tools never change state. Mutating tools
dry-run by default; real destructive or system-changing runs require
`dry_run=false`, `yes=true`, and the **Allow destructive MCP tasks** setting
enabled (off by default). MCP real runs request elevation through `pkexec` so
the desktop polkit agent can prompt; the MCP server never reads passwords or
uses `sudo` askpass. `update_settings` cannot change `mcp_allow_destructive`,
and `get_settings` omits secret-like fields. MCP results include structured
`actions` with app `wording` and an `applied` flag, so agents can report
exactly what was removed, trashed, restored, created, changed, or only
previewed.

## Uninstalling Package Purger itself

**Settings → About → Danger zone → Uninstall Package Purger…** or
`python3 -m package_purger self-uninstall`. Removes app-owned data created by
Package Purger itself; optional app-owned scanner leftovers are opt-in
(`--leftovers` / separate GUI choice); protected
paths and files owned by other packages are never touched; a source checkout
is never deleted. AppImage installs keep the
`.AppImage` file unless you opt in. Preview with `--dry-run`.

## Network access (update checks)

Package Purger does not phone home or send telemetry. Its only outbound
network feature is the optional GitHub Releases update check:

- Update checks contact `api.github.com` (`CutTheMike/package-purger` latest
  release metadata). Release metadata includes version, notes, and asset
  names, sizes, and download URLs.
- Downloads come from `github.com/CutTheMike/package-purger/releases`. No
  GitHub token is used or stored.
- Automatic checks are on by default and run at most once per 24 hours.
  Turn off **Settings → About → Updates → Check for updates automatically**
  to disable automatic checks; the toggle also blocks `package-purger update
  check`. Manual checks bypass the 24-hour throttle but still honor the
  off switch.
- Check state is cached in
  `$XDG_CACHE_HOME/package-purger/update-check.json` (fallback
  `~/.cache/package-purger/update-check.json`). Set
  `PACKAGE_PURGER_NO_NETWORK=1` to block all update-check HTTP calls.
- Downloaded updates are verified against the release's `SHA256SUMS`
  before use. A missing checksum entry or hash mismatch fails and deletes
  the partial file. If `gpg` is installed and the maintainer key
  `D573AAFE35E8FB9F8C8A204AF205ECAFAF030951` is already in the keyring,
  `SHA256SUMS.sig` is verified too; keys are never imported automatically.
- Native package updates are only downloaded and verified into the user
  cache. Package Purger shows the exact package-manager command and never
  runs `sudo`, overwrites package-manager files, or installs without explicit
  user action.
- AppImage updates use the same-directory download, verification, and
  atomic replacement path, keeping the previous file as `<name>.old` until
  the next successful start. No AppImage update is installed unless you
  confirm the download dialog.
