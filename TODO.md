# Apollo Cast TODO

**Build a coding harness that can finish one task while the developer keeps talking.** A correction should reach the owner before the next affected action. A follow-up can wait. Stop should work even with a full queue. After a restart or model change, show what changed, what is still open and which checks support the patch.

**Keep both routes.** Add an Apollo-controlled model and tool loop for direct connections. Keep wrappers for installed agents that run their own loop. Both will use one task history, approval path, scheduler and review. [Current support](docs/harness-qualification.md) · [Competitor findings](docs/harness-comparison.md) · [Runtime design](docs/harness-design.md)

**Next · 2F.1 then 2F.5** — Give each task a durable owner and an inbox that accepts messages during work. Start 2F.0 alongside identity. Use 2F.9 to turn related messages into one updated task before scheduling it. The first [end-to-end example](docs/harness-design.md#one-task-through-a-burst-and-a-restart) is a parser fix with a late constraint, a queued documentation change and a restart before review.

## Working order: implementation batches

<a name="recommended-continuation-after-research-reconciliation-2026-12-12"></a>

### Post-G11 closure sequence

**30 open implementation items.** Five optional extensions and human release review are separate. IDs stay stable. Read in delivery order.

| Batch | Open | What the developer gains | Order |
| --- | ---: | --- | --- |
| [2F](#batch-2f-agent-operations) | 10 | Steer one owner, keep working through limits and resume safely on either route | .1 and .0 → .5 and .3 → .9 → .6 and .8 → .7 → .2 → .4 |
| [3D](#batch-3d-everyday-workflow) | 3 | Start, correct and review a task in one place | .1 and .2 use the corresponding 2F records, then .3 |
| [4A](#4a-reproducible-runs) | 3 | Replay a failure with the same inputs | P11.1a → b → c |
| [4B](#4b-controlled-comparisons) | 4 | See where the harness lost an instruction or wasted a call | P11.2a after 4A.a, b after 4A.c, then c → d |
| [4C](#4c-research-lab) | 3 | Compare results and reuse a chosen setup | P11.3a after 4B.b, b after 4B.d, then c |
| [4D](#4d-strategy-and-learning) | 7 | Get an explainable choice of tools, help and cost | P11.4a after 4C.c, b and e in parallel, c/d/f after b, g last |

Keep local checks and saved assignments usable without a provider. Follow [platform and route restrictions](docs/harness-qualification.md), preserve exact plan approval and separate Start. A missing capability blocks only the affected operation. Live inference, permanent setup and external effects require applicable consent. [Human release review](#human-release-review) owns qualification.

#### Batch 2F: Agent operations

**Make a running task steerable**

- [ ] **2F.1 · One task and one owner across attempts.** Give the task, agent, role version, owner generation, run, attempt, conversation and action separate IDs. Keep decisions, evidence and pending work across rename, pause, restart or retirement. Expose lifecycle controls in Builder and the CLI. Reject stale edits and old workers. Persist each consequential action’s exact target, arguments, precondition and approval before dispatch. A new owner inherits no grants.
- [ ] **2F.0 · Keep installed agents working across upgrades.** Share one compatibility policy across discovery, CLI, Builder and dispatch. Start with Codex report, edit, acceptance and MCP separately. Use bounded non-mutating protocol probes for permissions, configuration isolation and event formats. Pin the exact executable, version and observed capabilities to approval. Recheck on dispatch and require new approval on drift. Keep drafts and offline replay usable. Show the missing capability and remedy. Cover the historical 0.166.0 contract, 0.179.0 as an unqualified comparison, compatible and breaking updates, malformed output, replacement and absence. Record actual support per operation.
- [ ] **2F.5 · Save every accepted message and control when it runs.** After .1, add the [durable inbox](docs/harness-design.md#message-intake-and-ordering) to the existing journal. Provide Steer, Queue next and Stop through shared controls. Preserve order and individual IDs through bursts, edits, retries and reconnects. Expose pending, included, uncertain and resolved messages. Stop blocks new dispatch immediately. Enforce the [finish and action checks](docs/harness-design.md#closing-a-turn-without-losing-a-correction) even during compaction. Cover one message, sustained bursts, two clients, cancellation and a send racing the final reply.
- [ ] **2F.3 · Keep usage and limits visible.** After .1, reserve local capacity atomically across runs and settle each attempt once. Attribute owner, helper, retry, summary, cache and verification usage by project, agent, account route and window. Keep verification capacity protected and unknown charges distinct from zero. Show overlap, alert thresholds, reset time when reported and a bounded retry or pause. Preserve the queue and unresolved reservations through restart, duplicate receipts and window rollover. Refuse unenforceable spend caps and silent changes of account, model or billing.
- [ ] **2F.9 · Consolidate related work before dispatch.** After .5, [route each message](docs/harness-design.md#consolidate-before-scheduling) to the current task, waiting work, both or a separate request. Preserve source clauses, timing and queue position. Flag named tasks on receipt. Combine compatible changes into one revision and one wakeup per affected task. Invalidate only affected proposals and checks. Hold conflicts and uncertain writes. Cover opposite wording, deliberate repeats, changes to several tasks and a claim racing an edit. Similarity alone cannot overwrite intent.

**Deliver the same task through either route**

- [ ] **2F.6 · Run the model and tools directly.** After .0, .3 and .9, add a bounded [Apollo turn loop](docs/harness-design.md#running-a-coding-turn) inside an admitted attempt. Start with a scripted model and one direct API adapter. Complete a scoped read → proposed edit → candidate check → repair → review. Implement streaming, tool/result matching, safe parallel reads, serialized writes, cancellation, finite retries and failure receipts. Block partial or duplicate calls, stale scope, unapproved tools and work beyond the budget. Protect independent checks.
- [ ] **2F.8 · Steer capable wrappers and preserve one-shot jobs.** After .0, .3 and .9, add a session adapter with explicit start, events, steering, interrupt and resume capabilities. Bind messages to the expected native turn and reconcile reconnects. Show which steps Apollo controls or cannot observe. On a one-shot route, hold input for a fresh approved attempt and offer cancellation. Never claim immediate delivery, resume or tool veto from a process handle. [Adapter targets](docs/harness-comparison.md#which-adapters-to-build-first)
- [ ] **2F.7 · Keep the right context across long tasks.** Build the [context and cache policy](docs/harness-design.md#building-the-next-context) against .5 and .6. Apply it to visible wrapper inputs as well. Pin exact corrections and unresolved work, bound tool output, preserve complete tool exchanges, checkpoint by revision and retrieve original evidence on demand. Separate compaction, fresh start, project memory and prompt caching. Cover repeated resets, a late correction, missing telemetry, revoked access, an oversized result and a cold cache.

**Recover safely and repeat useful work**

- [ ] **2F.2 · Resume, transfer or escalate.** Use .1, .5 and .7 to rebuild the [portable task brief](docs/code-graphs-and-memory.md#coming-back-to-work) for each recipient. Version decisions with author, rationale, scope, applicable revision and time. Resolve concurrent edits and preserve dissent and independent review boundaries. A helper returns findings. Only a reviewed transfer changes the owner. Reject racing transfers and surface blockers, paused owners, cycles and exhausted review limits. Distinguish undelivered work from an [uncertain effect](docs/architecture.md#planned-action-reconciliation). Resolve a lost reply against the original target before retrying on any route.
- [ ] **2F.4 · Schedule bounded work.** After .2 and .3, preview, enable, pause and cancel a recurrence with time zone, expiry, occurrence cap and missed-run policy. Deduplicate by occurrence across clock changes and restart. Recheck ownership, revision, limits, pending input, outstanding effects and authorization before dispatch. Surface missing approval. A local tick spends no model call and installs no service.

#### Batch 3D: Everyday workflow

Use the same records in the CLI, Builder and Office. Preserve the [guided journey](docs/design-research.md#minimal-interface-for-everyday-work), accessible list, Custom graph, room and examples. Update the illustrated workflow and browser coverage with each change.

- [ ] **3D.1 · Start, steer and resume.** Lead with repository, goal, one visible owner and a plan action. Align Quick task, recommended patch, CLI, assignments and issue intake. Keep explicit teams, project defaults, checks-only work and the optional CSV demo. Show who runs the loop, who bills it and when the next message can land. Put [Steer, Queue next and Stop](docs/harness-design.md#what-the-developer-sees) beside the composer. Show which tasks a message changes and allow regrouping before dispatch. Restore draft and focus after setup. Show the last decision, changes and pending messages on return. Preview each recipient’s context, reasons and size. Allow exclusions and team edits before approval. Handle invalid profiles and project switches.
- [ ] **3D.2 · Surface decisions and blockers.** Show pending messages on their task. Put only actionable blockers and decisions in the project attention list. Group active helpers and outstanding findings under the owner. Show the target, latest observation, quota risk, duplicate work or missed occurrence and one safe next action. Preserve filters and selection between Office, list and evidence. Derive progress from events. Cover empty, stale and replay states. Never offer a blind retry of an uncertain action.
- [ ] **3D.3 · Review changes against requests.** Link each request to its disposition, diff, revision, check, conflicting evidence and reproducible decision. Show what changed, permission lifetime, resource limits and warnings before acting. Block stale approvals, missing or irrelevant evidence and unresolved effects. Support [pinning, correcting, retiring and sharing memory](docs/code-graphs-and-memory.md#what-the-cast-remembers), cited code navigation, selected Markdown export and reviewed import. Cover keyboard, reduced motion, desktop and 390 px layouts without clipped actions or horizontal page scroll.

### Batch 4 · Strategy and Research Lab

Use established harness patterns directly. Build on the [existing Research Lab](docs/research-lab.md#retaining-developer-instructions) for the questions that depend on Apollo’s own runs. The developer can work with manual settings and a strong solo owner throughout. A team, experiment or learned recommendation is never required to make a patch.

#### 4A Reproducible runs

- [ ] **P11.1a · Freeze the task and its inputs.** Extend P09.1b, P09.2a and P09.6a with versioned fixture, variant and trial manifests. Pin revisions, environment, protected checks, task and mechanism criteria, repeat groups, seed where supported, instructions, tools, context, message timing, owner, allowed transitions, route, exposed settings, cost limits and permissions. Record observed changes and unknowns. Reject incompatible or stale inputs.
- [ ] **P11.1b · Repeat a run in isolation.** Use the existing scheduler and P09.6c. Separate retry from repeat. Isolate workspace, memory, queue and cache conditions. Reserve capacity and reconcile every outcome, cancellation, timeout and missing receipt. Require separate approval for live data, models and spending.
- [ ] **P11.1c · Reproduce and export failures.** Use P09.2c and G11 attribution for a no-cost paired fixture. Replay the [correction during a fix](docs/harness-design.md#one-task-through-a-burst-and-a-restart) with and without a reset. Distinguish replay from rerun, retain task and harness outcomes separately, catch contamination and export sanitized evidence. Unbound older receipts stay descriptive.

#### 4B Controlled comparisons

- [ ] **P11.2a · Register sources and tasks.** Version the benchmark, grading rules, development and held-out split. Preserve the research atlases, source dates, methods, rights, conditions, costs, limitations, negative findings and reproduction status. Exclude withdrawn or superseded claims from recommendations.
- [ ] **P11.2b · Compare against capable solo execution.** Use [matched tasks](docs/research-lab.md#comparing-orchestration-with-a-strong-solo-agent) across the four modes, direct and eligible native runs, fresh and continuous sessions, built-in delegation, minimal guidance and lower-cost alternatives. Change one mechanism at a time before combining factors. Include G08 disclosure × replication, complementary facts, handoffs, observer and selector choices, memory, judge order and [refinement against retries](docs/scientific-research.md#contrastive-harness-refinement). Predeclare endpoints, worthwhile effect, repeats, balancing, exclusions and budget. Keep hidden grading inputs private. Separate authorized pilots from blocked comparisons.
- [ ] **P11.2c · Explain where the run failed.** Join delivery, constraint retention, stale actions, wrong approvals, actual review exposure, duplicate investigation, conflicts, handoffs, interventions, first useful result and resource coverage. Separate setup and recurring cost, including probes, selection and reflection. Report raw counts, selected versus best available result, pass@k versus consistency, paired effects, interactions and uncertainty clustered by task. Break down by work type, horizon, coupling, risk and observed settings. Keep equal-time, equal-cost and whole-product comparisons separate.
- [ ] **P11.2d · Scale checks to the decision.** Version small regression sets, representative subsets, focused contrasts and full held-out suites. Track selection bias, errors against full results and missing coverage. Keep hard cases in the sample and label subset results.

#### 4C Research Lab

- [ ] **P11.3a · Build a comparison.** Reuse P10.6c and the headless contract for eligible tasks, saved configurations, model settings, contexts, roles, edges, observers, repeats, participation and cumulative limits. Preview the exact manifest. Require approval and separate start.
- [ ] **P11.3b · Inspect outcomes.** Link each task and mechanism result to the message, context, exposure, room, decision, artifact, trace and replay that explain it. Show uncertainty, extra cost, tradeoffs, missing evidence, failures and subset scope. Keep synthetic data distinct. Support authorized drill-down, accessible filters, pagination, narrow layouts and CLI parity.
- [ ] **P11.3c · Reuse a setup.** Save a chosen variant as a versioned profile even when results are inconclusive. Allow reruns and sanitized export. Never inherit credentials, grant access or promote a default through navigation.

#### 4D Strategy and learning

- [ ] **P11.4a · Suggest a plan before approval.** Use P10.6d profiles. Filter by eligibility, preserve explicit choices and show a simple fallback. Offer [solo, selective help, independent work or competing solutions](docs/architecture.md#planned-task-ownership-and-execution-modes). Explain each helper’s question, scope, tools, checks and incremental usage. Accept, edit or decline without starting work.
- [ ] **P11.4b · Estimate capacity and cost.** Use measured task, role, model, tool, policy and route outcomes. Account for dependency and write overlap, complexity, context pressure, quota and verification reserves. Show uncertainty, sample coverage, calibration and drift. Handle missing quota explicitly.
- [ ] **P11.4c · Rank eligible choices.** Build one inspectable learner and compare its selections with the static policy on unseen tasks. Keep the static default when data is insufficient. Any exploration is bounded and opt-in.
- [ ] **P11.4d · Choose the next useful action.** After .4b and P10.6b, rank a focused check, query, fresh context, replication, help, escalation or stop by expected decision benefit and cost. Reconsider on a stall or quota change. Support abstention and manual fallback. Preserve required checks and renew approval for scope changes.
- [ ] **P11.4e · Search within a fixed budget.** After .4a and P11.2d, implement bounded allocation across compatible variants. Compare against static and random choices. Keep diverse tradeoffs, parent versions, changes and unsuccessful probes. Freeze permissions and grading.
- [ ] **P11.4f · Turn recurring fixes into reusable procedures.** After .4b and P09.4e, propose scoped lessons with source, affected roles, conditions and counterexamples. Run them against the prior version and no procedure on independent tasks. Freeze retrieved material for held-out runs. Allow edits, dismissal, adoption, retirement and rollback. No automatic installation. Scheduled consolidation uses 2F.4.
- [ ] **P11.4g · Promote or roll back a change.** Keep candidate policies and procedures isolated. Show held-out results against strong solo, including unnecessary delegation, regressions, insufficient evidence and losses. Require explicit promotion and preserve all manual routes. Record drift and allow rollback.

Keep the [existing evidence rules](docs/research-lab.md#g11-controlled-evidence-and-hypotheses) for H1–H3, power, attribution, unavailable measurements and blocked trials. An inconclusive result can finish a comparison. It cannot justify a claim of improvement.

### Human release review

[Human reviewers](docs/human-verification.md#p121) own P07 and P12.1–4. G01–G11 are implementation checkpoints. Live qualification and [release acceptance](docs/project-history/apollo-audit-ledger.md#p12--full-end-goal-integration-and-release-acceptance-g11) remain open.

### Optional research

<details>
<summary>R02–R06 · Extensions outside the delivery path</summary>

- [ ] **R02 · Planning assistance.** Guided templates and editable proposed plans with visible ownership, dependencies, scope and approval.
- [ ] **R03 · Additional integrations.** Extend navigation, remote IDEs, worktrees, editing, review, browser feedback, MCP or provider coverage when a task needs it. Keep [additional code graphs](docs/code-graphs-and-memory.md#product-choices), [SpannerCG](docs/scientific-research.md#shared-graph-discovery-with-spannercg) and [NOCA Lite or OpenShell](docs/scientific-research.md#noca-and-execution-assurance) optional. Reuse the existing controls for any CLI shortcuts or extra Office views.
- [ ] **R04 · Additional provider settings.** Offer optional endpoint or key forms only for supported routes with secure storage and redaction. Reuse native configuration where available. Direct execution in 2F.6 includes its own approved credential reference. No credential synchronization or generic proxy.
- [ ] **R05 · More native setup targets.** Extend P03.7 with reviewed, idempotent links or registrations, preconditions, conflict refusal and rollback of Apollo-owned changes. Keep unmanaged files and secrets untouched. Cover fake homes and platform restrictions.
- [ ] **R06 · External session visibility.** Show opt-in native child events or hooks in Office where available. Avoid transcript scraping and control of unowned sessions.

</details>

## Completed implementation checkpoints

<a id="batch-2e-code-intelligence-and-semantic-mcp"></a>
<a id="p08--apollo-as-a-local-mcp-server-o11"></a>
<a id="p10--collective-execution-and-bounded-adaptive-policy-o21-o23"></a>
<a id="p12--full-end-goal-integration-and-release-acceptance-g11"></a>

| Batch | Scope | Guide |
| --- | --- | --- |
| [1. Execution completeness](docs/project-history/apollo-audit-ledger.md#closure-1-internal-packets-execution-completeness) | P09 and P10 | [Execution controls and supported boundaries](docs/feature-map.md#execution-controls) |
| [2A–2D. Native capabilities](docs/project-history/apollo-audit-ledger.md#closure-2-internal-packets-native-capability-completeness) | P01.1–4, P02.2–6, P03.1–7, P08.1–3 | [Native inventory and restricted skill adapter](docs/harness-qualification.md#native-registry-and-single-skill-reports) |
| [2E. Code intelligence and semantic MCP](docs/project-history/apollo-audit-ledger.md#batch-2e-code-intelligence-and-semantic-mcp) | 2E.1–2E.7 | [Shared navigation, optional backends and scoped delivery](docs/code-intelligence.md) |
| [3A–3C. Product experience](docs/project-history/apollo-audit-ledger.md#closure-3-internal-packets-product-experience-and-engineering) | P04.1–4, P05.1–3, P06.1 and P06.3–5 | [Guided workflow, Office, review and examples](docs/workflow.md) |

### Dependency-ordered delivery packets

See the [original G01–G11 dependency map](docs/project-history/apollo-audit-ledger.md#dependency-ordered-delivery-packets), [P08 delegation](docs/project-history/apollo-audit-ledger.md#p08--apollo-as-a-local-mcp-server-o11), [P10 execution](docs/project-history/apollo-audit-ledger.md#p10--collective-execution-and-bounded-adaptive-policy-o21-o23), [P11 partial implementation](docs/project-history/apollo-audit-ledger.md#p11--scientific-evaluation-and-research-lab-o22-o23) and [P12 release boundaries](docs/project-history/apollo-audit-ledger.md#p12--full-end-goal-integration-and-release-acceptance-g11). The [feature map](docs/feature-map.md) covers supported behavior. [Research index](docs/research-index.md) and [decision log](docs/project-history/apollo-decisions.md) preserve rationale.
