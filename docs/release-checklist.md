# Release checklist

Use this checklist for each release. It references the scripts in `scripts/`.

1. Bump version: `scripts/set-version.sh X.Y.Z`.
   `set-version.sh` stamps `pyproject.toml`, `package_purger/__init__.py`,
   `packaging/`, and AppStream metadata; it does not update release prose,
   `CHANGELOG.md`, README, or tags. Strip a leading `v`; versions must match
   semver-like `X.Y.Z`. Update `CHANGELOG.md` and
   `docs/Release notes/RELEASE-X.Y.Z.md` before running it. For AppStream, the script takes the release date from
   the matching `## [X.Y.Z] - YYYY-MM-DD` heading in `CHANGELOG.md` (or
   `RELEASE_DATE=YYYY-MM-DD`), takes the short release description from
   `RELEASE_DESCRIPTION`, and validates the XML; verify the top
   `<release>` in `package_purger/data/com.packagepurger.Gui.metainfo.xml`
   matches `CHANGELOG.md` and has a non-empty `<description>`.
2. Refresh and validate locale catalogs before testing:
   `bash scripts/update-pot.sh` (or verify with
   `bash scripts/update-pot.sh --check`), update `po/en.po` headers, and run
   `bash scripts/compile-locales.sh`. Run `python3 scripts/check_locale_catalogs.py`
   (GUI-only catalog check, headers/plurals, compiled `.mo` freshness) and the
   i18n string lint used by the test suite. Commit the refreshed
   `po/package-purger.pot`, all `po/*.po` catalogs, and the compiled `.mo`
   catalogs for en, de, fr, pt, pt_BR, ru, and zh_CN.
3. Run the full test suite: `python3 -m pytest`, then
   `python3 -m compileall package_purger`. With version X.Y.Z, verify
   `RELEASE_TAG=vX.Y.Z python3 -m pytest tests/test_version_consistency.py`
   and `python3 -m pytest tests/test_packaging_metadata.py`.
   The consistency test checks `RELEASE_TAG` first; v-prefixed
   `GITHUB_REF_NAME` is accepted when `RELEASE_TAG` is unset. The release-tag
   check checks tag vs `pyproject.toml`; companion checks verify `__version__`
   and installed metadata when present.
4. Build artifacts: `scripts/ready-to-ship.sh` for release packages, or
   `scripts/build-appimage.sh` + packaging scripts (see `packaging/README.md`).
   Build from a clean checkout and inspect generated artifacts. Run
   `python3 scripts/audit_artifacts.py <artifact-dir> --version X.Y.Z` and
   confirm all seven compiled `.mo` catalogs, `package_purger/mcp.py`, and the
   MCP entry point where expected (native `package-purger-mcp` console script,
   AppImage `--mcp` AppRun forwarder, source-zip `pyproject.toml` script) are
   present, update asset names match, and binary artifacts contain no tests,
   removed legacy protocol files, or build junk.
5. Smoke-test built artifacts (`--help`, `--version`, GUI launch) per
   `docs/getting-started.md`. `python3 -m package_purger` provides CLI; GUI is
   launched with `package-purger-gui`. Verify `python3 -m package_purger
   --version` prints X.Y.Z. Smoketest the stdio MCP server without a GUI:
   pipe `initialize` and `tools/list` JSON-RPC lines to `package-purger-mcp`
   (or `python3 -m package_purger.mcp`) and confirm valid JSON on stdout and
   logs only on stderr.
6. Tag `git tag -a vX.Y.Z -m "vX.Y.Z"`; push tag + artifacts. Re-run version
   consistency with `RELEASE_TAG=vX.Y.Z`.
7. Create checksums: `scripts/sha256sums.sh [artifact-dir]` (default `dist`).
   Input is all top-level release artifacts except `SHA256SUMS`, `SHA256SUMS.sig`,
   hidden files; output is `<artifact-dir>/SHA256SUMS`.
8. Sign checksums: `scripts/sign-release.sh [artifact-dir]`.
   `sign-release.sh` uses GPG detached armor; output `SHA256SUMS.sig`.
   Optional `GPG_KEY_ID`, `GPG_PASSPHRASE`, `GPG_PRIVATE_KEY`; private keys and
   passphrases are never committed. Do not use SSH signing with this script.
9. Verify locally in artifact directory: `sha256sum -c SHA256SUMS`, then
   `gpg --verify SHA256SUMS.sig SHA256SUMS`.
10. Publish GUI-only release + CLI-in-module artifacts; checksums `SHA256SUMS`,
    GPG signature `SHA256SUMS.sig`, release notes, tag.
