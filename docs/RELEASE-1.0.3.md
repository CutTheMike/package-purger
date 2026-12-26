# Package Purger v1.0.3 Release Notes

**Status:** local release candidate 2026-12-26; tag `v1.0.3` not created yet.
**Built from:** commit `8175672`, clean working tree, version stamped to
`1.0.3`, by `PACKAGE_PURGER_NO_NETWORK=1 ./scripts/ready-to-ship.sh 1.0.3 --yes`
with overwrite confirmation `y` (rc=0; 11 built, 7 native-signed, 0 skipped).
**Model:** GUI-only self-contained `package-purger-gui`, pure-Python, NOT
sandboxed, AppImage kind (Option B), no Flatpak, no CLI-only artifact; CLI in
module (`python3 -m package_purger`).
**Signing:** `SHA256SUMS` + `SHA256SUMS.sig`, native package signatures, and
detached sidecars; GPG fingerprint
`D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`. Alpine APK carries an abuild RSA
signature verified with shipped `builder-6b3002cd.rsa.pub`.
**Release:** pending tag and GitHub release publication.

## Changes since v1.0.2

- Localization pipeline with `Auto (System)` language detection, an English
  identity catalog (`po/en.po`), and a Settings Language row for English,
  Deutsch, Français, Português, Português (Brasil), Русский, and 简体中文.
- Compact Settings option-row action buttons; Settings search now uses the
  visible stack pages and shows a `No settings match` placeholder.
- GitHub Releases update flow in CLI and GUI: metadata check, checksum
  verification, optional GPG signature check, atomic AppImage replacement,
  and native package-manager commands.
- Audit fixes: invoking-user home/XDG resolution under `sudo`, Flatpak and
  dead-desktop scan roots, journal/log/trash fallbacks, bounded subprocess
  timeouts, GTK deprecation cleanup, plural/named-placeholder text helpers,
  AppImage scan pruning, and `--version`.
- AUD-17 refactor completed: removed `gui/_legacy.py`, `gui/_compat.py`, and
  the `rebind()` shim; explicit module/mixin layout with real imports, while
  keeping the `package_purger.gui` compatibility facade.
- Release checklist covers POT freshness, locale compilation, i18n lint,
  artifact audit, and `--version` smoke. Release artifact audits now require
  all seven compiled gettext catalogs, `package_purger/mcp.py`, and the MCP
  entry point where expected, while rejecting removed legacy protocol files,
  test payloads in binary packages, and build junk.

## Artifacts and SHA-256

`SHA256SUMS` covers these 10 files:

| Artifact | SHA-256 |
| --- | --- |
| `package-purger-gui-1.0.3-1-any.pkg.tar.zst` | `b27caf4eede0359e1fecf063b6f3b7e5c22bebf6e3939f62336df94f27470a31` |
| `package-purger-gui_1.0.3-1_all.deb` | `c05d8a225e0934865d935a97008dfe51934d75eb2184ba829774594fd165bbf9` |
| `package-purger-gui_1.0.3-1_amd64.buildinfo` | `837f82c8a0b48dc3f799e3376e6cbf16e97ccb60cc18c4c7bcbbffdea53a3505` |
| `package-purger-gui_1.0.3-1_amd64.changes` | `88bbf44b618c0daf1c1079db5eb0e629745a835e5f79bf358321229bbd31b8a2` |
| `package-purger-gui-1.0.3-1.fedora.noarch.rpm` | `6d0651cd12b7bb42d5dd28b552c44faaaf4dde7dbe32c86814895d33e3d7c915` |
| `package-purger-gui-1.0.3-1.suse.noarch.rpm` | `e2dce6c2e28d2edd6925a417d53a0087c4df1353b9ebdf3a48ef702491f70d75` |
| `package-purger-gui-1.0.3-r0-noarch.apk` | `72f010ef6530d55a514336a81dea4bad9a60b3a08c3999f97fa0f18133058170` |
| `package-purger-gui-1.0.3-source.zip` | `dd93d25d21da48085ee5d0eb84dfecb497d61527d2d7383ed38316e3d74d1e41` |
| `package-purger-gui-1.0.3-x86_64.AppImage` | `9b1154e9b1993b9e7096878fd0cb3766caae41cad139d468eb57e0e0c3ef2ef9` |
| `RELEASE-NOTES.md` | `e5566efb9c348964e43e9abc58bb3cc1622e5e032f623bb615721ffda89221d2` |

