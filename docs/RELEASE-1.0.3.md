# Package Purger v1.0.3 Release Notes

**Status:** release candidate 2026-12-28; tag `v1.0.3` not created yet.
**Source:** current `main` after the screenshot, safety, and documentation
updates since the last published release (`v1.0.2`).
**Build:** rebuild signed artifacts from the final release commit with
`PACKAGE_PURGER_NO_NETWORK=1 ./scripts/ready-to-ship.sh 1.0.3 --yes` and
confirm overwrite of the older local `dist/release/v1.0.3` candidate.
**Model:** GUI-only self-contained `package-purger-gui`, pure-Python, NOT
sandboxed, AppImage kind (Option B), no Flatpak, no CLI-only artifact; CLI in
module (`python3 -m package_purger`).
**Signing:** `SHA256SUMS` + `SHA256SUMS.sig`, native package signatures, and
detached sidecars; GPG fingerprint
`D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`. Alpine APK carries an abuild RSA
signature verified with the shipped `builder-6b3002cd.rsa.pub`.
**Release:** pending signed artifact rebuild, tag, and GitHub release
publication.

## Highlights

- Standalone stdio MCP server (`package-purger-mcp`) with 17 tools covering
  cleanup, trash and recovery, snapshots, settings, and run logs.
- GUI translations for Deutsch, Français, Português, Português (Brasil),
  Русский, and 简体中文, plus English, with `Auto (System)` language detection.
- GitHub Releases update flow in the GUI and CLI with SHA-256 verification,
  optional GPG signature checks, atomic AppImage replacement, and native
  package-manager commands.
- Safety fixes for confirmation gates, trash restore, and APK ownership lookup.
- Remastered screenshots and a new README showcase for features, settings, and
  themes.

## Changes since v1.0.2

### Added

- Add the standalone stdio MCP server (`package-purger-mcp` /
  `python3 -m package_purger.mcp`) with JSON-RPC 2.0 tools for whitelisted
  tasks, trash/recovery, snapshots, settings, and recent run logs. Mutating
  tools dry-run by default and require explicit permission in **Settings →
  Agent Integration**; MCP cannot change that permission switch itself.
  Results include structured `actions` with app wording and an `applied` flag.
- Add GUI-only gettext translations for Deutsch, Français, Português,
  Português (Brasil), Русский, and 简体中文 alongside the English identity
  catalog, with endonym labels, `Auto (System)` language detection, and a
  Language row in Settings. CLI output, logs, journal entries, exception
  messages, and `--json` output stay English.
- Add the GitHub Releases update flow in the CLI (`python3 -m package_purger
  update check`) and GUI, with release metadata, checksum verification,
  optional GPG signature checks, atomic AppImage replacement, and native
  package-manager guidance.
- Add the `--version` CLI flag and stable indexed/plural text helpers.
- Add a reproducible screenshot capture harness at
  `scripts/capture_screenshots.py`.

### Changed

- Replace the local HTTP control server with the standalone stdio MCP server;
  remove its credentials, ports, HTTP endpoints, and GUI start/stop controls.
- Redesign Settings option-row action buttons as compact buttons; fix Settings
  search to use visible stack pages and show a `No settings match`
  placeholder.
- Prune heavy and hidden directories from default AppImage scans; explicit
  paths still work.
- Release checklist covers POT freshness, locale compilation, i18n lint,
  artifact audit, and `--version` smoke.
- Update AppStream metainfo during version stamping: take the release date
  from the matching changelog heading, accept a release description via
  `RELEASE_DESCRIPTION` or keep existing text, and validate the XML.
- Refresh README with supported distributions, AppImage portability
  clarification, and screenshot and theme galleries.

### Fixed

- Resolve user homes and XDG roots from the invoking user under `sudo` across
  AppImage scans, Flatpak data cleanup, dead-desktop scans, journal/log
  fallbacks, and trash fallbacks.
- Add bounded timeouts to Flatpak queries, cache refreshes, and uninstall
  calls so the GUI cannot hang indefinitely.
- Replace deprecated GTK `StyleContext` provider calls with display-level CSS
  and remove another silent exception handler.
- Normalize user-visible strings, placeholders, and plural forms for
  translation.
- Hardened destructive confirmation gates: AppImage purge requires
  confirmation when `--yes` is absent, declined AppImage prompts no longer
  fall through to package removal, and orphan/unused Flatpak cleanup requires
  confirmation.
- Harden trash restore: reject forged normal trash entries outside allowed
  roots, preserve quarantine restores, abort when a replace backup fails,
  bound privileged ownership queries with a 15-second timeout, and restore the
  journaled trash location/kind/op id from GUI recovery.
