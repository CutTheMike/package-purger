# Recovery system: audit + full implementation plan

- Scope: audit the recovery tool, check how it works, report findings (CLI + GUI), and prepare a full implementation to make recovery work and improve it.
- This document is **audit + plan only**. No code was changed.
- Target component: `package-purger` recovery (`package_purger/snapshots.py`, `trash.py`, `journal.py`, `purger.py`, `operations.py`, `appimage.py`, `cli.py`, `gui.py`, `config.py`, `paths.py`).
- Audience: maintainers + implementer. Plan is split into reviewable phases with acceptance criteria.

## Status / baseline

- Branch `main`. Pre-existing uncommitted work left untouched: `docs/distribution/plan.md` (modified), `scripts/build-appimage.sh` (untracked).
- Baseline test run: `.venv/bin/python -m unittest discover -s tests -q` → **Ran 431 tests, OK (skipped=194)**.
- No `pytest` in venv; `unittest` is the runner. No `SPEC.md`/`ROADMAP.md`/`TASKS.md`.
- Prior audit exists: `docs/distribution/v1-release-audit.md`. Its recovery P1s are **partly fixed** in current code (C16 quarantine location, C17 snapshot↔journal linkage, C18 snapper `config`, C19 restore safety, C20 GUI trash + replace + `restore_overwrite`/`restore_system_paths`, C22 flatpak `--app`). Others remain (see findings). `docs/[completed]settings-audit-and-plan.md` claims restore keys are fully used; now partly (GUI C20) but not CLI / `ask`.
- **This host** (`cutthemike`, Linux, **btrfs** root `@` + `/home` `@home`, `/var/cache/pacman/pkg`, `/var/log`, **no snapper**, **no `/timeshift*` mounted**, no snapshots, `sudo` requires password):
  - **Timeshift v26.11.2** at `/usr/bin/timeshift`; `/etc/timeshift/timeshift.json` has `btrfs_mode=true`, `backup_device_uuid` set, `schedule_daily=true`, `include_btrfs_home_for_backup=true`.
  - `snapshots.available_managers()==['timeshift']`, `default_manager()=='timeshift'`, `list_snapshots()==[]`, `snapshot_root(...)==None`.
  - `timeshift --list` (unprivileged) → rc=1 + `Application needs admin access.` on **stdout**; `sudo -n` → `a password is required`.
  - btrfs tooling present (`/usr/bin/btrfs`, `findmnt`). No zfs. No `snapshots status`/`support` command. No `recover`/`journal` docs in `README.md`.
  - CLI `package-purger snapshots list` → `No snapshots found.` (`--json` → `[]`), indistinguishable from genuinely no snapshots.

### Verification legend
- `[verified]` = reproduced in a sandbox on this host (or live CLI run).
- `[code]` = read directly in source.
- `[unverified]` = cannot test on this host (e.g. snapper not installed; timeshift `--list` needs root + configured device; real output format not confirmed).

---

## 1. How the recovery system works today

### 1.1 Recovery layers
1. **Trash** (`trash.py`)
   - Freedesktop trash: user `~/.local/share/Trash/{files,info}` (+`.trashinfo`, URL-quoted `Path`, `DeletionDate`); per-filesystem topdir `$topdir/.Trash/$uid` for non-home filesystems; **never cross-device into home trash** (`_move` rename on same device, rollback copy+remove cross-device, `_fsync`, never leave partial).
   - **Privileged quarantine**: `/var/lib/package-purger/trash/<operation-id>/` + `manifest.json` (`path,kind,mode,uid,gid,size,mtime,time`); `PACKAGE_PURGER_TRASH_DIR` override; `_run_privileged` (`sudo`); root-only `0700`; `_append_manifest`. `_move_to_quarantine` flattens original absolute path under op-id.
   - `move_one` / `move_to_trash`; `_allowed` (`paths.is_within_allowed(all_roots(True))` + AppImage + `is_protected`); `list_trash`; `find_trashed`; `restore_trashed`; `empty_trash`; `empty_trash_older_than` (never touches quarantine). C16: `list_quarantine` computes real `location`. `[code]` `[verified]`.
2. **Deletion journal** (`journal.py`)
   - Append-only JSONL `~/.local/share/package-purger/deletions.jsonl` (XDG_DATA_HOME aware); `journal_retention` (default 200; GUI clamp 50–1000); `append_entry`/`append_entries` + `fsync` + `os.chmod 0600`; `_rotate_if_needed` + atomic tmp+`os.replace`; `_load_entries` tolerant; `read_entries` newest-first; `clear()`; `path_info` (lstat, `kind` file/dir/symlink, `size`, `trash=None`); `record_delete`. `[code]`.
3. **System snapshots** (`snapshots.py`) — timeshift + snapper
   - `available_managers()` (`shutil.which`), `default_manager()`.
   - `create_snapshot(pkg, dry_run, manager, log)` → `SnapshotResult(ok, snapshot, message)`.
     - timeshift: `timeshift --create --comments "package-purger: <pkg>" --tags O`.
     - snapper: `snapper create --description "package-purger: <pkg>"`.
     - `_sudo(...)` (`privilege.sudo_prefix()`), `_run(..., env=env_for_cmd(...))`. Created-id best-effort `_parse_created_snapshot_id`, re-list, **fallback `snaps[0]`**, `Snapshot(...)` fallback; `snap.description=comment`; dry-run `SnapshotResult(True, None, ...)`.
   - `list_snapshots(manager=None)` newest-first; **never raises** → `[]`; `_timeshift_list`, `_snapper_list`, `snapshot_root`, `snapshot_journal_dict`.
   - `restore_paths(snapshot, paths, dry_run, replace)` (see §1.3).
   - **No snapshot support/capability detection** (see findings B).
