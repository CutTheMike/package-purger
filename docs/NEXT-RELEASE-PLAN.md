# Next Release Plan (after v1.0.2)

- **Status:** Phase 0 closed (2026-12-21). Phase 6 is reopened by the
  2026-12-25 addendum (Section 14): replace MTP with a standalone stdio MCP
  server and ship GUI-only translations for four languages.
- **Date:** 2026-12-21 (addendum 2026-12-25)
- **Repository:** `package-purger`
- **Branch at planning time:** `main` (work stays on `main`, maintainer decision)
- **Working version:** `v1.0.3` (patch) — confirmed in Phase 0.
- **Primary focus:** multi-language GUI translations with automatic system
  language detection, compact Settings option-row buttons, GitHub Releases
  update flow, standalone stdio MCP server, and fixes from the v1.0.2
  post-release audit.
- **Related documents:** `docs/release-checklist.md`, `docs/TEST-MATRIX.md`,
  `docs/gui-guide.md`, `docs/safety.md`, `docs/distribution/plan.md`,
  `docs/RELEASE-1.0.2.md`.

## 1. Purpose

v1.0.2 shipped on 2026-12-19 with cross-distro, icon, and Recovery fixes.
The project now has four needs:

1. **Localization.** The GUI and CLI are English-only. A dead gettext stub
   exists in `package_purger/gui/_legacy.py` but no catalog, no setting, and
   no build support. Users need a language setting with an `Auto (System)`
   default and at least one real translation pipeline.
2. **Settings button redesign.** Action buttons inside Settings rows render
   as large boxed buttons that dominate each row. Per-group reset is a full
   row with a large `Reset` button, repeated for every group.
3. **In-app updates.** The app has no update check. Releases are published on
   GitHub with deterministic artifact names, `SHA256SUMS`, and
   `SHA256SUMS.sig`. The app can detect its install method already
   (`package_purger/install_method.py`).
4. **Audit fixes.** The post-v1.0.2 audit found real correctness issues
   (import-time `Path.home()`, missing subprocess timeouts, missing
   `--version`, stale AppStream release date, dead i18n code) and
   maintainability issues (`_legacy.py` rebind shim, hardcoded subtab list).

## 2. Scope

### In scope

- gettext-based localization of GUI and CLI strings, with plural support and
  named placeholders.
- A Language setting with `Auto (System)` detection from the process locale
  environment, plus explicit language overrides.
- Translation catalog layout, extraction/compile scripts, packaging changes,
  and tests.
- Compact buttons on Settings option rows: the action buttons inside
  preference rows (Open, Copy, Export, Import, Reset, Clear, Create) stay
  text labels but use compact styling. The per-group `Reset group` rows are
  removed; the global `Reset all settings` button stays in Diagnostics.
  Settings sidebar subtabs and the main tab bar are not changed.
- Update check against GitHub Releases (`releases/latest`):
  - manual check and optional automatic check (throttled),
  - version comparison,
  - install-method to artifact mapping,
  - download with mandatory SHA-256 verification and optional GPG signature
    verification,
  - AppImage self-replace and native package command/install path,
  - CLI `update` subcommand and `--version`.
- Audit findings AUD-1 through AUD-17 (Section 7), each with a test.
- Regression tests for every workstream.
- Documentation updates: `docs/gui-guide.md`, `docs/safety.md` (network use),
  `README.md`, `CHANGELOG.md`, `docs/RELEASE-1.0.3.md`.
- Rebuild and smoke-test all release artifacts, same matrix as v1.0.2.

### Out of scope

- Bundling GTK, libadwaita, PyGObject, or Python into native packages
  (unchanged: AppImage is the portable runtime path).
- Flatpak packaging and sandboxing.
- Snap support.
- arm64 claims without an actual arm64 run.
- GitHub Actions CI (no-CI decision stands; local scripts and hooks only).
- Automatic silent self-update. Every install action requires user
  confirmation.
- Translating logs, journal records, or machine-readable CLI output. Those
  stay stable English/structured data.
- Live in-place UI language switching without restart, unless Phase 2 shows
  it is safe (see Q3).
- Shipping machine-only translations that were never reviewed (see Q2).

## 3. Baseline and audit method

Recorded on the maintainer host on 2026-12-21:

- OS: Arch Linux.
- Python: 3.14.10 (`/usr/bin/python3`).
- GTK 4.24, libadwaita 1.10.
- `.venv` was present but empty (no `bin/python`). Recreated with:
  `uv venv --system-site-packages --python /usr/bin/python3 .venv` and
  `uv pip install pytest pyflakes ruff mypy`. Installed pytest 9.2.0,
  ruff 0.17.8.
- Test suite: **694 passed, 1 skipped, 3 warnings** in 78.09s with
  `.venv/bin/python -m pytest -q -p no:cacheprovider`. Skip is
  `tests/test_version_consistency.py` because `RELEASE_TAG` is not set.
- Gates: `ruff check .` passed; `pyflakes package_purger` clean;
  `mypy package_purger` clean (46 files); `compileall` clean.
- The 3 warnings are GTK deprecations in `settings.py:54` and
  `tests/test_settings_implementation.py:164` (AUD-8).
- Settings UI evidence captured with a temporary Xvfb script
  (`/tmp/opencode/shot_settings.py`, not committed):
  `/tmp/opencode/shot/settings-appearance.png` and
  `/tmp/opencode/shot/settings-diagnostics.png`. The screenshots show
  row-suffix buttons about 48 px tall (row height is set by the button), a
  full `Reset group` row per group, and two large buttons side by side in the
  `Config path` row.
- CLI check: `.venv/bin/python -m package_purger --version` fails with
  `error: the following arguments are required: command` (AUD-6).
- No background network calls existed at audit time. The only local server
  was the MTP HTTP server on `127.0.0.1` with basic auth; Section 14 replaced
  it with a standalone stdio MCP server for AI agents.

Audit covered: `package_purger/*.py`, `package_purger/gui/**`,
`pyproject.toml`, `MANIFEST.in`, `scripts/set-version.sh`,
`scripts/ready-to-ship.sh`, `docs/release-checklist.md`, AppStream metadata,
and the test suite. Findings are in Section 7.

## 4. Decision log

All decisions accepted on 2026-12-21.

| ID | Decision | Status |
| --- | --- | --- |
| D1 | Localization uses stdlib `gettext` only. No new runtime dependency. | Accepted |
| D2 | Catalogs live inside the Python package at `package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo`, so native packages, AppImage, pip, and source checkouts all find them without packaging path changes. | Accepted |
| D3 | `Auto (System)` is the default language and resolves from `LANGUAGE`, `LC_ALL`, `LC_MESSAGES`, `LANG` in that order, falling back to English. | Accepted |
| D4 | Log lines, journal records, and `--json` output are not translated. | Accepted |
| D5 | Settings option-row action buttons keep short text labels and use compact styling (smaller height and padding, flat where it fits). The Settings sidebar subtabs and the main tab bar are not changed. Per-group `Reset group` rows are removed; the global `Reset all settings` button stays in Diagnostics. | Accepted (user choice) |
| D6 | The update check uses the GitHub REST API `releases/latest` over HTTPS with stdlib `urllib`. No token, no telemetry beyond the request. | Accepted |
| D7 | Update downloads are never installed without explicit user confirmation. | Accepted |
| D8 | SHA-256 verification against release `SHA256SUMS` is mandatory before any install action. Missing `SHA256SUMS` disables in-app install and shows the manual link. | Accepted |
| D9 | GPG verification is attempted when `gpg` is available and the maintainer key fingerprint `D573AAFE35E8FB9F8C8A204AF205ECAFAF030951` is present in the user's keyring. Keys are never auto-imported. The UI reports which check ran. | Accepted |
| D10 | Native package updates do not overwrite package-manager-owned files. The app downloads to a user cache, verifies, and shows the exact package-manager command. In-app privileged install is P2. | Accepted |
| D11 | AppImage updates self-replace via download to the same directory, verify, `chmod 0755`, atomic `os.replace`, then offer restart. | Accepted |
| D12 | Update check runs at most once per 24 h unless the user clicks `Check for updates`. Failures are silent in the background. | Accepted |
| D13 | Import-time home directory resolution is removed in favor of lazy `paths.invoking_home()` and XDG-aware helpers. | Accepted |
| D14 | Version target is `1.0.3` (patch). Maintainer decision even though the release adds user-visible features. | Accepted (user choice) |
| D15 | 1.0.3 ships the gettext pipeline, `Auto (System)` detection, and the English identity catalog (`po/en.po` compiled to `package_purger/locale/en/LC_MESSAGES/package-purger.mo`). No translated catalog ships in 1.0.3; reviewed catalogs can be added later without code changes. | Superseded by D21 (2026-12-25) |
| D16 | A language change applies after restart. The UI saves the setting and shows a persistent notice with a `Restart now` action. Live rebuild of all tabs is P2. | Accepted (user choice) |

### Open questions

| ID | Question | Recommendation | Resolution |
| --- | --- | --- | --- |
| Q1 | Ship as `1.1.0` or `1.0.3`? | `1.1.0`: new language setting and update feature are minor features. | Resolved: `1.0.3` (user choice). |
| Q2 | Which languages ship in 1.0.3? | Superseded by D21 (2026-12-25): GUI-only translations for `de`, `fr`, `pt`, `pt_BR`, `ru`, and `zh_CN`, plus English source. | Resolved then superseded: pipeline + English identity catalog only in 1.0.3; replaced by six GUI translations. |
| Q3 | Does a language change apply live or after restart? | Restart with a `Restart now` action. Live rebuild of all tabs is P2 because tab state, worker threads, and AI integration callbacks live on the window. | Resolved: restart with `Restart now`. |
| Q4 | Is the automatic update check on by default? | On, once per 24 h, with a `Check for updates automatically` switch and a documented privacy note. No request carries user data beyond the standard HTTP request. | Resolved: on, once per 24 h. |
| Q5 | Should native package updates run in-app? | Command + `Copy command` + `Open folder`. In-app install through `privilege.privileged()` is P2. AppImage self-replace is P1. | Resolved: command-first. |
| Q6 | Settings button design: which buttons and what style? | The oversized buttons are the action buttons inside Settings option rows, not the sidebar subtabs or tab bar. Keep short text labels with compact styling. Remove per-group reset rows; keep the global reset in Diagnostics. | Resolved: compact text labels on option-row actions; remove per-group reset. |
| Q7 | Is `gpg` required for update verification? | No. Checksum is mandatory; signature is verified when possible and reported honestly. | Resolved: SHA-256 mandatory, GPG when available. |
| Q8 | Catalog location inside the package or `/usr/share/locale`? | Inside the package (D2): one path works for all formats and avoids per-packaging locale file lists. | Resolved: inside the package. |

