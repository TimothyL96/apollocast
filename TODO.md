# Open work

**Start with the correction and recovery workflow.** A developer who returns to a task should see what changed, which evidence still applies and what they can safely do next. [Product goal](docs/product.md) · [Current implementation](docs/feature-map.md) · [Source review](docs/orchestration-review.md) · [Release criteria](docs/human-verification.md)

The planned sequence through 4D has [implementation evidence](docs/project-history/apollo-audit-ledger.md#2026-12-26--task-ownership-and-delivery). It did not establish live compatibility or a performance advantage. The following are **proposed extensions**, grouped by dependency under existing requirement IDs. They do not reopen completed mechanisms, approve another batch or authorize provider use. [Original scope](docs/project-history/apollo-audit-ledger.md#dependency-ordered-delivery-packets) · [2F through 4D criteria](https://github.com/TimothyL96/apollocast/blob/ab736495bcc7769e49f91cce3f6f41cf6b7dc5d7/TODO.md)

## First priority

The first two items can proceed independently. The first supplies the shared record for later views. The second determines which operations a real runtime could support.

- [ ] **Show the consequences of a correction across the task** · 2F.5, 2F.9, 3D.1–3D.3

  Extend the existing [requirement links](docs/run-engine.md#tasks-and-project-agents) and [review handoff](docs/run-review.md) with one recipient-filtered explanation for CLI and Office. For each changed clause, show original text where allowed, delivery evidence, affected jobs, superseded findings, unaffected evidence and the next decision. Distinguish an answer due before work from an ordinary question. Require explicit resolution of ambiguous targets.

  **Done when** a correction during two parallel reports reopens the affected work and review, a justified unaffected result remains traceable, and an unrelated queued message stays pending. Restart, duplicate transport, deliberate repeat and a changed owner produce the same permitted explanation. A missing dependency or stale proof blocks reuse. No excluded text reaches a helper or independent reviewer. Extend the [restart example](examples/README.md#follow-a-correction-through-a-restart) and exercise keyboard and narrow-screen recovery.

- [ ] **Make uncertain outcomes actionable per route** · 2F.0, 2F.2, 2F.3, 2F.6, 2F.8

  Build on [action reconciliation](docs/architecture.md#action-reconciliation), [limits](docs/run-engine.md#shared-account-limits) and [operation qualification](docs/harness-qualification.md#compatibility-across-upgrades). Explain separately whether an attempt was admitted, an input reached the runtime, a tool ran, a charge is known and a result can be verified. Show what can settle each hold and where no supported lookup exists. Keep the existing local read verifier scoped to its exact receipt.

  **Done when** a failed connection before send, lost reply after send, late update after Stop, conflicting receipt, changed executable and account rotation have distinct outcomes. Only matching independent evidence can settle an effect once. Neither elapsed time nor a new conversation releases uncertain capacity. Show the safe fallback for an unsupported operation and retain all one-shot routes. Test simulated failures first. Actual route evidence belongs in [human verification](docs/human-verification.md#native-routes-after-batch-2).

## After the task record is clear

- [ ] **Return one revised outcome to a team caller** · 2F.1, 2F.7, 3D.2, P08, P11.4a

  After the correction and recovery work, extend [bounded delegation](docs/local-delegation.md) to present a proposed team, exact recipients, cost bounds and changes since the caller's last approved request. Reuse existing per-template limits and reviewed result release. Keep operator approval and Start separate. Preserve [custom teams](docs/collective-execution.md) and a solo option.

  **Done when** one caller can follow a two-investigator case through a revised question, a withdrawn helper and a fresh protected check. A stale caller sees no new result. A duplicate request creates no extra run. Disagreement remains visible to the permitted owner. No grant, raw private session or spending authority travels with a summary. [Design](docs/agent-callable-teams.md)

- [ ] **Improve exact lookup and explain gaps in context** · 2E, 2F.7, P11.2a–d

  Use the correction record to mark which source observations are still current. Extend the [bounded map](docs/code-search-and-headless-agents.md#what-the-current-call-limit-hides) to reserve space for the requested definition or caller, expose truncation and preserve a limited sample from other files. Distinguish file-level hints, exact locations, incomplete coverage and stale observations. Reuse [navigation scope](docs/code-intelligence.md) and [memory controls](docs/run-engine.md#memory-in-chat).

  **Done when** a late-file match, overloaded name, dynamic caller, changed candidate, revoked note and same-named sibling folder each produce the expected evidence or explicit uncertainty. A new owner can trace included and omitted inputs without receiving private text. Compare against the existing search on fixed questions, including cold indexing cost. Retain the simpler path if the extra work adds no usable evidence.

## Once comparable outcomes exist

- [ ] **Connect strategy advice to verified engineering results** · P11.1a–c, P11.2a–d, P11.3a–c, P11.4a–g

  After the first two items, connect the same task-level outcomes to [Research Lab](docs/research-lab.md#current-routes-and-authority). Preserve local checks and read-only historical comparison. Add an eligible coding comparison only for separately qualified routes. Support solo, selective help, parallel independent tasks and competing solutions with an equal-budget retry baseline. Show coverage, rejected alternatives, human effort and uncertainty beside the recommendation.

  **Done when** the [same evaluation](docs/product.md#how-we-would-know) counts every attempt and blocked case, separates new tasks from repeats, and can report inconclusive or negative results. Keep held-out tasks independent. Missing cost or stale evidence prevents a savings claim. Require explicit adoption of a versioned suggestion, retain override and demonstrate rollback without changing approved runs. Team and index variants depend on their respective work above.

## Optional connections and decisions

- [ ] **R03 · Select an integration only for a demonstrated workflow gap.** Compare the current CLI and Office workflow with one read-only index or session adapter at a time. For a proposed IDE, worktree, edit, review, browser, MCP or provider connection, document the missing operation, deployment and licensing constraints, credential owner, freshness check, failure behavior and removal path. Require a scoped prototype with negative fixtures and measurable benefit before adding a default dependency. [Options and rejection criteria](docs/orchestration-review.md#retrieval-and-memory-are-different-decisions)

| Decision still needed | Recommended stance until evidence changes |
| --- | --- |
| Which live workflow should qualify first? | Start with one bounded direct report followed by a separately approved candidate edit, independent check and review. Keep installed interactivity disabled until one release passes each requested operation. [Qualification record](docs/harness-qualification.md) |
| Should a personal subscription fund direct or delegated calls? | Keep the API-key path. Confirm distribution eligibility, scopes, revocation, background use and enforceable limits before designing a separate plan connection. [Access constraints](docs/harness-control-and-performance.md#can-a-direct-loop-use-a-subscription) |
| When can a strategy become a default? | Keep explicit configuration and visible advice until agreed task classes, minimum practical gain, spending bounds and held-out results justify a reversible change. [Promotion rules](docs/research-lab.md#strategy-selection-and-promotion) |

**Release remains open.** [Human verification](docs/human-verification.md) owns platform, native, usability, scientific and release acceptance, including P01.5, P05.4, P07, P10 and P12.1–4. [Research questions](docs/research-index.md#open-harness-questions) describe uncertainties. Record actual results once in the [audit ledger](docs/project-history/apollo-audit-ledger.md).