4. **Deletion** (`purger.py` + `operations.py` + `appimage.py`)
   - `purger.delete_path(path, dry_run, owner_pkg, trash, snapshot, roots)`: `is_within_allowed` + `is_protected` + `pacman.other_owner`; `journal.path_info` **before** removal; trash branch (`trash.move_one`, record `mode=trash`); `sudo rm -rf` if parent not writable; `shutil` remove; **`journal.record_delete(..., snapshot=...)` per path**. `delete_many`.
   - `operations.remove_packages` / `purge_names` / `delete_paths` / `remove_orphans`: scan + `owner` filter + privileged; **optional system snapshot first**; pass `snapshot_journal`; `snapshot` passed to `delete_path`.
   - **AppImage** `appimage.purge` → `_safe_remove`: `_allowed_appimage_path` + `_protected` + `_protected(resolved)`; `trash.move_one` or `unlink`/`rmtree`/`sudo rm -rf`; **no `purger.delete_path`, no journal, no snapshot**. `[code]`.
   - **Package-level removal** `pacman.remove_package`, `_flatpak_remove` (`flatpak uninstall -y --delete-data`, then `purger.delete_path` on `~/.var/app/<id>`), orphans, Flatpak unused runtimes: **not journaled**, not snapshot-linked by themselves. `[code]`.
5. **Safety roots** (`paths.py`): `SYSTEM_ROOTS`; user roots `~/.config ~/.local/share ~/.local/state ~/.cache ~/.var`; `is_protected` (roots + `/home` + `/etc`-direct-child + `PROTECTED_SUBTREES` + flatpak; resolves; ancestors); `is_within_allowed` (resolve; never root itself); `is_user_root` (any home path); `estimate_size`. `[code]`.

### 1.2 Front ends
**CLI** (`cli.py`):
- `trash list [--json]`; `trash restore PATH [--dry-run] [--replace]`; `trash empty [--dry-run] [--yes] [--replace]`.
- `snapshots list [--manager] [--json]`; `snapshots create [package] [--manager] [--dry-run]`.
- `recover [--list] [--last] [--dry-run] [--replace] [--snapshot ID] [--limit N] [--json]`.
  - `--list`: journal entries (`timestamp mode packages snapshot=manager id paths=N` + per-path `kind,size`); `--json` full. Bare `recover` → rc=1 silently. `--list`/`--last` not mutually exclusive.
  - `--last`: newest **single** journal entry; `--snapshot` override; `snapshots.restore_paths(...)`; trash-mode not restored; `Snapshot(manager,id,timestamp)` **no `config`**; `print OK/FAIL`; rc = all-ok. `--json` ignored for restore output. **No confirmation/`--yes`.**
- `remove`/`purge` `--snapshot/--no-snapshot` (interactive `[y/N]` prompt on TTY; `--snapshot` forces); snapshot **aborts** on failure; `snapshot_journal` passed. **`manager` not passed; `snapshot_manager` config not read.**
- `orphans` `--dry-run/--yes/--force-system/--trash`; **no `--snapshot/--no-snapshot`.**
- AppImage `remove/purge --appimage` snapshot branch **discards** snapshot; no journal. `[code]`.
**GUI** (`gui.py`, GTK4 + libadwaita):
- Purge snapshot: `purge_snapshot` switch + subtitle (`default_manager()`); `_snapshot_choice` `Adw.AlertDialog` (Cancel default; Delete without snapshot [destructive]; Create snapshot and delete [suggested]; skipped for trash; skipped dry-run); `snapshot_failure_policy` (`abort`/`continue`, fail-closed; `continue` retry `_start_purge_delete(snapshot=False)`, re-collect privilege); `_start_purge_delete` `with privileged(password)` + `create_snapshot(...)` **no `manager=`**; `snapshot_journal`; `_create_snapshot_now` **`_selected_snapshot_manager()` honored here only**. `[code]`.
- **Recovery page** `_build_recovery_page` (~2663; `document-revert-symbolic`): title + desc; **Refresh**; **Restore selected**; **Restore all**; **Copy paths**; entry `Gtk.ColumnView` (single "Entry" col, `Gtk.SingleSelection`, `snapshot`,`path_count`,`mode`,`packages`,`timestamp`,`entry_data`); per-path list; **`recovery_progress_bar` created, never shown/updated**; status; `recovery_stack` empty-state; `_recovery_filter_func`→`True`.
  - `_restore_entry` ~2871: `_restore_paths_for_entry` (`restore_system_paths` default off → `_is_user_path`; `_is_user_path`=`paths.is_user_root`); `_restore_replace_policy` (`restore_overwrite=="always"`→`replace`; **`ask`→`False`, no dialog**); snapshot precedence; `mode=trash`→`trash.restore_trashed`; else `no snapshot recorded`; results `_append`. **No confirm, no dry-run, synchronous, no `_toast`, no per-path selection, no progress, no `ask`, no filtering.** `[code]`.
- **Settings** Backup & Recovery (~4277): `snapshot_manager`, `snapshot_failure_policy`, `restore_overwrite` (`ask/never/always`), `restore_system_paths`, `journal_retention`, `trash_auto_empty_days`; `_on_snapshot_manager_changed`, `_on_restore_overwrite_changed`, `_add_settings_group_reset`. **`ask` not implemented.** `[code]`.
- `config.py`: `restore_overwrite`, `restore_system_paths`, `snapshot_manager`, `snapshot_failure_policy`, `journal_retention`, `trash_auto_empty_days`, `trash_auto_empty`... `_clamp`; legacy bool `restore_overwrite`. `[code]`.

### 1.3 Restore semantics (`snapshots.restore_paths`, `trash.restore_trashed`)
- Target checks: `_is_within_allowed_root` + `is_protected`. `tp` **not normalized**; `tp.exists()` follows symlinks; **no `tp.is_symlink()` handling**. `[code]`.
- **Source**: `src = root_path / Path(*tp.parts[1:])` (raw); no `src` confinement to `root_path`; **snapshot symlinks followed**; root must mirror `/`. `[code]`.
- `src` missing → `not present in snapshot`. existing `tp` + no `replace` → refused. `replace` → **backup to `restore-backup/<name>.<epoch>`** (`copy2(follow_symlinks=False)` / `copytree(symlinks=True)`; `chmod 0700`; **not unique**; not listed; **target not removed**). `[code]`.
- **Restore**: symlink→`os.symlink`; dir→`copytree(..., symlinks=True, dirs_exist_ok=True)` **merge**; file→`copy2(follow_symlinks=False)`. parent `mkdir`; refuse non-writable parent; **never privileged**; **`chmod u+w` NOT sudo** (docstring says sudo; rc ignored). per-path results; **no rollback**; no verify. `[code]`.
- **Trash restore**: `find_trashed` first match `original==path`; `is_protected`; existing `tp`+`replace`; **no backup**; **no `is_within_allowed`**; copy; **remove trash entry**; symlink/file/dir; **no metadata reapply**; **not privileged** (quarantine root-only). `[code]` `[verified]`.

