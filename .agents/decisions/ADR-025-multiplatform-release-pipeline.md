# ADR-025: Multi-platform repository and seven-stage Windows integration

- **Status**: Accepted; amended on 2026-12-04
- **Date**: 2026-12-03
- **Decision owner**: user-authorized multi-platform release setup
- **Baseline reference**: `v2.0-r18.1-ready` (internal version `0.2.1`)
- **Related**: `ADR-001`, `ADR-004`, `ADR-016`, `ADR-017`, `ADR-022`,
  `ADR-023`, `ADR-024`, `ADR-026`, `ADR-027`

## Background

The accepted macOS release is preserved at `v2.0-r18.1-ready`. Windows has not
started from the active repository. The accepted Windows plan is the supplied
`R01`-`R17` set grouped into seven stages, not the retired W1-W6 sequence.

One public repository must own the source, tests, documentation, CI, and final
multi-platform Release. A stage must leave the repository clean and buildable
before the next stage begins.

## Decision

1. **Repository role**
   - The public `harry-translate-v2` repository is the single development,
     pull-request, CI, and Release home for macOS and Windows.
   - Private or historical repositories may be retained as read-only archives.
     Their old Windows branches are not sync sources, reference implementations,
     or release bases.
   - New public commits must not contain private history, private checkpoint
     tags, unpublished hashes, secrets, local configuration, or personal paths.

2. **Branch, commit, and tag model**
   - `main` is release-ready.
   - Execute the Windows work in seven serial stages:
     - Stage 1: `R01`-`R02`
     - Stage 2: `R03`-`R05`
     - Stage 3: `R06`-`R07`
     - Stage 4: `R08`-`R09`
     - Stage 5: `R10`-`R12`
     - Stage 6: `R13`-`R15`
     - Stage 7: `R16`-`R17`
   - Use disposable local stage branches. Keep atomic commits per round or
     logical change. Do not use W1-W6 branch names or tags.
   - `ADR-027` permits a documented draft candidate upload before physical
     Windows acceptance. That upload is validation infrastructure, not the
     final accepted integration point.
   - Merge or push a stage only once, after the full stage gate and user
     confirmation pass. The final accepted integration is performed once after
     Windows verification and independent acceptance. A failed candidate is
     superseded by a new recorded generation; historical tags are never moved.
   - Preserve all accepted macOS tags as immutable.

3. **Artifacts and Release**
   - CI may build per-stage diagnostic artifacts for verification, but stage
     artifacts are not user Releases.
   - The final `v2.0-dual-platform-ready` Release contains:
     - the accepted macOS R18.1 DMG, unless Mac source changes require a new
       build and fresh acceptance;
     - the Windows NSIS installer;
     - the Windows portable ZIP;
     - per-asset `.sha256`, `SHA256SUMS.txt`, and `BUILD-METADATA.json`.
   - Binaries are Release assets, never Git content.

4. **Gates**
   - Every stage runs the applicable automated tests, package checks, public
     sanitization, Markdown checks, and Mac no-regression suite.
   - Windows CI proves compilation, contract tests, PyInstaller sidecar
     creation, packaging, and no-audio lifecycle only. It does not prove
     Win10/11 WebView2, Win32 focus or DPI behavior, WASAPI hardware capture,
     installer/uninstall behavior, or SmartScreen cold start.
   - Those items require a Windows physical-host acceptance record.
   - A macOS pass never substitutes for a Windows-host pass.

5. **Public sanitization**
   - The version-sync owner performs the one allowed stage push only after the
     development task reports a passed gate with concrete commands and results.
   - Before pushing, scan staged, tracked, and new content for secrets,
     `.env*`, credentials, local settings, logs, exports, build output,
     personal paths, and private hosts without printing secret values.
   - Preserve the sanitized `ADR-023`, `docs/RELEASE_REPORT_R18.1.md`, and
     overlay-resize fix record.

## Consequences

- The active roadmap has seven stages and seventeen round documents.
- Every stage ends with one reviewable integration point instead of per-round
  release-tag churn.
- The final Release offers Mac and Windows installers from one public home.
- macOS signing remains ad-hoc/notarization-pending; Windows remains unsigned
  unless a credential-backed build is separately supplied and accepted.

## Verification

- Stage plans map to all seventeen rounds without gaps or overlap.
- The repository contains no active W1-W6 release-tag policy.
- Each stage records gate commands, results, changed files, known limits, Mac
  regression evidence, and the single push authorization.

## Transitional note

`docs/MULTIPLATFORM_RELEASE.md` and `docs/releases/windows/W1.md` through
`W6.md` are outside this ADR's allowed edit scope and may still contain stale
W-era wording. Until a separately authorized release-document cleanup replaces
them, they are non-authoritative. This ADR, `ADR-024`, and the supplied
`R01`-`R17` set control planning and execution.