Additional files in `dist/release/v1.0.3`:

| File | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `0517ad7620dc5ce9b0323d56c3826bdd6d486a8d6236057eb41ff79b3b0f74aa` |
| `SHA256SUMS.sig` | `42efe0de314383bb4acd8dc26fa6194ec048e3db5b09f3b9eebbe6c7246a87b5` |
| `builder-6b3002cd.rsa.pub` | `a2a17fb12dca4a75286742cf779c7a3683c5ff26209a458b25014fa59a006795` |
| `package-purger-gui_1.0.3-1_all.deb.sig` | `9be2d066c567f55ecc6c23d53638d91f577bf566129f4e6c78d02fd3af2842cb` |
| `package-purger-gui_1.0.3-1_amd64.buildinfo.sig` | `957157574c870953c75a6fa521cab4bb262a75fc5d83fb72aad3f8699933b7ee` |
| `package-purger-gui_1.0.3-1_amd64.changes.sig` | `9af6bd5e155f4e10a72c0279a43ab551e069fa0ef783d2dcadd423f0ebe31b21` |
| `package-purger-gui-1.0.3-1-any.pkg.tar.zst.sig` | `e010cf6fae977c7f0e02b64a14ff5daf54e2bb5e0e9dee0087807db61011564e` |

## AppImage audit

Clean rebuild audit after `--appimage-offset` (944632) found 2511 entries.
Present: `AppRun`, `AppRun.wrapped` (`--mcp` forwards to
`python3.14 -m package_purger.mcp`), bundled
`usr/lib/python3.14/site-packages/bin/package-purger-mcp`, desktop file,
AppStream metainfo, icons, Python 3.14 runtime, `package_purger/mcp.py`, all
seven compiled catalogs under
`package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo`, and GTK
4/libadwaita libraries. No removed legacy protocol files, test payloads, or
build junk were found.

## Verification

All commands ran on clean commit `8175672` with `.venv/bin/python` and
`PACKAGE_PURGER_NO_NETWORK=1` where applicable.

- Targeted tests:
  `PACKAGE_PURGER_NO_NETWORK=1 xvfb-run -a .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_mcp.py tests/test_i18n.py tests/test_settings_implementation.py tests/test_settings_buttons.py tests/test_settings.py tests/test_gui.py tests/test_update_gui.py tests/test_update_check.py tests/test_artifact_audit.py tests/test_packaging_metadata.py`
  — `268 passed, 133 subtests passed` in 21.18s, rc=0.
- Full fast gate:
  `PACKAGE_PURGER_NO_NETWORK=1 bash scripts/test-all.sh --fast --run-dir dist/test-runs/phase9-fast-final`
  — 9 checks recorded, 0 failed (rc=0): POT up to date; 7 catalogs compiled;
  locale catalog check ok (7 catalogs); i18n lint ok; pytest
  `922 passed, 1 skipped, 143 subtests passed in 95.24s`; ruff all checks
  passed; pyflakes ok; mypy no issues in 51 source files; compileall ok.
  The only pytest skip is `tests/test_version_consistency.py:44` because
  `RELEASE_TAG` (or `GITHUB_REF_NAME`) is unset.
- Direct full pytest:
  `PACKAGE_PURGER_NO_NETWORK=1 .venv/bin/python -m pytest -q -p no:cacheprovider`
  — `922 passed, 1 skipped, 143 subtests passed in 95.28s`, rc=0; same
  `RELEASE_TAG` skip; no warnings summary.
- Independent checks: `ruff check .`, `pyflakes package_purger`, and
  `mypy package_purger` passed (mypy emitted only untyped-definition notes in
  GUI tabs); `update-pot.sh --check` up to date; `compile-locales.sh` built 7
  catalogs; `check_i18n_lint.py` ok; `check_locale_catalogs.py` ok;
  `git diff --check` rc=0. `msgfmt --check --statistics` on all seven PO
  files: `en.po` 597 translated; `de.po`, `fr.po`, `pt.po`, `pt_BR.po`,
  `ru.po`, and `zh_CN.po` each 456 translated and 141 untranslated (CLI/logs
  stay untranslated).
