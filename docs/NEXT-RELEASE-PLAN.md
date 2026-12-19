# Next Release Plan (after v1.0.1)

- **Status:** Phase 0 closed; WS-1 automation complete and CP1 approved; WS-2 through WS-4 implemented and committed (`7f607aa`); CP2 review findings fixed and CP2 closed (2026-12-18); WS-5 complete (2026-12-18); CP3 approved (2026-12-19); Phase 6 artifacts built, signed, and validated at `ce93054`; CP4 approved and Phase 7 complete (2026-12-19): tag `v1.0.2` and release published.
- **Date:** 2026-12-16
- **Repository:** `package-purger`
- **Branch at planning time:** `main` (work stays on `main`, maintainer decision)
- **Working version:** `v1.0.2` (patch) — confirmed in Phase 0.
- **Primary focus:** cross-distro correctness and testing, icon-detection
  correctness, Recovery UX cleanup.
- **Related documents:** `docs/distribution/plan.md`,
  `docs/release-checklist.md`.

## 1. Purpose

v1.0.1 shipped, but it was validated mainly on the maintainer's Arch Linux host.
The v1.0.1 release notes already list gaps:

- Debian, openSUSE, and Alpine artifacts were not built in the local release run.
- The AppImage contents audit returned an empty listing.
- arm64 was not tested.

This release closes those gaps and fixes two user-facing correctness problems:

1. Package icons can be matched to the wrong application, for example the Rust
   programming-language package showing the Rust video-game icon.
2. Recovery shows empty or no-longer-recoverable entries and uses a selection
   model that differs from the other tabs.

## 2. Scope

### In scope

- A local, repeatable distro test harness using Podman.
- Automatic local test triggers: pre-push gate and nightly full matrix.
- Cross-distro bug audit and fixes for package-manager, path, locale, privilege,
  and runtime-compatibility differences.
- Icon-detection matching rules that prefer no icon over a wrong icon.
- Recovery UX cleanup:
  - hide empty entries,
  - hide entries with no recoverable paths,
  - simpler toolbar,
  - checkbox multi-selection consistent with other tabs.
- Regression tests for every fix.
- Rebuild and smoke-test all release artifacts: Arch, Debian, Fedora, openSUSE,
  Alpine, AppImage, source zip.
- Honest documentation of supported distro versions and remaining limitations.
- Release notes and changelog for the next version.

### Out of scope

- Recovery entry deletion. Removed from this plan at the user's request.
- **Bundling GTK4, libadwaita, PyGObject, or Python into native packages.**
  Native packages keep system runtime dependencies. The AppImage is the
  portable-runtime path.
- Flatpak packaging. The application purges Flatpak apps, but is not packaged
  as one.
- Sandboxing.
- New package formats beyond the existing five native formats, AppImage, and
  source zip.
- Snap support.
- GitHub Actions CI unless the maintainer changes the earlier no-CI decision.
- arm64 claims without an actual arm64 run.

## 3. Baseline

Recorded on the maintainer host:

- OS: Arch Linux.
- Python: 3.14.10 in `.venv`.
- Podman: 6.2.1.
- `xvfb-run`: available.
- Local container images already present: Arch, Debian stable, Fedora, openSUSE
  Tumbleweed, Alpine, openSUSE Leap 15.5.
- Test suite: **612 passed, 1 skipped** with
  `.venv/bin/python -m pytest -q -p no:cacheprovider`.
- The one skip is `tests/test_version_consistency.py` because `RELEASE_TAG` was
  not set.

Confirmed on 2026-12-17 (Phase 0 close-out):

- `pytest -q -p no:cacheprovider`: **612 passed, 1 skipped** (122s), same skip.
- `.venv` shipped only `pytest`; installed `pyflakes 4.1.0`, `ruff 0.17.7`,
  `mypy 2.5.0` for the gate.
- Gate gaps found and fixed before Phase 1:
  - ruff had 327 errors (320 E402, 6 E741, 1 E714). Fixed E741 in
    `journal.py`/`tests/test_purge_stage1.py`, E714 in `cli.py`, moved an
    import in `os_detect.py`; added scoped E402 per-file ignores for
    `package_purger/__init__.py`, `package_purger/gui/_legacy.py`, and
    `tests/*.py` in `pyproject.toml`.
  - mypy had 1 error (`package_purger/gui/__main__.py:3` no attribute `main`).
    Fixed with a `TYPE_CHECKING` re-export in `package_purger/gui/__init__.py`.
  - ruff, pyflakes, mypy, compileall now pass.
- Podman rootless with `--userns=keep-id --user 0:0` mounts the repo
  read-only and maps container writes to host uid 1000.
- Local images: `archlinux:latest`, `alpine:latest`, `debian:stable`,
  `fedora:latest`, `opensuse/tumbleweed:latest`, `leap:15.5`. Not local yet:
  `ubuntu:24.04`, `ubuntu:22.04`, `debian:12`, `rockylinux:10`,
  `rockylinux:9`, `opensuse/leap:15.6`.

## 3a. Progress update (2026-12-17)

- **WS-1:** complete. Local harness (`test-all.sh`, `distro-test.sh`,
  `tests/matrix.tsv`, hook/timer installers, `docs/TEST-MATRIX.md`), CP1 fixes,
  and CP1 approval done.