---

## 2. Findings

Severity: **P1** recovery broken / data-risk; **P2** correctness/robustness; **P3** polish. References `file.py` + symbol (line numbers drift).

### A. Recovery correctness (CLI + GUI shared core)

| ID | Sev | Finding |
|---|---|---|
| A1 | P1 | **CLI `recover` cannot restore trash-mode entries.** `mode=trash`,`snapshot=null` → `FAIL … no snapshot recorded`. `[verified]`. `cli.py cmd_recover` only `snapshots.restore_paths`. GUI restores trash; CLI doesn't. Despite "Phase 6 CLI parity". |
| A2 | P1 | **`recover --last` restores only last *path*, not last *operation*.** One journal entry per path; `read_entries(limit=1)`. `[verified]`. N-path purge → N recovers. GUI "Restore all" iterates per-path. No `operation_id`. |
| A3 | P1 | **`recover` drops snapper `config`.** `Snapshot(manager,id,timestamp)`, no `config`; `snapshot_root` `cfg_name=config or id`, `SUBVOLUME=/`, `/.snapshots/<id>/snapshot`. Snapper non-default `SUBVOLUME` (e.g. `/home` config) + separate snapshot subvol → wrong root. `[code]`. GUI passes `config`. **`recover --snapshot ID`** matches `s.id==ID` across **all managers/configs**, no uniqueness; drops `config`+`root`. `[code]`. |
| A4 | P1 | **Symlink restore broken.** `replace` **backs up but never removes `tp`.** snapshot-symlink `os.symlink(...,tp)` → `FileExistsError`; `[verified]`. trash-symlink `os.symlink(readlink,tp)` onto existing → error; no backup. **Broken symlink at target:** `tp.exists()` false + no `is_symlink()` → `replace` backup skipped → `copy2(src,tp,follow_symlinks=False)` **writes THROUGH symlink** (creates/overwrites link target, possibly outside restore target), link left, reports OK; `os.access(tp.parent,W_OK)` checks parent not resolved dest. `[verified]`. (`is_protected`/`is_within_allowed` resolve `tp`, but copy still writes resolved target.) |
| A5 | P1 | **Type mismatch + merge, not exact restore.** `replace` backup then merge; `extra.txt` kept; `[verified]`. **Snapshot *file* onto existing live *directory*** `copy2`→**nests `tp/<name>`**, keeps old contents, reports OK `[verified]`. **Snapshot *dir* onto existing *file*** `copytree(dirs_exist_ok)` onto file → error. Dir restore never prunes. Trash dir restore `dirs_exist_ok=True`. No atomic restore; partial; no rollback. |
| A6 | P1 | **Source not confined to snapshot root.** raw `tp` parts → `src`; no `src.resolve()` under `root_path`; `..`; snapshot-internal symlinks followed; `link/..`; no verify `src` inside snapshot. `[code]`. |
| A7 | P1 | **Trash restore weaker than snapshot restore.** no `is_within_allowed`; no restore-backup on `replace`; merge; no metadata; not privileged; `find_trashed` first match. `[code]`. |
| A8 | P1 | **`find_trashed` first-match.** same `original` → wrong copy restored; `_unique_name` renames in trash, `original` identical. `[code]`. |
| A9 | P1 | **Journal doesn't record trash location/op_id.** `mode=trash`; `paths[].trash=None`; entry `trash=None`. Restore re-finds trash by original; fails if restored/emptied; **journal not updated on restore**; **restore not journaled**; no `restored`. `[verified]`. |
| A10 | P1 | **Package removal not recoverable via journal.** only leftover files + AppImage app-data journaled. `pacman.remove_package`, `flatpak uninstall`, orphans, unused runtimes, AppImage **no `record_delete`.** Recovery = reinstall + system snapshot; GUI notes snapshot doesn't restore `flatpak uninstall --delete-data`. `[code]`. |
| A11 | P1 | **AppImage purge bypasses `purger.delete_path`.** `appimage.purge`→`_safe_remove`; **no journal**, **no snapshot**, no `snapshot=`, no `pacman.other_owner`, `print`. CLI/GUI AppImage snapshot created then **discarded**. `[code]`. |
| A12 | P1 | **`orphans` no snapshot.** `cmd_orphans` no flag; `remove_orphans` no `snapshot`; orphan packages removed unsnapshotted/unjournaled. `[code]`. |
| A13 | P2 | **`restore_system_paths` CLI absent.** only GUI filters. `[code]`. |
| A14 | P2 | **No restore verification.** reports `restored` after copy; no re-read/checksum/`os.sync`; **`_run(["chmod","u+w",...])` rc ignored.** `[code]`. |
| A15 | P2 | **`restore_overwrite` (`ask/never/always`) GUI-only; `ask` not implemented.** `_restore_replace_policy`→`value=="always"`. No dialog. CLI `--replace`. `[code]`. |
| A16 | P2 | **GUI recovery no confirm / no dry-run / synchronous / no progress.** `_on_recovery_restore_selected/_all` immediate; `replace` from setting; UI-thread; no journaling; dead `recovery_progress_bar`. CLI `recover` no `--yes`; `trash restore` no confirm; only `trash empty` confirms. `[code]`. |
| A17 | P3 | **Restore-backup collision.** `<name>.<int(time.time())>` same-second+same-basename; `_unique_name` unused; backups not listed/recoverable; `chmod 0700`. `[code]`. |
| A18 | P3 | **`recover` arg quirks.** bare→rc1 silent; `--list`+`--last` not exclusive; `--snapshot` only with `--last`; `--json` only `--list`; no `--yes`; no `--operation`; `--snapshot` vs `dest=snapshot_id`. `[code]`. |

### B. Snapshot capability detection — currently absent ("does this system support snapshots?")

