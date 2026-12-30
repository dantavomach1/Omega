# Reuse-first engineering and project continuity

This is an additive project-local governance adapter, reviewed as a documentation-only branch. It supplements, never replaces, the root and scoped AGENTS.md, active work-order, and existing domain requirements. No application code, runtime configuration or permission is changed by this adapter.

## Mandatory pre-development decision

Before meaningful development, identify the actual last known-good and deployed baseline (source, build, artifact and evidence), not just the newest branch. Search prior versions, tags, branches and recoverable artifacts; existing modules and interfaces; authorized other projects and Core Blocks; and established maintained libraries, SDKs or open-source implementations. Record search coverage, candidates, provenance, compatibility, licensing/security, and the reason for reuse, adaptation or replacement. If access is missing, record it; do not pretend the search was complete. Prefer extending proven foundations; justify rebuilding or creating new infrastructure before implementing. Preserve existing behavior, protections, data, interfaces and rollback; isolate candidates and show parity/differential evidence and intended-workflow verification. Where feasible, qualify in parallel with the working version using authorized independent/read-only data and exclusive writers; never disrupt an existing operational system to test its replacement. Do not equate offline tests with operational qualification. Preserve stricter project rules and approval boundaries.

Record items 1–4 before implementing a meaningful change. Complete item 5 after verification, including failed or unavailable checks.

1. The requested objective, exclusions, exact branch/base, actually working artifact or evidence, current state and known blockers. If the deployed build cannot be verified, mark that explicitly; do not assume newest equals working.
2. Discovery coverage: prior local history/releases/artifacts, existing project modules, authorized reusable components across projects, and appropriate established external libraries or prior solutions. Inspect relevant source/API and license/compatibility/version and maintenance evidence. List unavailable sources honestly.
3. At least the credible reuse/adaptation options and tradeoffs; choose reuse, extend, adapt, or build with a specific evidence-based justification. For replacement, compare parity, migration costs, failure modes and rollback; preserve the known-good build.
4. Ownership, scoped files, existing and new acceptance tests, original behavior and permissions, isolated candidate and rollback. Parallel observation/testing must respect independent inputs, account/host/provider limits and exclusive ownership. No hidden changes to unrelated paths or active systems.
5. Recorded outcomes: exact revision/artifact, tests and commands actually run, evidence classes, remaining gaps, regression comparison, final scoped diff, privacy audit and next step. Update existing project memory, decision/work-order records and handoffs as appropriate. Register reusable candidates only under authorized access, without copying sensitive knowledge or binary/runtime data.

Search and review should be proportional to the change; for an obviously narrow patch, record the relevant prior/current component and alternatives concisely, not a needless full-system rewrite. Missing access or evidence is not approval to bypass a gate. Never use a reusable component to silently widen permissions or import a dependency with unknown license/data rights.

## Validation and rollout

Review the committed range with `git diff --check <verified-base>...HEAD` and `git diff --name-status <verified-base>...HEAD`. Check the worktree and index with `git diff --check`, `git diff --cached --check` and `git status --short`. Compare every changed path to approved scope, preserve existing instructions, inspect staged and untracked data for privacy, and run the applicable project checks. For real implementation, execute the intended workflow in the authorized environment when permitted and report anything not actually tested. Review/qualification/merge are separate approvals. Do not enable CI or deployment automatically.

## Project-specific preservation

Read docs/ARCHITECTURE.md, docs/WORK_QUEUE.md, docs/KNOWN_LIMITATIONS.md and the active branch/release instructions. Prefer prior working shell, library repository, contracts, metadata, player integration and packaging over rewrites. Preserve the MPV initialization order, privacy exclusions, surgical scope, staged-file audit and runtime smoke checks. This repository is public; never include private project identifiers, private registry contents, credential material, media, personal/local data or references revealing restricted source. Use only public or independently owner-authorized components with documented licensing, and keep any authorized private review evidence outside this repository.

## Authorized local validation and portability

These public-safe reuse-first rules are self-contained. When an owner supplies an approved, version-pinned local engineering policy/validator, apply it with its documented manifest, tests and work-order checks, only within the authorized local context. Do not publish private policy locations, identifiers, content, work-order details or validator results that contain private information. If no approved local copy is available, record that gap and use the self-contained checklist above and the existing project-specific validations. For continuity across accounts, start with this repository's current rules and verified project evidence, not presumed chat history or access. The local review is not operational authorization.
