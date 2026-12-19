# Package Purger v1.0.2 Release Notes

**Status:** release candidate at CP4; not tagged, pushed, or published.
**Built from:** clean checkout at `8b7f4a5`, version stamped to `1.0.2`.
**Model:** GUI-only self-contained `package-purger-gui`, pure-Python, NOT
sandboxed, AppImage kind (Option B), no Flatpak, no CLI-only artifact; CLI in
module (`python3 -m package_purger`).
**Signing:** `SHA256SUMS` + `SHA256SUMS.sig`, native package signatures, and
detached sidecars; GPG fingerprint
`D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`.

## Changes since v1.0.1

- Cross-distro package-manager, path, locale, and privilege fixes; runtime
  guard for GTK/libadwaita floor.
- Icon matching prefers no icon over a wrong icon.
- Recovery UX cleanup with checkbox multi-select and unrecoverable-entry
  filtering.
- Local Podman distro test harness and expanded matrix fixtures.
- AppImage bundles missing runtime libraries; old-runtime distros pass smoke.
- Alpine dependency corrected to `gtk4.0>=4.10`.
- RPM signing uses v6 plus legacy v4 OpenPGP tags for RPM 4.x compatibility;
  Arch detached signature is binary.

## Artifacts and SHA-256

| Artifact | SHA-256 |
| --- | --- |
| `package-purger-gui-1.0.2-1-any.pkg.tar.zst` | `ba41dfb8b4c2948845b5e724f917265a1702f6ecdfa04c7436189810d25cbffb` |
| `package-purger-gui_1.0.2-1_all.deb` | `07684dd30b8e18b2b58173a4bb2c0edad8cfcff1b006ab98c743269582b18142` |
| `package-purger-gui_1.0.2-1_amd64.buildinfo` | `cb503d71953c3e558c4cd7227d73e9c65d7297bbd362b830dda0f3e0987bddfc` |
| `package-purger-gui_1.0.2-1_amd64.changes` | `90df120b061fee36a59c7e3b602ae36bf7d5c3a05b60f2682238e16df477bb8e` |
| `package-purger-gui-1.0.2-1.fedora.noarch.rpm` | `92ee76e92cf72251bd0b1e52d571baa33b16df9f86d85ca2a45520d431f6294b` |
| `package-purger-gui-1.0.2-1.suse.noarch.rpm` | `01c8fc662984552e1ab10465da07ca55517e3dbf39577d1c5caa512972a16408` |
| `package-purger-gui-1.0.2-r0-noarch.apk` | `afbecc60a2d2815eed9871b63d0d879364e15eee25dd7a4b1be140af07564bd1` |
| `package-purger-gui-1.0.2-source.zip` | `31aa4c0dd2acbce0132b02cb6300e07e836f07335ac04aa748ec2787f96bee1e` |
| `package-purger-gui-1.0.2-x86_64.AppImage` | `34002e339cdf03a9d7678fd647637e6a10aa123742af8c9b7302974290adf5fc` |

Additional files: `RELEASE-NOTES.md`, `SHA256SUMS`, `SHA256SUMS.sig`,
`builder-6b26d696.rsa.pub`, and detached `.sig` sidecars for `.deb`,
`.buildinfo`, `.changes`, and `.pkg.tar.zst`.

## AppImage audit

Clean rebuild audit after `--appimage-offset` found 2484 entries. Present:
`AppRun`, `com.packagepurger.Gui.desktop`, AppStream metainfo, icons,
Python 3.14, `package_purger/__init__.py`, `package_purger/gui/__init__.py`,
GTK 4/libadwaita, `libfribidi.so.0`, `libharfbuzz.so.0`,
`libfontconfig.so.1`, `libfreetype.so.6`, `libstdc++.so.6`, `libgcc_s.so.1`.

## Verification

Final full gate on signed artifacts:
`dist/test-runs/20261219T191136Z/summary.txt` — **22 checks, 0 failed**.

- Host: pytest `694 passed, 1 skipped` (`RELEASE_TAG` unset), ruff, pyflakes,
  mypy, compileall, desktop-file, AppStream, CLI smoke, GUI smoke PASS.
- Distro T1: `arch`, `debian-stable`, `ubuntu-24.04`, `fedora-latest`,
  `opensuse-tumbleweed`, `alpine-latest` PASS.
- T1e/T2: `rocky-10`, `rocky-9`, `pop-24.04`, `debian-12`, `ubuntu-22.04`,
  `opensuse-leap-15.6`, `pop-22.04` PASS.
- RPMs: `rpmkeys --checksig` reports `digests signatures OK` under openSUSE
  Tumbleweed RPM 4.20 and Fedora RPM 6.1.
- Detached signatures verify with GPG; `SHA256SUMS` and `SHA256SUMS.sig`
  verify.

## Skips

- **arm64:** `SKIPPED`. Host is `x86_64`; no `qemu-aarch64`/`qemu-arm64` in
  `/proc/sys/fs/binfmt_misc`; `podman run --platform linux/arm64
  alpine:latest uname -m` fails with `exec container process /bin/uname: Exec
  format error`. No arm64-tested claim is made; native artifacts are `noarch`.
- **SELinux enforcing / COSMIC Wayland:** documented skips requiring real
  Rocky/RHEL and Pop!_OS VMs. Ubuntu-proxy rows and Xvfb smoke ran instead.

## CP4 note

Do not tag, push, or publish until CP4 review approves the artifact list and
release notes.