## 5. Priority definitions

- **P0 - Blocker:** correctness, safety, or release-blocking infrastructure.
  Must be complete before the release build.
- **P1 - Required:** user-visible feature or fix required for the release
  claims. Can slip only with an explicit documented limitation.
- **P2 - Optional:** polish, extra coverage, or follow-up refactors. Never
  blocks the release, but skipped work must be reported.

## 6. Workstream overview

| WS | Title | Priority | Main files |
| --- | --- | --- | --- |
| WS-1 | Localization and Auto language | P1 | `package_purger/i18n.py` (new), `text.py`, `cli.py`, `gui/**`, `config.py`, `pyproject.toml`, `MANIFEST.in`, `scripts/` |
| WS-2 | Settings button redesign | P1 | `gui/tabs/settings.py`, `gui/themes.py`, `gui/tabs/uninstall.py`, `gui/widgets/` |
| WS-3 | GitHub Releases update flow | P1 | `package_purger/update_check.py` (new), `install_method.py`, `cli.py`, `gui/tabs/settings.py`, `gui/_legacy.py`, `config.py` |
| WS-4 | Audit fixes | P0/P1/P2 | Section 7 files |
| WS-5 | Regression tests and gates | P0 | `tests/**`, `scripts/test-all.sh` |
| WS-6 | Artifacts, docs, release | P0 | `scripts/**`, `docs/**`, `CHANGELOG.md`, `README.md`, packaging |

## 7. Audit findings

Each finding has an ID, evidence, impact, fix, and test. Priorities follow
Section 5.

### Correctness and safety

| ID | Priority | Finding | Evidence | Fix | Test |
| --- | --- | --- | --- | --- | --- |
| AUD-1 | P1 | `appimage.py` captures `HOME = Path.home()` at import time and builds `APPIMAGE_SEARCH_ROOTS` from it. Under `sudo` this resolves to `/root`, so user AppImages are not found and `_allowed_appimage_path()` rejects valid user paths. `XDG_DATA_HOME` and `~/.local/bin` are handled inconsistently. | `package_purger/appimage.py:15`, `appimage.py:17-25`, `appimage.py:246` | Resolve roots lazily from `paths.invoking_home()` plus XDG dirs. Keep a function `search_roots()` and update callers. Do not cache at import. | Test with simulated `SUDO_UID`/`HOME`: roots point at invoking home; `_allowed_appimage_path` accepts invoking user path; purge/restore path test. |
| AUD-2 | P1 | `paths.is_user_root()` uses `Path.home()`. Under `sudo` a real user path is not recognized as a user root. | `package_purger/paths.py:365` | Use `invoking_home()` with `resolve()`. | Unit test with patched `HOME` and `SUDO_UID`. |
| AUD-3 | P1 | Flatpak data cleanup uses `Path.home() / ".var" / "app" / app_id`. Under `sudo` it checks `/root/.var` and skips the invoking user's data. | `package_purger/operations.py:74` | Use `paths.invoking_home()` or a shared helper for the Flatpak data root. | Test with simulated invoking uid/home: leftover data is found and trashed. |
| AUD-4 | P1 | Dead-desktop scan roots and `.var` leftover scan use `Path.home()`, same sudo problem. | `package_purger/scanner.py:124`, `scanner.py:180`, `scanner.py:336` | Use `paths.invoking_home()` and `XDG_DATA_HOME` consistently. | Scanner tests with patched home; existing dead-desktop tests stay green. |
| AUD-5 | P2 | Journal, log dir, and trash fallbacks use `Path.home()` when XDG variables are unset. Under `sudo` these can land under `/root`. | `package_purger/journal.py:25`, `package_purger/log_setup.py:39`, `package_purger/trash.py:66` | Fall back to `paths.invoking_home()`; keep XDG first. | Path tests for unset XDG plus `SUDO_UID`. |
| AUD-6 | P2 | CLI has no `--version` flag. `docs/release-checklist.md` step 4 tells the releaser to smoke-test `--version`, which currently exits with a usage error. | `package_purger/cli.py:753-756`, `docs/release-checklist.md:4` | Add `--version` printing `Package Purger <version>` from `package_purger.__version__`. Also required by WS-3. | `tests/test_cli_version.py`: `--version` exits 0, prints version, no command required. |
| AUD-7 | P2 | Subprocess calls without timeout can hang the GUI indefinitely (Flatpak queries, cache refresh at startup, Flatpak uninstall). | `package_purger/flatpak.py:38`, `flatpak.py:98`, `flatpak.py:123`, `package_purger/operations.py:47`, `operations.py:66`, `package_purger/icons.py:270`, `icons.py:278`, `icons.py:286` | Add bounded timeouts (for example 10 s queries, 120 s uninstall, 15 s cache refresh) and treat timeout as failure with the existing error paths. | Tests with a fake subprocess that sleeps or raises `TimeoutExpired`; GUI scan completes. |
| AUD-8 | P2 | Deprecated GTK `StyleContext` API produces 3 warnings in the test run and will be removed in a future GTK. | `package_purger/gui/tabs/settings.py:54`, `tests/test_settings_implementation.py:164` | Replace widget-level `get_style_context().add_provider()` with a display-level provider or app CSS class loaded in `themes.py`. Update the test to inspect CSS classes instead of `get_border()`. | Test run has zero deprecation warnings; sidebar border test still passes. |
| AUD-9 | P2 | `runtime_guard.py` has a silent `except Exception: pass` around dialog destroy. Minor, but violates the project's logging pattern. | `package_purger/runtime_guard.py:137-140` | Log at debug like other GUI guards. | Optional; covered by existing runtime guard tests. |

### Localization blockers

| ID | Priority | Finding | Evidence | Fix | Test |
| --- | --- | --- | --- | --- | --- |
| AUD-10 | P1 | Dead gettext scaffolding: `_legacy.py` imports gettext, binds domain `package-purger` to a nonexistent `package_purger/locale` directory, sets `_`, and never uses `_`. No `.po`/`.mo` files exist; no build script compiles them; `MANIFEST.in` and `pyproject.toml` package-data exclude locale files. | `package_purger/gui/_legacy.py:508-523`, `pyproject.toml` package-data, `MANIFEST.in` | Replace with `package_purger/i18n.py` (WS-1). Remove the dead block. Add catalog paths to packaging. | `tests/test_i18n.py`; build audit checks `.mo` presence in artifacts. |
| AUD-11 | P1 | About 1,520 string literals with spaces exist in `package_purger/`, including GUI labels, dialogs, toasts, CLI help, and errors. None are wrapped for translation. F-strings embed counts and sentences, which fixes English word order. | AST count: `gui/tabs/settings.py` 218, `cli.py` 195, `gui/tabs/purge.py` 92, `snapshots.py` 87, `gui/tabs/recovery.py` 75, `self_uninstall.py` 74, `pkgman.py` 69, `operations.py` 65, `gui/_legacy.py` 62, total 1,520 (includes log/help text) | WS-1 wraps user-visible strings and converts sentence f-strings to named placeholders. | Extraction check; `test_i18n` coverage; lint test for unwrapped user-visible literals with an explicit allowlist. |
| AUD-12 | P2 | `text.py` pluralization is English-only and count helpers build sentences with f-strings. `count_parenthesized` is unused dead code. `_IRREGULARS` has an odd `entr(y/ies)` key. | `package_purger/text.py:40-75` | Use `ngettext`-based helpers with named placeholders; delete unused helper and odd key. | Plural tests with a catalog that has 1/2/5 plural forms (for example a fake Slavic catalog). |
| AUD-13 | P2 | AppStream metainfo release date is `2026-12-05`, but `CHANGELOG.md` and `docs/RELEASE-1.0.2.md` say the release was `2026-12-19`. `set-version.sh` stamps the date at stamp time, not release time. | `package_purger/data/com.packagepurger.Gui.metainfo.xml:68`, `CHANGELOG.md:6`, `docs/RELEASE-1.0.2.md:3` | Release step updates the metainfo date to the actual release date and adds a short `<description>` for the release. Add a checklist item and a test that the top release entry matches `CHANGELOG.md`. | `tests/test_packaging_metadata.py` extension. |

### Performance, design, maintainability

| ID | Priority | Finding | Evidence | Fix | Test |
| --- | --- | --- | --- | --- | --- |
| AUD-14 | P2 | AppImage scan walks `$HOME` and every second-level directory and opens every executable file to read 16 bytes. Big homes (`node_modules`, `.venv`, `.cache`) make the AppImages tab and scans slow. | `package_purger/appimage.py:211-237`, `appimage.py:38-57` | Skip hidden directories except known ones, skip heavy cache/build directories, or limit second-level scan to known AppImage folders. Keep explicit paths working. | Timing/scan test with a synthetic deep tree; hidden cache dirs are not scanned. |
| AUD-15 | P1 (WS-2) | Settings row action buttons are oversized: row-suffix buttons are about 48 px tall and dominate rows; `Reset group` is a full row with a large button repeated for every group; the `Config path` row has two large buttons side by side. | Screenshots `/tmp/opencode/shot/settings-appearance.png` and `settings-diagnostics.png`; code `gui/tabs/settings.py:805-996`, `settings.py:1520-1526` | WS-2 redesign. | Screenshot review at CP2 plus widget tests. |
| AUD-16 | P2 | `_filter_settings` hardcodes a tuple of 10 subtab names. Adding or renaming a subtab silently breaks search filtering. Search with no matches leaves the content area blank with no message. | `package_purger/gui/tabs/settings.py:462-473`, `settings.py:452-486` | Iterate visible stack pages instead of the hardcoded tuple. Show a `No settings match` placeholder when no page matches. | Tests: new subtab is searchable; no-match query shows placeholder. |
| AUD-17 | P2 | `_legacy.py` is 1,953 lines and the extracted tabs are bound back into its globals with `rebind()` (`types.FunctionType` with legacy globals). This makes module state duplicated, hides code from mypy, and keeps import-time coupling. | `package_purger/gui/_legacy.py:1-1953`, `package_purger/gui/_compat.py:11-29`, imports at `_legacy.py:44-506` | **Resolved in 1.0.3:** remove `_legacy.py` and `_compat.py`; move constants to `gui/constants.py`, GTK imports to `gui/gtk.py`, shared helpers to `gui/helpers.py`, and window state to `gui/window.py`; convert tabs/themes/icons/widgets to explicit mixins with real imports. | Existing GUI tests; mypy over all package modules; ruff/pyflakes clean; source-structure test. |

