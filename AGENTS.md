# Project Agent Entry

## Current program boundary (2026-12-04)

- The accepted macOS application is complete at `v2.0-r18.1-ready`
  (internal version `0.2.1`). Preserve its accepted behavior, install state,
  evidence, and historical tags.
- The Mac-applicable requirements in R01-R17 were individually verified during
  Mac development and written back with "verified" status after each pass.
  Those Mac conclusions remain valid evidence; Windows work must not downgrade
  them to hypothetical requirements.
- Windows implementation starts from zero. The active repository may still
  contain only the accepted macOS implementation and Mac-only tests; do not
  describe Windows source, packages, or real-device checks as delivered.
- The only execution spine is the supplied `R01` through `R17` plan set,
  organized into seven stages. `Windows版专门改进计划文档.md` is a Windows
  technical-difference reference, not a second roadmap.
- Do not use old `W1` through `W6` delivery documents, old Windows branches,
  or old Windows reports as planning input. They do not define order, scope,
  tags, releases, or acceptance.
- The final repository must support both macOS and Windows releases from one
  source tree. Windows must match the accepted macOS UI, information
  architecture, interactions, state semantics, copy, and user experience,
  except for the documented OS-level differences.

## Document precedence

Use this order when instructions appear to conflict:

1. the user's latest explicit instruction;
2. this file and `.agents/PROJECT_CONTRACT.md`;
3. accepted ADRs, especially `ADR-024`, `ADR-025`, `ADR-026`, and `ADR-027`;
4. the integrated R01-R17 master plan;
5. the current R01-R17 round document;
6. the cross-platform consistency specification;
7. the Windows specialist document only for platform-specific technical
   differences.

Before changing code, read:

1. `.agents/PROJECT_CONTRACT.md`
2. `.agents/decisions/ADR-024-windows-from-zero-r01-r17.md`
3. `.agents/decisions/ADR-025-multiplatform-release-pipeline.md`
4. `.agents/decisions/ADR-026-subagent-model-routing.md`
5. `.agents/decisions/ADR-027-windows-stage-candidate-validation.md`
6. `.agents/decisions/ADR-008-r095-single-window-wire-budget.md`
7. `.agents/decisions/ADR-009-r10-r12-phase4-closeout.md`
8. `docs/RELEASE_REPORT_R18.1.md` and `docs/RELEASE_REPORT_v2.0.md`
9. the supplied integrated R01-R17 plan, the current round document, the
   cross-platform consistency specification, and the Windows specialist
   reference
10. the current handoff or fix record only when it is supplied in the task
   context

## Mandatory subagent model routing

For Windows R01-R17 and seven-stage work, every delegated prompt must name the
assigned role, model, reasoning effort, write scope, and whether edits are
allowed.

| Role | Model | Reasoning effort |
| :--- | :--- | :--- |
| review, judgment, architecture guidance, root-cause adjudication | `cn:kimi-k3.1-pro` | `xhigh` |
| independent acceptance | `cn:deepseek-v4.1-flash` | `xhigh` |
| adversarial QA | `cn:deepseek-v4.1-flash` | `xhigh` |
| code construction, normal implementation, long-horizon execution, cross-module integration, scripts, tests | `cn:deepseek-v4.1-flash` | `xhigh` |
| simple web research, source lookup, factual cross-checks | `hy4flash-free` | `xhigh` |

Do not silently downgrade a model or effort tier. If a requested model or
effort is unavailable, disclose the limitation before using a fallback.
Subagents must not read secrets, push, create or move tags, or publish
releases. The main agent owns integration and final evidence.
Independent acceptance must still run in a fresh read-only context and rely on
its own evidence, even when it uses the same model family as implementation.
Adversarial QA may edit only its assigned tests or QA tooling, never production
code.

## Stage integration

