# Apollo Cast · Open work

**Goal** — Build a local coding harness that finishes a changing task without making the developer repeat instructions. One owner tracks the work and the answers owed across direct model calls, installed agents, resets and handoffs. Let the owner manage a team and surface only decisions that need the developer. Use measured outcomes to recommend better strategies while preserving manual control and independent checks.

<a id="working-order-implementation-batches"></a>
<a id="recommended-continuation-after-research-reconciliation-2026-12-12"></a>
<a id="post-g11-closure-sequence"></a>

**Next** — Start 2F.1 and 2F.0 together. Ownership unlocks the inbox and shared limits. Compatibility work can proceed independently. The first [end-to-end case](docs/harness-design.md#one-task-through-a-burst-and-a-restart) follows a correction through a restart to a reviewed patch.

[2F](#batch-2f-agent-operations) → [3D](#batch-3d-everyday-workflow) → [4A](#4a-reproducible-runs) → [4B](#4b-controlled-comparisons) → [4C](#4c-research-lab) → [4D](#4d-strategy-and-learning). Read each batch in order unless a parallel path is shown. Linked guides own the detailed acceptance criteria. [Research questions](docs/research-index.md#open-harness-questions) and [human release decisions](docs/human-verification.md) are separate.

## Batch 2F: Agent operations

- [ ] **2F.1 · Durable ownership.** Keep one [task identity](docs/harness-design.md#task-ownership-and-transfer) across attempts. Reject stale owners and approvals.
- [ ] **2F.0 · Installed agent compatibility.** Detect [supported operations](docs/harness-qualification.md#compatibility-across-upgrades) before approval and recheck at dispatch.
- [ ] **2F.5 · Live inbox.** After .1, [save every accepted message](docs/harness-design.md#message-intake-and-ordering). Support Steer, Queue next and Stop through retries, reconnects and [turn closure](docs/harness-design.md#closing-a-turn-without-losing-a-correction).
- [ ] **2F.3 · Shared usage limits.** Alongside .5, [reserve and reconcile capacity](docs/harness-design.md#limits-and-failure-recovery) across runs. Protect verification and keep unknown charges visible.
- [ ] **2F.9 · Route before scheduling.** After .5, [combine related work](docs/harness-design.md#consolidate-before-scheduling) across active and queued tasks. Preserve each clause and [answer owed](docs/harness-design.md#check-the-answer-as-well-as-the-work).
- [ ] **2F.6 · Direct execution.** After .0, .3 and .9, deliver a [bounded model and tool loop](docs/harness-design.md#running-a-coding-turn) from scoped read through checked repair and review.
- [ ] **2F.8 · Interactive wrappers.** In parallel with .6 after .0, .3 and .9. [Steer and resume](docs/harness-design.md#installed-agent-sessions) only where supported. Keep one-shot jobs usable.
- [ ] **2F.7 · Context and cache.** After .5 and .6, [restore exact constraints and current evidence](docs/harness-design.md#building-the-next-context) on both routes. Handle resets, cold caches and revoked access.
- [ ] **2F.2 · Resume, transfer or escalate.** After .1, .5 and .7, rebuild the [recipient brief](docs/code-graphs-and-memory.md#coming-back-to-work) and [reconcile uncertain actions](docs/architecture.md#planned-action-reconciliation) before retry.
- [ ] **2F.4 · Recurring work.** After .2 and .3, [schedule bounded occurrences](docs/harness-design.md#recurring-work) without duplicate execution or inherited approval.

## Batch 3D: Everyday workflow

Build .1 and .2 on the corresponding 2F records across CLI, Builder and Office. Use one [visual and accessibility standard](docs/swarm-ux.md#visual-language).

- [ ] **3D.1 · Start, steer and resume.** Start with [one goal](docs/swarm-ux.md#first-use-and-visual-design). Restore the owner, draft and pending work. Explain [send mode](docs/harness-design.md#what-the-developer-sees), context and cost.
- [ ] **3D.2 · Decisions and blockers.** Show [one decision per shared blocker](docs/swarm-ux.md#how-to-count-decisions). Preview recipients, preserve filters and keep grants separate.
- [ ] **3D.3 · Review and memory.** After .1 and .2, [trace feedback](docs/swarm-ux.md#from-goal-to-review) to answers, changed lines, valid checks and decisions. Support [memory controls](docs/code-graphs-and-memory.md#what-the-cast-remembers) and cited navigation.

## Batch 4 · Strategy and Research Lab

### 4A Reproducible runs

- [ ] **P11.1a · Freeze inputs.** Bind each trial to a [versioned manifest](docs/research-lab.md#reproducible-trials).
- [ ] **P11.1b · Isolate repeats.** Separate retries, fresh runs and replays. Account for every outcome.
- [ ] **P11.1c · Reproduce failures.** Replay a [late correction with and without reset](docs/research-lab.md#retaining-developer-instructions) and export sanitized evidence.

### 4B Controlled comparisons

- [ ] **P11.2a · Register evidence.** After P11.1a, version sources, tasks, grading and held-out splits in the [registry](docs/research-lab.md#registry-and-experiment-workflow).
- [ ] **P11.2b · Compare strategies.** After P11.2a and P11.1c, measure the [four modes against a strong solo owner](docs/research-lab.md#comparing-orchestration-with-a-strong-solo-agent).
- [ ] **P11.2c · Explain failures.** Attribute missed instructions, incorrect decisions, handoff losses and total cost using [paired results](docs/research-lab.md#measurement-and-coverage).
- [ ] **P11.2d · Scale comparisons.** Calibrate focused checks and representative subsets against full held-out results.

### 4C Research Lab

- [ ] **P11.3a · Configure comparisons.** After P11.2b, [preview and approve](docs/research-lab.md#comparison-controls) exact variants, participation and limits.
- [ ] **P11.3b · Inspect outcomes.** After P11.3a and P11.2d, trace each result, tradeoff and unknown to evidence.
- [ ] **P11.3c · Reuse a setup.** Save versioned profiles, rerun and export without inheriting credentials or approvals.

### 4D Strategy and learning

Use [controlled promotion criteria](docs/research-lab.md#strategy-selection-and-promotion). Start .4a after P11.3c, then .4b and .4e in parallel. Use .4b for .4c, .4d and .4f. Finish with .4g.

- [ ] **P11.4a · Recommend an editable plan.** Explain the [execution mode](docs/architecture.md#planned-task-ownership-and-execution-modes), helper roles and incremental cost before approval.
- [ ] **P11.4b · Estimate resources.** Include uncertainty, quotas, overlap, drift and verification reserves.
- [ ] **P11.4c · Rank eligible strategies.** Compare one inspectable learner with static defaults.
- [ ] **P11.4d · Choose the next action.** Rank checks, retrieval, restarts, help, escalation or stopping by benefit and cost.
- [ ] **P11.4e · Search within budget.** Compare bounded alternatives with static and random choices.
- [ ] **P11.4f · Learn procedures.** Turn recurring fixes into scoped, editable lessons with counterexamples.
- [ ] **P11.4g · Promote or roll back.** Require held-out evidence and explicit adoption. Keep manual choices available.

### Human release review

[Human verification](docs/human-verification.md#scenarios-by-original-requirement) owns P07 and [P12.1–4](docs/human-verification.md#p121). Implementation alone cannot establish release readiness.

### Optional research

- [ ] **R02 · Planning assistance.** Editable templates with ownership, dependencies, scope and approval.
- [ ] **R03 · Integrations.** Reuse existing CLI and Office controls for optional remote IDE, worktree, edit, review, browser, MCP and provider support. See [code graphs](docs/code-graphs-and-memory.md#product-choices), [SpannerCG](docs/scientific-research.md#shared-graph-discovery-with-spannercg) and [execution assurance](docs/scientific-research.md#noca-and-execution-assurance).
- [ ] **R04 · Provider settings.** Optional endpoint and key forms with secure storage and redaction. Reuse native configuration. No credential sync or generic proxy.
- [ ] **R05 · Native setup.** Extend P03.7 with reviewed, idempotent links or registrations. Check preconditions and conflicts with fake homes and platform fixtures. Roll back only Apollo-owned changes. Preserve unmanaged files and secrets.
- [ ] **R06 · External visibility.** Opt-in native child events in Office, without transcript scraping or control of unowned sessions.