## 8. Workstreams

### WS-1: Localization and Auto language (P1)

**Goal:** every user-visible GUI and CLI string can be translated. The
default language setting `Auto (System)` follows the user's locale
environment and falls back to English.

**New module `package_purger/i18n.py`**

- `DOMAIN = "package-purger"`.
- `locale_dir()` resolves the bundled catalog directory relative to the
  package. An environment override `PACKAGE_PURGER_LOCALE_DIR` exists for
  tests.
- `available_languages() -> list[Language]` scans `locale/*/LC_MESSAGES`
  for compiled `.mo` files and returns language codes with endonym display
  names from a static table. English is always present as the source
  language.
- `detect_system_language(env=None) -> str`:
  - Read `LANGUAGE` (colon-separated priority list), then `LC_ALL`,
    `LC_MESSAGES`, `LANG`.
  - Strip encoding and modifier (`de_DE.UTF-8` -> `de_DE`, `sr_RS@latin` ->
    `sr_RS`).
  - Match exact catalog code, then language prefix (`pt_PT` -> `pt`, `de_AT`
    -> `de`).
  - `C`, `POSIX`, empty, and unknown values fall back to `en`.
  - `env=None` uses `os.environ`.
- `init(language: str | None = None) -> str`: resolve setting
  (`"auto"` -> `detect_system_language()`), load `gettext.translation` with
  `fallback=True`, install `_`, `ngettext`, `pgettext` helpers, and return
  the effective language code. Never raises.
- `gettext` helpers exported: `_(msg)`, `ngettext(singular, plural, n)`,
  `N_(msg)` for deferred strings.
- Do not call `locale.setlocale(LC_ALL, "")`. Package-manager parsing must
  stay on the forced C locale in `pkgman.run()`.

**String rules**

- Wrap user-visible strings in `_()` at render time, not at module import
  time, so a language set after import still applies. Module-level constants
  that hold text use `N_()` and are translated where displayed.
- Use named placeholders: `_("Delete %(packages)s and %(leftovers)s?")`,
  never f-strings or positional `%s` in translated sentences.
- Keep Pango markup out of translatable strings where possible. Where markup
  is required (`&amp;`), translate the text only and build markup in code.
- Logs, journal entries, exception messages, and `--json` payloads stay
  English. Tests assert that log lines and journal records do not change with
  the language.
- CLI: call `i18n.init()` before `build_parser()` and wrap `description`,
  `help`, and user-facing errors. Command names and flags stay English.
- GUI: wrap labels, subtitles, tooltips, dialog titles/buttons, toasts,
  banners, notifications, empty states, and status lines. Reuse `text.py`
  helpers after rewriting them on `ngettext`.
- `text.py`: rewrite `count`, `found_line`, `purge_summary`,
  `scan_cancelled` on `ngettext` with named placeholders. Remove
  `count_parenthesized` and the `entr(y/ies)` key (AUD-12).

**Language setting**

- New key `language` in `DEFAULT_GUI_SETTINGS`, default `"auto"`.
- Settings -> Appearance -> Language group with `Adw.ComboRow`:
  - first entry `Auto (System)` — same wording as Color mode, Theme,
    Reduce motion, and Text scale (`tests/test_ux_consistency.py` asserts
    this). Use one shared label constant for all system-following rows so
    the wording cannot drift.
  - then each available language by endonym (`Deutsch`, `Español`, ...),
  - English (`English`) always listed.
  - In 1.0.3 only `Auto (System)` and `English` are listed because no
    translated catalog ships (D15). The list grows automatically when a
    catalog is added to `package_purger/locale/`.
- Changing the setting saves `language` and shows a persistent toast or
  banner: `Language changed. Restart to apply.` with a `Restart now` button
  that spawns a new instance and quits (D16; live rebuild is P2).
- CLI: respect the same environment detection through `i18n.init()`.
  `PACKAGE_PURGER_LANG` overrides for tests and debugging; document it.
- For RTL languages: GTK widget direction must be set from the resolved
  language (`Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL)`) when
  an RTL catalog is added. RTL layout verification is P2 and documented.

**Catalog layout and scripts**

- Source catalogs: `po/<lang>.po`; template `po/package-purger.pot`.
- Compiled catalogs: `package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo`.
  `.mo` files are build outputs; decide in Phase 0 whether they are committed
  (needed for source checkouts and pip) or compiled by `scripts/compile-locales.sh`
  in every build path. Recommendation: commit `.mo` for pip/source users and
  recompile in `ready-to-ship.sh` and `build-appimage.sh`; add a freshness
  check.
- `scripts/update-pot.sh`: extract strings (`xgettext` or a small Python
  extractor for `_()`, `ngettext()`, `N_()`) into the POT; `--check` mode
  fails when the POT is stale.
- `scripts/compile-locales.sh`: run `msgfmt --check --statistics` for every
  `.po`; fail on errors.
- `pyproject.toml`: add `"locale/*/LC_MESSAGES/*.mo"` to package-data.
  `MANIFEST.in`: include `po/*.po`, `po/*.pot`, and the compiled locale tree.
- Packaging: because catalogs are inside `package_purger/`, existing package
  recipes pick them up through the Python package. Verify in each artifact
  with an audit check that at least one `.mo` exists.

**Tests (`tests/test_i18n.py` and additions)**

- Auto detection matrix: `LANG=de_DE.UTF-8`, `LANG=pt_BR.UTF-8`,
  `LANGUAGE=fr:de`, `LC_ALL=C`, `LANG=POSIX`, empty env, unknown locale.
- Explicit setting overrides env; `auto` ignores a stale explicit value.
- Missing `.mo` falls back to English without error.
- Fake catalog test: build a temporary `.mo` in a test (or ship a test
  catalog under `tests/fixtures/locale`) with a different word order and
  plural forms; assert `_()`, `ngettext()`, and `text.count()` use it.
- `text.py` helpers: singular/plural in English and in a fake multi-form
  catalog; named placeholder order.
- Language setting: default `"auto"`, saved, first option is
  `Auto (System)` matching Color mode, Theme, Reduce motion, and Text scale;
  English is always listed, and any available catalog adds its endonym.
- Log/journal stability: a log line and journal entry are identical for
  `en` and a fake translation.
- String extraction lint: AST scan of GUI/CLI modules reports user-visible
  string literals not wrapped in `_()`/`N_()` (explicit allowlist for logs,
  CSS, icon names, paths, test ids). Start with an allowlist and burn it
  down during WS-1; gate fails on new unwrapped user-visible strings.
- Catalog compile check in the gate: `scripts/compile-locales.sh` passes.

**Acceptance**

- With a `de` catalog installed (test fixture in 1.0.3; a future reviewed
  catalog later), `LANG=de_DE.UTF-8` shows translated GUI and CLI text;
  untranslated strings fall back to English.
- With no catalogs (1.0.3 default), `Auto (System)` resolves to English and
  the UI works with no traceback.
- `Auto (System)` is default; explicit language overrides env.
- No traceback when catalogs or `gettext` data are missing.
- Logs and journal stay English.
- All user-visible strings are extracted; `--check` and compile scripts pass.
- Existing 694 tests stay green.

### WS-2: Settings option-row button redesign (P1)

**Goal:** the action buttons inside Settings option rows stop dominating
rows. They keep short text labels and use compact styling consistent with the
rest of the app. This workstream does not change the Settings sidebar
subtabs, the search entry, or the main tab bar.

**Scope**

- In scope: buttons that sit inside Settings option rows (`Adw.ActionRow`
  suffix buttons) and the per-group reset rows.
- Out of scope: Settings sidebar subtabs, main tab bar, search entry,
  dialog buttons, Ko-fi image button.

**Evidence**

- `/tmp/opencode/shot/settings-appearance.png`: the `Reset group` row holds a
  large `Reset` button about 48 px tall.
- `/tmp/opencode/shot/settings-diagnostics.png`: nine large boxed buttons
  (`Open`, `Reset`, `Copy`, `Export`, `Import`, `Open folder`, `Copy path`)
  fill the right side of every row. Row height is driven by the button.

**Design**

1. **Remove per-group reset rows.**
   - Delete the `Reset group` `Adw.ActionRow` and the per-group reset
     button created by `_add_settings_group_reset()` (`settings.py:1520`).
   - Remove the per-group reset wiring and the `_reset_settings_group`
     helper if nothing else uses it.
   - Keep the global `Reset all settings` button in Diagnostics
     (`_reset_settings`, `settings.py:970` area) with its confirmation.
   - Keep the `_add_settings_group_reset` reset key lists only if they are
     still needed for defaults; otherwise drop them with the rows.
