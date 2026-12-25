# Package Purger v1.0.3 Release Notes

**Status:** release candidate 2026-12-25; tag `v1.0.3` not created yet.
**Built from:** commit `1b6e464`, version stamped to `1.0.3`, by
`./scripts/ready-to-ship.sh 1.0.3 --yes` in one signed run.
**Model:** GUI-only self-contained `package-purger-gui`, pure-Python, NOT
sandboxed, AppImage kind (Option B), no Flatpak, no CLI-only artifact; CLI in
module (`python3 -m package_purger`).
**Signing:** `SHA256SUMS` + `SHA256SUMS.sig`, native package signatures, and
detached sidecars; GPG fingerprint
`D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`.
**Release:** pending tag and GitHub release publication.

## Changes since v1.0.2

- Localization pipeline with `Auto (System)` language detection, an English
  identity catalog (`po/en.po`), and a Settings Language row.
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
  artifact audit, and `--version` smoke.

## Artifacts and SHA-256

| Artifact | SHA-256 |
| --- | --- |
| `package-purger-gui-1.0.3-1-any.pkg.tar.zst` | `74077d040b545489d692631eb4877902f4c8859862575e1937f51060af66c693` |
| `package-purger-gui_1.0.3-1_all.deb` | `e64b7b4c7a2e936287fb3de2d3e61a55e332a4a66b7b1efd4a421893623cf847` |
| `package-purger-gui_1.0.3-1_amd64.buildinfo` | `6e4389f6971c5dfc01e797b8e9c4c2622fda292ecb8f9e324bd500928123cdf4` |
| `package-purger-gui_1.0.3-1_amd64.changes` | `8ba6a9b4027aa70c89d6e016ae6d32bc5298f1d7167acb7919dfdbeb03943285` |
| `package-purger-gui-1.0.3-1.fedora.noarch.rpm` | `389e60282b53aa3caed52572896b97a5d38a8a7bba2596cc93c2991a2e12cbc2` |
| `package-purger-gui-1.0.3-1.suse.noarch.rpm` | `c1fca387ec866337189b104b4a7933dec4873cf3b0203b3f2b5b1c1bfdd2983d` |
| `package-purger-gui-1.0.3-r0-noarch.apk` | `30ae42f7b7a982d1242241e7ecd9d1f6f8d62aa21bea33c0b0174eecc8e93f82` |
| `package-purger-gui-1.0.3-source.zip` | `6f49f62fb9ffdba517217325e7603b1c12649dc336b62a1f9876d1c68d137d97` |
| `package-purger-gui-1.0.3-x86_64.AppImage` | `0dcfcc6d181090ba9d5a54e38e1d7d6813bc77ef13b9b3fd41e451bd999df03b` |

Additional files: `RELEASE-NOTES.md` (`780a879334607d1bc557e4bccfc8204773a1082c55da12fca7a50f90d5cb4f19`),
`SHA256SUMS`, `SHA256SUMS.sig`, `builder-6b2e952e.rsa.pub`, and detached
`.sig` sidecars for `.deb`, `.buildinfo`, `.changes`, and `.pkg.tar.zst`.

## AppImage audit

Clean rebuild audit after `--appimage-offset` (944632) found 2492 entries.
Present: `AppRun`, `com.packagepurger.Gui.desktop`, AppStream metainfo, icons,
Python 3.14, `package_purger/__init__.py`, `package_purger/gui/__init__.py`,
`package_purger/gui/window.py`, `package_purger/gui/constants.py`, compiled
`package_purger/locale/en/LC_MESSAGES/package-purger.mo`,
GTK 4/libadwaita, `libfribidi.so.0`, `libharfbuzz.so.0`,
`libfontconfig.so.1`, `libfreetype.so.6`, `libstdc++.so.6`, `libgcc_s.so.1`.

## Verification

Single-command signed build: `./scripts/ready-to-ship.sh 1.0.3 --yes` — rc=0,
11 built, 7 native-signed, 0 skipped. Build gate: host pytest
`867 passed, 1 skipped, 26 subtests passed` (`RELEASE_TAG` unset skip),
compileall, pyflakes, desktop-file, AppStream, CLI-in-module, `--version`,
and GUI smoke PASS. Pytest under `PACKAGE_PURGER_NO_NETWORK=1` also passed
with ruff and mypy in `dist/test-runs/phase6-fast-2/summary.txt` — 8 checks,
0 failed.

Artifact checks: `sha256sum -c SHA256SUMS` — all 10 files OK;
`gpg --verify SHA256SUMS.sig SHA256SUMS` — good signature from
`D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`. Detached signatures for `.deb`,
`.buildinfo`, `.changes`, and Arch package verify with GPG. Both RPM headers
carry RSA/SHA512 signatures from key ID `f205ecafaf030951`. In the container
matrix, the release public key was exported from the Arch signature and
imported into pacman/rpm keyrings; `pacman -U`, `dnf install`, and
`zypper install` succeeded. Alpine APK was installed with
`apk --allow-untrusted` (not signature-checked in the matrix).
`scripts/audit_artifacts.py dist/release/v1.0.3 --version 1.0.3` — 9 checks,
0 failed; compiled `.mo` present in AppImage, deb, both RPMs, Arch pkg,
Alpine APK, and source zip.

### Container matrix

`bash scripts/distro-test.sh --run-dir dist/test-runs/phase6-distro-final2
--jobs 3 --artifacts --artifact-dir "$PWD/dist/release/v1.0.3"` — 13/13 rows
PASS (`distro-summary.txt`).

- T1/T1e artifact rows: arch, debian-stable, ubuntu-24.04, fedora-latest,
  opensuse-tumbleweed, alpine-latest, rocky-10, rocky-9 (AppImage),
  pop-24.04.
- T2 AppImage rows: debian-12, ubuntu-22.04, opensuse-leap-15.6, pop-22.04.
- Source suite inside containers: arch `867 passed, 1 skipped, 26 subtests`;
  alpine/fedora/opensuse-tumbleweed `864 passed, 4 skipped, 26 subtests`;
  debian-stable/ubuntu-24.04/pop-24.04 `864 passed, 4 skipped`;
  rocky-10 `402 passed, 1 skipped` (GUI modules excluded; no Xvfb in Rocky 10).
  Skips in containers are `msgfmt`/`xgettext` missing and `RELEASE_TAG` unset.
- Artifact install, CLI help, CLI dummy-package purge with trash/recovery
  verification, AppImage extract-and-run smoke, and GUI Xvfb smoke passed on
  every row where available. Rocky 10 has no Xvfb and its GUI smoke is
  skipped. Alpine GUI smoke exited rc=143; others exited rc=124 (timeout).

## Skips

- **arm64:** `SKIPPED`. Host is `x86_64`; no `qemu-aarch64`/`qemu-arm64` in
  `/proc/sys/fs/binfmt_misc`; `podman run --platform linux/arm64
  alpine:latest uname -m` fails with `exec container process /bin/uname: Exec
  format error`. No arm64-tested claim is made; native artifacts are `noarch`.
- **SELinux enforcing / COSMIC Wayland:** documented skips requiring real
  Rocky/RHEL and Pop!_OS VMs. Ubuntu-proxy rows and Xvfb smoke ran instead.
- **Alpine history:** Alpine keeps no removed-package history by default;
  leftover detection for removed packages returns empty unless `/var/log/apk.log`
  is written.