- **WS-2:** complete (XD-1 through XD-10). Container evidence recorded in
  `docs/TEST-MATRIX.md`: Fedora dnf5, Alpine apk, and the old-runtime guard on
  Ubuntu 22.04. SELinux-enforcing and COSMIC/Wayland checks remain documented
  skips because they need real VMs.
- **WS-3:** complete. Score model, cached ownership checks, Exec/TryExec
  evidence, exact/derived separation, ambiguity and raw-icon guards,
  `NoDisplay` handling, and AppImage integration. Rust game collision test is
  green.
- **WS-4:** complete through user review. Checkbox multi-select, inline paths
  under each entry, no separate path pane, no path checkboxes, no Preview, no
  Restore all, no hidden-entry count. Unrecoverable entries keep a disabled
  checkbox and an explicit reason.
- **Gate:** `660 passed, 1 skipped`; ruff, pyflakes, mypy, compileall pass.
  Latest summary: `dist/test-runs/20261217T223118Z/summary.txt`.
- **CP2 review fixes (2026-12-18):** restore plan resolved on the main thread
  and missing entries restore nothing; trash symlink-component guard and
  invoking-uid mount trash; dnf `Removing` prose ignored and NEVRA normalized;
  runtime-guard dialog runs a main loop; pacman cache protection and invoking
  home under sudo; select-all honors the search filter; checked keys kept only
  for visible selectable entries; raw owned icons matched by exact name only;
  AppImage ambiguity suppresses theme-name fallback; restore records grouped
  per entry; PM cache keyed on binary availability.
- **Gate after CP2 fixes:** `674 passed, 1 skipped`; ruff, pyflakes, mypy,
  compileall pass. Summary: `dist/test-runs/20261218T165840Z/summary.txt`.
- **WS-5 (2026-12-18):** regression expansion done. `tests/test_ws5_fixtures.py`
  adds 18 os-release rows and apt/dpkg, dnf4/dnf5, zypper, apk, rpm output
  fixtures, localized output proving `LC_ALL=C`, and trash restore-parent
  guards. Fixtures drove parser fixes in `pkgman.py` (dnf autoremove summary
  rows, NEVRA normalization, per-front errors, 6-column zypper table) and a
  restore guard fix in `trash.py` (direct children of allowed system roots).
  Python 3.10/3.11: `debian:12` (3.11.2) and `ubuntu:22.04` (3.10.12) each ran
  `435 passed, 260 skipped`; the skips are GUI tests below the GTK/libadwaita
  floor plus `RELEASE_TAG`. `scripts/distro-dummy-test.sh` now performs the
  destructive dummy purge on every native row. `package_purger.runtime_guard`
  moved out of the GUI package so tests can check the floor without importing
  the GUI.
- **WS-5 matrix (2026-12-18):** official run
  `dist/test-runs/20261218T181438Z-ws5-official/distro/distro-summary.txt`:
  all six T1 rows PASS with dummy purge, `rocky-10` PASS (non-GUI subset because
  Rocky 10 has no Xvfb/Xorg), `pop-24.04` PASS, and the AppImage rows
  `SKIPPED: AppImage artifact not built` until Phase 6.
- **Gate after WS-5:** `694 passed, 1 skipped`; ruff, pyflakes, mypy,
  compileall pass. Summary: `dist/test-runs/20261218T181440Z/summary.txt`.
- **CP3 (2026-12-19):** approved. Host gate rerun: `694 passed, 1 skipped`;
  ruff, pyflakes, mypy, compileall pass (`dist/test-runs/20261219T173533Z/summary.txt`).
  Full matrix rerun: six T1 rows and `rocky-10`/`pop-24.04` PASS with source
  tests and dummy purge; four AppImage rows SKIPPED until Phase 6 builds the
  artifact (`dist/test-runs/20261219T173752Z/summary.txt`). Test GUI import
  guards narrowed to `(Exception, SystemExit)` and `docs/TEST-MATRIX.md`
  staged-check order aligned with the harness before approval.
- **Next:** v1.0.2 released (2026-12-19). No later release plan started.

## 4. Decision log

| ID | Decision | Status |
| --- | --- | --- |
| D1 | Native artifacts keep system GTK/libadwaita dependencies. Do not bundle the runtime. | Accepted |
| D2 | The AppImage is the compatibility path for distros below the GTK4/libadwaita floor. | Accepted |
| D3 | Native support targets the latest stable release of each distro family, with older releases documented as AppImage-only. | Accepted; T1 matrix confirmed (2026-12-18) |
| D4 | Testing automation stays local on this machine unless the maintainer asks for CI. | Accepted |
| D5 | Recovery entry deletion is removed from scope. The journal is not rewritten by this feature. | Accepted (user request) |
| D6 | Recovery filtering is a UI concern. Empty and unrecoverable entries are hidden, not deleted from the journal. | Accepted |
| D7 | Recovery entry selection uses checkbox multi-select, matching Installed, Leftovers, and AppImages. | Accepted |
| D8 | Icon matching must prefer no icon over an incorrect icon. | Accepted |
| D9 | Recovery paths render inline under each entry; the entry checkbox is the only selection control. No separate path pane or path checkboxes. | Accepted (user request) |
| D10 | Recovery `Preview` is removed as redundant with the dry-run output of the restore flow. | Accepted (user request) |
| D11 | Hidden-entry counts are not shown in the Recovery status line. | Accepted (user request) |