2. **Compact text buttons for option-row actions.**
   - Shared helper in `gui/widgets/` (for example
     `settings_action_button(label, callback, destructive=False)`):
     a `Gtk.Button(label=label)` with `valign=Gtk.Align.CENTER` and the
     compact CSS class. Keep the existing labels: `Open`, `Copy`, `Reset`,
     `Clear…`, `Export`, `Import`, `Open folder`, `Copy path`, `Create`,
     `Add`. Whether the button is flat is a CP2 screenshot decision.
   - CSS in `themes.py`: `.compact-action { min-height: 28px; padding: 2px 10px;
     font-size: 0.9em; }`. Buttons must not grow the row height beyond the
     normal `Adw.ActionRow` height. Check against compact density mode.
   - `Config path` row: two compact text buttons (`Open folder`, `Copy path`)
     that fit on one row.
   - `Clear journal…` and `Reset all settings…` keep destructive styling
     and their confirmation dialogs.
   - `Add` in the protected-path entry row stays a compact text button.
   - Tooltips remain where a label is short or ambiguous; accessible names
     come from the button label.
3. **Consistency.**
   - Use the same helper for every option-row button in all Settings pages.
   - Align the About `Uninstall…` button with the same compact sizing;
     keep its text label and confirmation.
   - Ko-fi image button stays unchanged.
4. **Accessibility.**
   - Text labels stay visible; no icon-only controls are introduced.
   - Keyboard focus order stays row order; no action becomes hover-only.
   - Destructive actions keep confirmation dialogs.

**Deliverables**

- Updated `gui/tabs/settings.py`, `gui/widgets/` helper, `gui/themes.py`
  CSS, `gui/tabs/uninstall.py` sizing alignment.
- Before/after screenshots of Appearance, Safety, Backup & Recovery,
  Diagnostics, About for the CP2 review (temporary screenshots stay outside
  the repo unless the maintainer wants them committed).

**Tests**

- `tests/test_settings_buttons.py`:
  - every Settings option-row action button has the compact CSS class;
  - no `Reset group` row exists in any Settings page; `_reset_settings_group`
    is gone or unused;
  - the global `Reset all settings` button still exists and resets defaults,
    including `mcp_allow_destructive` back to off
    (`test_reset_rebuilds_and_resets_mcp_permission`);
  - option-row buttons keep text labels (`Open`, `Copy`, `Reset`, `Clear…`,
    `Export`, `Import`, `Create`, `Add`);
  - `Config path` row has two compact buttons on one row;
  - every button has a non-empty label or accessible name;
  - destructive buttons keep confirmation (existing dialog tests).
- Existing tests that reference `settings_snapshot_button` keep passing.
- GUI Xvfb smoke passes.

**Acceptance**

- No Settings option row is dominated by a full-height boxed button; row
  height stays normal.
- All Settings actions remain reachable, labeled, and keyboard accessible.
- Per-group reset rows are gone; global reset in Diagnostics still works.
- CP2 screenshot review approves the result.
- Existing tests updated and green.

### WS-3: GitHub Releases update flow (P1)

**Goal:** the app can tell the user when a newer GitHub release exists,
download the right artifact for this install, verify it, and offer a safe
update path.

**Core module `package_purger/update_check.py`** (stdlib only, no GTK)

- Constants:
  - `REPO = "CutTheMike/package-purger"`
  - `LATEST_URL = "https://api.github.com/repos/CutTheMike/package-purger/releases/latest"`
  - `MAINTAINER_FPR = "D573AAFE35E8FB9F8C8A204AF205ECAFAF030951"`
  - `USER_AGENT = f"package-purger/{__version__}"`
- `fetch_latest_release(*, timeout=8, etag=None, opener=None) -> FetchResult`
  - `urllib.request` with `Accept: application/vnd.github+json`,
    `X-GitHub-Api-Version: 2022-11-28`, `User-Agent`, optional
    `If-None-Match`.
  - Cap response size (for example 512 KiB).
  - HTTPS only. Reject redirects to non-HTTPS. `urllib` verifies TLS by
    default; do not disable.
  - Map failures to a result type: network error, timeout, HTTP 403/429
    rate limit (`X-RateLimit-Remaining: 0`), 404, malformed JSON, too large.
    Never raise to GUI callers.
  - 304 returns `not_modified` and keeps cached data.
- `ReleaseInfo` dataclass: `version` (tag without `v`), `tag`, `html_url`,
  `published_at`, `notes`, `assets` (`name`, `url`, `size`).
  Ignore drafts. Ignore prereleases unless the running version is a
  prerelease.
- `parse_version(text) -> tuple[int, int, int, int, str]` and
  `is_newer(current, latest) -> bool`:
  - numeric `X.Y.Z` comparison; prerelease sorts before its release;
    non-version tags return `False`; local fallback versions compare
    normally.
- Cache/state file `$XDG_CACHE_HOME/package-purger/update-check.json` (fallback
  `~/.cache/...` via `invoking_home()`):
  - `{last_checked, etag, latest_version, latest_tag, html_url, dismissed_version}`.
  - Default throttle 24 h. Manual check bypasses throttle. Failures are
    cached for at most 1 h to avoid hammering a down API.
- `select_asset(release, method_info, os_info) -> Asset | None`:
  - AppImage -> `package-purger-gui-<ver>-x86_64.AppImage` (match suffix
    `-x86_64.AppImage`; never pick another arch).
  - Debian/Ubuntu `.deb` -> `package-purger-gui_<ver>-1_all.deb`.
  - RPM: Fedora/RHEL family -> `package-purger-gui-<ver>-1.fedora.noarch.rpm`;
    openSUSE/SLES -> `package-purger-gui-<ver>-1.suse.noarch.rpm`. Use
    `os_detect.detect_os()` fields (`id`, `id_like`) to choose.
  - Arch -> `package-purger-gui-<ver>-1-any.pkg.tar.zst`.
  - Alpine -> `package-purger-gui-<ver>-r0-noarch.apk`.
  - pip / source checkout -> `package-purger-gui-<ver>-source.zip` is not
    installed automatically; return `None` and show the command hint.
  - Unknown -> `None`; always offer the release page link.
  - Asset names come from the API; validate with `os.path.basename` and
    reject path separators or `..`.
- `verify_download(path, sums_text, asset_name, sig_text=None, gpg_keyring=None) -> VerifyResult`:
  - SHA-256 computed locally, compared to the `SHA256SUMS` line for the
    asset. Mismatch or missing entry -> fail, delete the partial file.
  - Optional GPG: if `gpg` is available and the maintainer key is present in
    the keyring, verify `SHA256SUMS.sig` against `SHA256SUMS`; report
    `signature=verified|unavailable|failed`. Signature failure blocks
    install. Never auto-import keys.
- `download_asset(asset, dest_dir, *, progress=None, cancel=None, timeout=30)`:
  - Stream to `<dest>.part` in a `0700` directory under
    `~/.cache/package-purger/updates/<version>/` or the AppImage's directory
    for self-replace. Size cap from API metadata plus slack. Atomic rename
    after verification.
- `update_plan(method_info, os_info, asset) -> UpdatePlan`:
  - AppImage: `kind="self_replace"`, target = running AppImage path
    (`APPIMAGE` env or `sys.argv[0]`); requires writable directory.
    `install()` verifies, `chmod 0755`, `os.replace`, keeps the old file as
    `<name>.old` until next successful start (cleanup best effort).
  - Native: `kind="command"`, `command` list:
    - Arch: `sudo pacman -U <file>`
    - Debian: `sudo apt install <file>`
    - Fedora/RHEL: `sudo dnf install <file>`
    - openSUSE: `sudo zypper install <file>`
    - Alpine: `sudo apk add <file>` (note signature/key trust in the UI if
      apk rejects the key)
  - pip: `pipx upgrade package-purger` or
    `pip install --upgrade <source-zip>` hint; source checkout: `git pull`.
  - No command is executed without explicit user action.

**CLI**

- `package-purger --version` prints `Package Purger <version>` (AUD-6).
- `package-purger update check [--json] [--force]`:
  - prints `Up to date (vX.Y.Z).` or `Update available: vX.Y.Z` plus the
    release URL and the install hint for the detected method;
  - `--json` returns structured fields (`current`, `latest`, `available`,
    `url`, `asset`, `method`, `error`);
  - exit 0 when check succeeded (up to date or update available); exit 1 on
    check failure. Document exit codes.
- `package-purger update download [--yes]`: P2, not required for 1.0.3.

**GUI**

- New settings keys:
  - `check_updates`: bool, default `True` (Q4).
  - `update_dismissed_version`: string, default `""`.
- Settings -> About:
  - `Updates` group:
    - row `Check for updates automatically` (switch);
    - row `Check for updates` with compact button (WS-2 style);
    - status row: `Up to date` / `Update available: vX.Y.Z` /
      `Could not check for updates` / `Last checked ...`;
    - when an update is available: `View release`, `Download update`
      (per method), `Copy command` for native, `Restart now` after AppImage
      replace.
  - Update check runs on a worker thread; UI updates only via
    `GLib.idle_add`. Never block startup or settings rendering.
- Startup: after the window is shown, if `check_updates` is on and the cache
  is stale, run one background check. On update:
  - show an info banner in the main window: `Package Purger vX.Y.Z is
    available.` with `View release` and dismiss. Dismiss stores
    `update_dismissed_version` so it does not return for that version.
  - background failure is silent (logged at debug/info only).
- Download/install flow:
  - confirmation dialog showing version, asset name, size, source URL;
  - progress row with cancel;
  - download -> `SHA256SUMS` fetch -> verify -> show `Signature verified` or
    `Checksum verified (signature not checked)` -> install/self-replace or
    show command;
  - any failure leaves no partial file and shows a clear error.
- Network disclosure: Settings -> About or Diagnostics note that update
  checks contact `api.github.com` and downloads come from
  `github.com/CutTheMike/package-purger/releases`. Document in
  `docs/safety.md`.

**Tests (`tests/test_update_check.py`, `tests/test_update_gui.py`)**

- Version comparison: newer patch/minor/major, equal, older, prerelease
  ordering, non-version tags, empty strings.
- Fetch: mocked `urlopen` for 200, 304, 403 rate limit, 429, 404, timeout,
  malformed JSON, oversized body, redirect to non-HTTPS (rejected).
- No real network in tests: patch `urllib.request.urlopen`; optional guard
  env `PACKAGE_PURGER_NO_NETWORK=1` in tests.
