# Distro Test Matrix

Local container validation for Package Purger. Runs on the maintainer host;
there is no CI (decision D4). Row data lives in `tests/matrix.tsv`.

## Commands

```bash
./scripts/test-all.sh --fast                     # host checks
./scripts/test-all.sh --distro --jobs 3          # container matrix
./scripts/test-all.sh --only arch,fedora --jobs 3 # subset
./scripts/test-all.sh --full                     # fast + smoke + matrix + artifacts
bash scripts/install-git-hooks.sh                # pre-commit/pre-push hooks
bash scripts/install-git-hooks.sh --timer        # nightly systemd user timer
```

- Logs: `dist/test-runs/<UTC timestamp>/logs/<check>.log`
- Summary: `dist/test-runs/<UTC timestamp>/summary.txt` (one
  `PASS`/`FAIL`/`SKIPPED` line per check; survives failed runs)
- Distro details: `dist/test-runs/<UTC timestamp>/distro/logs/<id>.log` and
  `dist/test-runs/<UTC timestamp>/distro/distro-summary.txt`
- Exit code is `0` only when every required check passes. Any `FAIL` or any
  `SKIPPED` Tier `T1` row makes `test-all.sh --distro` nonzero.

## Harness safety

- Rootless Podman, `--rm`, `--userns=keep-id --user 0:0`, `timeout`
  (default `CONTAINER_TIMEOUT=1800` seconds).
- Repository mounted read-only at `/src`; each row gets its own writable
  work dir under the run dir. The repo is copied inside the container before
  tests run.
- No host package manager is invoked. The destructive dummy-package purge runs
  inside a disposable container with `--rm`; host package managers are never
  called.
- Missing Podman, missing/unpullable image, or missing artifact records
  `SKIPPED` with the reason. A skip is never reported as `PASS`.

## Matrix

Required rows are Tier `T1`. `T1e` and `T2` rows are optional evidence rows;
skips there are allowed but must be recorded.

| ID | Image | Kind | Tier | Required | Notes |
| --- | --- | --- | --- | --- | --- |
| `arch` | `archlinux:latest` | arch | T1 | yes | pacman -U; artifact install, GUI Xvfb smoke, CLI help, dummy purge |
| `debian-stable` | `debian:stable` | debian | T1 | yes | apt install ./deb; artifact install, GUI smoke, CLI, dummy purge |
| `ubuntu-24.04` | `ubuntu:24.04` | debian | T1 | yes | apt install ./deb; artifact install, GUI smoke, CLI, dummy purge |
| `fedora-latest` | `fedora:latest` | fedora | T1 | yes | dnf install ./rpm; artifact install, GUI smoke, CLI, dummy purge |
| `opensuse-tumbleweed` | `opensuse/tumbleweed:latest` | suse | T1 | yes | zypper install ./rpm; artifact install, GUI smoke, CLI, dummy purge (repo `hello`; rpmbuild Lua ABI mismatch) |
| `alpine-latest` | `alpine:latest` | alpine | T1 | yes | apk add --allow-untrusted ./apk; gtk4.0/libadwaita/py3-gobject3 present; dummy purge via abuild v3 APK |
| `rocky-10` | `rockylinux:10` | fedora | T1e | no | RHEL 10 compatible stand-in; dnf install ./rpm; CLI; dummy purge; GUI smoke skipped (no Xvfb/Xorg in Rocky 10); SELinux enforcing is a documented skip |
| `rocky-9` | `rockylinux:9` | appimage | T1e | no | RHEL 9 compatible stand-in; AppImage smoke; CLI |
| `pop-24.04` | `ubuntu:24.04` | debian | T1e | no | Pop!_OS library proxy only (no official image); dummy purge; real VM needed for COSMIC/Wayland |
| `debian-12` | `debian:12` | appimage | T2 | no | AppImage smoke |
| `ubuntu-22.04` | `ubuntu:22.04` | appimage | T2 | no | AppImage smoke |
| `opensuse-leap-15.6` | `opensuse/leap:15.6` | appimage | T2 | no | AppImage smoke if image available |
| `pop-22.04` | `ubuntu:22.04` | appimage | T2 | no | Pop!_OS library proxy only; AppImage smoke |

Runtime floor for native packages: Python >= 3.10, GTK >= 4.10,
libadwaita >= 1.5, PyGObject, gobject-introspection.

## Runtime package names

Installed inside each container by `scripts/distro-test.sh`:

| Kind | Packages |
| --- | --- |
| `arch` | `python python-pytest gtk4 libadwaita python-gobject xorg-server-xvfb` |
| `debian` (Debian/Ubuntu) | `python3 python3-pytest python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 xvfb` |
| `fedora` | `python3 python3-pytest python3-gobject gtk4 libadwaita xorg-x11-server-Xvfb` |
| `suse` | `python313 python313-pytest python313-gobject python313-gobject-Gdk python313-gobject-cairo libgtk-4-1 libadwaita-1-0 typelib-1_0-Adw-1 typelib-1_0-Gtk-4_0 xorg-x11-server-Xvfb` |
| `alpine` | `python3 py3-pytest py3-gobject3 gtk4.0 libadwaita xvfb util-linux` |
| `appimage` rows | `xvfb` + host EGL/GBM display libs + best-effort FUSE libs; no GTK/PyGObject runtime installed |