- Resolve APK file owners individually during owner-cache prefetch instead of
  caching unknown owners.

### Refactor

- Complete AUD-17: remove `package_purger/gui/_legacy.py` and `_compat.py`
  with the `rebind()` shim; extract explicit modules and mixins for constants,
  GTK imports, shared helpers, window state, tabs, themes, icons, menus, and
  output. Keep the `package_purger.gui` compatibility facade with real
  imports and module state.

### Packaging and documentation

- Harden release artifact audits to require all seven compiled gettext
  catalogs, `package_purger/mcp.py`, and the MCP entry point where expected;
  reject removed legacy protocol files, test payloads in binary artifacts, and
  build junk.
- Stamp version 1.0.3 across `pyproject.toml`, package metadata, AppStream
  metainfo, and distro packaging files.
- Remaster `purge`, `installed`, `appimages`, `leftovers`, `recovery`, and
  `themes` screenshots; add five Settings screenshots, eight individual theme
  screenshots, and a 2×2 theme overview. Update README with feature/settings
  and theme galleries.

## Artifacts

`SHA256SUMS` covers these 10 files:

- `package-purger-gui-1.0.3-1-any.pkg.tar.zst`
- `package-purger-gui_1.0.3-1_all.deb`
- `package-purger-gui_1.0.3-1_amd64.buildinfo`
- `package-purger-gui_1.0.3-1_amd64.changes`
- `package-purger-gui-1.0.3-1.fedora.noarch.rpm`
- `package-purger-gui-1.0.3-1.suse.noarch.rpm`
- `package-purger-gui-1.0.3-r0-noarch.apk`
- `package-purger-gui-1.0.3-source.zip`
- `package-purger-gui-1.0.3-x86_64.AppImage`
- `RELEASE-NOTES.md`

Additional files in `dist/release/v1.0.3`: `SHA256SUMS`,
`SHA256SUMS.sig`, `builder-6b3002cd.rsa.pub`, and detached `.sig` sidecars
for the `.deb`, `.buildinfo`, `.changes`, and Arch package.

Record the final SHA-256 values after rebuilding the signed artifacts from the
release commit.

## Verify

```bash
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.sig SHA256SUMS
```

Native package signatures: import the maintainer public key and verify RPMs
with `rpmkeys --checksig`; verify `.sig` sidecars with GPG; verify the Alpine
APK with the shipped `builder-6b3002cd.rsa.pub` key.

## Source validation

Run on source commit `a692f44` and rechecked after the release-note and
metadata updates with `.venv/bin/python` and
`PACKAGE_PURGER_NO_NETWORK=1`:

- Full fast gate:
  `bash scripts/test-all.sh --fast --run-dir /tmp/opencode/package-purger-release-gate`
  — 9 checks recorded, 0 failed:
  - POT up to date; 7 locale catalogs compiled; locale catalog check ok;
    i18n lint ok.
  - pytest: `936 passed, 1 skipped, 143 subtests passed` in 172.98s. The
    skip is `tests/test_version_consistency.py:44` because `RELEASE_TAG` is
    unset in the general test run.
  - ruff, pyflakes, mypy (51 source files), and compileall passed.
- Release metadata, safety, and artifact-audit tests:
  `RELEASE_TAG=v1.0.3 .venv/bin/python -m pytest -q -p no:cacheprovider
  tests/test_version_consistency.py tests/test_packaging_metadata.py
  tests/test_audit_safety.py tests/test_artifact_audit.py` — `28 passed`.
- CLI: `python3 -m package_purger --version` prints `Package Purger 1.0.3`;
  `--help` exits 0.
- GUI Xvfb smoke: `GUI smoke OK (rc=124)` (timeout exit after launch, no
  tracebacks).
- `desktop-file-validate` passed; `appstreamcli validate` succeeded with
  `pedantic: 1` informational output; `bash -n scripts/ready-to-ship.sh` and
  `git diff --check` passed.

## Pending before publication

- Rebuild the signed artifacts from this release commit, overwriting the stale
  local `dist/release/v1.0.3` candidate.
- Run `scripts/audit_artifacts.py dist/release/v1.0.3 --version 1.0.3`,
  verify `SHA256SUMS` and `SHA256SUMS.sig`, and refresh the artifact evidence.
- Re-run the distro artifact matrix against the rebuilt artifacts.
- Tag `v1.0.3` and publish the GitHub release with the rebuilt artifacts,
  checksums, signature, and these notes.