- Cache throttle: second call within 24 h makes no request; `--force`
  bypasses; failure cached at most 1 h.
- Asset selection table per install method and distro family, including
  unknown method and wrong architecture.
- Verification: matching hash, mismatched hash, missing entry in
  `SHA256SUMS`, missing `SHA256SUMS` file, GPG unavailable, GPG present and
  valid, GPG invalid (blocks), key absent.
- Path safety: asset names with `..` or `/` rejected; download dir is user
  owned; partial file removed on failure/cancel.
- AppImage self-replace: simulated file replace in temp dir; `.old` backup;
  non-writable dir falls back to manual link.
- Native commands: exact command lists per distro family.
- CLI: `--version`; `update check --json` with mocked API; exit codes;
  no network when `check_updates` is off.
- GUI: About rows exist and show status; banner appears once per version;
  dismiss persists; worker uses `GLib.idle_add`; no check when disabled.
- Settings defaults and config validation for new keys.

**Acceptance**

- A real release newer than the running version is detected against the
  live GitHub API in a manual smoke (not in the automated suite).
- No automatic network call when `check_updates` is off.
- Checksum mismatch or missing `SHA256SUMS` blocks install.
- AppImage update replaces the file atomically and offers restart.
- Native install path shows the correct command for each distro family.
- No partial files remain after cancel or failure.
- Privacy and network behavior documented.

### WS-4: Audit fixes (P0/P1/P2)

Implement AUD-1 through AUD-17 from Section 7. P0/P1 items must land with
failing-then-passing tests. P2 items may be deferred only with a written
reason in the release notes.

Order:

1. AUD-1 to AUD-5 (home/XDG correctness) — small, isolated, testable.
2. AUD-6 (`--version`) — needed by WS-3.
3. AUD-7 (timeouts) and AUD-8 (GTK deprecations).
4. AUD-10 to AUD-12 as part of WS-1.
5. AUD-13 (metainfo date) with release scripts.
6. AUD-14 (AppImage scan performance).
7. AUD-15 as WS-2.
8. AUD-16 (settings search) and AUD-9 (logging).
9. AUD-17 (`_legacy.py` rebind) is completed before 1.0.3; full test and
   container gates must pass on the explicit module/mixin structure.

### WS-5: Regression tests and gates (P0)

- Add tests with each fix and feature.
- Extend `scripts/test-all.sh --fast` with:
  - `scripts/compile-locales.sh` (when catalogs exist),
  - `scripts/update-pot.sh --check`,
  - the i18n string lint.
- Keep `--distro` matrix rows and the dummy purge unchanged; add an artifact
  audit check that `.mo` files are present in every format.
- Add a GUI smoke that switches to Settings and takes the same screenshot
  check under Xvfb (optional script under `scripts/`).
- Run the suite on host Python 3.14 and in the container matrix (Python 3.10
  and 3.11 rows) to catch gettext/argparse differences.

### WS-6: Artifacts, docs, and release (P0)

- Update `docs/gui-guide.md` (Language setting, Updates group, redesigned
  Settings actions).
- Update `docs/safety.md` with the update network behavior and verification.
- Update `README.md` features and support matrix.
- Write `docs/RELEASE-1.0.3.md` and the `CHANGELOG.md` section.
- Update `docs/release-checklist.md` for the metainfo date, POT freshness,
  locale compile, and `--version` smoke.
- Run `scripts/set-version.sh 1.0.3`.
- Build, sign, checksum, and smoke all artifacts (same set as v1.0.2).
- Record hashes and any skips honestly.
- Tag `v1.0.3` only after all artifacts pass smoke.
- Publish the GitHub release with the artifacts the update flow expects.

## 9. Execution phases

| Phase | Work | Priority | Depends on | Exit gate |
| --- | --- | --- | --- | --- |
| 0 | Resolve Q1-Q8, confirm version, capture before screenshots | P0 | none | Closed 2026-12-21: `1.0.3`; decisions recorded in Section 4 |
| 1 | WS-1 i18n infrastructure, string wrapping, Auto detection, catalogs | P1 | Phase 0 | `test_i18n` green; POT check and compile pass; manual `LANG=de_DE.UTF-8` run |
| 2 | WS-2 Settings button redesign | P1 | Phase 0 | Before/after screenshots approved at CP2; widget tests green |
| 3 | WS-3 update flow (core, CLI, GUI) | P1 | Phase 1 (translated strings), Phase 2 (button helper) | Update tests green; manual live API smoke; checksum failure blocks |
| 4 | WS-4 audit fixes | P0/P1/P2 | Phase 1 | Every P0/P1 finding has a test; P2 deferred items listed |
| 5 | WS-5 full validation | P0 | Phases 1-4 | Host suite, linters, container matrix, GUI smoke pass |
| 6 | WS-6 artifacts, docs, release | P0 | Phase 5 | Signed artifacts, checksums, notes, tag checklist |

### Parallel lanes

- **Lane A (i18n):** WS-1 -> parts of WS-4 (AUD-10 to AUD-12) -> WS-5.
- **Lane B (design):** WS-2 -> parts of WS-4 (AUD-15) -> WS-5.
- **Lane C (updates):** WS-3 -> WS-5 (depends on `--version` from WS-4).
- **Lane D (audit fixes):** AUD-1 to AUD-9, AUD-13, AUD-14, AUD-16 can run
  in parallel with A-C.

### Approval checkpoints

- **CP1:** Plan and Q1-Q8 decisions approved (closed 2026-12-21).
- **CP2:** Review WS-1, WS-2, WS-3 diffs and the before/after Settings
  screenshots.
- **CP3:** Review audit-fix diff, full test/matrix summary, and remaining
  P2 list before building artifacts.
- **CP4:** Review release notes, artifact list, and update-flow smoke
  before tagging or publishing.

## 10. Validation commands

