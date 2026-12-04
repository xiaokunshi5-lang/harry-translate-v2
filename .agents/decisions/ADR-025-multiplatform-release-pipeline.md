# ADR-025: Multi-Platform Release Pipeline

- **Status**: Accepted; supersedes the W1-W6 release policy
- **Date**: 2026-12-04
- **Decision owner**: user
- **Baseline**: accepted macOS `v2.0-r18.1-ready`, application version `0.2.1`
- **Related**: `ADR-001`, `ADR-004`, `ADR-016`, `ADR-023`, `ADR-024`

## Context

The active release workflow and contributor documents described retired W1-W6
branches and per-round Releases. The current Windows plan is R01-R17 in seven
stages. The repository must keep the accepted Mac asset and avoid accidental
rewrites of existing tags, Releases or assets.

## Decision

1. The final dual-platform user Release is created only after all seven stages,
   Windows 10/11 x64 physical verification, documentation parity and explicit
   user acceptance.
2. Candidate builds use CI artifacts and draft PRs, not user-facing Releases or
   per-stage tags.
3. The release workflow accepts only the exact final tag. It builds without
   write permission; only the final publishing job receives `contents: write`.
4. The publishing job creates a new Release and fails if one already exists.
   It must not edit an existing Release, overwrite assets, accept an arbitrary
   tag input or move historical tags.
5. The Windows packaging workflow must fail clearly if the final Windows
   packaging scripts/assets are not present. CI artifacts and hosted runners do
   not prove physical Windows behavior.
6. The accepted Mac DMG may be reused as an asset, but its original source
   Release is read-only. Its current asset set contains the DMG and SHA-256
   sidecar; generate per-release metadata from that artifact rather than
   assuming metadata exists in the source Release. A later Mac binary requires
   its own accepted build.

## Consequences

- `release.yml` is tag-triggered and limited to `v2.0-dual-platform-ready`.
- The release notes source must be updated with actual accepted evidence before
  creating the final tag.
- Historical W1-W6 release records remain archived and are not referenced by
  the active workflow.
- Release immutability is enforced in workflow logic; repository settings and
  branch protection remain administrator-managed controls.

## Verification

- Workflow tests assert the exact tag route and absence of Release edit or
  asset clobber commands.
- The final publication job requires successful macOS and Windows asset jobs.
- The release workflow has no manual arbitrary-tag input.