### Open questions

| ID | Question | Recommendation | Resolution |
| --- | --- | --- | --- |
| Q1 | Ship as `1.0.2` or `1.1.0`? | `1.0.2` if Recovery changes are treated as fixes; `1.1.0` if the new selection UX and test harness count as minor features. | Resolved: `1.0.2`. |
| Q2 | Is Alpine a supported native target? | Keep it only if the Alpine image provides GTK4 >= 4.10 and libadwaita >= 1.5. Otherwise document AppImage-only or drop it honestly. | Resolved: native T1. `alpine:latest` provides `gtk4.0` 4.22.4, `libadwaita` 1.9.2, `py3-gobject3` 3.56.3. |
| Q3 | Are real VMs available for GUI checks? | Use containers for logic and one VM each for Fedora, Debian, and openSUSE final GUI validation if possible. | Resolved (1.0.2): no real VMs available; container source runs cover logic, and SELinux-enforcing / COSMIC/Wayland GUI smoke stay documented skips. |
| Q4 | How much RHEL/Rocky/Pop!_OS support is promised? | Treat Rocky as the RHEL-compatible test stand-in. Treat Pop!_OS 24.04 as native, 22.04 as AppImage. Record substitutions honestly. | Resolved (1.0.2): Rocky 10/9 containers are RHEL-compatible stand-ins; Pop!_OS uses Ubuntu library proxies. No native Pop!_OS/COSMIC claim without a real VM. |
| Q5 | Keep a separate `Restore all` action? | Remove it. `Select all` + `Restore` is equivalent and simpler. | Resolved: removed in WS-4. |

## 5. Priority definitions

- **P0 - Blocker:** correctness, safety, or release-blocking test infrastructure.
  Must be complete before the release build.
- **P1 - Required:** user-visible fix or validation required for the release
  claims. Can slip only with an explicit documented limitation.
- **P2 - Optional:** polish, extra distro coverage, or arm64 when hardware exists.
  Never blocks the release, but skipped work must be reported.

## 6. Distro test matrix

Runtime floor for **native** packages: Python >= 3.10, GTK4 >= 4.10,
libadwaita >= 1.5, PyGObject, gobject-introspection. The AppImage bundles its own
runtime.

| Tier | Target | Environment | Package path | Required checks |
| --- | --- | --- | --- | --- |
| T1 | Arch Linux | `archlinux:latest` | `pacman -U` | install, GUI Xvfb smoke, CLI help, dry-run scan |
| T1 | Debian stable | `debian:stable` | `apt install ./…deb` | install, GUI smoke, CLI, purge dummy package |
| T1 | Ubuntu 24.04 LTS | `ubuntu:24.04` | `apt install ./…deb` | install, GUI smoke, CLI, purge dummy package |
| T1 | Fedora latest | `fedora:latest` | `dnf install ./…rpm` | install, GUI smoke, CLI, purge dummy package |
| T1 | openSUSE Tumbleweed | `opensuse/tumbleweed:latest` | `zypper install ./…rpm` | install, GUI smoke, CLI, purge dummy package |
| T1 | Alpine latest | `alpine:latest` | `apk add --allow-untrusted ./…apk` | install, GUI smoke, CLI, purge dummy package, **only if GUI runtime exists** |
| T1e | Rocky Linux 10 / RHEL 10 compatible | `rockylinux:10` | Fedora noarch RPM if runtime meets floor | install, GUI smoke, CLI, SELinux check |
| T1e | Rocky Linux 9 / RHEL 9 compatible | `rockylinux:9` | AppImage | AppImage smoke, CLI |
| T1e | Pop!_OS 24.04 | Real VM, or `ubuntu:24.04` as a library proxy | Debian `.deb` | install, GUI smoke on COSMIC/Wayland in VM |
| T2 | Debian 12 | `debian:12` | AppImage | AppImage smoke |
| T2 | Ubuntu 22.04 | `ubuntu:22.04` | AppImage | AppImage smoke |
| T2 | openSUSE Leap 15.6 | `opensuse/leap:15.6` if available | AppImage | AppImage smoke |
| T2 | Pop!_OS 22.04 | Real VM, or `ubuntu:22.04` as a library proxy | AppImage | AppImage smoke |

Notes:

- RHEL has no free official container image. Rocky Linux is the compatible
  stand-in. Record the substitution in the matrix output.
- There is no official Pop!_OS container image. Ubuntu is a library/package
  proxy only. COSMIC and Wayland behavior needs a real VM.
- Every row must be marked `PASS`, `FAIL`, or `SKIPPED` with a reason. Missing
  image or missing tool is `SKIPPED`, never `PASS`.

## 7. Workstreams

### WS-1: Local test automation (P0)

**Goal:** one entry point for tests, with triggers that do not depend on the
developer remembering commands.

**Deliverables**

- `scripts/test-all.sh`
- `scripts/distro-test.sh`
- `tests/matrix.tsv`
- `scripts/install-git-hooks.sh`
- `scripts/systemd/package-purger-test.service`
- `scripts/systemd/package-purger-test.timer`
- `docs/TEST-MATRIX.md`

