# Repository Governance

This file records the repository's layout conventions and known cleanup debt.
It is a guide, not a requirement to move files during unrelated product work.

## Top-Level Map

| Path | Responsibility |
| --- | --- |
| `app/` | Python application services, audio, engines and session state |
| `frontend/` | Shared React application, views and platform-specific UI adapters |
| `src-tauri/` | Tauri host, Rust native integration, capabilities and platform packaging |
| `config/`, `glossary_bank/` | Public defaults and shipped glossary data; user settings remain local |
| `tests/` | Python, frontend, Rust-host integration, regression and smoke coverage |
| `scripts/` | Build, validation, release, recovery and platform-specific automation |
| `docs/` | Current product/engineering docs, accepted evidence and explicitly marked archives |
| `legacy/v1/` | Manual emergency fallback only; not part of the V2 runtime path |
| `logs/`, `exports/` | Local runtime output; contents are ignored by Git |

Generated output, local environment state, credentials, user configuration,
logs, exports, screenshots and validation artifacts do not belong in the source
tree or release commit.

## Active Sources Of Truth

- Project state and safety boundaries: `AGENTS.md`.
- Product invariants and confirmed direction: `.agents/PROJECT_CONTRACT.md`.
- Repository/release decisions: `.agents/decisions/ADR-024-*` and `ADR-025-*`.
- Contribution and local checks: `CONTRIBUTING.md`.
- Release and stage status: `docs/releases/README.md`.
- Retired W1-W6 documents: `docs/releases/archive/windows-w1-w6/` only.

Avoid copying the same current status into multiple documents. Where duplication
is needed for an entry point, link to the source document and keep the summary
short.

## Known Cleanup Debt

These are findings, not changes made by this repository-governance update:

1. **Platform identity in package metadata.** Python, frontend and Rust package
   names still include `mac` in places while the source tree is intended to
   become multi-platform. Normalize names only with a compatibility plan for
   bundle identifiers, app data locations, package upgrades and existing
   installs; do not rename identities as cosmetic cleanup.
2. **Platform ownership in native code.** Some Rust modules and configuration
   retain macOS-specific names/defaults in shared paths. Move them only when a
   Windows implementation consumes a clear platform interface and tests cover
   both targets.
3. **Script placement.** macOS launch scripts remain at the repository root
   for user discoverability. New automation should go under `scripts/macos/`,
   `scripts/windows/` or `scripts/shared/`; existing entry points move only
   when their links, installer references and user habits are handled together.
4. **Application composition.** `app/main.py` owns several lifecycle and
   assembly responsibilities. Split it only around stable, tested service
   boundaries, not to satisfy a preferred file count.
5. **Reusable workflow kit.** `docs/workflows/` contains reusable templates and
   helper scripts as well as project-facing references. It remains optional;
   simplify or separate it only after updating its bootstrap tests and links.

## Change Hygiene

- Keep changes scoped by user outcome and ownership boundary; avoid drive-by
  directory moves.
- Prefer paths and names that describe responsibility rather than operating
  system when code is genuinely shared.
- Keep platform code behind explicit modules/target guards and test behavior,
  not directory spelling alone.
- Use lockfiles and reproducible package commands. Add dependencies only when
  their deployment and license fit the project.
- Run local-link, whitespace, secret and package checks appropriate to the
  changed files. Do not claim an operating-system check that did not run.
- Archive retired material with a clear index; never leave conflicting plans
  beside the active roadmap without a deprecation label.