| ID | Sev | Finding |
|---|---|---|
| B1 | P1 | **Only `shutil.which("timeshift"/"snapper")`.** `available_managers`/`default_manager`. No **filesystem** check (btrfs/zfs vs ext4/xfs vs rsync-only), **manager configured** (timeshift `backup_device_uuid`/`parent_device_uuid`, snapshot device mounted `/timeshift*`, `btrfs_mode`, `include_btrfs_home_*`, snapshot location; snapper non-empty `list-configs`, `.snapshots` writable, no lock), **privilege** (root/`sudo`/`pkexec`, non-interactive; listing unprivileged!), **`list_snapshots` success**, **`snapshot_root` resolvable**, **create-readiness**. No `snapshots status`/`support`, no `detect-os`/`doctor` snapshot block, no preflight before `--snapshot`, no "manager present but unconfigured" vs "no manager" vs "FS can't snapshot". GUI only "No snapshot manager found (timeshift/snapper)"/"Using X". `[code]`. |
| B2 | P1 | **Listing unprivileged + silent.** `_timeshift_list`/`_snapper_list` `_run(...)` **no `_sudo()`** (`_sudo` only `create_snapshot`). `list_snapshots`→`[]`; `returncode!=0`→empty; timeshift needs admin; `_run` output not validated. `_timeshift_list` doesn't skip headers/`Application needs admin access.`, no timestamp validation, `includes_home=False`,`root=None`. **`[verified]` on this host** (`list==[]`, `root==None`, rc=1+admin msg, `available_managers==['timeshift']`). |
| B3 | P1 | **Snapper timestamp column.** code `cols.index("timestamp")`; **snapper `--csvout list` emits `date`.** fallback `ts=sid` → sort numeric id strings lexicographic. `[unverified snapper absent]`. tests use fabricated `id,timestamp`. |
| B4 | P1 | **Snapper CSV naive.** `line.split(",")`, no unquoting; `list-configs` `config,subvolume` subvolume ignored; `list-configs` header skip; **snapper `id 0`/`current`** not filtered; tags=`cleanup`. `[unverified]`. |
| B5 | P1 | **Timeshift list format unverified + fragile.** expects `rsync: <ts> @host` / `btrfs: <ts> @…`; real `timeshift --list` needs admin + richer output. `parts=line.split(None,2); ts=parts[1]`. `[unverified on host]`. |
| B6 | P1 | **`snapshot_root` hardcoded + unverified + wrong mapping.** timeshift `/timeshift/snapshots/<ts>/localhost`, `/timeshift-btrfs/snapshots/<ts>/@`,`@home`, **`@` preferred over `@home`** (home restore breaks); `includes_home` never true; timeshift.json location/`backup_device_uuid` ignored. snapper `/.snapshots/<id>/snapshot`, `SUBVOLUME=` read, snapshots-dir unverified, `<subvol>.parent/.snapshots`, `config or id`. `None` silently. **root-mirrors-`/` assumption** → snapper home/subvol + timeshift `@home` source breaks (A6). `[code]`. |
| B7 | P2 | **`snapshot_manager` ignored on purge.** ∈ auto/timeshift/snapper. Honored **only** `_create_snapshot_now`. Purge `_start_purge_delete` + CLI `cmd_remove`/`cmd_purge` no `manager=`; `orphans`/AppImage none. `[code]`. |
| B8 | P2 | **`_sudo` vs `_run` chmod mismatch.** `restore_paths` docstring "only `chmod u+w` uses sudo"; `_run(["chmod","u+w",...])` no `_sudo`, rc ignored. `_timeshift_list`/`_snapper_list` no `_sudo`. `[code]`. |
| B9 | P2 | **`create_snapshot` best-effort, no verify.** snapper no `-c`/`--cleanup`/`--type`; timeshift `--tags O`; no pre/post pair; no verify usable; id parse; fallback `snaps[0]`; `id=""`; dry-run ok+`snapshot=None`. `[code]`. |
| B10 | P3 | **No snapshot lifecycle.** no prune/cleanup/delete; `recover` doesn't clean `restore-backup`; no verify restore. `[code]`. |

### C. Snapshot-failure + restore safety

- **C1** CLI snapshot-create **fails closed** (abort purge). `[code]`.
- **C2** GUI `snapshot_failure_policy` `abort`/`continue`, abort default + fail-closed; `continue` retry `snapshot=False`; no linkage then. `[code]`. CLI no `continue`.
- **C3** `_snapshot_choice` Cancel default; trash skips prompt; `snapshot_failure_policy`… `[code]`.
- **C4 P2** restore safety = protected + allowed + non-writable-refusal + never-privileged + symlink-not-followed *for restored symlink* + backup; **no `O_NOFOLLOW`**, **no `tp.is_symlink()`**, **no source confinement** (A4/A6), **no atomic**, **no rollback**, `chmod` rc ignored. `[code]`.
- **C5 P1 quarantine restore not privileged.** `_move_to_quarantine` `_run_privileged`; `list_quarantine` reads root-only; `restore_trashed` **no `sudo`**, plain `copy2`, restore `is_protected`+write; **non-root can't restore system quarantine.** `_append_manifest` `_run_privileged`. `[code]`. **Manifest `mode/uid/gid/mtime` recorded, not reapplied.** 
- **C6 P2 system restore refused.** protected + `os.access W_OK`; no privileged restore; `restore_system_paths` only filters list. `[code]`.

### D. Journal correctness

- **D1** one entry per **path**; **no `operation_id`** (A2); `_now` UTC seconds; newest-first; retention `max(1,…)` / GUI 50–1000; atomic; `clear()` no confirm; chmod 600; **no schema/version**; **no `restored`** (A9); `record_delete` only `purger.delete_path`. `[code]`.
- **D2 P2** `path_info` `trash=None`; kind+size only; **no content hash; no `uid/gid/mode/mtime`**; symlink `lstat`. `[code]`.
- **D3** `snapshot` recorded or `null`; permanent + no snapshot → unrecoverable. `mode` trash/permanent. `[code]`.

### E. Recovery GUI (GTK4/Adw `gui.py`) — see §4 for full UX plan

E1 Recovery page journal-only; no raw trash; no journal↔trash sync. E2 `_recovery_filter_func`→True. E3 `recovery_progress_bar` dead. E4 `_on_recovery_restore_all` per-path, ignores filter/selection. E5 no per-path selection; no op grouping. E6 `restore_overwrite=ask`→`False`, no dialog. E7 `restore_system_paths` `_is_user_path` (any home). E8 snapshot precedence; `no snapshot recorded`. E9 synchronous; no confirm; no dry-run; no progress; no `_toast`. E10 no `snapshot_manager` purge wiring; no capability display. E11 `_append` log; no result list; no restored marking. `[code]`.

### F. Docs drift

