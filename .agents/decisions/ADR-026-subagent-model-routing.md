# ADR-026: Mandatory subagent model routing

- **Status**: Accepted
- **Date**: 2026-12-04
- **Amended**: 2026-12-04 - independent acceptance and adversarial QA moved to
  `cn:deepseek-v4.1-flash` by user instruction; review and adjudication remain
  `cn:kimi-k3.1-pro`.
- **Decision owner**: user
- **Related**: `ADR-024`, `ADR-025`

## Background

The Windows R01-R17 program contains architecture review, long implementation
runs, adversarial acceptance, and simple factual lookups. These roles have
different failure costs. Silently substituting a lower reasoning tier can make
an implementation agent approve its own incomplete work or lose long-horizon
context.

## Decision

Every delegated prompt for Windows R01-R17 or the seven-stage program must
name the role, model, reasoning effort, write scope, and whether edits are
allowed.

| Role | Required model | Required effort |
| :--- | :--- | :--- |
| review, judgment, architecture guidance, root-cause adjudication | `cn:kimi-k3.1-pro` | `xhigh` |
| independent acceptance | `cn:deepseek-v4.1-flash` | `xhigh` |
| adversarial QA | `cn:deepseek-v4.1-flash` | `xhigh` |
| code construction, normal implementation, long-horizon execution, cross-module integration, scripts, tests | `cn:deepseek-v4.1-flash` | `xhigh` |
| simple web research, source lookup, factual cross-checks | `hy4flash-free` | `xhigh` |

If an assigned model or effort is unavailable, the limitation must be
disclosed before any fallback. Lower tiers must not be substituted silently.

Subagents must not read secrets, push, create or move tags, or publish
releases. Read-only reviewers must receive a read-only write scope. The main
agent remains responsible for integration, conflict resolution, and final
evidence.
Independent acceptance must use a fresh read-only context and its own evidence,
even when it shares a model family with implementation.
Adversarial QA may edit only its assigned tests or QA tooling, never production
code.

## Consequences

- Delegation is auditable from the prompt alone.
- Architecture review and adjudication remain separate from implementation by
  both role and model.
- Independent acceptance remains separate by fresh context, read-only scope and
  an independently collected evidence set.
- Adversarial QA remains separated by a test-only write scope and its own
  failure evidence.
- A missing model becomes an explicit blocker or disclosed exception rather
  than a hidden quality downgrade.

## Verification

- Every delegation record includes role, model, effort, write scope, and edit
  permission.
- No subagent prompt grants tag, release, or secret access.
