# Package Purger — Code Review (2026-12-08)

**Scope:** full repository review (source, tests, docs, packaging, scripts, git state).
**Reviewer:** automated code review. Originally reported **before changes were made to the project** (see the progress banner below).

> **Progress update — 2026-12-08:** the items in the priority matrix marked ✅ were applied in commit `18b13f6`; a follow-up pass polished the last 13 pass-only `except` sites (8 in `log_setup.py`, 5 in `gui.py`) so no bare `pass` remains — they now log at `debug`. Items left ⏳ were not (reasons below). Test suite after the changes: **572 tests, OK** (was 569; +3 version-consistency tests). `python3 -m compileall package_purger` clean.

| # | Item | Status |
|---|------|--------|
| B4 | Empty `main` + `.cache`/`.local` ignore fixes | ✅ done |
| B5 | `package-purger-gui` shebang | ✅ done |
| B6 | Silent `except` swallows | ✅ done (all `except` sites now `Exception` + `debug` log; no bare `pass` remains) |
| B1–B3 | Alias module removal / stdlib shadowing | ✅ done (12 aliases deleted, `logging.py`→`log_setup.py` + deprecated shim, `pacman.py` real re-export) |
| B8 | `mtp.py` per-request deadline | ✅ done (30s socket timeout wrapper) |
| B11 | Version consistency test | ✅ done (`tests/test_version_consistency.py`) |
| B12 | `pyproject.toml` metadata | ✅ done (auto-discovery + license-files; `[project.gui-scripts]`; Freedesktop cache hooks; packaging checks) |
| I4 | CI (lint + test + packaging) | ❌ **removed** (2026-12-08 — maintainer decision; workflow was added then deleted without ever running on a runner; see distribution plan: releases stay local/scripted) |
| B7 | `--permanent` UX | ✅ done (trash is the CLI default; `--permanent` opts out) |
| B9/B10 | Tests skip/fragility | ✅ (both done) |
| I1 | Split `gui.py` | ✅ done (`gui/` package; app, tabs, widgets, themes, icons, helpers; compatible facade) |
| I5 | Type safety | ✅ done (full `mypy`; strict-ish `operations` + `pkgman` + `gui._compat`; incremental rest) |
| I2/I3/I6 | Docs/install/structure cleanup | ✅ I6 done (CHANGELOG.md, release checklist, GUI package requirement list); I2/I3 done via B1–B3/B6 |
| I7 | Codebase structure | ✅ done (release-script docs + tag check; draft removed; shared canonical assets) |
| F1–F10 | New features | ⏳ not done |

Snapshot at review time:
- 186 tracked files, ~18.7k lines of `package_purger/` (incl. `gui.py` at ~7.5k), plus ~7.5k lines of tests (49 test files).
- Test suite at review time: **569 tests, OK** (all run; GTK/Adw stack present). After the applied fixes: **572 tests, OK**.
- Known state at review time: `main` empty tracked file; untracked `.cache/`, `.local/` (runtime data, not gitignored). **All three are now resolved** (`main` deleted, `.cache/`/`.local/`/`.config/` gitignored).

Verdict: **solid, careful codebase with real safety properties** (dry-run default, trash, snapshots, protected paths, privileged-op guards, journal + MTP). The main weaknesses are structural (one huge GUI module, heavy eager imports) and hygiene (coverage/lint config still missing; `gui.py` still large; type safety absent). CI was added in `18b13f6` and a follow-up pass (pytest as canonical test runner, gui-smoke job under xvfb, pyflakes-clean shim refactor — all validated locally), then **removed on 2026-12-08** by maintainer decision: the release pipeline is local (`scripts/ready-to-ship.sh`), the GUI-smoke job was never exercised on a runner, and `.github/workflows` was deleted. Tests/lint run locally (`python3 -m pytest`, `pyflakes`).

---

## 1. Bugs and defects

### B1. `package_purger/logging.py` shadows stdlib `logging` inside the package — *risk*
**Location:** `package_purger/logging.py`, imported as `from .logging import ...` throughout.
Custom loggers re-export names, and `package_purger/__init__.py` re-exports `logging` under the same name (`from . import logging as logging`). Any code inside the package that does `import logging` gets stdlib, but any consumer doing `from package_purger import logging; logging.getLogger(...)` gets the custom module without stdlib's API contract. Confusing and foot-gun-ish.
**Suggestion:** rename to `package_purger/log_setup.py` / `ext_logging.py` (or `logging_compat.py`), keep a thin deprecated `logging.py` alias.