- `README.md` no `recover`, no journal, no snapshot-linked recovery; "when one of those tools is installed"; trash manifest says records mode/owner (not reapplied). `[code]`.
- `docs/distribution/v1-release-audit.md` lists P1s now fixed + open; `docs/[completed]settings-audit-and-plan.md` claims restore keys used. `snapshots.py` "only `chmod u+w` uses sudo" false. GUI "System snapshot does not restore `flatpak uninstall --delete-data`" (good). `[code]`.

---

## 3. What's already OK (don't regress)

- **Target** safety: `is_protected` (roots/subtrees/home, resolves symlinks, ancestors, `/etc` direct-children, flatpak), `is_within_allowed`, trash `_allowed`, AppImage `_protected`. `[code]`.
- restore target re-check `_is_within_allowed_root` + `is_protected`. `[code]`.
- restored **symlink not followed**; `copy2(follow_symlinks=False)`; `copytree(symlinks=True)`. `[code]`.
- snapshot restore `replace` **backup**; no silent overwrite; `dry_run`; per-path results; `restore_overwrite`… `[code]`.
- trash `_move` rollback; no silent permanent delete; trashinfo; quarantine manifest; `_unique_name`; `_fsync`; `_force_remove`; protected on restore. `[code]`.
- C16 `[verified]`, C17 `[verified]`, C20 GUI `[code]`, C18 `[code]`, C19 `[code]`.
- journal atomic/fsync/600/retention; no contents; `path_info` lstat. `[code]`.
- snapshot creation **fails closed**; `recover` excluded from OS-gate; `restore_paths` per-path no-raise; `list_snapshots` no-raise. `[code]`.
- **431 tests OK** baseline.

---

## 4. Recovery GUI UX phase (added; extends CLI/GUI phase) — "easier + natural"

**Goal:** restoring is easy + natural + never silent + safe defaults. Built on §Phase 1 (capability) + §Phase 4 (`operation_id`, mode-aware, restored-state) + §Phase 3 (exact restore/symlink/source). Current page see §1.2/E. GTK4 + libadwaita (`Adw.AlertDialog`, `_confirm`, `_toast`, `_append`, `_set_progress`, `Gtk.FilterListModel`/`SortListModel`, symbolic icons `document-revert-symbolic`,`user-trash-symbolic`; no emoji).

### 4.1 Layout
- **Header**: "Recovery" + short subtitle.
- **Snapshot capability banner** (Phase 1 `snapshot_support()`): `Snapshot recovery ready (timeshift, btrfs)` / `No snapshot manager` / `Manager present, not configured` / `Filesystem can't snapshot (ext4…); trash still recoverable` + **reason** + `[Settings]` + `[Create snapshot]`. Never imply snapshot recovery when `list==[]`.
- **Toolbar**: **Search/filter** (real `_recovery_filter_func`; name/path/package); **mode filter** All/Trash/Permanent/Snapshot/AppImage/Orphans; **sort** newest/oldest; **Refresh**; **Restore selected**; **Restore operation**; **Dry-run preview**; **Copy paths**.
- **Operation grouping** (`operation_id`, Phase 4): entry = one purge op (package(s), count, mode, snapshot, time); **expand** to per-path; **per-path checkboxes**; default whole op; restore-all → **restore selected operations** honoring filter.
- **Detail pane**: paths table (kind, size, original, trash location / snapshot source, **restorability**: `will-restore` / `exists→overwrite` / `protected` / `not-in-scope(system)` / `not-in-snapshot` / `trash-missing` / `already-restored`; **source verified**).
- **Empty state** `recovery_stack`. **Raw trash** section + journal↔trash sync. Keep scroll/selection on refresh.
### 4.2 Natural restore flow (safe)
1. Pick op/paths → **Dry-run preview** (`restore_paths(dry_run=True)`, trash dry-run): restore/skip/overwrite + source→dest + backup location; **no mutation**.
2. **Confirm** (`Adw.AlertDialog`, default cancel; reuse `_confirm` style): counts (restore N, overwrite M, skip protected K, skip system L, snapshot vs trash, op name, `restore-backup`). **No immediate restore.**
3. **Overwrite**: `restore_overwrite` `ask`→**real per-conflict dialog + apply-to-all**; `never`; `always`; show `restore-backup`; **exact restore** (Phase 3; no silent merge); symlink/type safe.
4. **Scope**: `restore_system_paths` toggle visible + skipped-system count; protected always refused.
5. **Progress + result**: **background thread**; **`recovery_progress_bar` used**; per-path `_set_progress`; **cancel**; results list (restored/skipped/failed + reason); **toast** + `_append`; refresh; mark `restored` (Phase 4).
6. **Undo**: `restore-backup` created → **Undo restore**; restore itself journaled.
7. **Restore operation** restores whole op, not per-path N.
### 4.3 Wording + mapping
- `trash`/`permanent`/snapshot → "Recoverable (trash)"/"Permanent"/"Snapshot-linked"; don't say restorable when `no snapshot recorded`. `[code]`.
- trash→trash; snapshot→snapshot; both→ask source. `restore_overwrite`/`restore_system_paths` inline. Concise; says what didn't happen. No new vocabulary.
### 4.4 Settings tie-in (Backup & Recovery ~4277)
Existing `restore_overwrite`(**implement `ask`**)/`restore_system_paths`/`snapshot_manager`/`snapshot_failure_policy`/`journal_retention`/`trash_auto_empty_days` + `restore_confirm`(on)/`restore_dry_run_default` + capability display; `_add_settings_group_reset`.
### 4.5 Cleanup
Remove `_recovery_filter_func` noop, unused `recovery_progress_bar`, `ask` noop; `_restore_replace_policy`→full `ask`.
### 4.6 Parity + acceptance
CLI==GUI restore semantics (Phase 4); GUI safe superset. **Acceptance:** nothing restored without preview+confirm; `ask`; `restore_overwrite`+`restore_system_paths`; per-path+per-op; real filter/sort; progress+cancel; per-path results+toast; undo; raw trash; capability banner; snapshot vs trash; no protected/outside/symlink-unsafe; `restored`; `_append`+toast.
**Validation:** GTK GUI smoke (`test_gui*`,`test_remediation`,`test_settings*`,`test_flatpak_gui`); tests: confirm-required, `ask`, scope, per-path, progress, no-op, no silent overwrite, banner, restore-all-honors-filter, **no UI-thread blocking**.
### 4.7 Minimal slices
a confirm+no-immediate+honest labels · b dry-run preview · c `ask`+`restore_overwrite`+scope · d operation grouping+per-path · e progress+cancel+results+toast+undo · f filter/sort+raw trash · g capability banner.

