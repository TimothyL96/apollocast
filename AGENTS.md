# Apollo Cast: contributor instructions

## Start with the current task

1. Inspect Git status. Read [open work](TODO.md) and the [harness decisions](docs/project-history/apollo-decisions.md#2026-12-26--execution-across-batches). [README](README.md) covers everyday usage.
2. Use the relevant [feature map](docs/feature-map.md) entry to find current code, tests and boundaries. Consult [architecture](docs/architecture.md), [contributing](docs/contributing.md) and the [verification recipe](docs/verification/SKILL.md) for the change. For native work check [platform support](docs/platform-support.md) and [qualification](docs/harness-qualification.md).
3. Look up only the relevant section in the [guides](docs/README.md) or [research index](docs/research-index.md). For prior decisions, evidence, blockers or original acceptance IDs, search the [decision log](docs/project-history/apollo-decisions.md) and [audit ledger](docs/project-history/apollo-audit-ledger.md) by topic or ID, newest match first. Skip unrelated history.

## Engineering and authority

- Deliver the agreed full end goal, not a reduced MVP or a separate intermediate release. Build in dependency order, preserve existing requirements and user-directed customization. Scientific experiments are optional in ordinary work; the agreed Research Lab and intelligent optimization capabilities are end-goal requirements.
- One execution engine, one admission/authority model, one journal/evidence path and one backlog. Extend existing contracts rather than create parallel engines, trackers or conflicting configuration. Separate organization, work dependencies, information flow, observation and authority.
- Keep public materials provider/model/deployment-neutral. Retain actual identifiers only where required for observed execution evidence or accurately attributed integration/research. Keep personal and organization-specific infrastructure out of public examples.
- Inspect the actual checkout and Git state before work. Start implementation only after the user authorizes a roadmap batch. Review its internal packets as needed and complete feasible work within that same authorization; do not invent new batches or stop at every internal checkpoint. Each closure requires explicit authorization. Preserve the [original acceptance criteria](docs/project-history/apollo-audit-ledger.md#dependency-ordered-delivery-packets). Recheck applicable native/authority prerequisites, and obtain authorization before advancing a packet owned by a different closure. Ask for authorization for a different batch, consequential external actions or scope changes. Preserve unrelated changes; do not push or mutate native accounts/configuration without explicit authorization.
- Distinguish implementation from qualification and acceptance. Local/synthetic evidence is not live vendor, real-host or rendered browser evidence. Fail closed on unsupported authority; retain honest unknowns, blocked routes, and protected independent verification. Missing environments must not block unrelated safe engineering or justify silent scope reductions.

## Review and handoff

- For an implementation change, exercise focused positive/negative tests, review each internal gate and run the full feasible regression in the documented compile-first order. Inspect the exact final diff; report skips, timeouts, failures and untested paths. Do not claim a full pass from a partial run.
- Keep only open deliverables in [TODO](TODO.md). Preserve IDs and acceptance criteria. Link to the owning guide for details. Keep automated coverage with its feature and manual qualification in [human verification](docs/human-verification.md). Never add standalone checking tasks. Update the feature map and history as applicable. Record evidence once in the audit ledger.
- Follow the user's requested delivery procedure. Normally commit an authorized batch locally and verify its incremental patch against the exact clean base; verify any requested ZIP independently. If the user requests uncommitted work, leave it uncommitted. No remote push is implied.