Keep atomic local commits per round or logical change. The implementation
agent may prepare a stage candidate on a disposable local branch, but the
dedicated version-sync owner may upload a documented draft candidate before
physical Windows acceptance, as authorized by `ADR-027`. Candidate upload is
not final integration. Merge to `main` remains one accepted integration point
after automatic gates, Windows verifier evidence, independent acceptance,
documentation parity, public sanitization and explicit user acceptance. Never
force-push or move historical tags.

Phase 5 (R13-R15), R15.5, R15.5S and R15.6 were confirmed passed by the user
on 2026-11-23. R16 is explicitly authorized and its automated candidate has
passed the target, full-regression and package checks. Manual review confirmed
that the MD/SRT/JSON user-facing download/open path is not available yet; the
user chose to defer that work while retaining the backend foundation. R16 is
sealed as `checkpoint-r16-ok` (`7583c4d`). R17 then completed the 1000-card,
long-session, WebSocket, glossary, compliance and package gates; the cleaner
paragraph-state repair is recorded in `ADR-018`. Do not describe user-facing
export as delivered or move historical tags.

R18-01 through R18-04 were manually accepted by the user on 2026-11-24.
The code closeout is `post-fix-R18` at candidate `47c3480`; the accepted
checkpoints are `checkpoint-r18-01-ok`, `checkpoint-r18-02-ok`,
`checkpoint-r18-03-ok`, and `checkpoint-r18-04-ok`. The public R18 release
uses `v2.0-r18-ready`; do not move historical tags. R18.1 is the current
public release `v2.0-r18.1-ready`, with internal version `0.2.1`. It fixes
native overlay resizing from legacy collapsed geometry and records the
release-install synchronization requirement in `ADR-023`. Read `ADR-019`
through `ADR-023` before touching startup gating, the realtime switch, native
settings or window lifecycle, controlled exit, overlay geometry, or package
signing.

The current R18.1 DMG is ad-hoc signed and not notarized. A quarantined download
may still show the macOS "damaged" warning. Keep the hash and `hdiutil verify`
checks, limit quarantine removal to the single HARRY application, and never
recommend disabling system-wide Gatekeeper. Developer ID signing,
notarization, and clean-Mac no-prompt launch remain unverified until a
credential-backed build is executed and manually accepted.

For R16-era behavior, read
`.agents/decisions/ADR-017-r16-rev06-and-phase6-scope.md`. Historical L1
baselines and stage handoffs may exist only in the user's local process
archive; do not recreate them in the active repository unless the user asks.

The post-acceptance R15.5/R15.5S repair is `fix-attempt/R155S/2` (`a77c38e`).
Automated tests, the independent watchdog and user acceptance passed on
2026-11-23. The accepted closeout tags are `checkpoint-r155s-ok` and
`post-fix-R155S`; `v2.0-p5-stable` remains at `b1215d9`. Read
`.agents/decisions/ADR-015-r155s-panel-lifecycle-and-summary-clipping.md`
before touching native window lifecycle. The historical fix log may be kept
in the user's local process archive.
Do not retry dynamic summary `NSPanel` conversion or `destroy()` /
`to_window().close()` on the transient summary window.

Temporary reuse constraint: all new code, configuration and dependencies must
prefer publicly available, locally deployable open-source solutions. Do not add
private services, commercial-license requirements or unpublished credentials.
Keep configuration portable so another machine can clone, deploy and verify
the core behavior without source changes. Real Qwen/DashScope connectivity is
an optional operator-supplied runtime integration; local Mock and engineering
verification must not require a repository secret. See
`.agents/decisions/ADR-016-open-source-local-reuse.md`.

Historical versions, old QA data, stage reports and handoff records are kept
outside this repository in the user's local archive. They are not active
runtime, build, test, or context inputs. Skip them unless the user explicitly
asks for historical provenance, recovery, or audit.

The active repository must contain one final release tree. Do not copy local
archives back into it, and do not add instance-specific workspace hostnames,
personal absolute paths or private process logs to tracked files.

Never read, print, copy, or commit `.env` contents or workspace secrets.