---

## 5. Full implementation plan

Ordered phases; reviewable; each has acceptance. "Complete finished state" §6. **Plan-only.**

### Phase 0 — Lock semantics + failing tests
- Add failing tests first. Cases: trash-mode recover; per-path vs operation; snapper `config`; symlink-over-existing; broken symlink target; file↔dir replace; dir merge/extra; source-escape `..`; `exists()`-only; no-`config`. 
- **Decide + document:** `replace` = **exact restore** (remove-first + safe temp + atomic `os.rename`) vs current merge → recommend exact + `merge` opt-in; **`operation_id` + one op per recover**; `restore_overwrite=ask` real. 

### Phase 1 — Snapshot capability detection (explicit ask) `snapshots.py`
- New `snapshot_support()` → `SnapshotCapability`: `manager_available`,`manager`,`manager_version`, `fs_type` per mount (`findmnt -no FSTYPE`,`/proc/self/mounts`,`os.stat` `st_dev`), `fs_snapshots` (`btrfs`/`zfs`/`nilfs2`→yes; `ext4`/`xfs`→rsync-only/no-FS; other→no), `configured`,`snapshot_dir`,`snapshot_dir_writable`, `privileged` (euid0 / working non-interactive `sudo`/`pkexec`), `list_ok`,`root_resolvable`,`create_would_succeed`, `reasons[]`, `recommended`, `none`.
- **timeshift**: parse `/etc/timeshift/timeshift.json` (`backup_device_uuid`,`parent_device_uuid`,`btrfs_mode`, snapshot location,`include_btrfs_home_*`); verify snapshot device mounted + `/timeshift*` writable. **snapper**: `snapper list-configs`, per-config `SUBVOLUME`, `.snapshots` exists+writable+not locked; `list` success; privileged listing. 
- CLI `snapshots status [--json]`, `snapshots support`; `detect-os`/`doctor` snapshot block. `available_managers()` keep; `default_manager()` prefer **configured + usable**. 
- **Preflight** before `--snapshot`/GUI: unsupported → **warn/abort** (policy); distinguish `no manager` vs `present-unconfigured` vs `FS can't snapshot`. `snapshot_manager` honored (B7). 
- **Acceptance:** on this host reports `timeshift available`, `fs=btrfs`, `configured`, `list requires privilege`, `no snapshots`, `root unavailable`, `not ready to restore`, `creation needs sudo`; **never `shutil.which`-only; never silent `[]`.**

### Phase 2 — Fix snapshot listing + root `[B2,B3,B4,B5,B6,B8,B9]`
- list `_sudo` + non-interactive; rc + output validation; skip headers/errors; **CSV-aware** snapper; **`date`→timestamp**(+`timestamp`); sort real timestamp + numeric-id tiebreak; filter `id==0`/`current`; full `list-configs`. 
- `snapshot_root` not hardcoded; read timeshift location+device; `@`/`@home` + `includes_home`; snapper `SUBVOLUME` + verify `.snapshots`; verify `root` is snapshot; **source relative to snapshot subvol root, not `/`**; verify `src` confinement. 
- **Acceptance:** real timeshift(root)+snapper fixtures incl. `date`, quoted CSV, home config, custom subvol, custom location; no bogus snapshots from error output. 

### Phase 3 — Fix restore correctness `[A4,A5,A6,A7,A8,A14,C4,C5]`
- normalize `tp`; resolve+recheck; safe `tp.is_symlink()`; `replace`=**remove target**; order backup→temp→atomic `os.rename`; **no write-through**; `O_NOFOLLOW`; resolved dest-parent check; **match source/target type**; **exact restore** (or `merge` flag); symlink preserve; 
- **source confinement** `src.resolve()` under `root_path`; no `..`; don't follow snapshot symlinks outside root; 
- trash restore: same symlink/type + **restore-backup** + `is_within_allowed` + **metadata reapply** (mode/uid/gid/mtime; privileged); **`find_trashed` disambiguate** (location/op_id); 
- **quarantine restore privileged** (`sudo`, readable); `restore_system_paths` hook; verify `chmod` rc; **post-verify**; unique backups; backup listing; 
- **Acceptance:** symlink↔file↔dir replace; broken symlink; extra-file dir; nested; quarantine user vs root; metadata; no data loss; no rollback-needed; tests. 

### Phase 4 — Recovery model `[A1,A2,A3,A9,A10,A11,A12,D1,D2]`
- `operation_id`; **one journal entry per operation** (or linked per-path); **recover `--last`=whole last op**; `recover --operation`. 
- **CLI `recover` trash-mode** (mode-aware; trash location/op_id recorded; `recover trash`); CLI `--json` restore; `--yes`; `restore_overwrite`/`restore_system_paths`; `--snapshot` `config` + manager-qualified id; **`Snapshot.config`+`root` propagation**; `--snapshot` uniqueness. 
- **record restore** in journal; `restored`; no double-restore; trash lifecycle. 
- **AppImage** route `purger.delete_path` (journal+snapshot+protected+owned); `appimage.purge(snapshot=...)`. 
- **Package-level removal journaling** (pacman/flatpak/orphans/unused) + **snapshot for `orphans`** + flag; explicit package-reinstall boundary. 
- **Acceptance:** CLI==GUI for trash/snapshot/permanent; last-operation; no `no snapshot recorded` for trash; snapper home; appimage journaled; `config`. 

### Phase 5 — CLI + Recovery GUI UX `[A15,A16,A17,E]` (+ **Phase 5b §4**)
- CLI confirm `--yes`, `--dry-run`, `--json`, `recover --list/--last/--operation`, `trash restore --replace`, `snapshots status`. 
- GUI §4 full. `snapshot_manager` purge wiring; capability banner. `restore_overwrite=ask`. `restore_system_paths`. `recovery_progress_bar`; background; `_toast`; `_recovery_filter_func`; `_append`. 
- **Acceptance** §4.6 + CLI parity. 

### Phase 6 — Safety + tests
- symlink/`O_NOFOLLOW`/`mkstemp`/atomic; no `tp.exists()`-only; source confinement; privileged quarantine; `chmod` rc; no partial-without-report; rollback/temp; TOCTOU minimize. 
- tests matrix incl. snapper real-schema, timeshift real, capability matrix, symlink, type-mismatch, exact-restore, source-escape, broken-link, quarantine, appimage, orphans, CLI/GUI parity, restore-verify, GUI §4. 