**`test-all.sh` interface**

```bash
./scripts/test-all.sh --fast      # host: pytest, ruff, pyflakes, mypy, compileall
./scripts/test-all.sh --distro    # container matrix
./scripts/test-all.sh --full      # fast + distro + GUI Xvfb + artifact install
./scripts/test-all.sh --only arch,fedora --jobs 3
```

Behavior:

- Write logs to `dist/test-runs/<UTC timestamp>/`.
- Write `summary.txt` with one line per check: `PASS`, `FAIL`, or `SKIPPED`.
- Exit `0` only when all required checks pass.
- Exit nonzero if a required distro is skipped.
- Send `notify-send` on completion when available.
- Never mount the host repository writable into a destructive test container.

**`distro-test.sh` design**

- Read `tests/matrix.tsv` with columns:
  `id`, `image`, `kind`, `tier`, `notes`.
- Run Podman rootless with `--rm`, `--userns=keep-id`, read-only repo mount,
  and a writable per-run temp directory.
- Install the matching runtime and test tools inside the container.
- Resolve exact distro package names during implementation and record them in
  `docs/TEST-MATRIX.md`.
- Run containers in parallel with a bounded job count.
- Cache image pulls and package downloads where practical.
- For destructive checks, install a harmless dummy package, create known
  config/data files, run the purge workflow, verify removal and recovery, then
  discard the container.

**Triggers**

- Pre-commit hook: `test-all.sh --fast`.
- Pre-push hook: `test-all.sh --distro`.
- Nightly systemd user timer: `test-all.sh --full`.
- Optional file watcher while actively editing:
  `watchexec --exts py,toml,sh,css -- ./scripts/test-all.sh --fast`.

Install hooks with `scripts/install-git-hooks.sh` because `.git/hooks` is not
version-controlled.

**Acceptance**

- `test-all.sh --fast` passes on the host.
- `test-all.sh --distro` runs at least Arch, Debian, Fedora, openSUSE, and
  Alpine, or records an honest `SKIPPED` with reason.
- Logs and summary survive a failed run.
- No test can purge a host package.

### WS-2: Cross-distro correctness audit (P0/P1)

**Goal:** fix assumptions that only hold on Arch.

| ID | Priority | Suspect | Evidence | Fix | Tests |
| --- | --- | --- | --- | --- | --- |
| XD-1 | P0 | `/usr/lib64` missing from `SYSTEM_ROOTS` | `package_purger/paths.py:9` | Add `/usr/lib64`; evaluate `/usr/libexec`, `/lib64` | Path-root test; Fedora/openSUSE leftover fixture |
| XD-2 | P0 | Package-manager state dirs not protected | `paths.py:40` protected roots/subtrees | Protect `/var/lib/dnf`, `/var/lib/zypp`, `/var/lib/apt`, `/var/lib/apk`, `/var/cache/dnf`, `/var/cache/zypp`, `/var/cache/apt` | `is_protected()` tests for each dir |
| XD-3 | P0 | Child commands inherit locale | `pkgman.run()` at `pkgman.py:105` | Force `LC_ALL=C` and `LANG=C` in the child environment only | Parser fixtures with localized output |
| XD-4 | P1 | dnf5 log and `repoquery` differences | `pkgman.py:353`, `pkgman.py:464` | Detect dnf5; read `/var/log/dnf5.log`; add `dnf repoquery --unneeded` fallback or `dnf autoremove` simulation | Fedora container integration test |
| XD-5 | P1 | Alpine removed-package history is empty | `pkgman.py:371` returns `[]` for apk | Evaluate `apk audit` or log-based leftovers; document if impossible | Alpine fixture + integration test |
| XD-6 | P1 | PM detection can claim a manager that is absent | `os_detect.py:435` returns `dnf` for Fedora family even without dnf | Require the binary; fall back to `rpm`, `yum`, or `unknown` with an honest reason | Simulated `PATH` tests |
| XD-7 | P1 | Privilege and trash paths under sudo | `privilege.py:274`, `trash.py` XDG paths | Test `sudo` env reset; ensure trash lands in the invoking user's trash or a documented system quarantine; test `pkexec`/`doas` fallback | Privilege env tests; trash location test |
| XD-8 | P1 | Runtime floor is not checked before import | GUI startup | Detect GTK/libadwaita versions; show a clear dialog pointing to the AppImage; no traceback | Version-guard unit test; old-runtime container smoke |
| XD-9 | P2 | Derivative detection is incomplete | `os_detect.py:97-147` | Add fixtures for RHEL/Rocky/Alma/Pop/Mint/Kali/Raspberry Pi OS/Nobara/Bazzite/CachyOS/Manjaro | os-release table tests |
| XD-10 | P2 | SELinux and Wayland behavior are untested | RHEL/Rocky/Pop | Run GUI smoke under enforcing SELinux and COSMIC/Wayland where available | Documented VM evidence |

**Acceptance**

- Every P0 item has a failing test first, then a fix.
- Each P1 item is fixed or explicitly documented as a limitation in the release
  notes.
- The full matrix records no unexpected `SKIPPED` for Tier 1.