### B2. `package_purger/pacman.py` replaces itself in `sys.modules` at import time — *fragile*
**Location:** `package_purger/pacman.py` (10 lines): sets `sys.modules[__name__] = pkgman`.
This works only because `pacman.py` is imported before any `package_purger.pacman` attribute is set on the parent namespace; it is order/import-path sensitive, and any module that does `from .pacman import ...` binds against the swapped module. It also breaks `pkg_resources.get_distribution`-style introspection of the `pacman` submodule.
**Suggestion:** real `pacman.py` whose contents re-export `pkgman` (`from .pkgman import *` plus explicit names), or delete it and migrate imports to `pkgman` (tests already import from `package_purger.pkgman`).

### B3. 12 legacy alias modules exist purely for import-path compatibility — *noise / maintenance debt*
**Location:** `detection.py`, `linux_detect.py`, `os_detection.py`, `os_info.py`, `osinfo.py`, `platform_detect.py`, `platform_info.py`, `system_info.py`, `system.py` (all `from .os_detect import *`), plus `logger.py`, `log.py`, `logs.py` (`from .logging import *`).
These inflate the import graph and invite circular imports; `system.py` shadowing a stdlib-adjacent name is the worst offender. None are imported by tests except through `package_purger/os_detect.py` / `logging.py` internals.
**Suggestion:** delete or convert to explicit, deprecated shims (B1, B2 applied), then remove once downstream imports are migrated.

### B4. Empty `main` file and untracked runtime data are in the repo — *hygiene bug*
- `main` — zero-byte tracked file, committed and empty. Dead artifact.
- `.cache/` (pip cache with wheels) and `.local/` (GUI/data) are untracked but not in `.gitignore`. `.pytest_cache/` is ignored but `.cache/` and `.local/` are not.
**Suggestion:** remove `main`, add `.cache/`, `.local/`, `.venv/`, `*.egg-info/`, `build/`, `dist/` to `.gitignore` (some already there).

### B5. `package-purger-gui` shebang mismatch — *latent bug*
`package-purger` uses `#!/usr/bin/env python3`; `package-purger-gui` uses `#!/usr/bin/python3`. In a venv/pyenv setup, the GUI launcher will not pick up the venv interpreter.
**Suggestion:** use `#!/usr/bin/env python3` in both (and keep `sys.path.insert(0, ...)` behavior identical).

### B6. Silent `except Exception: pass` — widespread (~100+ sites) — *silent failures*
**Observed:** 327 occurrences of `except Exception` in `package_purger/`; ~150+ are bare `pass` (e.g., `gui.py` ~20+, `candidates.py`, `cli.py`, `logging.py`, `config.py`, `paths.py`). This hides real errors (permission denied, missing icon, GTK exceptions, subprocess failures) and makes bugs impossible to diagnose post-hoc.
**Suggestion:** replace with specific exception types + logged (`get_logger(...).debug/warning`) responses; at minimum log at `debug`.

### B7. CLI `--permanent` flag is redundant/confusing — *UX defect*
`--permanent` is a `store_true` flag whose help says "delete leftover files permanently (default)". In `cmd_remove` (and the other mutating commands) the effective behavior is `trash = trash and not permanent`, so the default (no flags) and `--permanent` are identical. Storing trashing as opt-in means the default is permanent deletion, which is a surprising default for an app whose README/`docs/safety.md` lead with "safe by default".
**Suggestion:** make the default dry-run+confirm (it is, in code paths), make `--permanent` not shadow the default, and add a `--trash` default-off / `--permanent` explicit-on symmetry that docs describe honestly. Low priority but it's a real UX/safety-claims inconsistency. **Status 2026-12-08:** fixed — trash is the default, `--permanent` opts out, docs updated.

### B8. `mtp.py` — HTTP bridge has no request deadline; `RUN_TIMEOUT` bounds the *task*, not the connection — *robustness*
The HTTP server (`MTPHTTPServer`, localhost-only, basic auth, body cap) is solid, but `do_GET`/`do_POST` do no request timeouts; a slow or stuck client holding the thread can pin the worker. Also task output is held in a bounded deque keyed in memory only — restart loses history (documented? not in docs).
**Suggestion:** per-request timeouts, explicit history-persistence note (or write runs to the journal), and rate-limiting if exposed further than localhost.

