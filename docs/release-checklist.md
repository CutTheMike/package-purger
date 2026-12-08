# Release checklist

Use this checklist for each release. It references the scripts in `scripts/`.

1. Bump version: `scripts/set-version.sh X.Y.Z` (updates `pyproject.toml`,
   `package_purger/__init__.py` metadata fallback, docs, and the README badge).
2. Run the full test suite: `python3 -m unittest discover -s tests -q` and
   `python3 -m compileall package_purger`.
3. Build artifacts: `scripts/build-appimage.sh` and the packaging scripts under
   `packaging/` (see `packaging/README.md`).
4. Smoke-test the built artifacts (`--help`, `--version`, GUI launch) per
   `docs/getting-started.md`.
5. Tag the release: `git tag -a vX.Y.Z -m "vX.Y.Z"` and push with the artifacts.
6. Sign the release: `scripts/sign-release.sh` (GPG/ssh signing of release
   artifacts); publish checksums with `scripts/sha256sums.sh`.
7. Update `CHANGELOG.md` and `docs/RELEASE-X.Y.Z.md` with the release notes.
8. Publish the release (GitHub Releases), noting in the release notes that it is
   a GUI-only artifact with CLI included in the module.
