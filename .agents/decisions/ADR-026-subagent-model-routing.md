# ADR-026: Mandatory subagent model routing

- **Status**: Accepted
- **Date**: 2026-12-03
- **Decision owner**: user instruction
- **Scope**: Windows W1-W6 and the staged Windows parity execution

## Decision

1. Review, judgment, architecture guidance, independent acceptance, adversarial
   QA, and root-cause adjudication are assigned to
   `cn:kimi-k3.1-pro` with reasoning effort `xhigh`.
2. Code construction, normal implementation, long-horizon or holistic work,
   cross-module integration, scripts, and tests are assigned to
   `cn:deepseek-v4.1-flash` with reasoning effort `xhigh`.
3. Simple web research, source lookup, and factual cross-checks are assigned to
   `hy4flash-free` with reasoning effort `xhigh`.

Do not silently lower the requested model or reasoning tier. If an assigned
model is unavailable, report that limitation before choosing a fallback.

## Required Delegation Contract

Every subagent prompt must state:

- the assigned role and model;
- the reasoning effort;
- the write scope and whether edits are allowed;
- the verification command or review output expected.

Reviewers are read-only unless the user explicitly assigns implementation to
them. Workers must stay inside their assigned files and return changed paths
plus test evidence.

## Security And Release Boundary

Subagents must not read, print, copy, or commit `.env*` or workspace secrets.
They must not push commits, create or move tags, publish releases, or make
commercial-signing claims. The main agent remains responsible for integration,
conflict resolution, final verification, and the honest Windows-host boundary.

## Consequences

- High-consequence review and implementation use different model roles.
- Model routing becomes auditable from the delegation prompt and ADR record.
- A missing model is an explicit execution limitation, not a silent quality
  downgrade.