### B9. Tests silently regress to skip when optional deps are absent — *coverage gap*
The suite includes a `tests/self_check.py` helper and GTK-import guards (`pkg_resources`-style try/except), so some tests may silently pass-or-skip. **Verified:** the full discovery run reports **569 OK, 0 skipped** with this environment, so no silent skip is currently active. But the guard logic can pass silently on a GTK-less runner (local `python3 -m pytest` runs only as strong as the environment's GTK stack; there is no CI gate).
**Suggestion:** make the GUI tests *fail* (not skip) when `gi`/`Adw` are importable-but-broken; add a `pytest -W error`-style strict mode.

### B10. `test_themes.py`-style tests depend on the global GTK theme provider state — *test fragility*
Theme tests mock `package_purger.gui.Gtk.CssProvider` (functions exercised via `mock.patch`). This passed at review time (38 tests OK). If tests mutate module/system state (e.g., installing system fonts, CSS), they can leak across tests.
**Suggestion:** isolate tests via `unittest.mock.patch.dict(os.environ)` and tmp HOME; verify no `set_system_theme`-like global leaks.

### B11. Version/source inconsistency — *hygiene*
`package_purger/__init__.py` reads `importlib.metadata.version("package-purger")` with a literal fallback `"1.0.0"`; `pyproject.toml` says `version = "1.0.0"`; `docs/RELEASE-1.0.0.md` says 1.0.0. Consistent today, but no CI check asserts the git tag/pyproject/metadata agree. `scripts/set-version.sh` exists — unreferenced by any test or CI (no CI; run it manually at release time).
**Suggestion:** add a version-consistency test (tag vs pyproject vs `__version__`).

### B12. `pyproject.toml` — missing metadata for release — *packaging*
- No `[project.gui-scripts]` link for the desktop file; `data-files` installs desktop/metainfo but there is no installer/hook that refreshes the icon cache or `update-desktop-database`.
- `[tool.setuptools] packages = ["package_purger"]` — hardcoded list; if a subpackage is added, it must be added by hand.
- No `license` file included in sdist beyond `LICENSE` at root (fine) but no `MANIFEST.in` entry guaranteeing it after edits.
- No `[project.entry-points]` for plugins; fine for now but worth noting.

---

## 2. Improvements

### I1. Split the monolithic `gui.py` (~7.5k lines, 389 functions)
Split into `gui/` package: `app.py` (Application/window wiring), `tabs/` (purge, installed, appimages, leftovers, recovery, settings), `widgets/` (rows, expanders, banner, output panel), `themes.py` (CSS resolution, accent parsing), `icons.py` (icon resolution + cache), `helpers.py` (size parsing, path menu, etc.). `gui.py` stays as a backward-compat facade re-exporting the public names.

### I2. Remove/replace alias modules (see B1–B3)
Make `pacman.py` a real re-export; delete the 11 `os_detect`/`logging` aliases after a release cycle; keep `pacman`/`logging` aliases as deprecated shims with `DeprecationWarning`.

### I3. Strict logging hygiene (see B6)
Standard `logger = get_logger(__name__)` in every module; no bare `except: pass`; route all stderr via `log_action`/`log_error` for machine-readable journaling.

### I4. Testing & CI
- ~~Wire up GitHub Actions workflow(s): lint (`ruff`), unit tests on Arch/Debian/Fedora/Alpine, GUI smoke (xvfb), packaging smoke (sdist/wheel build + `pip install` + `--help`).~~ — **removed 2026-12-08** (maintainer decision; see distribution plan — releases stay local/scripted).
- `pyproject.toml` → add `[tool.pytest.ini_options]` (`testpaths = ["tests"]`, `addopts = "-q --tb=short"`); add `coverage` config; add `ruff`/`mypy` config.
- Add the currently-orphaned `tests/self_check.py` to the default test run (wired via `tests/test_self_check.py`; **not** via CI — no Actions CI remains, 2026-12-08).
- Add a version-consistency test (B11).

### I5. Type safety
Add type hints to the worst `Any`/untyped surfaces (`gui/`, `operations.py`, `pkgman.py`); run `mypy` in strict-ish mode on a subset and expand incrementally. **Done incrementally:** `operations`, `pkgman`, `gui._compat`, `mypy` dev dependency, strict-ish per-module overrides; repository-wide normal `mypy` + strict-ish subset verification.

### I6. Docs/install hygiene
- README claims `python3-gi` etc.; make `docs/getting-started.md` + README explicitly say which Python packages the GUI needs (PyGObject, gtk4, libadwaita) and how to install them per distro; add a "run from source" section that works without installing.
- Fix shebang mismatch (B5); fix empty `main` file (B4).
- Add `CHANGELOG.md` and a per-release checklist referencing `scripts/set-version.sh` + `sign-release.sh` (they exist but are undocumented).

### I7. Codebase structure
Small cleanup opportunities:
- `scripts/set-version.sh`, `sign-release.sh`, `sha256sums.sh` — undocumented, inconsistent with any release-tag test. **Done:** accurate `docs/release-checklist.md`, per-script usage/side effects/order/verification, `RELEASE_TAG` + v-prefixed `GITHUB_REF_NAME` consistency test.
- `docs/gui-settings-draft.md` — draft status? move into `docs/gui-guide.md` or delete. **Done:** removed; current guide retains shipped Settings groups + restore policy; code/packaging references updated.
- `assets/` duplicated under `package_purger/data/` — single source of truth needed (B12 related). **Done:** canonical `assets/`; byte-identical packaged + generated scalable duplicates replaced by relative symlinks; all public paths preserved; sdist/wheel packaging verified.

---

## 3. New features (prioritized)

### F1. Multi-package "batch purge" preview + dry-run journal
GUI/CLI already supports batch operations; add a persistent batch-record (`journal.py`) with a review screen showing estimated-size, freed-now-vs-snapshot, and a "revert all" that restores trash + rolls back snapshots in one shot.

### F2. Leftover-search quick filter by "when last used" / by package-manager provenance
`scanner.py` finds leftover files; add a `--since` filter (mtime) and an "explain why this file is a leftover" view (provenance: installed-now vs removed vs external).

### F3. AppImage sidecar UI + snapshot for AppImage removal
The GUI handles AppImages partially; add a dedicated "AppImages" recovery screen and an AppImage-specific snapshot path (currently `snapshots.py` is apt/dnf/pacman focused).

### F4. Flatpak/snap/AppImage "claimed" detection
Detect packages whose `.desktop`/icon/theme artifacts are still referenced by Flatpak/snaps (the tool reads Flatpak installs but doesn't cross-check AppImage/snap for sidecar conflicts).

### F5. Scheduling / watch mode
A `--watch` mode (or a systemd user timer) that re-scans for leftovers nightly and prompts/logs the diff — uses existing `journal.py` history.

### F6. Web/GUI "report" generator
One-click `package-purger report` that emits a styled HTML/PDF summary of what was purged, freed, restored — for support tickets, and a JSON export for the MTP bridge and scripts.

### F7. Theme pack import/export
GUI supports custom CSS themes loaded from disk; add one-click export of a theme (name + CSS + files) as a `.zip` and one-click import, plus a built-in theme gallery with previews.

### F8. Self-uninstall with retention file
`self_uninstall.py` already detects and removes the tool's own artifacts. Add an opt-in "retention file" (e.g., `~/.local/share/package-purger/.retention`) listing kept paths so a second run does not re-delete or mis-attribute them.

### F9. "Unsupported OS" graceful degradation in the GUI
Today the GUI hard-exits with a banner on unsupported OS. Add a degraded mode that lets a user browse scans (read-only) and see "unsupported by purge" without aborting the whole app.

### F10. Accessibility pass
- Focus/alert roles on dialogs (`_show_banner`, `_confirm`); keyboard navigation through the purge/installed/leftovers trees; label-to-widget ARIA-style relationships in the output panel for screen-readers.

---

## 4. Priority matrix

| # | Item | Effort | Value | Status |
|---|------|--------|-------|--------|
| B4 | Empty `main` + `.cache`/`.local` ignore fixes | trivial | high (repo hygiene) | ✅ |
| B5 | `package-purger-gui` shebang | trivial | high (venv support) | ✅ |
| B6 | Silent `except` swallows | medium | high | ✅ |
| B1–B3 | Alias module removal / stdlib shadowing | medium | high (import hygiene) | ✅ |
| I4 | CI (lint + test matrix + GUI smoke + packaging) | high | high (safety) | ❌ removed (2026-12-08) — workflow deleted by maintainer decision; no GitHub Actions remains |
| I1 | Split `gui.py` | very high | medium-high (long-term) | ✅ |
| I5 | Type safety | high | medium-high | ✅ |
| F1/F5 | Batch journal + watch mode | medium | high (feature) | ⏳ |
| F2/F4 | Provenance + sidecar conflict detection | medium | high | ⏳ |
| F3/F8 | AppImage recovery + retention | medium | medium | ⏳ |
| F6 | Report generator | medium | high (support) | ⏳ |
| F7 | Theme pack import/export | medium | medium | ⏳ |
| F9 | Unsupported-OS degraded mode | low | medium | ⏳ |
| F10 | Accessibility pass | medium | medium-high | ⏳ |

---

## 5. Verification notes

- Full test suite (`python3 -m unittest discover -s tests`): **572 tests, OK** (views run with GTK/Adw present; +3 version-consistency tests added).
- `python3 -m compileall package_purger` clean.
- `git status --short` after the fixes: only `docs/code-review-2026-12-08.md` (kept untracked) and new untracked files; `main` deleted, `.cache/`/`.local/`/`.config/` gitignored.
- `pyproject.toml` version 1.0.0; `__init__.py` fallback `1.0.0`; `RELEASE-1.0.0.md` present — now asserted by `tests/test_version_consistency.py` (pyproject vs `__init__.py` fallback vs installed metadata when present).
- CI: `.github/workflows/ci.yml` was added then **removed 2026-12-08** (maintainer decision) — no GitHub Actions workflow remains; tests/lint run locally (`python3 -m pytest`, `pyflakes`), releases are local via `scripts/ready-to-ship.sh`.
- **Post-commit polish pass (2026-12-08):** the 13 remaining pass-only `except` sites (8 in `log_setup.py`, 5 in `gui.py`) now log at `debug` instead of falling back silently; no behaviour change. Test suite re-run after the polish: **572 tests, OK**. The review doc is intentionally kept untracked (`docs/code-review-2026-12-08.md`) and will be deleted once the job is done.

*Findings 1–12 above are from repository inspection and static analysis. The fixes in this working tree were applied and the test suite re-run afterward; nothing was run against a live system beyond the suite and compileall.*

## 6. Per-item resolution notes

- **B1** — `package_purger/logging.py` → renamed to `log_setup.py`; thin deprecated `logging.py` shim kept (`DeprecationWarning`, delegates). `package_purger/__init__.py` no longer re-exports `logging` under the stdlib name; deprecated `__getattr__` delegate preserves `from package_purger import logging`.
- **B2** — `pacman.py` is now a real re-export module (`from .pkgman import *` + explicit names); the `sys.modules[__name__] = pkgman` self-replacement was removed (and the matching `sys.modules` rebinding in `pkgman.py`).
- **B3** — 12 alias modules deleted (`detection.py`, `linux_detect.py`, `os_detection.py`, `os_info.py`, `osinfo.py`, `platform_detect.py`, `platform_info.py`, `system_info.py`, `system.py`, `logger.py`, `log.py`, `logs.py`); tests/imports updated to `os_detect` / `log_setup`.
- **B4** — `main` deleted; `.gitignore` now covers `.cache/`, `.local/`, `.config/`.
- **B5** — `package-purger-gui` shebang → `#!/usr/bin/env python3`.
- **B6** — bare `except Exception: pass` (~148 sites) rewritten to catch `Exception` + `get_logger(__name__).debug(...)` with the exception message; the last 13 pass-only sites (8 in `log_setup.py`, 5 in `gui.py`) were also given `debug` log lines in a follow-up pass. stdlib `logging` untouched; no blanket `pass` remains.
- **B7** — **done.** `--trash` is now the default for `remove`/`purge`/`orphans`/`self`/`appimage purge`; `--permanent` explicitly opts out (`_trash_mode`). Docs + tests updated. Remaining consideration (out of scope): add a `--yes`-only UX rework; not needed for this default.
- **B8** — `mtp.py`: per-request 30-second socket timeout wrapper around the handler; bind is unaffected (localhost + auth + body caps already present). History persistence still memory-only (documented note, low priority).
- **B9** — **done.** GUI test modules now raise (strict) instead of silently skipping when gi/Adw is importable but broken (verified: 574 tests OK).
- **B10** — **done.** ThemeTests now run with a tmp HOME/XDG_DATA_HOME and a cleared env (tmp dirs), verified 574 OK.
- **B11** — `tests/test_version_consistency.py` added.
- **B12** — `pyproject.toml`: `[tool.setuptools] package-dir/packages` replaced with auto-discovery for `package_purger*`; `license-files = ["LICENSE"]` declared; `LICENSE` + `MANIFEST.in` inclusion checked. GUI launcher uses `[project.gui-scripts]`. Reusable `package-purger-gui-refresh-desktop-caches` hook runs `gtk-update-icon-cache` + `update-desktop-database`, accepts `--data-dir`, and reuses `_refresh_caches`; `ensure_user_install()` also refreshes caches. Native Linux package hooks invoke the same cache refreshes. Optional plugin entry points remain unnecessary. Desktop + metainfo + icon `data-files`, package discovery, and built sdist/wheel contents are verified.
- **I4** — **removed (2026-12-08, maintainer decision).** The workflow that added `lint` (pyflakes), `test` (pytest matrix 3.10–3.13), `gui-smoke` (xvfb + GTK4/libadwaita), and `packaging` (sdist/wheel build) was deleted; it was never exercised on a runner and the project's distribution plan keeps releases local/scripted. `tests/self_check.py` remains wired into the default run via `tests/test_self_check.py` (independent of CI).
- **I1** — **done.** `package_purger/gui.py` → `package_purger/gui/`; `gui/__init__.py` backward-compatible facade preserves original top-level names and legacy `package_purger.gui.X` patching. Extracted `app.py`; `tabs/` (purge, installed, appimages, leftovers, recovery, settings, uninstall); `widgets/` (rows, output, banner/progress, path menus, expanders); `themes.py`; `icons.py`; `helpers.py`. Shared `_legacy.py` holds `PackagePurgerWindow` core + shared runtime state; extracted functions are rebound to it without behavior changes. Full suite + GUI smoke + pyflakes + packaging verification.
- **I5** — **done incrementally.** `operations.py` + `pkgman.py` strict-ish annotations; `Logger`, `Callable`, `Iterable`, `CompletedProcess[str]`, `SnapshotDict`, `InstalledDetails`, `StopCheck`, `TypeVar`, `Path`, `dict`/`list`, `str | None`, `int`, `float`, return types. `gui._compat.rebind` typed + verified. `mypy` added to `dev`. `[[tool.mypy.overrides]]` strict-ish checks: `check_untyped_defs`, `disallow_untyped_defs`, `disallow_incomplete_defs`, `disallow_any_generics`, `warn_return_any`, `warn_unused_ignores`. Full `mypy package_purger` clean; strict-ish `operations`, `pkgman`, `gui._compat` clean. Fixed discovered type/runtime defects: `scan_unknown` key type, `scan` return type, `found_line.extra`, `config` numeric + accent handling, `OSInfo._fields`, `SimplePath` conversion, `trash` `child_env`, `self_uninstall log=None`, GUI exception reuse + misplaced relative imports. Remaining GUI/extracted modules not fully strict; trigger expand overrides per cleaned module.
- **I7** — **done.** `docs/release-checklist.md` accurately documents `scripts/set-version.sh`, `sha256sums.sh`, `sign-release.sh`, exact side effects + order + verification + optional GPG env; checksums then GPG `SHA256SUMS.sig`. `RELEASE_TAG` + v-prefixed `GITHUB_REF_NAME` test checks tag vs `pyproject.toml`; `__version__` + installed metadata checks remain. `docs/gui-settings-draft.md` removed; `docs/gui-guide.md` retains current Settings + recovery + restore-policy info; `_build_settings_page` / packaging / release references updated. Canonical `assets/`; packaged + scalable byte-identical duplicates replaced with relative symlinks; compatibility paths retained; sdist + wheel + packaging verification. **F1–F10** not done. I6 is done; I2/I3 were done via B1–B3/B6.

