# Windows Stage 1 candidate (R01-R02)

R01 adds an explicit-target PowerShell and CMD rollback, protected-file
recovery and rescue branches. R02 adds the Python watchdog and reproducible
Stage 1 verification package. The candidate also covers Windows Sidecar
process ownership, file locking and shared Sidecar lifecycle tests.

This candidate integrates the stage changes with the current repository
layout. Its package records the source commit in `BUILD-METADATA.json`.
The builder requires `--source-commit` to resolve to the checked-out `HEAD`
so a package cannot record the SHA of a different checkout.
The builder reads payload files from the resolved Git commit and normalizes
Windows script line endings for the verifier.
The draft PR stage card will record the candidate, package and Windows report
hashes, together with Windows Runner, macOS regression, independent acceptance
and user acceptance status. Earlier evidence applies to its original source
commit.

The scope of this stage is rollback, repository and watchdog gates, and
Sidecar regressions. Native Windows desktop, WASAPI hardware, application ACLs
and installation are scheduled in the later R01-R17 stages.

The shared soak again showed a false failure from the Windows CPU timer's
15.625 ms steps. The Windows test records five independent sessions with a
high-resolution elapsed clock and checks the median of the five tail/head
ratios against 1.2. Each session still covers 2,000 sentences and checks
card history and retained memory. macOS uses the same repeated sessions with
CPU time and the same performance threshold.

The Windows gate tests watchdog output on non-UTF-8 parent locales. It
checks that both launch paths preserve the child exit code, Unicode failure
signatures and invalid output bytes.
 On a clean Windows checkout of the accepted
baseline commit, run `python scripts/capture_baseline.py <stable-ref>` with
that checkout's configured workflow commands. Then run the watchdog against
its candidate with the captured local evidence. The Windows watchdog rejects
baselines captured on another platform. The evidence stays in the checkout's
ignored `.agents/baseline` directory.

On Windows, pytest reports six native macOS bootstrap fixtures as
deselected. They exercise POSIX file modes, Bash runtime and the macOS venv
layout. The macOS run keeps all six fixtures, and shared bootstrap tests
run on both platforms. The watchdog diff scan still checks all added test
lines.

Windows stage pull requests and manual CI runs execute the macOS regression
on a macOS 15 ARM64 runner and check its architecture before testing.
Enable `windows_package` on the manual entry when running
the separate NSIS and portable package checks scheduled in later stages.

See the [staged verification workflow](../../workflows/WINDOWS_STAGE_VALIDATION_WORKFLOW.md)
and [backend audit](../../WINDOWS_BACKEND_AUDIT.md).