### WS-3: Icon-detection correctness (P1)

**Goal:** never show a wrong application icon for a package.

**Root cause**

- `package_purger/pkg_icons.py:343` `_is_match()` accepts a desktop entry when
  its `id`, `stem`, `Icon=`, or `StartupWMClass=` equals the package name.
- `_name_variants()` also adds prefix-stripped names, for example
  `python-rust` -> `rust`.
- Step 3 at `pkg_icons.py:373` adds the bare package name and any raw icon file
  with that name.
- `gui/tabs/installed.py:287` calls the resolver with `include_owned=False`, so
  package-owned desktop files are never consulted on the Installed tab.
- A game desktop entry or a generic `rust.png`/`rust.svg` can therefore win over
  the actual Rust language tooling.

**Matching rules**

1. Add a score model instead of a flat match set:
   - `100`: package-owned `.desktop` file, or exact Flatpak app id.
   - `90`: desktop id/stem exact and `Exec`/`TryExec` basename matches the
     package or a known alias.
   - `80`: `StartupWMClass` exact with executable evidence.
   - `40`: `Icon=` exact.
   - `10`: bare theme name or prefix-stripped variant.
2. Verify ownership on name collisions with `pkgman.other_owner(desktop_path)`,
   cached. Accept when the owner is the package. Accept a user-owned entry only
   when `Exec`/`TryExec` matches. Reject when another package owns it.
3. Parse `Exec` and `TryExec` into real executable names. Handle `env`, absolute
   paths, and Flatpak `run <app-id>` forms. Reject `Exec=steam ...` for `rust`.
4. Keep exact and derived name variants separate. Never use derived variants for
   raw icon lookup.
5. If two entries match with equal evidence and different icons, return no
   icon. Prefer no icon over a wrong icon.
6. Return a raw icon file only when a desktop entry references it or the package
   owns it.
7. Skip `NoDisplay=true` entries unless they are package-owned.
8. Apply the same evidence rules to AppImage desktop integration matching.

**Tests**

- Fake Rust game desktop entry (`Icon=rust`, `Exec=steam`, `Categories=Game`)
  plus package `rust`: game icon is never returned.
- Package-owned desktop beats a global same-name desktop.
- `Exec` mismatch is rejected.
- Ambiguous same-name entries return no bare icon.
- `firefox`, VS Code, and a Flatpak app id still resolve.
- A lone `rust.svg` is not returned.
- Installed-tab path with `include_owned=False` still rejects the game entry.
- `reset_icon_caches()` clears the ownership cache.

**Acceptance**

- The Rust example returns no icon or the correct language icon, never the game
  icon.
- Existing icon tests stay green.
- Icon smoke runs on each Tier 1 distro.

### WS-4: Recovery UX cleanup (P1)

**Goal:** show only actionable recovery entries and make the tab behave like the
other list tabs.

Recovery entry deletion is not part of this workstream.

**UI changes**

- Entry list: checkbox column, `Gtk.NoSelection`, multi-select.
- `Select all` toggles to `Deselect selected`, same wording as other tabs.
- Toolbar:
  - `Refresh` icon button.
  - Search entry.
  - `Select all`.
  - `Restore` (suggested action, disabled until something is checked).
- Remove `Restore all`. `Select all` + `Restore` replaces it.
- Remove `Preview` (redundant with restore dry-run output).
- Move `Cancel` into the progress row and show it only while restoring.
- Paths render inline under their entry. No separate path pane and no path
  checkbox: the entry checkbox is the only selection control.

**Filtering rules**

- Hide entries with no paths.
- Hide entries whose paths are all terminal-unrecoverable.
- Keep entries with at least one `will-restore` or `exists->overwrite` path.
- Keep `not-in-scope(system)` entries, but label them
  `System path - enable in Settings`.
- Terminal states to hide: `protected`, `outside-allowed`, `no-snapshot`,
  `snapshot-root-unavailable`, `not-in-snapshot`, `trash-missing`,
  `already-restored`.
- Partial entries stay visible. Impossible paths are disabled and unchecked.
- Status line: visible entry count only; hidden entries are not mentioned.
- Preserve checked entries across refresh with an in-memory key derived from the
  entry content. No journal schema change.
- Recompute hidden status on refresh. Do not delete journal entries.

**Restored tracking without a journal schema change**

- `journal.record_restore()` already appends restore records. Extend it to
  record per-path results, or append one record per restored path.
- Recovery builds an index of successful restore records by path and timestamp.
- A delete entry path is treated as `already-restored` when a successful restore
  record is newer than the delete record and targets the same path.
- A later delete of the same path creates a newer delete record, so it is not
  hidden by the older restore.

**Data-model changes**

- `RecoveryEntryItem`: add `selected`, `status`, `recoverable_count`.
- `RecoveryPathItem`: add an in-memory `entry_key`, `available`, `status`.
  `entry_key` is derived from entry content and is not persisted to the journal.

**Tests**

- Empty entry is hidden.
- Trash-missing entry is hidden.
- Snapshot-root-unavailable entry is hidden.
- Partial entry shows only possible paths.
- System-scope entry is shown with the Settings hint.
- Checkbox selection and `Select all` match Installed/Leftovers behavior.
- Restore uses only checked entries and checked paths.
- Path pane follows checked entries.
- Refresh preserves checked keys.
- Fully restored entry is hidden. Partially restored entry keeps remaining
  paths.