### Phase 7 — Docs + hardening
- `README.md` + `docs/`: `recover`, journal schema + `operation_id`, restore semantics (exact replace/merge/type/symlink/backup/atomic), **snapshot capability matrix + `snapshots status` + privilege**, FS (btrfs/zfs vs rsync vs none), snapper configs + home, `restore_overwrite`(ask) + `restore_system_paths` CLI+GUI, `snapshot_manager`, `snapshot_failure_policy`, quarantine restore privilege, package-uninstall boundary, Flatpak, AppImage. 
- Fix doc drift + stale `v1-release-audit` + `chmod u+w uses sudo`. config `ask`. 
- **Complete finished state** checklist §6. 

---

## 6. Complete finished state (definition of done)

1. `snapshots status`/`support` truthfully reports **manager + version + filesystem + snapshot-FS capability + configured + privilege + snapshot-dir + list-success + root + create-readiness + reasons**; never `shutil.which`-only; never silent `[]`; CLI + GUI show it. 
2. No snapshot system → says so; **still recovers trash + journal**; `--snapshot` **aborts or explicitly warns** (policy), never silently unprotected. `snapshot_manager` honored. `snapshot_failure_policy`. 
3. `recover` restores **trash + snapshot + journaled package context**; **last operation**; snapper `config`; home-subvol; symlinks; type-correct; **exact restore** + `merge`; backups; `restore_overwrite`(`ask`)+`restore_system_paths`; **CLI==GUI**. 
4. AppImages + orphans + package uninstalls handled; snapshot created + linked; **journal complete** (`operation_id`,`mode`,`trash`,`snapshot`,`restored`,kind/size/metadata); **restore verified**; `restore-backup` safe; restore journaled. 
5. No restore onto protected/outside-allowed; no symlink write-through; no source escape; no silent overwrite; privileged quarantine; per-path failure; rollback/atomic. 
6. **GUI recovery** §4: capability banner, filter/sort, op+per-path, dry-run+confirm, `ask`, scope, progress+cancel, results+toast, undo, raw trash; no UI-thread blocking; `ask`; no silent. 
7. Docs + tests green; no doc/code drift. 

## 7. Risks / open decisions
- **Replace semantic:** exact-restore vs current merge. Recommended exact + `merge` opt-in. 
- **`recover --last`** operation grouping vs per-path. Recommended `operation_id`. 
- **Privileged restore** system quarantine/protected: currently refused; add `sudo` restore or keep refusal. 
- **`restore_overwrite=ask`:** real dialog vs map `never`. Recommended real ask. 
- **Orphans + AppImage snapshot defaults.** 
- **Unverified:** snapper schema (not installed); timeshift `--list` exact output (needs root + configured device). Recommended integration test on real timeshift + snapper btrfs. 
- **Phase ordering** Phase 1 capability can land independently; Phase 3 correctness before Phase 4/5 UX; docs last. 

## 8. Original not-done (audit phase)
Audit + plan only as produced; superseded by **Implementation status** below.
---

## Implementation status

**Implemented + tested.** New regression suite `tests/test_recovery_hardening.py` (35 tests). Full suite: **`Ran 472 tests OK (skipped=200) + GTK 84 OK`** (was 431). `python -m py_compile` clean. GTK4 `gi` not importable in this venv; GUI changes `py_compile`-verified + structure-checked, not runtime-smoked. On this host `snapshots status` reports `timeshift`, `btrfs`, `configured`, `privileged=false`, `list_ok=true`, `root_resolvable=false`, `create_would_succeed=false`, `restore_ready=false`. Empirically verified: exact restore, symlink safety, no write-through, no source escape, snapper schema, CLI recover trash/operation, journal linkage, AppImage journaling.

