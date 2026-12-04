# Release Records

## Current State

- Accepted macOS release: `v2.0-r18.1-ready`, application version `0.2.1`.
- Windows: implementation and acceptance are governed only by R01-R17 in seven
  stages. No Windows release is declared by this repository index.
- Final dual-platform release: not created; it is gated on all seven stages,
  Windows 10/11 x64 device verification and explicit user acceptance.

## Stage Reports

| Stage | Rounds | Report | State |
| --- | --- | --- | --- |
| 1 | R01-R02 | Separate candidate branch; report is not in this `main` snapshot | Candidate state must be verified from its current branch report before integration |
| 2 | R03-R05 | Created at stage closeout | Not started |
| 3 | R06-R07 | Created at stage closeout | Not started |
| 4 | R08-R09 | Created at stage closeout | Not started |
| 5 | R10-R12 | Created at stage closeout | Not started |
| 6 | R13-R15 | Created at stage closeout | Not started |
| 7 | R16-R17 | Created at stage closeout | Not started |

Stage reports must distinguish implemented, automatically verified,
physical-device verified, user accepted and deferred states. A candidate branch,
CI result or validation package is not a release or acceptance.

## Historical Archive

`archive/windows-w1-w6/` contains retired W1-W6 planning drafts and an old
dual-platform release template. They are retained for provenance only. Do not
use their scope, order, branch names, tags or validation claims as current
instructions. The final release notes must be authored from current evidence
after stage 7; the archived template is not a source.