Host:

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q package_purger
.venv/bin/python -m pyflakes package_purger
.venv/bin/python -m mypy package_purger
.venv/bin/python -m ruff check .
bash scripts/compile-locales.sh
bash scripts/update-pot.sh --check
xvfb-run -a bash scripts/gui-smoke-xvfb.sh 8
```

Automation:

```bash
./scripts/test-all.sh --fast
./scripts/test-all.sh --distro --jobs 3
./scripts/test-all.sh --full
```

Release:

```bash
scripts/set-version.sh 1.0.3
RELEASE_TAG=v1.0.3 .venv/bin/python -m pytest tests/test_version_consistency.py
scripts/ready-to-ship.sh 1.0.3
(cd dist/release/v1.0.3 && sha256sum -c SHA256SUMS)
(cd dist/release/v1.0.3 && gpg --verify SHA256SUMS.sig SHA256SUMS)
```

## 11. Risks and mitigations

| ID | Risk | Mitigation |
| --- | --- | --- |
| R1 | Wrapping 1,500+ strings breaks markup, word order, or counts | Named placeholders, `ngettext`, keep markup out of strings, string lint test, fake-catalog tests |
| R2 | Language switch needs restart and confuses users | Persistent notice with `Restart now`; live rebuild evaluated as P2 |
| R3 | Unreviewed machine translations ship as complete | 1.0.3 ships the English identity catalog only (D15); future catalogs ship only after review; English fallback for missing strings |
| R4 | Settings redesign hides actions or breaks accessibility | Tooltips plus accessible labels; CP2 screenshot review; widget tests |
| R5 | Update check leaks data or surprises users | Off switch, documented request, no token, 24 h throttle, no telemetry |
| R6 | GitHub API rate limit or outage | ETag cache, 24 h throttle, 1 h failure cache, silent background failure, manual release link |
| R7 | Malicious or corrupted download | HTTPS only, pinned repo, mandatory SHA-256, optional GPG with pinned fingerprint, no auto-exec |
| R8 | Wrong artifact for a distro | Explicit method/distro-family mapping table with tests; unknown method falls back to release page |
| R9 | AppImage self-replace breaks a running app | Download to same dir, atomic `os.replace`, `.old` backup, restart prompt, non-writable fallback |
| R10 | Native package update conflicts with package manager | Never overwrite files; show exact package-manager command; P2 in-app install only through confirmation |
| R11 | XDG/home fixes change existing path behavior | Simulated `SUDO_UID` tests; keep XDG first and fall back to invoking home |
| R12 | Container matrix rows lack gettext tooling | `msgfmt`/`xgettext` only needed on the build host; runtime uses compiled `.mo`; script tests skip when gettext tools are absent; verify `.mo` presence in artifacts |
| R13 | `_legacy.py` refactor expands scope | Complete AUD-17 before 1.0.3; gate with pytest, ruff, pyflakes, mypy, compileall, GUI smoke, artifact audit, and container matrix |
| R14 | arm64 still untested | Same as v1.0.2: `SKIPPED` with reason; no claim |

## 12. Out of scope and removed items

- Bundling GTK/libadwaita/PyGObject/Python into native packages.
- Flatpak packaging and sandboxing.
- Snap support.
- CI unless requested.
- arm64 release claims without a run.
- Automatic silent updates.
- Translating logs, journal, or JSON output.
- Recovery entry deletion (removed in the previous plan, stays removed).

## 13. Task checklist

### Phase 0 - Plan approval

Decisions confirmed by the maintainer on 2026-12-21.

- [x] Confirm version target `1.0.3` (Q1). -> `1.0.3`.
- [x] Confirm languages shipped in 1.0.3 (Q2). -> pipeline + English only.
- [x] Confirm restart-required language switch (Q3). -> restart with `Restart now`.
- [x] Confirm update check default and privacy wording (Q4). -> on, once per 24 h.
- [x] Confirm native update is command-first (Q5). -> command-first.
- [x] Approve Settings redesign approach (Q6). -> compact text labels on option-row actions; remove per-group reset rows.
- [x] Confirm GPG verification policy (Q7). -> SHA-256 mandatory, GPG when available.
- [x] Confirm catalog location (Q8). -> inside the Python package.
- [x] Re-record baseline on the agreed `.venv` setup.

### Phase 1 - Localization (WS-1)

- [x] Add `package_purger/i18n.py` with `init`, `detect_system_language`,
      `available_languages`, `_`, `ngettext`, `N_`.
- [x] Remove dead gettext block from `gui/_legacy.py` (AUD-10).
- [x] Add `language` setting default `"auto"` in `config.py`.
- [x] Add Language combo row under Settings -> Appearance.
- [x] Add restart notice and `Restart now` action.
- [x] Rewrite `text.py` helpers on `ngettext` and named placeholders
      (AUD-12).
- [x] Wrap user-visible GUI strings (all tabs, dialogs, toasts, banners,
      notifications, helpers).
- [x] Wrap CLI help and errors; call `i18n.init()` before parser build.
- [x] Add `scripts/update-pot.sh` and `scripts/compile-locales.sh`.
- [x] Add `po/package-purger.pot` (English source). No translated catalog
      ships in 1.0.3 (D15); the English identity catalog `po/en.po` compiles
      to `package_purger/locale/en/LC_MESSAGES/package-purger.mo`.
- [x] Add locale files to `pyproject.toml`, `MANIFEST.in`, and build scripts.
- [x] Add i18n tests and string lint.
- [x] Manual run with `LANG=de_DE.UTF-8` using a temporary test catalog;
      confirm English fallback with no catalog.

### Phase 2 - Settings redesign (WS-2)

- [x] Add compact text button helper in `gui/widgets/`.
- [x] Add `.compact-action` CSS in `gui/themes.py`.
- [x] Delete per-group `Reset group` rows and `_add_settings_group_reset`.
- [x] Keep global `Reset all settings` in Diagnostics.
- [x] Convert option-row action buttons to compact text buttons (same
      labels).
- [x] Fit `Config path` row's two compact buttons on one row.
- [x] Align About `Uninstall…` styling.
- [x] Capture before/after screenshots for CP2.
- [x] Add `tests/test_settings_buttons.py`; update existing tests.
- [x] GUI smoke passes.

### Phase 3 - Update flow (WS-3)

- [x] Add `package_purger/update_check.py` (fetch, parse, compare, cache,
      asset selection, verification, update plan).
- [x] Add `--version` to CLI (AUD-6).
- [x] Add `update check` CLI subcommand with `--json` and `--force`.
- [x] Add settings keys `check_updates` and `update_dismissed_version`.
- [x] Add Settings -> About -> Updates group.
- [x] Add startup background check, banner, dismiss.
- [x] Add download/verify/install flow with progress and cancel.
- [x] Add AppImage self-replace with `.old` backup and restart.
- [x] Add native command mapping and `Copy command`.
- [x] Document network behavior in `docs/safety.md`.
- [x] Add update tests; no real network in tests.
- [x] Manual live API smoke with a newer release tag (mocked or real).
      Live API 2026-12-23: current 1.0.2 up to date (rc=0); current 1.0.1
      reported 1.0.2 with `package-purger-gui-1.0.2-1-any.pkg.tar.zst`
      (rc=0); repeated request ETag 304 handled; GUI Xvfb smoke passed.

### Phase 4 - Audit fixes (WS-4)

- [x] AUD-1 lazy AppImage roots.
- [x] AUD-2 `is_user_root` invoking home.
- [x] AUD-3 Flatpak data dir invoking home.
- [x] AUD-4 scanner roots invoking home.
- [x] AUD-5 journal/log/trash fallbacks invoking home.
- [x] AUD-7 subprocess timeouts.
- [x] AUD-8 remove GTK deprecation warnings.
- [x] AUD-9 log runtime guard exception.
- [x] AUD-13 metainfo release date and release notes.
- [x] AUD-14 AppImage scan performance.
- [x] AUD-16 settings search iterates pages; no-match placeholder.
- [x] AUD-17 `_legacy.py` rebind refactor (completed before 1.0.3; see note below).

**AUD-17 completion note:** `package_purger/gui/_legacy.py` and
`package_purger/gui/_compat.py` are removed. Shared constants live in
`gui/constants.py`, pinned GTK imports in `gui/gtk.py`, reusable helpers in
`gui/helpers.py`, and shared window state/methods in `gui/window.py`.
Per-tab, theme, icon, menu, and output logic lives in explicit mixin modules
with real imports. `PackagePurgerApp`, `main`, and the unsupported-runtime
window live in `gui/app.py`; `gui/__init__.py` is a static compatibility
facade with no `rebind` loop or attribute sync. The full host and container
validation gates run against this structure.

### Phase 5 - Full validation (WS-5)

- [x] Host pytest green with new tests.
      `./scripts/test-all.sh --fast`: 867 passed, 1 skipped, 26 subtests
      passed (RELEASE_TAG unset skip); `8 checks recorded, 0 failed`.
- [x] ruff, pyflakes, mypy, compileall clean.
- [x] Zero deprecation warnings in pytest output.
      Settings/i18n tests also pass under
      `PYTHONWARNINGS=error::DeprecationWarning`.
- [x] Locale compile and POT freshness checks pass.
- [x] i18n string lint passes.
- [x] Container matrix rows pass (Arch, Debian, Ubuntu 24.04, Fedora,
      openSUSE, Alpine, Rocky 10, Pop proxy) and AppImage rows pass.
      `GNUPGHOME=/tmp/opencode/gnupg-test bash scripts/distro-test.sh
      --run-dir dist/test-runs/phase5-distro-final3 --jobs 3 --artifacts
      --artifact-dir /tmp/opencode/pp-artifacts-audit` -> 13/13 PASS:
      native Arch, Debian stable, Ubuntu 24.04, Fedora latest, openSUSE
      Tumbleweed, Alpine latest, Rocky 10, Pop 24.04; AppImage Debian 12,
      Ubuntu 22.04, openSUSE Leap 15.6, Rocky 9, Pop 22.04. Native rows
      passed source suite, dummy purge, signed artifact install, CLI smoke,
      and Xvfb GUI smoke; Rocky 10 skipped GUI tests/smoke because image has
      no Xvfb (non-GUI source subset passed). All AppImage rows passed GUI
      smoke. Test build used version 1.0.2 signed with temporary test key in
      `/tmp/opencode/gnupg-test`; Phase 6 repeats with 1.0.3 and the release
      key.
- [x] GUI Xvfb smoke passes.
      `env PACKAGE_PURGER_CONFIG=/tmp/opencode/pp-smoke-config.json
      XDG_CACHE_HOME=/tmp/opencode/pp-smoke-cache
      PACKAGE_PURGER_NO_NETWORK=1 PYTHON=.venv/bin/python
      ./scripts/gui-smoke-xvfb.sh 8` -> `GUI smoke OK (rc=124)` (timeout kill, script exit 0).
- [x] Artifact audit confirms `.mo` files and update asset names.
      `GNUPGHOME=/tmp/opencode/gnupg-test ./scripts/ready-to-ship.sh 1.0.2
      --output /tmp/opencode/pp-artifacts-audit --yes` -> exit 0;
      `scripts/audit_artifacts.py /tmp/opencode/pp-artifacts-audit
      --version 1.0.2` -> `9 checks, 0 failed`; compiled `.mo` present in
      AppImage, deb, Fedora RPM, SUSE RPM, Arch pkg, Alpine APK, source zip;
      `select_asset` mapping passes; `SHA256SUMS` covers all 7 artifacts;
      `sha256sum -c` and test-key `gpg --verify` pass. Test build only; Phase
      6 rebuilds signed 1.0.3.

### Phase 6 - Release (WS-6)

- [x] Update `docs/gui-guide.md`, `docs/safety.md`, `README.md`.
- [x] Write `docs/RELEASE-1.0.3.md` and `CHANGELOG.md`.
- [x] Update `docs/release-checklist.md`.
- [x] Run `scripts/set-version.sh 1.0.3`.
- [x] Update metainfo release date to the actual release date.
- [x] Run version consistency with `RELEASE_TAG=v1.0.3`.
      `RELEASE_TAG=v1.0.3 PACKAGE_PURGER_NO_NETWORK=1 .venv/bin/python -m
      pytest -q tests/test_version_consistency.py` -> `4 passed in 0.02s`.
- [x] Run full gate.
      `PACKAGE_PURGER_NO_NETWORK=1 ./scripts/test-all.sh --fast --run-dir
      dist/test-runs/phase6-fast-2` -> 8 checks, 0 failed; pytest `867 passed,
      1 skipped, 26 subtests passed`; ruff, pyflakes, mypy, compileall, POT,
      locales, i18n lint PASS. Signed build verification gate also passed
      (including desktop-file, AppStream, GUI smoke, CLI-in-module, version).
- [x] Build, sign, and verify all artifacts and checksums.
      `GPG_PASSPHRASE=... PACKAGE_PURGER_NO_NETWORK=1
      ./scripts/ready-to-ship.sh 1.0.3 --yes` -> rc=0; 11 built, 7
      native-signed, 0 skipped into `dist/release/v1.0.3`; `sha256sum -c
      SHA256SUMS` 10/10 OK; `gpg --verify` good signature from
      `D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`; `audit_artifacts.py
      dist/release/v1.0.3 --version 1.0.3` -> 9 checks, 0 failed; container
      matrix 13/13 PASS (`dist/test-runs/phase6-distro-final2`). arm64 not
      tested.
- [ ] Tag `v1.0.3` (deferred: user requested no GitHub upload/tag/push).
- [ ] Publish GitHub release with artifacts, `SHA256SUMS`,
      `SHA256SUMS.sig`, notes, and Alpine pubkey (deferred: user requested no
      GitHub upload/tag/push).
- [ ] Confirm the update flow sees `v1.0.3` and selects the right asset on a
      v1.0.2 install (requires published release; deferred).

## 14. Addendum (2026-12-25): standalone MCP server and GUI translations

- **Status:** active; reopens Phase 6 (artifacts, release notes, and container
  evidence are stale until this addendum is complete).
- **Version:** remains `v1.0.3` (D14) unless the maintainer changes it.
- **Supersedes:** D15 and Q2. The release now ships six translated GUI
  catalogs.
- **Local-only rule:** no GitHub upload, push, tag, or release publication.

### 14.1 Addendum decisions

| ID | Decision | Status |
| --- | --- | --- |
| D17 | Remove MTP completely: module, protocol, HTTP server, Basic auth, credentials, port, start/stop controls, config keys, UI, docs, tests, and lint allowlist entries. Replace it with a standalone stdio Model Context Protocol (MCP) server for agents. | Accepted |
| D18 | The MCP server runs as its own process over stdio. It must not require the GUI, an HTTP port, Basic auth, or any network listener. Reuse the existing task whitelist, `build_command`, `run_task`, lock, timeout, output truncation, and in-memory run logs. | Accepted |
| D19 | Preserve safety gates: dry-run is the default; a real destructive run requires `dry_run=false`, `yes=true`, and the new config switch `mcp_allow_destructive=true` (default `false`). The GUI exposes only this permission switch and setup information for MCP; there is no server start/stop control. Old `mtp_*` keys and legacy `gui.mtp` mappings are removed, not migrated. | Accepted |
| D20 | MCP transport is newline-delimited JSON-RPC 2.0 over stdin/stdout. Support `initialize`, `notifications/initialized`, `ping`, `tools/list`, and `tools/call`. Expose `list_tasks`, `get_logs`, and the whitelisted task tools (`scan_leftovers`, `purge_orphans`, `purge_leftovers`, `purge_appimage`, `remove_packages`). stdout carries protocol messages only; logs go to stderr. No resources, prompts, sampling, HTTP, or SSE. | Accepted |
| D21 | Translation is GUI-only. English remains the source language. Ship translated GUI catalogs for `de` (Deutsch), `fr` (Français), `pt` (Português), `pt_BR` (Português (Brasil)), `ru` (Русский), and `zh_CN` (简体中文). CLI output, logs, journal records, exception messages, and `--json` output stay English. The CLI must not load translated catalogs. | Accepted (user direction) |
| D22 | Rebuild and verify signed `v1.0.3` artifacts locally after code, config, UI, locale, and documentation changes. Update local release notes with new hashes and evidence. Do not upload, push, tag, or publish. | Accepted (user direction) |
| D23 | Extend MCP beyond cleanup tasks with trash/recovery, snapshots, and settings tools: `list_trash`, `restore_trash`, `empty_trash`, `list_recovery`, `recover`, `list_snapshots`, `snapshot_status`, `create_snapshot`, `get_settings`, `update_settings`. Read-only tools never mutate. Mutating tools keep the same dry-run default and require `dry_run=false`, `yes=true`, and `mcp_allow_destructive=true`. `get_settings` omits secret-like fields. `update_settings` accepts known GUI settings but rejects `mcp_allow_destructive` so MCP cannot grant itself destructive permission. | Accepted (user direction) |

### 14.2 Addendum scope

**In scope**

- Full removal of MTP references from code, configuration, GUI, packaging,
  tests, scripts, and active documentation.
- New standalone MCP server module and stdio entry point, with protocol tests
  and safety-gate tests.
- MCP configuration switch and simplified Settings UI.
- Expanded MCP coverage for trash/recovery, snapshots, and settings with the
  same dry-run/yes/permission gates and protected `mcp_allow_destructive`.
- GUI-only translation catalogs for `de`, `fr`, `pt`, `pt_BR`, `ru`, and
  `zh_CN`, compiled into the bundled locale tree.
- Tests proving GUI localization works and CLI/log/journal/JSON output stays
  English.
- Updated release docs, rebuilt local artifacts, artifact audit, checksum
  and signature verification, and container matrix rerun.

**Out of scope**

- HTTP, WebSocket, SSE, or network-accessible MCP transports.
- MCP authentication, ports, tokens, or remote exposure.
- MCP resources, prompts, sampling, or roots.
- Translating CLI output, logs, journal entries, exception messages, or
  `--json` output.
- Adding languages outside the six translated catalogs.
- arm64 claims without an actual arm64 run.
- Publishing to GitHub, creating tags, pushing commits, or creating a
  GitHub release.

### 14.3 WS-7: MTP removal and standalone stdio MCP server (P0)

**Goal:** agents can run Package Purger tasks through a standard stdio MCP
server without starting or connecting to the GUI, while all existing safety
limits remain enforced.

**Remove MTP**

- Delete `package_purger/mtp.py` and `tests/test_mtp.py` (replace tests with
  `tests/test_mcp.py`).
- Remove `mtp` imports, `MTPController` creation, watchdog, and shutdown hooks
  from `package_purger/gui/window.py` and uninstall/quit paths.
- Remove `DEFAULT_MTP_PORT`, `DEFAULT_MTP_USER`, `PBKDF2_ITERATIONS`,
  `hash_password`, `verify_password`, `mtp_settings`, `save_mtp_settings`,
  `verify_credentials`, `mtp_start_on_launch`, `mtp_allow_destructive`,
  `mtp_log_size`, and the `gui.mtp` legacy mapping from `config.py`.
- Remove MTP settings widgets, password generation/display, start/stop
  handlers, curl example, and reset/show wiring from
  `package_purger/gui/tabs/settings.py`.
- Remove MTP mentions from `README.md`, `docs/gui-guide.md`,
  `docs/safety.md`, `docs/release-checklist.md`, `CHANGELOG.md`,
  `docs/RELEASE-1.0.3.md`, scripts, and comments. Add a check that no active
  MTP references remain outside historical release notes.
- Remove MTP entries from `scripts/check_i18n_lint.py` allowlist and update
  tests that assert settings reset or page contents.

**New MCP server**

- Add `package_purger/mcp.py` (stdlib only, no GTK import) and a module entry
  point: `python3 -m package_purger.mcp`.
- Add console script `package-purger-mcp = "package_purger.mcp:main"` in
  `pyproject.toml`; verify every native package installs it. If packaging
  strips console scripts, fix packaging or document and test the module
  command. Verify each artifact has a working no-GUI launch path; add an
  AppImage `--mcp` forwarder only if required to run the bundled module over
  stdio without starting the GUI.
- Transport:
  - read one JSON-RPC 2.0 message per line from stdin; write one compact
    JSON response per line to stdout; flush after each response;
  - never write logs, warnings, or tracebacks to stdout; configure logging
    for stderr and keep the log logger named `mcp`;
  - enforce a bounded request size and return JSON-RPC parse/invalid-request
    errors without exiting;
  - accept notifications without a response; exit cleanly on EOF; handle
    `KeyboardInterrupt`/`SIGTERM` without corrupting stdout;
  - implement `initialize` with protocol version negotiation, `tools`
    capability, and server info; `ping`; `tools/list`; `tools/call`;
    unknown methods return JSON-RPC `-32601`; invalid params return `-32602`.
- Tool surface:
  - `list_tasks` returns task id, name, description, parameters, and whether
    the task is read-only or destructive;
  - `get_logs` returns recent in-memory runs; `limit` is an integer clamped to
    the fixed history bound (no configurable MTP log-size key);
  - one tool per whitelisted task: `scan_leftovers`, `purge_orphans`,
    `purge_leftovers`, `purge_appimage`, `remove_packages`;
  - trash/recovery tools: `list_trash`, `restore_trash`, `empty_trash`,
    `list_recovery`, `recover`;
  - snapshot tools: `list_snapshots`, `snapshot_status` (never `probe-create`),
    `create_snapshot`;
  - settings tools: `get_settings` (known GUI settings, no secret-like fields)
    and `update_settings` (known GUI keys only, same gates, rejects
    `mcp_allow_destructive`);
  - each mutating/read-only tool has a JSON Schema with its parameters plus
    `dry_run` (boolean, default `true`) and `yes` (boolean, required to be
    `true` only for a real run). Validate package names, paths, identifiers,
    limits, and settings values; read-only tools never mutate;
  - `scan_leftovers` is read-only and always returns dry-run output;
  - return a structured MCP result containing the run report (`id`, task,
    dry-run flag, return code, summary, stdout, stderr, duration, command)
    and set `isError: true` for task validation, lock, permission, timeout,
    or nonzero-exit failures instead of crashing the server;
  - expose parsed JSON payloads (`entries`, `status`, `results`) and
    action wording for trash/recovery/snapshot/settings operations.
- Safety and execution:
  - `run_task` keeps the single non-blocking run lock, subprocess timeout
    (`RUN_TIMEOUT`), `child_env()`, privilege lock, output truncation, and
    bounded in-memory run history;
  - real destructive/system-changing runs fail unless `dry_run=false`,
    `yes=true`, and `mcp_allow_destructive` is `true` in config; config is
    re-read per task;
  - dry-run remains the default for every request; no implicit destructive
    behavior; MCP cannot change `mcp_allow_destructive` itself;
  - no HTTP server, socket bind, basic-auth code, password handling, or
    network dependency; no GUI import.

**Configuration and GUI**

- Add `mcp_allow_destructive: False` to `DEFAULT_GUI_SETTINGS` and
  nested/flat config round-trip support. Remove all MTP keys and aliases.
- Replace the Settings Remote Control MTP page with an Agent Integration
  (MCP) page/group containing:
  - a short explanation that MCP runs locally over stdio when an agent starts
    `package-purger-mcp` (or `python -m package_purger.mcp`);
  - a step copy field or selectable example command;
  - the `Allow destructive MCP tasks` switch, default off, with a warning
    that real deletions still require explicit `dry_run=false` and `yes=true`;
  - no start/stop server buttons, port, username, password, or auth fields.
- Keep the page reachable from Settings navigation and search; update
  `tests/test_settings_implementation.py`, `tests/test_settings_buttons.py`,
  and any UX consistency tests.

**Tests (`tests/test_mcp.py` and updated config/GUI tests)**

- Config: new `mcp_allow_destructive` defaults to `false`; saves and reloads;
  old MTP keys are absent from defaults and ignored/not exposed; no password
  hashing helpers remain.
- Protocol: initialize/negotiated version, initialized notification with no
  response, ping, tools/list schemas, unknown method, malformed JSON,
  invalid request, unknown tool, invalid arguments, oversized line, EOF.
- Stdout purity: run with fake stdin/stdout streams; assert every stdout line
  is valid JSON-RPC and no log text appears there; logs go to stderr.
- Tool calls: `list_tasks`, `get_logs`, and each task tool; dry-run default;
  real run denied without `yes`; real run denied with config switch off;
  real run allowed only with all three gates; read-only scan cannot become
  destructive; lock contention; timeout; nonzero exit; output truncation;
  name validation; no network or socket calls.
- No-GUI launch: `python -m package_purger.mcp` imports and handles
  initialize/tools/list without importing GTK or creating a window.
- MTP removal: import fails for `package_purger.mtp`; no `mtp` references in
  code/config/UI active docs; settings page exposes no MTP controls.
- Packaging/audit: MCP module is present in source zip and native packages;
  documented no-GUI launch path works in artifact checks.

### 14.4 WS-8: GUI-only translations (P1)

**Goal:** GUI users can select English, German, French, Portuguese, Brazilian
Portuguese, Russian, or Simplified Chinese; all translated strings are GUI
strings, while CLI and logs stay English.

**Catalogs and extraction**

- Keep `po/en.po` as the English identity catalog and add:
  - `po/de.po` — German, 2 plural forms;
  - `po/fr.po` — French, 2 plural forms;
  - `po/pt.po` — Portuguese, 2 plural forms;
  - `po/pt_BR.po` — Brazilian Portuguese, 2 plural forms;
  - `po/ru.po` — Russian, 3 plural forms;
  - `po/zh_CN.po` — Simplified Chinese, 1 plural form.
- Translate GUI-owned strings only: strings rendered by `package_purger/gui/**`
  and shared text helpers used by the GUI (`text.py`, `constants.py` where
  rendered in the GUI). Keep CLI-only msgids untranslated in shipped catalogs
  (empty `msgstr` -> English fallback). Do not translate log messages,
  journal text, exception strings, or `--json` keys.
- Keep `po/package-purger.pot` complete for source tracking, or add an explicit
  GUI-only extraction mode if needed; either way, add a check that shipped
  `.po` files contain translations only for GUI msgids. Preserve gettext
  headers, `Language`, plural forms, `msgctxt`, and placeholder names.
- Compile with `scripts/compile-locales.sh` into
  `package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo` and commit the
  compiled catalogs alongside the sources, matching the existing `en` layout.
  Update the script comment that claims 1.0.3 ships English only.
- Ensure `available_languages()` lists English plus `de`, `fr`, `pt`,
  `pt_BR`, `ru`, and `zh_CN` with endonyms (`English`, `Deutsch`, `Français`,
  `Português`, `Português (Brasil)`, `Русский`, `简体中文`), and `Auto (System)`
  remains first in the Settings Language row.
- `i18n.py` language matching must handle `de_DE`, `fr_FR`, `pt_PT`, `pt_BR`,
  `ru_RU`, and `zh_CN`/`zh_CN.UTF-8`; unknown locales fall back to English.

**CLI and non-GUI English rule**

- Remove translated-catalog loading from the CLI path: CLI output must stay
  English regardless of `LANG` or `PACKAGE_PURGER_LANG`. If the CLI calls the
  shared i18n helpers, initialize/force English so catalogs cannot translate
  CLI text.
- Verify logs, journal records, exception messages, and JSON output are
  byte-identical under English and translated locales.
- GUI-only strings change with the selected language; untranslated or missing
  GUI strings fall back to English without traceback.

**Tests and checks**

- Update `tests/test_i18n.py`:
  - language discovery includes the seven catalogs and endonyms;
  - `LANG=de_DE.UTF-8`, `LANG=fr_FR.UTF-8`, `LANG=pt_PT.UTF-8`,
    `LANG=pt_BR.UTF-8`, `LANG=ru_RU.UTF-8`, and `LANG=zh_CN.UTF-8` resolve to
    the right catalog;
  - each catalog loads and translates representative GUI labels, dialogs,
    toasts, and counts;
  - placeholders are preserved and plural forms work for German, French,
    Portuguese, Russian, and Chinese;
  - untranslated GUI strings fall back to English; missing/broken catalogs
    fall back safely;
  - GUI-only check finds no non-GUI translated msgids;
  - CLI output, logs, journal entries, exceptions, and `--json` stay English
    with each catalog;
  - compiled `.mo` files match `.po` sources (freshness check).
- Update i18n lint allowlist to remove MTP entries and cover new MCP GUI
  strings.
- Run `msgfmt --check` and `scripts/compile-locales.sh`; POT freshness and
  i18n lint must pass.
- GUI Xvfb smoke with each language: language row lists all seven languages,
  selecting one shows the restart notice, and launching with each locale has
  no traceback.

### 14.5 Addendum execution phases

| Phase | Work | Priority | Exit gate |
| --- | --- | --- | --- |
| 7 | WS-7 remove MTP; implement stdio MCP server, config switch, UI, entry point | P0 | MCP/removal tests green; no active MTP references; no-GUI stdio smoke passes |
| 8 | WS-8 add six GUI catalogs, compile `.mo`, enforce CLI English, update i18n tests/checks | P1 | `msgfmt`/compile/POT/lint pass; GUI locale smoke passes; CLI/log/journal/JSON English proven |
| 9 | Validation and local artifact rebuild | P0 | full gates, artifact audit, checksum/GPG, container matrix, updated local release notes |
| 10 | Local commit only | P0 | clean tree; no push/tag/release |

### 14.6 Addendum task checklist

#### Phase 7 - MTP removal and MCP

- [x] Delete `package_purger/mtp.py`, `tests/test_mtp.py`, and MTP GUI hooks.
- [x] Remove all MTP config keys, credential helpers, legacy mapping, and UI.
- [x] Implement standalone stdio MCP server module and entry point.
- [x] Implement initialize, ping, tools/list, tools/call, and error handling.
- [x] Expose task tools and list/get logs with JSON Schemas.
- [x] Keep dry-run default and require `dry_run=false` + `yes=true` +
      `mcp_allow_destructive=true` for real destructive runs.
- [x] Add Agent Integration (MCP) Settings page with destructive switch only.
- [x] Replace MTP tests with MCP protocol, safety, stdout-purity, and launch
      tests; add no-MTP-reference gate.
- [x] Expand MCP with trash/recovery, snapshots, and settings tools.
- [x] Enforce dry-run/yes/config gates on every mutating tool and forbid
      changing `mcp_allow_destructive` through MCP.
- [x] Add structured payload/action parsing and tests/docs for expanded tools.
- [ ] Verify packaging launch path for all artifacts without starting GUI.

#### Phase 8 - GUI translations

- [x] Add `po/de.po`, `po/fr.po`, `po/pt.po`, `po/pt_BR.po`, `po/ru.po`, and
      `po/zh_CN.po`.
- [x] Translate GUI strings only; keep non-GUI msgids untranslated.
- [x] Compile all seven `.mo` catalogs and update locale build comments.
- [x] Verify language list endonyms and Auto detection for all shipped locales.
- [x] Force CLI output and logs/journal/exceptions/JSON to stay English.
- [x] Update i18n tests, GUI-only catalog check, lint allowlist, and POT/compile
      checks.
- [x] Run GUI Xvfb smoke per language.

#### Phase 9 - Validation and local release rebuild

- [ ] Run targeted MCP/i18n tests with `PACKAGE_PURGER_NO_NETWORK=1` and
      `.venv/bin/python`.
- [ ] Run full fast gate and full pytest; record warnings and skips honestly.
- [ ] Run ruff, pyflakes, mypy, compileall, POT check, locale compile, and
      i18n lint.
- [ ] Run GUI Xvfb smoke and stdio MCP handshake/tool smoke.
- [ ] Rebuild signed `1.0.3` artifacts locally into `dist/release/v1.0.3`.
- [ ] Run artifact audit, `sha256sum -c`, GPG verification, and container
      matrix; confirm six translated `.mo` files and MCP module/entry point
      are present in each artifact where expected.
- [ ] Update `docs/RELEASE-1.0.3.md`, `CHANGELOG.md`, and release checklist
      with new hashes and evidence.
- [ ] Commit locally only; do not push, tag, or publish.

### 14.7 Addendum acceptance criteria

- No MTP code, config keys, UI, docs, tests, or lint references remain.
- `package-purger-mcp` / `python -m package_purger.mcp` is a working stdio
  MCP server with no GUI, HTTP port, Basic auth, or network listener.
- MCP initialize/tools work across cleanup, trash/recovery, snapshots, and
  settings; dry-run is default; real mutating tasks require all three gates;
  MCP cannot change `mcp_allow_destructive`; lock, timeout, logs, and
  validation remain intact.
- GUI language picker lists English, Deutsch, Français, Português,
  Português (Brasil), Русский, and 简体中文; each translated catalog renders GUI
  strings correctly.
- CLI output, logs, journal entries, exceptions, and `--json` stay English.
- All automated gates and artifact/container checks pass with reported skips.
- Local signed `v1.0.3` artifacts and release notes are rebuilt and verified;
  nothing is pushed or published.

### 14.8 Addendum risks

| ID | Risk | Mitigation |
| --- | --- | --- |
| R15 | Destructive MCP tool runs without intent | Dry-run default, `dry_run=false` + `yes=true` + config switch, default-off switch, tests for every gate; no auth bypass via direct run helper |
| R16 | MCP server writes logs or tracebacks to stdout, breaking JSON-RPC | Logs to stderr only; fake-stream test asserts every stdout line is valid JSON-RPC |
| R17 | Translation breaks placeholders, plural forms, or markup | `msgfmt --check`, placeholder/plural tests per locale, GUI-only catalog check, English fallback |
| R18 | CLI or logs become translated despite GUI-only rule | CLI forces English; explicit tests for CLI/log/journal/exception/JSON stability under translated locales |
| R19 | Old release artifacts still contain MTP or English-only GUI | Rebuild and audit artifacts after changes; verify six translated `.mo` files and MCP entry point; update hashes/evidence |
| R20 | MCP settings tool grants itself destructive permission or leaks secrets | Reject `mcp_allow_destructive` in `update_settings`; `get_settings` filters known non-secret keys; tests cover rejection and omission |
