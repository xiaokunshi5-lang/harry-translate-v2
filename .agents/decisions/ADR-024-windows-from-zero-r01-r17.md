# ADR-024: Windows from-zero parity through R01-R17

- **Status**: Accepted planning baseline; Windows implementation not started
- **Date**: 2026-12-04
- **Decision owner**: user
- **Mac reference baseline**: `v2.0-r18.1-ready` / internal version `0.2.1`
- **Related**: `ADR-001`, `ADR-004`, `ADR-016`, `ADR-017`, `ADR-023`, `ADR-025`, `ADR-026`

## Background

The macOS application is complete and has passed its accepted release gates.
The Windows application has not started from the current active repository.
Earlier W1-W6 material, old Windows branches, and old Windows reports do not
describe the accepted present state and are not an execution spine.

The user supplied seventeen round documents grouped into seven stages. Those
documents are the sole Windows program definition. The Windows specialist
document remains useful because it records Win32, DPI, WASAPI, file-locking,
font, NSIS, and portable-package differences, but it does not define a second
order of execution.

## Decision

1. Preserve the accepted macOS behavior, release evidence, install state, and
   historical tags. Do not use Windows work as a reason to change accepted Mac
   semantics.
2. Build Windows from zero through `R01`-`R17`, grouped into seven serial
   stages. Do not substitute W1-W6, old branches, or old delivery reports.
3. Use one source tree for both platforms. Reuse platform-neutral frontend and
   Python behavior; isolate Windows-only differences under explicit platform
   guards and thin native wrappers.
4. Match the accepted macOS interface, information architecture, Design
   Tokens, typography, component states, window routes, copy, interactions,
   and user-perceived behavior. Only the bounded OS exceptions documented in
   the cross-platform specification may differ.
5. Keep atomic local commits per round or logical change. A stage may be
   pushed only once after its complete gate, Mac no-regression check, public
   sanitization, and user confirmation pass.
6. Treat the current absence of Windows files as expected. Existing Mac-only
   tests are not evidence that Windows is out of scope; the authorized round
   that introduces each Windows surface must evolve those tests in the same
   change.
7. Do not claim Windows delivery from static inspection, mocks, or CI alone.
   Win10/11 WebView2, Win32 focus and DPI behavior, WASAPI capture, installer,
   portable package, uninstall, and SmartScreen cold start require a Windows
   physical-host acceptance.
8. Keep these boundaries deferred until separately authorized:
   user-facing MD/SRT/JSON download/open, native per-application WASAPI
   Process Loopback, and commercial Authenticode signing.

## Consequences

- Planning documents must distinguish the accepted Mac state from the planned
  Windows target state.
- The Windows branch and release policy follows `ADR-025`, not W-era tags.
- Every stage starts from the latest accepted `main` and leaves the repository
  clean, buildable, testable, and conflict-minimized.
- The final release remains a single public repository that offers Mac and
  Windows installers from the same Release.

## Verification

- All seventeen round documents are present and ordered into seven stages.
- The start prompt, cross-platform specification, and Windows specialist
  reference point to the same R01-R17 spine.
- No required document presents W1-W6 as the active roadmap or Windows as
  already delivered.
- Each stage records concrete commands, results, changed files, known limits,
  and the single permitted push.
