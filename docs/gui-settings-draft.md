# GUI Settings Draft

Original vision document referenced by `gui.py` ("Ordered GTK4/libadwaita GUI
settings" organized groups). The shipped GUI implements these groups in
`package_purger/config.py` (`GUI_SETTING_GROUPS`, `DEFAULT_GUI_SETTINGS`,
`_clamp_gui_settings`); see `docs/[completed]settings-audit-and-plan.md`.

## Organized Settings groups

Ordered groups (see `_open_preferences`, `docs/gui-settings-draft.md`):

1. **General** — theme, accent, reduce-motion, text-scale, notifications.
2. **Purge** — defaults for dry-run/trash/snapshot/force policy, deep scan.
3. **Safety** — protected paths, force-system, restore protected paths.
4. **Backup & Recovery** — snapshot manager, snapshot failure policy
   (`abort`/`continue`, default `abort`), **restore overwrite**
   (`ask`/`never`/`always` → `restore_overwrite`), **restore system paths**
   (`restore_system_paths`), trash auto-empty, journal retention.
5. **Flatpak** — include/exclude, unused-runtime cleanup.
6. **AppImage** — search roots, input-only (no AppImage self-distribution).
7. **MTP** — localhost bridge, `mtp_allow_destructive`, credentials.
8. **Advanced** — logging, output, keybinds, locale.

## Recovery (GUI)

Restore selected / restore all journal entries. Snapshot-linked entries restore
via `snapshots.restore_paths`; trash entries (`mode=trash`, no snapshot) restore
via `trash.restore_trashed`. `restore_overwrite` + `restore_system_paths` are
honored. See `docs/[completed]settings-audit-and-plan.md`.