- GUI Xvfb smoke for all seven locales using
  `PACKAGE_PURGER_LANG=<lang> PACKAGE_PURGER_CONFIG=<temp>
  PACKAGE_PURGER_NO_NETWORK=1 PYTHON="$PWD/.venv/bin/python"
  PACKAGE_PURGER_GUI=module bash scripts/gui-smoke-xvfb.sh 5`: `en`, `de`,
  `fr`, `pt`, `pt_BR`, `ru`, `zh_CN` all exited `GUI smoke OK (rc=124)`
  (timeout after 5 s, no tracebacks). Automated tests cover the Language row
  endonyms, restart notice, and persisted selection.
- Stdio MCP smoke without GUI: piped `initialize`, `notifications/initialized`,
  `ping`, `tools/list`, and dry-run `tools/call` (`list_tasks`) into
  `PACKAGE_PURGER_NO_NETWORK=1 PACKAGE_PURGER_CONFIG=<temp>
  PACKAGE_PURGER_LANG=de .venv/bin/python -m package_purger.mcp`. stdout had
  exactly 4 valid JSON-RPC 2.0 responses (ids `[1, 2, 3, 4]`), initialize
  protocolVersion `2024-11-05` server `package-purger`, 17 tools listed,
  `list_tasks` `isError=False` with 1 content item; stderr carried only two
  info log lines; stdout had no log text. `importlib.util.find_spec` and
  import both confirm `package_purger.mtp` is absent.
- Build: `ready-to-ship.sh` found host `dpkg-buildpackage` and `abuild`
  unavailable and used its Podman container builds. Verification gate inside
  build: pytest `922 passed, 1 skipped, 143 subtests passed`, compileall,
  pyflakes, desktop-file validation, AppStream validation (`pedantic: 1`
  informational), CLI-in-module, `--version`, and GUI smoke `OK (rc=124)`.
  Output directory overwrite was confirmed interactively; signing used the
  existing GPG key `D573AAFE35E8FB9F8C8A204AF205ECAFAF030951` (no passphrase
  required).
- Offline artifact audit:
  `python3 scripts/audit_artifacts.py dist/release/v1.0.3 --version 1.0.3` —
  9 checks, 0 failed. Each of AppImage (2511 entries), .deb (256), Fedora RPM
  (248), SUSE RPM (248), Arch pkg (263), Alpine APK (262), and source zip
  (284) contains all seven compiled catalogs and `package_purger/mcp.py`;
  native formats contain `package-purger-mcp`, AppImage has the `--mcp`
  `AppRun.wrapped` forwarder, and source zip has
  `package-purger-mcp = "package_purger.mcp:main"` in `pyproject.toml`.
  Binary artifacts contain no tests, removed legacy protocol files, or build
  junk; source zip retains repository tests by design and has no removed
  legacy files or cleaned junk.
- Checksums and signatures:
  `(cd dist/release/v1.0.3 && sha256sum -c SHA256SUMS)` — all 10 files OK.
  `gpg --verify SHA256SUMS.sig SHA256SUMS` — good signature from CutTheMike
  key `D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`. Detached `.sig` sidecars
  for .deb, .buildinfo, .changes, and Arch pkg all verify as good signatures
  from the same key. Both RPM headers verify with imported release key:
  OpenPGP V4 RSA/SHA512 fingerprint
  `d573aafe35e8fb9f8c8a204af205ecafaf030951: OK`, plus SHA256 payload/header
  digests OK. Debian has detached `.sig` (not in-package dpkg-sig) because
  `dpkg-sig` is unavailable. Alpine APK signature verified in a disposable
  Alpine container using shipped `builder-6b3002cd.rsa.pub` (`apk add` without
  `--allow-untrusted` rc=0).

### Container matrix

`bash scripts/distro-test.sh --run-dir dist/test-runs/phase9-distro --jobs 3 --artifacts --artifact-dir "$PWD/dist/release/v1.0.3"`
— 13/13 rows PASS, rc=0 (`distro-summary.txt`).

