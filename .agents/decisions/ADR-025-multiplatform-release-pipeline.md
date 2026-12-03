# ADR-025: Multi-platform public repository and per-round Windows releases

- **Status**: Accepted
- **Date**: 2026-12-03
- **Decision owner**: user-authorized multi-platform release setup
- **Baseline reference**: `v2.0-r18.1-ready` (internal version `0.2.1`)
- **Related**: `ADR-001`, `ADR-004`, `ADR-016`, `ADR-017`, `ADR-022`, `ADR-023`, `ADR-024`

## Background

The accepted macOS release lives in the public repository
`harry-translate-v2-mac`, while `harry-translate-v2` is the private development
repository. The Windows W1-W6 plan requires the same source tree, one public
release home, and a reviewable artifact for every round. The previous process
built packages locally and uploaded them by hand, with no CI and no per-round
downloadable checkpoint.

The public repository is now the primary development and release repository.
Its history is already sanitized; new commits must not add private development
history, private checkpoint tags, private commit hashes or personal paths. The
old private repository remains an archive and holds the static parity candidate
for reference.

## Decision

1. **Repository roles**
   - `harry-translate-v2` is the primary development, pull-request and release
     repository for both platforms. All daily branches, CI and Releases live
     here.
   - `harry-translate-v2-dev` is an archive/reference repository. It holds the
     old private history and the `windows/static-parity-candidate` branch; it is
     not a daily sync target.
   - Do not push private history, private branches or local tags to the public
     repository. New public commits must remain sanitized.

2. **Branch and tag model**
   - `main` is release-ready. Each W round uses a `windows/wN` branch from the
     latest `main` and a pull request; merge W1-W6 in order so each round starts
     from the updated `main`.
   - Historical macOS tags remain immutable.
   - New tags: `win-w1-ok` ... `win-w6-ok`, and the final
     `v2.0-dual-platform-ready`. The accepted `v2.0-r18.1-ready` remains the
     clean W1 starting point. The static parity candidate is preserved on the
     private `windows/static-parity-candidate` branch for reference only. A
     failed tagged build is superseded by a new tag such as `win-w1-ok-r2`;
     tags are never moved.

3. **Release assets**
   - GitHub Actions builds Windows NSIS and portable ZIP packages on
     `windows-2022` for every `win-w*-ok` tag and for the final tag.
   - Each pre-release contains the installer, portable ZIP, per-asset
     `.sha256`, `SHA256SUMS.txt` and `BUILD-METADATA.json`.
   - The first dual-platform release reuses the accepted macOS R18.1 DMG so the
     published Mac binary remains the artifact that was manually accepted. If
     macOS source changes, a new DMG must be built and re-accepted.
   - Binaries are never committed to Git. They are Release assets only.

4. **CI gates**
   - `ci.yml` runs frontend checks and hygiene on every pull request. The
     Windows-specific Python/Rust suite and the Windows package job run only for
     `windows/**` branches and pull requests; the package job also runs for
     release tags.
   - The macOS Python/Rust job is manual because GitHub-hosted macOS runners are
     currently cancelled before assignment for this account. Mac 0-regression
     gates run locally on Apple Silicon before every W round.
   - `release.yml` is tag-driven and also supports a manual dry run.
   - Windows CI proves compilation, unit/contract tests, PyInstaller sidecar
     creation, NSIS/portable packaging and the no-audio lifecycle smoke. It does
     not prove Windows 10/11 WebView2/Win32 GUI, WASAPI hardware capture,
     install/uninstall behavior or SmartScreen cold start; those remain manual
     Windows-host acceptance items.

5. **Public sanitization**
   - Public commits are direct pull-request merges. The sanitized versions of
     `ADR-023`, `docs/RELEASE_REPORT_R18.1.md` and
     `docs/fixes/ISSUE-OVERLAY-RESIZE.md` are preserved.
   - New commits must not introduce private development commit hashes, private
     checkpoint tags, personal home paths or workspace hosts.
   - `scripts/release/check_public_sanitization.py` scans added diff lines in CI.

## Consequences

- One public repository is the primary home for both platforms; the old private
  history remains in the archive repository.
- Every W1-W6 round has a reproducible, downloadable checkpoint and a
  four-column delivery report.
- The final `v2.0-dual-platform-ready` release contains the accepted Mac DMG and
  the Windows installer/portable package in one place.
- macOS keeps its existing ad-hoc signing and notarization boundary; Windows
  packages remain unsigned by default. SmartScreen and Gatekeeper caveats stay
  documented.
- The Windows runner is a Windows Server environment, not a Win10/11 desktop.
  The honest verification boundary remains part of every release note.
