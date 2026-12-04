# ADR-027: Windows stage candidates and verified final integration

- **Status**: Accepted by latest user instruction
- **Date**: 2026-12-04
- **Decision owner**: user
- **Related**: `ADR-024`, `ADR-025`, `ADR-026`
- **Operational detail**:
  `docs/workflows/WINDOWS_STAGE_VALIDATION_WORKFLOW.md`

## Background

The user requires a Windows verifier to inspect a stage on a physical Windows
host. The verifier needs a reproducible branch, validation artifact and draft
pull request before final manual acceptance. The earlier `ADR-025` wording can
be read as forbidding any remote upload until the entire stage gate has passed,
which creates a circular dependency when the Windows-host evidence is part of
that gate.

## Decision

1. A Windows stage candidate may be uploaded to a disposable
   `windows/stage-*` branch and draft pull request before physical Windows
   acceptance. This candidate upload is not a user Release, final integration
   or acceptance decision.
2. Candidate upload requires Mac gates, applicable Windows Runner checks,
   documentation synchronization, public sanitization, exact commit metadata
   and a validation artifact with SHA-256.
3. Final integration to `main` remains a separate, single accepted integration
   point. It requires the Windows verifier report, independent acceptance, no
   S0/S1 defect, documentation parity and explicit user acceptance.
4. A failed candidate may receive corrective commits needed to close S0/S1
   defects in the same stage. Every changed source commit creates a new
   generation with a new artifact hash; force-push is forbidden.
5. The previous generation is immediately marked superseded when the source or
   artifact changes. Old PASS reports, hashes and artifacts cannot be reused.
6. The implementation owner and version-sync owner use a documented single
   writer lock. Only one may modify the Git worktree at a time.
7. No stage tag is created. Historical tags remain immutable. No stage is
   published as a user Release.

## Consequences

- Windows manual evidence can be collected before final integration without
  weakening the accepted final gate.
- Candidate uploads and candidate fix generations are auditable but are not
  represented as completed Windows delivery.
- The next stage starts only from the latest accepted `main`, after the current
  stage merge is complete and the worktree is clean.

## Verification

- The stage card records source commit, documentation commit, artifact commit,
  artifact SHA-256 and report SHA-256.
- The final merge commit is traceable to the accepted Windows report and
  independent acceptance record.
- No candidate tag or Release exists.
- Validation reports never enter Git history.