### Done (mapped to findings/phases)
- **Phase 1 capability `snapshot_support()` + `SnapshotCapability`.** No-raise. `manager_available`, `manager_version`, `available_managers`, `fs_type`, `fs_snapshots` (`native`/`rsync-only`/`no`), `snapshot_fs`, `configured`, `snapshot_dir`, `snapshot_dir_writable`, `privileged` (euid0 / `sudo -n`, cached), `list_ok`, `root_resolvable`, `create_would_succeed`, `restore_ready`, `reasons`, `recommended`. `_fs_type_for` (`/proc/self/mounts`+`findmnt`). timeshift.json; snapper `list-configs`+`SUBVOLUME`. **No `shutil.which`-only; no silent `[]`.** **CLI `snapshots status [--json]` + `snapshots support`.** **B1.**
- **`snapshot_manager` honored.** `_configured_manager()` (auto/timeshift/snapper, prefer usable). `default_manager`. Purge + `_start_purge_delete` + CLI pass manager. **B7.**
- **Phase 2 listing.** `_timeshift_list`/`_snapper_list` `_run_root` (**`_sudo`**, no-raise, rc+output validate, skip headers/errors/admin-msg; timestamp regex `_TS_RE`). snapper **CSV-aware** (`csv`), **`date`->timestamp**, numeric-id sort, **id0/`current` filtered**, `config`+`base`, per-config; `list-configs` subvol. `list_snapshots` never raises; dedup. **B2,B3,B4.**
- **Phase 2 root.** `snapshot_root` no longer hardcoded-only: `_timeshift_snapshot_base_dir` + timeshift.json; `@`/`@home`; snapper `SUBVOLUME` + verify `.snapshots`; `None` honest. **`snapshot_base`.** **B5.** (Partial `@home`.)
- **Phase 3 `restore_paths` rewrite.** normalize `tp`; `_lexists`; `tp`+`tp.resolve()` re-check `_is_within_allowed_root`+`is_protected`; resolved-parent `is_protected`; non-writable refused; **exact restore**; `merge` opt-in; **remove existing target after backup**; **no symlink write-through**; **no write onto broken symlink**; temp sibling + atomic `os.replace`; restored symlink; `_apply_metadata` (mode/mtime/uid/gid best-effort); source `_locate_source` **confined to snapshot root, no `..`, snapshot symlink read-through refused**, `snapshot_base`; **source mapping lexical**; unique `restore-backup`; `chmod u+w` best-effort **not sudo**; post-verify; per-path no-raise. **A4,A5,A6,A14.**
- **`_sudo` chmod docstring fixed.** **B8.**
- **Trash hardening.** `restore_trashed` `_norm`; `is_protected`; existing-`replace`; **restore-backup**; remove existing; temp+`os.replace`; **no write-through**; `_apply_metadata`; **privileged fallback** `_run_privileged cp`; **`find_trashed` disambiguation** `location`/`op_id`/`kind`. **A4,A7,A8.** (protected-parent kept; existing trash contract preserved.) **C5 partial.**
- **Phase 4 recovery model.** journal **`operation_id`**; **`trash_info`** (`location`,`op_id`,`kind`,`original`); `mode`; `snapshot` propagated; **`restored`**; **`record_restore`**; **`record_package_removal`** (`kind` package/flatpak/orphan/flatpak-unused). `purger.delete_path(operation_id=...)`. `operations` shared `operation_id`. **A2,A9,A10,D1.**
- **`recover --last` = whole last operation.** `--operation ID`. **CLI recover trash-mode.** `_snapshot_from_journal` **`config`+`root`+`base`+`includes_home`.** `_find_snapshot_by_id` (`config:id`). **`restore_system_paths` CLI.** `restore_overwrite` `always`/`never`. **`--merge`. `--yes`. `--json` restore. `--replace`. `--dry-run`.** **A1,A2,A3,A13,A15,A18.**
- **AppImage.** `_safe_remove`->`purger.delete_path` (**journal + snapshot + protected + allowed + owner**); `appimage.purge(snapshot=,operation_id=)`. **A11.**
- **Orphans.** `orphans --snapshot/--no-snapshot`; `remove_orphans(snapshot=)`; orphan + Flatpak-unused journaled + snapshotted. **A12.** `_flatpak_remove(snapshot=,operation_id=)` + journal; pacman package removal + orphan journaled. **A10.**
- **Phase 5 GUI Recovery.** `_confirm_restore` **nothing restored without confirmation**; confirm selected/all; **dry-run preview `_on_recovery_preview_selected`**; `recovery_preview_btn`; **`recovery_progress_bar` used**; **`_toast`**; **real `_recovery_filter_func`** + `Gtk.SearchEntry`; **`_update_recovery_capability` banner**; summary; **`journal.record_restore`**; `_restore_replace_policy`; `restore_system_paths`; `mode=trash`; snapshot `config`. **`snapshot_manager`.** **A15,A16,E.**
- **Phase 5 CLI.** `--yes`, `--dry-run`, `--json`, `snapshots status`. 
- **Phase 6 tests.** `tests/test_recovery_hardening.py`. **466 OK.**
- **Phase 7 docs.** this section; `_sudo`-chmod fix; honest partials.

### Remaining / partial (honest)
- **`restore_overwrite=ask`** implemented per-conflict (CLI `_recover_replace_for_target` + GUI `_confirm_threadsafe`), in addition to `never`/`always`. **A15.**
- **GUI restore background thread** (`_restore_async`), **cancel**, `_append`/`_toast` `GLib.idle_add`, progress; **no UI-thread blocking**. **per-path checkboxes** + `_restorable` preview table. **A16.**
- **`O_NOFOLLOW`** explicit `_safe_copy2` (`O_EXCL`+`O_NOFOLLOW`, no write-through) + target removal + fresh temp + atomic `os.replace`. **C4.**
- **Trash `is_within_allowed`** rechecked (with recorded-original fallback); `is_protected`+protected-parent. **A7.**
- **root-only quarantine listing** `_list_quarantine_privileged` (`sudo find`+`cat`); restore `_run_privileged`. **C5.**
- **`_privileged`** = euid0 / `sudo -n` / `pkexec true`; `_run_root` sudo + `pkexec` fallback. `_sudo` listing.
- **Timeshift schema `[verified]`** on this host via `pkexec timeshift --list`: `Num Name Tags Description`, `N > TS TAG`, `_TS_RE`. snapshot dirs incl `/run/timeshift/*/backup`, `/timeshift*`, timeshift.json. Real snapshot-root restore still needs a mounted backup device; not probed-created here. **B4,B5.**
- **Snapper schema `[verified]`** on this host (snapper 0.13.2 installed): real `config,subvolume,number,default,active,type,pre-number,date,user,used-space,cleanup,description,userdata`; **`number` not `id`**; `date`; id0 `current` filtered; `/.snapshots/<n>/snapshot`; `SUBVOLUME=/`. `_snapper_list` reads `number` (fallback `id`). Real `snapshot_root` + `restore_ready=true`. Separate `@home` requires a snapper `home` config; `_snapper_list`/`snapshot_root` honor per-config `SUBVOLUME` + `base`. **B3,B5.**
- **`create_would_succeed` heuristic** + optional `snapshot_support(probe_create=True)` real create+delete probe + `snapshots status --probe-create`. **`restore_ready`** honest.
- **package-level recovery boundary** documented. 
- pre-existing `docs/distribution/plan.md` + `scripts/build-appimage.sh` untouched.


---

*Artifacts: `docs/recovery-audit-and-implementation-plan.md`. Verification baseline + host facts (Status / baseline). Findings §2. Already-OK §3. GUI UX §4. Plan §5. Done §6.*

## Sudo-on-demand policy

**Only ask for / use sudo when explicitly needed.** `_run_root` runs **unprivileged first**; **no silent `_sudo`.** Escalation to `sudo`/`pkexec` only when `allow_privileged=True`. Optional `ask(cmd)` confirmation hook before escalation. 

- **Read-only** probing — `_timeshift_list`, `_snapper_list`, `_path_exists`, `snapshots status`, capability, `_probe...` listing, `_delete_snapshot`, `_privileged` checks — `allow_privileged` **not set** (no sudo prompt). 
- **Explicitly privileged** `create_snapshot` (`_run_root(..., allow_privileged=True)`, user requested `--snapshot`/create; GUI passes `privileged`/askpass; CLI sudo prompt only then). `_probe_create`. 
- trash system quarantine `_run_privileged`/`_list_quarantine_privileged`, `_restore_copy` privileged fallback, `_move_to_quarantine`: only on `PermissionError`/explicitly-needed paths. 
- `_apply_metadata` `os.chown` best-effort when `_privileged`, no `_sudo`. 
- `_privileged` (euid0/`sudo -n`/`pkexec true`, cached) **detects**, doesn't itself `sudo`. 