- Existing `test_recovery_gui.py`, `test_recovery_hardening.py`, and
  `test_journal.py` stay green.

**Acceptance**

- No empty or unrecoverable entry is visible.
- Toolbar has no redundant action.
- Entry selection uses the same checkbox model as other tabs.
- No restore runs on unchecked entries.
- No journal entry is deleted by this feature.

### WS-5: Regression-test expansion (P0/P1)

Add tests before or with each fix.

- os-release fixtures: Arch, Debian, Ubuntu, Fedora, openSUSE Tumbleweed/Leap,
  Alpine, RHEL, Rocky, Alma, Pop!_OS, Mint, Kali, Raspberry Pi OS, Nobara,
  Bazzite, CachyOS, Manjaro.
- Package-manager output fixtures: apt/dpkg, dnf4, dnf5, zypper, apk, rpm.
  Include localized output to prove `LC_ALL=C` handling.
- Path and protection tests: `/usr/lib64`, package-manager state dirs.
- Icon collision tests from WS-3.
- Recovery UX tests from WS-4.
- Python 3.10 and 3.11 compatibility: run the suite inside Debian/Ubuntu
  containers, not only on the host Python 3.14.

### WS-6: Artifacts, AppImage, and arm64 (P1/P2)

- Build all artifacts with `scripts/ready-to-ship.sh` from a clean checkout.
- Install, launch, and uninstall each native artifact in its matching container.
- Validate desktop file, AppStream metainfo, icons, and dependency resolution.
- AppImage:
  - Require a non-empty `unsquashfs` audit.
  - Smoke on Debian 12 and Ubuntu 22.04 as the old-runtime path.
  - Smoke on Fedora latest as the current-runtime path.
  - Confirm the bundled GTK runtime is used when the host lacks GTK.
- arm64:
  - Run `ARM_TEST=1` only when native aarch64 or Podman + qemu binfmt is
    available.
  - Otherwise record `SKIPPED` with the exact reason.
- Record every artifact hash and every skip in the release notes.

### WS-7: Release readiness (P0)

- Decide the version number.
- Update `CHANGELOG.md`, `docs/RELEASE-X.Y.Z.md`, `README.md` support matrix,
  and `docs/distribution/plan.md` status.
- Run `scripts/set-version.sh X.Y.Z`.
- Run the full gate:
  - host pytest,
  - container matrix,
  - mypy,
  - pyflakes,
  - ruff,
  - compileall,
  - desktop-file validation,
  - AppStream validation,
  - GUI Xvfb smoke,
  - CLI smoke,
  - version consistency with `RELEASE_TAG=vX.Y.Z`.
- Build and sign artifacts.
- Generate and verify `SHA256SUMS` and `SHA256SUMS.sig`.
- Tag only after artifacts pass smoke.
- Publish release notes with honest limitations.

## 8. Execution workflow

### Phase order

| Phase | Work | Priority | Depends on | Exit gate |
| --- | --- | --- | --- | --- |
| 0 | Baseline, decisions, branch/worktree | P0 | none | Plan approved; version/support questions answered or deferred |
| 1 | Test harness + automation (WS-1) | P0 | Phase 0 | `--fast` passes; `--distro` runs and reports honestly |
| 2 | Cross-distro correctness (WS-2) | P0/P1 | Phase 1 | P0 fixes tested; P1 fixed or documented |
| 3 | Icon detection (WS-3) | P1 | Phase 1 | Rust collision test passes; no wrong icon |
| 4 | Recovery UX (WS-4) | P1 | Phase 1 | Empty/unrecoverable entries hidden; checkbox UX matches |
| 5 | Regression expansion + full matrix (WS-5) | P0 | Phases 2-4 | Full Tier 1 matrix passes |
| 6 | Artifacts + AppImage + arm64 (WS-6) | P1/P2 | Phase 5 | Every artifact built or honestly skipped |
| 7 | Release readiness (WS-7) | P0 | Phase 6 | Signed artifacts, checksums, notes, tag checklist |

### Parallel lanes

After Phase 1, three lanes can run in parallel:

- **Lane A (correctness):** WS-2 -> WS-5 -> WS-6.
- **Lane B (icons):** WS-3 -> WS-5.
- **Lane C (recovery):** WS-4 -> WS-5.

Release work (WS-7 documentation) can start early, but the version bump and tag
come last.

### Approval checkpoints

- **CP1:** Review WS-1 scripts and matrix before running destructive container
  tests.
- **CP2:** Review WS-2, WS-3, and WS-4 diffs plus their failing-then-passing
  tests.
- **CP3:** Review the full matrix summary before building release artifacts.
- **CP4:** Review release notes and artifact list before tagging or publishing. Approved (2026-12-19) for `v1.0.2`.

## 9. Validation commands