Alpine evidence: `alpine:latest` ships `gtk4.0` 4.22.4, `libadwaita` 1.9.2,
`py3-gobject3` 3.56.3; the GTK package name is `gtk4.0`, not `gtk4`.

## Staged checks

Execution order inside each container:

1. **Source test** (native kinds): copy repo to the container work dir, start
   `Xvfb :99`, run `python -m pytest -q -p no:cacheprovider` as the uid 1000
   `--userns=keep-id` user with `HOME` under the run work dir (no container
   root test run; covers distro Python versions). If the image has no Xvfb
   (Rocky/RHEL 10), GUI test modules are excluded and the GUI launch smoke is
   skipped with an explicit reason.
2. **Destructive dummy-package purge** (all native rows): install one harmless
   dummy package per distro, create leftover files under `/opt/$PKG` and
   `/work/home/.config/$PKG`, run `python -m package_purger remove $PKG --yes
   --no-snapshot`, verify the package and leftovers are gone, list trash, and
   restore both paths. Fedora builds an RPM with `rpmbuild`; Debian/Ubuntu a
   `.deb` with `dpkg-deb`; Arch a `.pkg.tar.zst`; Alpine an APK with `abuild`
   (apk-tools 3 rejects a hand-built v2 archive); openSUSE Tumbleweed installs
   the repository `hello` package because its `rpm-build` hits a Lua ABI
   mismatch (`rpm` needs Lua 5.4, `librpmbuild` links Lua 5.5). The test runs
   in the disposable container only and discards it afterward.
3. **Artifact install + smoke** (`--full`, or `--artifacts`): locate the built
   artifact for the row kind (newest `dist/release/v*` unless
   `--artifact-dir` is set), import the release public key exported from the
   artifact's embedded/detached signature for Arch/RPM rows, install it with
   the native package manager, run `python3 -m package_purger --help` (native),
   and launch the GUI under Xvfb for 8 seconds. AppImage rows only run the
   AppImage with `APPIMAGE_EXTRACT_AND_RUN=1` under Xvfb. A missing artifact
   records `SKIPPED`.

## Honest limitations

- Pop!_OS has no official container image; `ubuntu:24.04` / `ubuntu:22.04`
  rows are library proxies only. COSMIC/Wayland behavior needs a real VM.
- `opensuse/leap:15.6` and `rockylinux:*` rows run only when the image is
  available; otherwise they record `SKIPPED` with the pull reason.
- Rocky/RHEL 10 repositories ship neither `Xvfb` nor any other X/Wayland
  server, and no `python3-pytest`. The row installs pytest with pip and runs
  the non-GUI source modules (299 passed, 1 skipped on Python 3.12) plus the
  dummy purge; GUI smoke is skipped with an explicit reason. The `rocky-10` row
  is RHEL-compatible evidence, not a real SELinux-enforcing VM.
- arm64 rows are not part of this script; `ready-to-ship.sh` handles opt-in
  `ARM_TEST=1` and records skips when no aarch64 runner or qemu binfmt exists.
- SELinux (enforcing) and COSMIC/Wayland GUI smoke (XD-10) are documented
  skips for 1.0.2: they need a real Rocky/RHEL VM with SELinux enforcing and a
  real Pop!_OS/COSMIC or other Wayland session. Xvfb X11 smoke runs instead;
  no container can substitute for those sessions.
- Alpine keeps no removed-package history by default (XD-5). Leftover
  detection for removed packages therefore returns empty unless the operator
  writes `/var/log/apk.log`; orphan detection still uses
  `apk list --orphaned`.
- AppImage rows run on the built `1.0.2` artifact and PASS on `rocky-9`,
  `debian-12`, `ubuntu-22.04`, `opensuse-leap-15.6`, and `pop-22.04`; a missing
  artifact still records `SKIPPED` with the reason.
- Debian 12 and Ubuntu 22.04 ship GTK/libadwaita below the native GUI floor:
  Debian 12 has Python 3.11.2 with GTK 4.8.3 and libadwaita 1.2.2; Ubuntu
  22.04 has Python 3.10.12 with GTK 4.6.9 and libadwaita 1.1.7. Their source
  runs prove Python 3.10/3.11 compatibility for non-GUI logic and skip GUI-only
  tests with an explicit runtime-floor reason; they do not prove native GUI
  support. The AppImage is their supported GUI path.

## Recorded cross-distro evidence (1.0.2)

- WS-5 fixtures (`tests/test_ws5_fixtures.py`): 18 os-release rows covering
  Arch, Debian, Ubuntu, Fedora, Tumbleweed, Leap, Alpine, RHEL, Rocky, Alma,
  Pop!_OS, Mint, Kali, Raspbian, Nobara, Bazzite, CachyOS, and Manjaro;
  apt/dpkg, dnf4/dnf5 (including NEVRA normalization), zypper table and
  history, apk, and rpm output; localized `de_DE` apt output proves child
  commands run with `LC_ALL=C` / `LANG=C`.
