# Windows Stage 1 candidate (R01-R02)

R01 adds an explicit-target PowerShell and CMD rollback, protected-file
recovery and rescue branches. R02 adds the Python watchdog and reproducible
Stage 1 verification package. The candidate also covers Windows Sidecar
process ownership, file locking and shared Sidecar lifecycle tests.

This candidate integrates the stage changes with the current repository
layout. Its package records the source commit in `BUILD-METADATA.json`.
The draft PR stage card will record the candidate, package and Windows report
hashes, together with Windows Runner, macOS regression, independent acceptance
and user acceptance status. Earlier evidence applies to its original source
commit.

The scope of this stage is rollback, repository and watchdog gates, and
Sidecar regressions. Native Windows desktop, WASAPI hardware, application ACLs
and installation are scheduled in the later R01-R17 stages.

See the [staged verification workflow](../../workflows/WINDOWS_STAGE_VALIDATION_WORKFLOW.md)
and [backend audit](../../WINDOWS_BACKEND_AUDIT.md).
