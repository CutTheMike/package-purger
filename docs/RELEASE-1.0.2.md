# Package Purger v1.0.2 Release Notes

**Status:** released 2026-12-19; tag `v1.0.2`.
**Built from:** clean checkout at `ce93054`, version stamped to `1.0.2`, by
`./scripts/ready-to-ship.sh 1.0.2 --yes` in one signed run.
**Model:** GUI-only self-contained `package-purger-gui`, pure-Python, NOT
sandboxed, AppImage kind (Option B), no Flatpak, no CLI-only artifact; CLI in
module (`python3 -m package_purger`).
**Signing:** `SHA256SUMS` + `SHA256SUMS.sig`, native package signatures, and
detached sidecars; GPG fingerprint
`D573AAFE35E8FB9F8C8A204AF205ECAFAF030951`.
**Release:** https://github.com/CutTheMike/package-purger/releases/tag/v1.0.2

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
- Release builder detects existing output directories and asks before
  overwriting; newer abuild key/output paths are supported.

## Artifacts and SHA-256

| Artifact | SHA-256 |
| --- | --- |
| `package-purger-gui-1.0.2-1-any.pkg.tar.zst` | `f6de54a3a42ec5269da2c0c1788c6ec2e168abebbeb49d21bc6edf143d38eb12` |
| `package-purger-gui_1.0.2-1_all.deb` | `07684dd30b8e18b2b58173a4bb2c0edad8cfcff1b006ab98c743269582b18142` |
| `package-purger-gui_1.0.2-1_amd64.buildinfo` | `5c5ae4018b8d98d6b337c637d298f3b5829da0ced9d37653ed43f33916953224` |
| `package-purger-gui_1.0.2-1_amd64.changes` | `f733b4bcc572195e0af4d307c3aa1fe28679633d933799640f57cad9d5d507da` |
| `package-purger-gui-1.0.2-1.fedora.noarch.rpm` | `dc01674c1df9be3287918d23042cbeeb77d2b45759ea0138cc9e6ddc5f8bf77f` |
| `package-purger-gui-1.0.2-1.suse.noarch.rpm` | `360187e4c4cdb6576ff09ea3507f0668d0039641209853fb73ae4a1c665d4531` |
| `package-purger-gui-1.0.2-r0-noarch.apk` | `4645717b276c645940aebeccc249d0236aa5e5fd02f2cf435844b1acf748f555` |
| `package-purger-gui-1.0.2-source.zip` | `b3a80f46f3e9a33cf63959a794baa6ef74d6b82e0c536e4b72c002a1199d42fb` |
| `package-purger-gui-1.0.2-x86_64.AppImage` | `67ba28859e996f9f3c6d0eda9c2d54ce8cfc00cc661199ac0f87dca42674f7ac` |

Additional files: `RELEASE-NOTES.md`, `SHA256SUMS`, `SHA256SUMS.sig`,
`builder-6b26db10.rsa.pub`, and detached `.sig` sidecars for `.deb`,
`.buildinfo`, `.changes`, and `.pkg.tar.zst`.

## AppImage audit

Clean rebuild audit after `--appimage-offset` found 2484 entries. Present:
`AppRun`, `com.packagepurger.Gui.desktop`, AppStream metainfo, icons,
Python 3.14, `package_purger/__init__.py`, `package_purger/gui/__init__.py`,
GTK 4/libadwaita, `libfribidi.so.0`, `libharfbuzz.so.0`,
`libfontconfig.so.1`, `libfreetype.so.6`, `libstdc++.so.6`, `libgcc_s.so.1`.

## Verification

Final full gate on signed artifacts:
`dist/test-runs/20261219T193025Z/summary.txt` — **22 checks, 0 failed**.
Single-command signed build: `./scripts/ready-to-ship.sh 1.0.2 --yes` — rc=0,
11 built, 7 native-signed, 0 skipped.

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