Host:

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q package_purger
.venv/bin/python -m pyflakes package_purger
.venv/bin/python -m mypy package_purger
.venv/bin/python -m ruff check .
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
scripts/set-version.sh X.Y.Z
RELEASE_TAG=vX.Y.Z .venv/bin/python -m pytest tests/test_version_consistency.py
scripts/ready-to-ship.sh X.Y.Z
(cd dist/release/vX.Y.Z && sha256sum -c SHA256SUMS)
(cd dist/release/vX.Y.Z && gpg --verify SHA256SUMS.sig SHA256SUMS)
```

## 10. Risks and mitigations

| ID | Risk | Mitigation |
| --- | --- | --- |
| R1 | Native runtime floor excludes older distros | AppImage path; document the floor; clear runtime dialog |
| R2 | Destructive container tests damage host data | Read-only repo mount, disposable containers, dummy packages, no host package manager calls |
| R3 | Localized package-manager output breaks parsers | `LC_ALL=C` for child commands; localized fixtures |
| R4 | Icon heuristics produce false negatives | Prefer no icon; test known apps; keep exact/owned matches first |
| R5 | Hiding an entry that later becomes recoverable | Recompute on refresh; never delete journal entries |
| R6 | Scope creep from Recovery UX | Delete-entry feature explicitly removed; keep the WS-4 list closed |
| R7 | No CI means automation depends on this machine | systemd timer, logs, summary file, notification |
| R8 | Alpine lacks a usable GTK runtime | Mark unsupported or AppImage-only honestly |
| R9 | RHEL/Rocky/Pop claims outrun evidence | Rocky as RHEL stand-in; Ubuntu as Pop library proxy; real VM for COSMIC |
| R10 | arm64 unavailable | `SKIPPED` with reason; no unverified claim |

## 11. Out of scope and removed items

- Recovery entry deletion. Removed at the user's request.
- Bundling GTK/libadwaita/PyGObject/Python into `.deb`, `.rpm`, `.apk`, or
  `.pkg.tar.zst`.
- Flatpak packaging and sandboxing.
- New distro formats.
- CI unless requested.
- Snap support.
- arm64 release claims without a run.

## 12. Task checklist

### Phase 0 - Baseline

- [x] Confirm version target (`1.0.2` vs `1.1.0`). -> `1.0.2`.
- [x] Confirm support floor and Tier 1 distro list.
- [x] Confirm Alpine native support if the runtime exists. -> native T1.
- [x] Create a working branch or worktree. -> stay on `main` (maintainer decision).
- [x] Record baseline test output. -> 612 passed, 1 skipped; gate gaps fixed.

### Phase 1 - Automation

- [x] Add `scripts/test-all.sh`.
- [x] Add `scripts/distro-test.sh`.
- [x] Add `tests/matrix.tsv`.
- [x] Add `scripts/install-git-hooks.sh`.
- [x] Add systemd user service and timer.
- [x] Add `docs/TEST-MATRIX.md`.
- [x] Prove `--fast` passes. -> 5/5 PASS (`dist/test-runs/20261217T162546Z/summary.txt`).
- [x] Prove `--distro` runs and records honest skips. -> 6/6 T1 rows PASS (`dist/test-runs/distro-phase1f/summary.txt`); a missing-artifact run recorded `SKIPPED` and exited 1 (`dist/test-runs/distro-skip-proof/distro-summary.txt`).

Phase 1 proof surfaced these fixes (in WS-1 scope, not WS-2):

- `tests/self_check.py` assumed pacman; it now accepts the detected distro
  package manager (`pacman`, `apt`, `dnf`, `yum`, `zypper`, `apk`).
- `tests/test_remediation.py` assumed Arch CLI wording; it now asserts that
  `--force-system --yes` does not prompt instead of matching one distro message.
- Settings rebuild segfaulted on GTK 4.14 (Ubuntu 24.04) when removing pages
  from a `Gtk.Stack` attached to a `Gtk.StackSidebar`; the sidebar is parked on
  a throwaway stack during the rebuild, then reattached.

### Phase 2 - Cross-distro fixes

- [x] XD-1 `/usr/lib64`.
- [x] XD-2 package-manager state protection.
- [x] XD-3 locale normalization.
- [x] XD-4 dnf5.
- [x] XD-5 Alpine removed-package history.
- [x] XD-6 PM detection honesty.
- [x] XD-7 privilege and trash path.
- [x] XD-8 runtime version guard.
- [x] XD-9 derivative fixtures.
- [x] XD-10 SELinux/Wayland evidence or documented skip.

### Phase 3 - Icon detection

- [x] Add failing Rust collision test.
- [x] Add score model.
- [x] Add ownership verification cache.
- [x] Add `Exec`/`TryExec` parsing.
- [x] Separate exact and derived variants.
- [x] Add ambiguity guard.
- [x] Add raw-icon guard.
- [x] Skip `NoDisplay` unless owned.
- [x] Apply to AppImage integration.
- [x] Keep existing icon tests green.

### Phase 4 - Recovery UX

- [x] Add `selected` and status properties to recovery items.
- [x] Replace single selection with checkbox multi-select.
- [x] Add `Select all` / `Deselect selected`.
- [x] Simplify toolbar.
- [x] Move Cancel to progress row.
- [x] Filter empty entries.
- [x] Filter terminal-unrecoverable entries.
- [x] Keep system-scope entries with a hint.
- [x] Disable impossible paths in partial entries.
- [x] Show paths for checked entries.
- [x] Restore only checked entries and paths.
- [x] Preserve checked keys on refresh.
- [x] Track restored paths from restore records.
- [x] Add Recovery UX tests.

### Phase 5 - Full validation

- [x] Run host suite on Python 3.14. -> `694 passed, 1 skipped` (RELEASE_TAG).
- [x] Run suite in Debian container (Python 3.11). -> `debian:12`, Python 3.11.2: `435 passed, 260 skipped` (GTK/libadwaita below native floor; AppImage path).
- [x] Run suite in Ubuntu 24.04 container. -> T1 row PASS, `694 passed, 1 skipped`.
- [x] Run suite in Fedora container. -> T1 row PASS, `694 passed, 1 skipped`.
- [x] Run suite in openSUSE container. -> T1 row PASS, `694 passed, 1 skipped`.
- [x] Run suite in Alpine container or record skip. -> T1 row PASS, `694 passed, 1 skipped`.
- [x] Run Rocky 10 and Rocky 9 rows. -> Rocky 10 PASS (non-GUI subset `299 passed, 1 skipped`; no Xvfb in Rocky 10) and dummy purge PASS; Rocky 9 AppImage row PASS on signed artifact.
- [x] Run Pop!_OS native/AppImage rows. -> `pop-24.04` Ubuntu-proxy row PASS with dummy purge; `pop-22.04` AppImage row PASS on signed artifact.
- [x] Run AppImage rows on old-runtime distros. -> `debian-12`, `ubuntu-22.04`, `opensuse-leap-15.6`, `pop-22.04` all PASS on signed artifact (`20261219T191136Z`).
- [x] Record every `SKIPPED` reason. -> `docs/TEST-MATRIX.md`.

### Phase 6 - Artifacts

- [x] Build Arch package. -> `package-purger-gui-1.0.2-1-any.pkg.tar.zst` built from clean `ce93054`; installed in `arch` row.
- [x] Build Debian package. -> `.deb` + `.buildinfo` + `.changes`; installed in Debian/Ubuntu rows.
- [x] Build Fedora RPM. -> `.fedora.noarch.rpm`; installed in `fedora-latest` and `rocky-10` rows.
- [x] Build openSUSE RPM. -> `.suse.noarch.rpm`; installed in `opensuse-tumbleweed` via `zypper`.
- [x] Build Alpine APK or record skip. -> `-r0-noarch.apk` + abuild pubkey; installed in `alpine-latest`.
- [x] Build AppImage. -> `x86_64.AppImage`; smoke PASS on `rocky-9`, `debian-12`, `ubuntu-22.04`, `opensuse-leap-15.6`, `pop-22.04`.
- [x] Audit AppImage contents. -> `unsquashfs` 2484 entries; AppRun, desktop, metainfo, icons, Python 3.14, GTK/libadwaita, `libfribidi`, `libharfbuzz`, `libfontconfig`, `libfreetype`, `libstdc++`, `libgcc_s`, `package_purger` modules present.
- [x] Build source zip. -> `package-purger-gui-1.0.2-source.zip`; earlier smoke passed (`pip install` + CLI + Xvfb GUI).
- [x] Install and smoke each artifact. -> Final full gate `dist/test-runs/20261219T193025Z/summary.txt`: 22 checks, 0 failed; one-command signed build `./scripts/ready-to-ship.sh 1.0.2 --yes` rc=0, 11 built, 7 native-signed, 0 skipped.
- [x] Run arm64 test or record skip. -> `SKIPPED`: host `x86_64`; no `qemu-aarch64`/`qemu-arm64` binfmt; `podman run --platform linux/arm64 alpine:latest uname -m` fails with `exec container process /bin/uname: Exec format error`. No arm64 claim.
- [x] Sign artifacts. -> GPG key `F205ECAFAF030951`; RPMs embedded v4+v6 OpenPGP signatures and verified with `rpmkeys --checksig` on RPM 4.20 and 6.1; detached `.sig` for `.deb`/`.buildinfo`/`.changes` (armored) and `.pkg.tar.zst` (binary); APK embedded abuild signature.
- [x] Generate and verify checksums. -> `SHA256SUMS` covers 10 files; `sha256sum -c SHA256SUMS`, `gpg --verify SHA256SUMS.sig SHA256SUMS`, and all detached sidecars verified.

### Phase 7 - Release

- [x] Update changelog. -> `CHANGELOG.md` 1.0.2 section.
- [x] Write release notes. -> `docs/RELEASE-1.0.2.md` and release `RELEASE-NOTES.md` with final hashes/skips.
- [x] Update README support matrix. -> `README.md` release 1.0.2 support matrix.
- [x] Update distribution plan status. -> `docs/distribution/plan.md` current release status and honest limitations.
- [x] Bump version with `scripts/set-version.sh`. -> version `1.0.2` stamped; consistency verified.
- [x] Run version consistency with `RELEASE_TAG`. -> `RELEASE_TAG=v1.0.2` pytest 4 passed.
- [x] Run final full gate. -> `dist/test-runs/20261219T193025Z/summary.txt`: 22 checks, 0 failed.
- [x] Tag. -> annotated tag `v1.0.2`.
- [x] Publish artifacts and notes. -> GitHub release `v1.0.2` with signed artifacts, checksums, signature, notes, and Alpine pubkey.