- Python 3.10/3.11 compatibility: source suite in `debian:12` (Python 3.11.2,
  GTK 4.8.3, libadwaita 1.2.2) and `ubuntu:22.04` (Python 3.10.12, GTK 4.6.9,
  libadwaita 1.1.7) each reported **435 passed, 260 skipped**. The skips are
  259 GUI tests (runtime below native floor) plus `RELEASE_TAG` in
  `test_version_consistency.py`; no non-GUI logic failed. The runtime guard
  now lives in `package_purger.runtime_guard`, so tests can check the floor
  without importing the GUI package.
- Official matrix run (2026-12-18,
  `dist/test-runs/20261218T181438Z-ws5-official/distro/distro-summary.txt`):
  all six T1 rows PASS with dummy purge (`694 passed, 1 skipped` each),
  `rocky-10` PASS (`299 passed, 1 skipped`, non-GUI subset), `pop-24.04` PASS
  (`694 passed, 1 skipped`), and the four AppImage rows
  `SKIPPED: AppImage artifact not built` until Phase 6.
- CP3 matrix rerun (2026-12-19,
  `dist/test-runs/20261219T173752Z/summary.txt`): same result on the reviewed
  tree; six T1 rows and `rocky-10`/`pop-24.04` PASS with dummy purge, four
  AppImage rows `SKIPPED: AppImage artifact not built` until Phase 6.
- Automated destructive dummy-package purge (`scripts/distro-dummy-test.sh`):
  each native row installs a harmless package, creates `/opt/$PKG` and
  `/work/home/.config/$PKG` leftovers, runs `remove --yes --no-snapshot`,
  verifies removal, lists trash, and restores both entries. Alpine builds an
  `abuild` v3 APK; openSUSE Tumbleweed uses repository `hello` because its
  `rpm-build` has a Lua 4/5 ABI mismatch.
- XD-4 dnf5: `fedora:latest` (`dnf` 5.4.6.0) reads `/var/log/dnf5.log`;
  `dnf5 repoquery --unneeded` and `dnf5 autoremove --assumeno` both run.
  In-container code check returned `pm: dnf`, `removed: []`, `orphans: []`.
- XD-5 Alpine: `alpine:latest` has no `/var/log/apk*`; `apk audit` compares the
  package database to the filesystem, not removed-package history. In-container
  code check returned `pm: apk`, `removed: []`, `orphans: []`.
- XD-8 runtime guard: `ubuntu:22.04` (GTK 4.6.9, libadwaita 1.1.7) was rejected
  with `Required: GTK 4.10+ and libadwaita 1.5+.` and the AppImage pointer;
  no traceback.
- Phase 6/7 clean artifact build + signing (2026-12-19, commit `ce93054`):
  `./scripts/ready-to-ship.sh 1.0.2 --yes` completed one signed run (rc=0, 11
  built, 7 native-signed, 0 skipped); `SHA256SUMS` covers 10 files and
  `SHA256SUMS.sig` plus all detached `.sig` sidecars verify. RPMs carry v6 plus
  legacy v4 OpenPGP signatures; `rpmkeys --checksig` reports `digests signatures
  OK` in `opensuse/tumbleweed:latest` (RPM 4.20) and `fedora:latest` (RPM 6.1).
  Existing output dirs now require interactive overwrite confirmation; non-TTY
  refuses overwrite and `n` aborts without deleting.
- Phase 6 AppImage audit: `unsquashfs -o <--appimage-offset>` found 2484
  entries; present `AppRun`, `com.packagepurger.Gui.desktop`, metainfo, icons,
  Python 3.14, `package_purger/__init__.py`, `package_purger/gui/__init__.py`,
  GTK/libadwaita, `libfribidi.so.0`, `libharfbuzz.so.0`, `libfontconfig.so.1`,
  `libfreetype.so.6`, `libstdc++.so.6`, and `libgcc_s.so.1`.
- Phase 7 final full gate on signed artifacts (2026-12-19,
  `dist/test-runs/20261219T193025Z/summary.txt`): **22 checks, 0 failed**;
  host pytest `694 passed, 1 skipped`, all six T1 rows PASS, `rocky-10`,
  `rocky-9`, `pop-24.04`, `debian-12`, `ubuntu-22.04`,
  `opensuse-leap-15.6`, and `pop-22.04` PASS.
- arm64 (2026-12-19): `SKIPPED`. Host is `x86_64`; no `qemu-aarch64` or
  `qemu-arm64` in `/proc/sys/fs/binfmt_misc`; `podman run --platform
  linux/arm64 alpine:latest uname -m` fails with `exec container process
  /bin/uname: Exec format error`. Native artifacts are `noarch`; no arm64
  runtime claim is made.

## Result semantics

- `PASS`: container exited 0 and all requested checks completed.
- `FAIL`: container exited nonzero or timed out; log path is in the summary.
- `SKIPPED`: missing tool/image/artifact; Tier `T1` skips make the run fail.