| Row | Tier | Artifact/result | Source suite |
| --- | --- | --- | --- |
| `arch` | T1 | Arch pkg install, CLI smoke, dummy purge, GUI smoke rc=124 | 922 passed, 1 skipped, 143 subtests passed |
| `debian-stable` | T1 | .deb install, CLI smoke, dummy purge, GUI smoke rc=124 | 919 passed, 4 skipped |
| `ubuntu-24.04` | T1 | .deb install, CLI smoke, dummy purge, GUI smoke rc=124 | 919 passed, 4 skipped |
| `fedora-latest` | T1 | Fedora RPM install, CLI smoke, dummy purge, GUI smoke rc=124 | 919 passed, 4 skipped, 143 subtests passed |
| `opensuse-tumbleweed` | T1 | SUSE RPM install, CLI smoke, dummy purge, GUI smoke rc=124 | 919 passed, 4 skipped, 143 subtests passed |
| `alpine-latest` | T1 | Alpine APK install, CLI smoke, dummy purge, GUI smoke rc=143 | 919 passed, 4 skipped, 143 subtests passed |
| `rocky-10` | T1e | Fedora RPM install, CLI smoke, dummy purge; GUI smoke skipped (no Xvfb) | 399 passed, 1 skipped, 34 warnings |
| `rocky-9` | T1e | AppImage extract-and-run GUI smoke rc=124 | not run (AppImage row) |
| `pop-24.04` | T1e | .deb install, CLI smoke, dummy purge, GUI smoke rc=124 | 919 passed, 4 skipped |
| `debian-12` | T2 | AppImage extract-and-run GUI smoke rc=124 | not run (AppImage row) |
| `ubuntu-22.04` | T2 | AppImage extract-and-run GUI smoke rc=124 | not run (AppImage row) |
| `opensuse-leap-15.6` | T2 | AppImage extract-and-run GUI smoke rc=124 | not run (AppImage row) |
| `pop-22.04` | T2 | AppImage extract-and-run GUI smoke rc=124 | not run (AppImage row) |

Container skips: six source rows skipped `tests/test_i18n.py:800` and
`:820` (`msgfmt` not installed) and `:810` (`xgettext` not installed);
all eight source rows skipped `tests/test_version_consistency.py:44`
(`RELEASE_TAG` unset). Rocky 10 GUI smoke is skipped because Xvfb/Xorg is not
available in that image; the 34 warnings are Python 3.12 deprecation warnings
from `gi`/`pkgutil` during `test_icons_ws3`. AppImages print expected GTK
session-bus/no-machine-id, GtkImage baseline, Fontconfig, and MESA/DRI3
warnings without tracebacks.

## Warnings and skips

- **Build warnings:** Arch package `WARNING: Package contains reference to
  $srcdir`; Alpine `No maintainer` and `Found /usr/share/doc` name warnings;
  AppImage linuxdeploy emitted 104 strip-skip warnings and 2 rpath-skip
  warnings; `appimagetool` reported missing upstream AppStream metadata. None
  failed the build.
- **Fedora/Rocky install warning:** `dnf` reported
  `Warning: skipped OpenPGP checks for 1 package from repository:
  @commandline` for local RPM installs; RPM header signatures were verified
  independently with `rpm -Kv` and the exported release key.
- **arm64:** `SKIPPED`. Host is `x86_64`; no `qemu-aarch64`/`qemu-arm64` in
  `/proc/sys/fs/binfmt_misc`, and `podman run --platform linux/arm64
  alpine:latest uname -m` fails with `exec format error`. No arm64-tested
  claim is made; native artifacts are `noarch`.
- **SELinux enforcing / COSMIC Wayland:** documented skips requiring real
  Rocky/RHEL and Pop!_OS VMs. Ubuntu-proxy rows and Xvfb smoke ran instead.
- **Alpine history:** Alpine keeps no removed-package history by default;
  leftover detection for removed packages returns empty unless `/var/log/apk.log`
  is written.
- **Host test skip:** `tests/test_version_consistency.py:44` (`RELEASE_TAG`
  unset). No tag was created.
