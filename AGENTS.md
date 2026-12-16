# Apollo Cast: contributor instructions

## Read before changing the repository

1. [README](README.md) for the product and current capability boundary.
2. [Documentation index](docs/README.md) and [research index](docs/research-index.md) for the full intended product and relevant design/research sections.
3. [TODO](TODO.md) for the single authoritative backlog, acceptance criteria, current [post-G11 closure sequence](TODO.md#post-g11-closure-sequence), original dependency order and parallel qualification track.
4. Both project-history records: [decision log](docs/project-history/apollo-decisions.md) for rationale and approved decisions, and [audit ledger](docs/project-history/apollo-audit-ledger.md) for actual implementation, test evidence and blockers. Read the newest entries first; older status, paths and commit references are historical.
5. [Feature map](docs/feature-map.md), [architecture](docs/architecture.md), [contributor guide](docs/contributing.md) and [verification recipe](docs/verification/SKILL.md); trace the relevant TODO IDs to source, tests and guides. Consult [platform support](docs/platform-support.md) and [harness qualification](docs/harness-qualification.md) for native work.

## Engineering and authority

- Deliver the agreed full end goal, not a reduced MVP or a separate intermediate release. Build in dependency order, preserve existing requirements and user-directed customization. Scientific experiments are optional in ordinary work; the agreed Research Lab and intelligent optimization capabilities are end-goal requirements.
- One execution engine, one admission/authority model, one journal/evidence path and one backlog. Extend existing contracts rather than create parallel engines, trackers or conflicting configuration. Separate organization, work dependencies, information flow, observation and authority.
- Keep public materials provider/model/deployment-neutral. Retain actual identifiers only where required for observed execution evidence or accurately attributed integration/research. Keep personal and organization-specific infrastructure out of public examples.
- Inspect the actual checkout and Git state before work. Start implementation only after the user authorizes a roadmap batch. Review its internal packets as needed and complete feasible work within that same authorization; do not invent new batches or stop at every internal checkpoint. All G01-G11 have implementation checkpoints; the five closure passes reuse original criteria and require explicit authorization for each, with Closure 1 implemented for supported routes and Closure 2 next. Recheck applicable native/authority prerequisites, and obtain authorization before advancing a packet owned by a different closure. Ask for authorization for a different batch, consequential external actions or scope changes. Preserve unrelated changes; do not push or mutate native accounts/configuration without explicit authorization.
- Distinguish implementation from qualification and acceptance. Local/synthetic evidence is not live vendor, real-host or rendered browser evidence. Fail closed on unsupported authority; retain honest unknowns, blocked routes, and protected independent verification. Missing environments must not block unrelated safe engineering or justify silent scope reductions.

## Review and handoff

- For an implementation change, exercise focused positive/negative tests, review each internal gate and run the full feasible regression in the documented compile-first order. Inspect the exact final diff; report skips, timeouts, failures and untested paths. Do not claim a full pass from a partial run.
- Track implementation deliverables in TODO.md. Keep manual testing, qualification and release decisions in [human verification](docs/human-verification.md). Never add a standalone TODO for testing or checking. Keep automated regression coverage with the feature. Preserve stable IDs, record actual evidence separately and update the relevant guides, feature map and history.
- Follow the user's requested delivery procedure. Normally commit an authorized batch locally and verify its incremental patch against the exact clean base; verify any requested ZIP independently. If the user requests uncommitted work, leave it uncommitted. No remote push is implied.
