# Apollo Cast architecture

The Python CLI and loopback UI share local assignment, planning, and review code. Team Builder saves assignments and plan drafts. Live Office reads the execution journal and submits the same approval and control requests as the CLI.

See [current operations](feature-map.md#agent-operations-and-everyday-use), [collective execution](collective-execution.md) and [local delegation](local-delegation.md) for implemented boundaries. The [target architecture](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels) and [harness design](harness-design.md) explain the decisions and alternatives.

## From assignment to handoff

| Stage | What Apollo Cast records or verifies |
| --- | --- |
| Prepare | Creates selected project paths. Team Builder stores saved assignments, profiles, drafts, and catalog data in the project database. External delegation grants and proposals are separately issued and pinned to saved drafts. |
| Plan | Resolves the saved assignment revision, Git commit, job owners, prerequisites, effective runtime, exact paths, tool pins and inputs, and the review checkpoint. Approval binds those values to one digest. |
| Execute | The scheduler atomically acquires capacity, checks readiness, and records each attempt. It validates dependency evidence before handing it to another job. |
| Deliver | Scoped edit proposals become local patches. The scheduler seals compatible edits in a disposable Git index. Candidate checks and source-blind acceptance bind to the resulting tree. |
| Review | Apollo Cast joins evidence to the frozen plan and presents it to an independent reviewer. The human verdict binds to the exact handoff. An eligible approval can be exported. |

[Plan structure](run-engine.md) · [Bounded quorum and requests](collective-execution.md#optional-result-quorum-and-preapproved-in-run-requests) · [Review checkpoints and amendments](run-review.md) · [Handoff export](issue-intake.md#export-an-approved-handoff)

## Local state

| Location | Contents |
| --- | --- |
| Project `.orchestrate/builder.sqlite3` | Assignments and revisions, team profiles, plan drafts, issue snapshots, catalog definitions, grants, tool receipts, immutable research registry versions, experiment intents and dispatch receipts, and scoped external delegation grants, hashed credentials/leases and proposals. |
| Execution workspace `.orchestrate/runs/execution.sqlite3` | Frozen plans, approvals, scheduler state, attempt and event history, review decisions and unique delegated proposal-to-run mappings. |
| Project `.orchestrate/runs/artifacts/` | Scoped input snapshots and local report or patch artifacts, organized by run and attempt. Each nested project keeps its own artifacts when projects share a journal. |
| Per-account Apollo Cast state | Named editor workspaces, registered execution workspace roots, and durable admission leases. |

The execution workspace is the project by default. For multiple projects it can be a shared prepared parent. Each admission binds to the workspace journal's generation, physical file, and attempt checkpoint. A missing, replaced, or rolled-back journal blocks starts while leases are outstanding. Settle active workers and admissions before copying or restoring databases. Reconciliation needs the same account registry, workspace, and journal. [Parallel work and recovery](run-engine.md#parallel-work)

## Execution boundaries

**Today.** Apollo owns assignment, admission, recovery and review. The installed agent controls its conversation and internal tools. A local check runs directly under its approved contract. [Route capabilities](../run_engine/capabilities.py) currently exclude steering, compaction, fork and resume.

**Planned.** Keep those wrappers. Add an [Apollo-controlled turn loop](harness-design.md#running-a-coding-turn) for direct model calls within the same admitted attempt. Both routes use the [task inbox](harness-design.md#message-intake-and-ordering), journal, usage reservations and review path. Distinguish what Apollo enforces, what it can observe and what remains opaque. Refuse a route when required control is missing.

In 2F, record the attempt before dispatch. A missing acknowledgement leaves delivery uncertain until the runtime confirms whether work started. Separate recovery of an unstarted assignment from reconciliation of an external effect. A change to the goal, route or authority requires amendment and renewed approval. See the [release source comparison](competition-threats-2026-12-23.md#who-owns-the-next-action).

- The external stdio MCP bridge creates only bounded proposals. Operator CLI and authenticated local Office preview/approval go through the existing journal, followed by a separate start and exact reviewed handoff. No browser-token reuse, independent execution engine, general peer messaging or native process identity attestation. [Local delegation](local-delegation.md)

- Typed graph plans freeze exact allowed content routes independently from reporting and ordering; the scheduler verifies them before dispatch. Optional quorum waits use the same job DAG and journal claims: first-passing selected evidence is pinned at admission, and a report may choose only already approved correlated request slots, including a subsequent frozen round. An optional durable deadline closes unadmitted slots and excludes late results; addressed mode releases only the selected recipient text. Metadata observers and candidate comparisons consume the same trace and review records; explicit controls use their own admission and review paths. No general live mailbox, native-session suspension, implicit grants or automatic candidate approval. [Typed collective execution](collective-execution.md)
- A tool run uses a pinned check and validated arguments. For a harness job, the plan records which parts of the assignment, seat guidance, committed files and prerequisite results the seat can receive. The scheduler applies that selection before dispatch. Material supplied to the harness goes to its configured inference provider. [Seat context](user-guide.md#choose-what-each-seat-receives) · [Tool catalog](tools.md) · [Harness support](harness-qualification.md)
- An edit attempt proposes complete text for approved destinations. Apollo Cast validates the paths and content, and materializes the local candidate apart from the project's index and working files. An approved source-blind acceptance job sees only its approved instructions and selected numeric or boolean observations from checks of the exact tree. [Scoped edits](run-engine.md#scoped-source-edits) · [Source-blind acceptance](run-review.md#review-a-combined-source-change)
- Live Office reconstructs recorded state from events. Studio uses Canvas 2D with procedural characters and a fixed isometric view. Hierarchy has the same evidence and controls and works when Canvas 2D is unavailable. [Live Office](live-office.md) · [Loopback API](live-office-api.md)
- Review previews bound and filter the displayed text. Approval and export revalidate the recorded evidence against its full content digest. [Evidence API](live-office-api.md#evidence-references)

The [run trace](live-office.md#read-a-run-trace) is a local journal projection. Attempts sit inside jobs, while a handoff links two attempts that may belong to different seats or runs. This uses the distinction between a parent operation and a causal link in [OpenTelemetry traces](https://opentelemetry.io/docs/concepts/signals/traces/). The Office groups repeated activity and keeps individual events inspectable, a pattern also used in [Langfuse agent graphs](https://langfuse.com/docs/observability/features/agent-graphs).

Research Lab uses the project registry and the same approved run and review records. It dispatches only eligible built-in local checks after exact registration and separate consent. Retained candidate analysis is read-only. Scientific comparisons preserve missing evidence, resource coverage and blocked routes. Experimental optimization ranks eligible configurations and can propose bounded allocation changes, but does not start runs, expand grants or change defaults. Separate held-out task blocks and exact reviewed policy transitions prevent development observations from silently becoming production policy. This deliberately sacrifices automated exploration of unavailable routes rather than manufacture comparative evidence. [Research Lab](research-lab.md) · [Experimental optimization](research-lab.md#experimental-optimization-g10).

The current runtime and delegation mechanisms keep admission separate from model reasoning. Final metadata rechecks and dispatch-bound process evidence reduce ordinary drift and ambiguous recovery, but are not an atomic executable or OS sandbox guarantee. External credentials authorize scoped requests, not arbitrary native capability; rotation is not cancellation of an already approved run. Scoped memory and candidate recovery use retained evidence and fresh approved plans rather than claiming to restore hidden native state. [Platform foundation](platform-support.md#g01-reconciliation) · [Delegation](local-delegation.md) · [Cognitive foundation](cognitive-foundation.md).

<a id="planned-project-memory"></a>

## Project memory

The journal owns actions and scoped note versions. Only explicitly shared [account preferences](run-engine.md#memory-in-chat) live in the local registry. Plans pin references and resolve them at the recipient boundary. [Project memory](code-graphs-and-memory.md#what-the-cast-remembers) owns decisions and their effective dates. [Context construction](harness-design.md#building-the-next-context) selects a permitted view for each recipient. Recheck eligibility and approval on a model switch. Imported notes and background summaries remain proposals until reviewed.

<a id="semantic-code-intelligence-proposal"></a>

## Semantic code intelligence

**Current boundary.** [Scoped retrieval](../run_engine/retrieval.py) searches approved text. [Structural hints](../run_engine/foundation.py) use Python syntax. The [MCP endpoint check](../team_builder/mcp_check.py) can initialize a server and list tools with consent. [External inventory](../run_engine/capabilities.py) confers no execution grant. Apollo's own MCP servers and its exact native CSV grant do not give agents general access to an IDE.

**[Batch 2E](code-intelligence.md)** adds an explicit report input. The planner freezes one scoped SCIP query or reuses a consented IntelliJ observation. Source-blind seats and delegated reports cannot receive this input. The scheduler and journal retain the existing approval boundary.

| Report delivery | Enforcement and evidence |
| --- | --- |
| Restricted MCP read | A Codex report can request its exact frozen result once over stdio. The scheduler requires the local helper audit and a corresponding tool completion. No interactive connection to the IDE is exposed. |
| Apollo-managed evidence | The report prompt includes bounded locations and coverage. Context proofs and the dispatch event bind the input. |

The [navigation contract](../run_engine/navigation.py) binds the commit, selected files, backend revision and query. The [SCIP reader](../run_engine/scip.py) caches one artifact with per-query scope. The [IntelliJ adapter](../run_engine/intellij.py) checks disk state around the call and requires separate project-wide inspection consent for callers. The operator asserts saved IDE state. Incompatible routes fail closed. To revert to lexical retrieval, remove the selection and review the changed plan.

An index build or language-server import may execute project code or fetch dependencies. Review that authority separately. Exclude writes, refactoring, terminal, database and debugger access from navigation grants. Static references cannot establish runtime wiring or replace independent acceptance checks. See [backend options and evaluation](scientific-research.md#semantic-navigation-experiment).

## Why the boundaries matter

| Decision | Benefit and cost | Where it is enforced |
| --- | --- | --- |
| Store navigation hints by project and saved revision | A user can resume a task without saving its content in browser storage. A stale selection is discarded when the underlying work changes. | [Builder](../team_builder/web/builder.js) and [plan drafts](../team_builder/plan_drafts.py) |
| Keep reporting lines separate from dependencies and disclosure | A reviewer can wait for a task without receiving its private inputs. The planner has to validate each relationship separately. | [Planner](../run_engine/planner.py) and [context](../run_engine/context.py) |
| Scope a native skill to one attempt | A narrow manifest, private directory and exact version limit what can load. Skills requiring extra files or tools are unsupported. | [Skill adapter](../run_engine/native_skill.py) and [dispatch](../run_engine/scheduler.py) |
| Register a Python check separately from execution | A reviewed version remains reproducible. Local Python still has the operating system authority of its user, so a reviewer must trust the script and any code it imports. | [Registry](../tool_catalog/registry.py) and [project checks](../tool_catalog/project_checks.py) |
| Derive Office counts from saved tasks | Switching rooms or paging a large roster cannot change scheduling. Other sessions need an explicit refresh. | [Run projections](../team_builder/runs.py) and [Office](../team_builder/web/office.js) |

The [design rationale](design-research.md) and [collective execution model](collective-inference.md) describe alternatives. The [feature map](feature-map.md) records the current boundary.

<a id="planned-task-ownership-and-execution-modes"></a>

## Task ownership and execution modes

One capable agent owns an ordinary engineering task from investigation through delivery. The owner keeps the goal, decisions, unresolved questions and evidence across attempts. A helper returns scoped findings or a candidate to that owner. A transfer of responsibility is an explicit, recorded exception. No planner, implementer or reviewer handoff is required by default. Required independent checks, separation of duties and human approval still apply.

The [human decision view](swarm-ux.md#how-to-count-decisions) reads task, wait and effect records under the viewer’s permissions. It cannot grant authority or dispatch work on its own.

Ownership survives a fresh conversation. Continue the same session when supported and useful. If progress stalls, preserve the task record and consider a structured restart before adding workers. The existing [report restart](../run_engine/continuation.py) has a narrower scope and cannot resume arbitrary native sessions.

| Execution mode | When to choose it | What the owner does |
| --- | --- | --- |
| Single agent | Work is sequential, changes share state, or extra help has no demonstrated benefit. | Investigate, implement and run applicable checks. |
| Selective delegation | A specific uncertainty or independent check can be isolated. | Ask a bounded question, assess the returned evidence and integrate it. |
| Parallel independent tasks | Work can proceed concurrently with stable interfaces and disjoint writes. | Define boundaries and reconcile outputs with integration checks. |
| Competitive solution generation | Several plausible fixes exist and a meaningful check can distinguish them. | Isolate alternatives for the same problem, compare evidence and select one or reject all. |

**Automatic selection** is the proposed policy for choosing among these four modes. It is a policy, so the same scheduler, journal and admission rules apply. Check route eligibility first. Weigh dependency structure, task complexity, demonstrated model capability with the available tools, and remaining quota after reserving verification capacity. Unknown provider quota must stay visible. With weak evidence prefer an eligible solo route. If none is eligible, explain the constraint and request a decision. Retain explicit profile choices, custom graphs and checks-only workflows.

Reassess at a material change such as a new dependency, an inconclusive check or depleted quota. Record the reason and incremental cost. Only preapproved actions within the current plan and resource envelope may proceed. Changes beyond it require a revised preview and approval. Preserve mandatory checks even if discretionary work must stop.

[Guided planning](../team_builder/web/journey.js), [assignment creation](../team_builder/store.py) and [issue intake](../issue_intake/cli.py) share a single-owner fallback, **Graph / Focused solo**. Retain explicit profile choices, compatible project defaults, checks-only plans and saved assignments. A seat still requires a suitable configured route before execution. [Plan advice](../run_engine/advice.py) explains the selected graph, its dependency depth, writes, quota constraints and protected checks. Automatic switching among strategies remains a research goal.

<a id="planned-action-reconciliation"></a>

### Action reconciliation

When the project revision changes during recovery, keep the task identity and reconcile the original attempt against its approved revision. Require a fresh plan and approval before acting on the new revision. [Native session recovery](competition-threats-2026-12-23.md#when-the-reply-disappears) supplies context only.

[Task records](../run_engine/tasks.py) extend the existing journal. [Recovery](../run_engine/recovery.py) checks scheduler ownership and process exit. A stopped process cannot tell us whether a remote submission succeeded. A single owner remains responsible for resolving that question, including when a helper initiated the action.

Before a consequential dispatch, persist the action identity and its exact approved scope. Distinguish an undelivered request from an uncertain effect. If the response is lost after dispatch, block replay and check the original target using an authorized read. A confirmed effect settles once. Confirmed absence permits reconsideration only after the usual authority, freshness and capacity checks. If neither outcome can be established, preserve uncertainty and ask for human resolution. A cancellation request, new owner or recurring wakeup cannot clear the uncertainty. A target or argument change requires fresh approval.

The [current observer](../run_engine/task_continuity.py) rechecks a retained local MCP read against its exact arguments, attempt and receipt. Managed sessions have no qualified read-back for other external effects. Direct calls use `store: false`. A lost response can leave its charge and result uncertain. Keep these cases on hold. [Requirement links](run-engine.md#tasks-and-project-agents) bind each reviewed check to the exact handoff and task. A human still judges whether the evidence addresses the question.

## Read the implementation

| Source | Responsibility |
| --- | --- |
| [`orchestrate.py`](../orchestrate.py) | Clone-local entry point, setup and dispatch to the CLI commands. |
| [`team_builder/`](../team_builder/) | Assignment and profile model, local API, browser views. |
| [`run_engine/`](../run_engine/) | Planning, scheduler and recovery, harness adapters, delivery and review. |
| [`tool_catalog/`](../tool_catalog/) | Pinned tools, fixture checks, scoped sessions and receipts. |
| [`issue_intake/`](../issue_intake/) | Issue normalization, preview and local import. |
| [`tests/`](../tests/) | Python integration and unit coverage and Chromium browser scenarios. |
