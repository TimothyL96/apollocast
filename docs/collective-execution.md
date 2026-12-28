# Run a team with explicit dependencies and permissions

[Build the team](user-guide.md#design-a-custom-architecture) · [Choose inputs](user-guide.md#choose-what-each-seat-receives) · [Inspect a handoff](live-office.md#read-a-run-trace) · [Compare candidates](decision-policies.md)

Suppose a reviewer waits for two investigators and can read just one report. Give the reviewer two prerequisites and select one output to share. A reporting line alone does neither. If the reviewer should request clarification, approve the return channel and limits separately.

This guide describes the implemented manually configured collective path and bounded follow-up mechanisms. The [complete architecture target](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels) and [Custom builder design](design-research.md#custom-architecture-builder) are broader. See the [acceptance criteria](project-history/apollo-audit-ledger.md#dependency-ordered-delivery-packets). No additional model, paid service or intelligent picker is required to configure these primitives. Native dispatch still needs its existing qualified account, executable, source and tool permissions; a group is not an OS sandbox.

## Directional handoffs and fallback

In Architecture, add a seat by choosing a role or dragging it onto the diagram. A new seat starts without a parent, task dependencies or tool grants. Choose a group explicitly. Use the connection form to set each direction independently. The same draft validation and undo history cover pointer and keyboard changes.

For an ordinary report share, choose the smallest useful payload.

| Content policy | What reaches the receiving job |
| --- | --- |
| `none` | No channel for content. Keep a scheduling dependency separately. |
| `assignment-only` | The receiver waits for the prerequisite and works from its approved assignment without the earlier report. |
| `minimal` | Only the passing status in the report body. The handoff still identifies the job, attempt and source digest. |
| `targeted` | Excerpts selected by the approved retrieval query. |
| `custom` | One to sixteen top-level text fields named in `report_fields`. The report must be a JSON object within 8 KiB. Missing or repeated keys and non-text selections fail closed. |
| `full-authorized` | Authorized report content within the prompt budget. |

The three filtered share modes apply to ordinary reports outside request barriers. They cannot change standing instructions, release addressed messages, modify source-blind review or confer tool access. Filtering precedes retrieval and prompt assembly. Selected text can still contain sensitive information. Review what an author is allowed to put in each field.

For a follow-up question, set `minimum_replies` to require a matching status from that many distinct supplied respondents in the last round. Use either this threshold or a named `from_member`. The chosen question still binds an exact reply digest. Unknown and denied responses can trigger clarification without satisfying a requirement for available evidence.

For ordered fallback, set `series.first_success` to true. Choose two to eight distinct optional report seats watching the same source. Each may have a different approved task, event trigger or escalation role. A failed report lets the next eligible seat claim its own reserved slot. A passed report closes later slots with `settled-by-peer`. Skipped slots consume no activation. Interruption and cancellation cannot trigger a fallback through this rule. Do not combine it with a milestone chain. Success here means a report was produced. Independent evaluation and human review still govern delivery.

## Propose an action

Use `run RUN_ID --action-proposal FILE` with the usual project selection, or the [Office API](live-office-api.md#typed-action-previews). A file containing `{"kind":"rollback","options":{}}` asks Apollo to find a retained alternative after a verified regression. The response binds the run revision, reserve, proposed operation and destination. Use the destination’s own approval and execution flow. The proposal ID cannot start work.

| Kind | Options | Destination |
| --- | --- | --- |
| `continue`, `stop` | Empty object | Resume a paused run or cancel eligible work |
| `restart` | `job` | Retry with the original restart policy and remaining allowance |
| `replicate`, `investigate`, `retrieve`, `reassign`, `escalate` | `job`, `target`, and applicable `instruction`, `paths`, `query` | New report plan. Retrieval requires a query. Replication preserves the task. Reassignment requires a failed or blocked origin. |
| `delegate`, `disclose` | Managed `grant` or evidence `query` respectively | Reviewed child plan or exact evidence release |
| `capture`, `prune`, `restore` | Current `parent` after capture | Checkpoint history |
| `fork`, `promote` | Active `checkpoint` | Reviewed bundle or patch export after exact human approval |
| `verify`, `merge` | `checkpoints` array with this run first | Fresh plan for one exact recheck or compatible parents |
| `rollback` | Empty object | Fresh protected recheck of the uniquely eligible retained tree |

New checkpoints bind reported session openings, ordered attempts, cumulative claims including earlier amendments, protected evidence hashes and the work contract. Earlier checkpoints retain their original format. No restoration refunds claims, clones native state or discards rejected work.

When inspecting a failed or blocked delivery, Apollo automatically evaluates the active checkpoints in the project with the same base, goal and protected evaluator. A fresh undisputed failed check must identify the regression. Only one eligible alternative tree may become the recovery choice. The catalogue holds on missing evidence, conflicting results, over seven matching alternatives or over 256 other runs with checkpoints. Use an explicit ordered pool and reviewed decision when needed. Inspect the selected tree and failed receipts before approving a new plan. The failed run and working files stay unchanged.

## Limit requests and decide when to continue

For a requester with three approved responders, set **Maximum requests this round** to two (`"max_requests": 2` on the requester). Set the continuation’s minimum replies to one or two. Preview rejects limits that make the combined thresholds impossible, including when several continuations share requesters. The requester chooses the recipients at runtime. An over-limit report fails as a whole before any of its requests are released. Selecting too few can still block the continuation. The limit grants no new targets and does not release protected claims. Author rounds separately or [repeat a typed exchange template](#generate-follow-up-work-in-the-same-run).

For an observer or adaptive stage, choose a measure and enter an inclusive range. For example, `"resource_gate": {"metric": "reported_input_tokens", "minimum": 1, "maximum": 5000}` selects a stage only if all scoped measurements are available, their sum falls within the range and the other conditions pass. A missing field holds the stage. This controls a decision after settlement. It cannot prevent a provider from consuming more tokens.

In Office, **Inspect job and evidence graph** shows each task’s frozen context, source and write counts, check, request source and limits, observer subjects and adaptive inputs. Compare those with the recorded exchanges. [Search scoped inputs](cognitive-foundation.md#inspect-approved-inputs-and-claim-relationships) without sending another request.

For a candidate decision choose **More than half of contributing sources** (`"method":"majority"`). After eligibility checks, exclusions and vetoes, each distinct contributing source supplies one first preference. A 2–1–1 split abstains. A 3–1 split recommends the leading tree. Duplicate runs of the same tree cannot add weight to one ballot. Conflicting reuse of a source prevents selection. Use the same policy for declared or reviewed report ballots. Retain independent checks and human review.

## Configure an architecture

1. In Setup, select an assignment and open **Architecture** beside Crew Portrait and Hierarchy. Enable typed architecture explicitly. The existing reporting and dependency structure stays intact, but future cross-seat content disclosure becomes opt-in. Review the affected plan again. Legacy teams that are not converted retain their single-root contract and existing approved runs remain unchanged.
2. Use **Add seat** to add any compatibility role, including multiple roots. Select a seat to edit its reporting parent, ordinary seat context/instructions, runtime and task. Set a custom role label with allowed report, edit, check and/or observe behaviors. These restrict execution, not grant permissions; a base role still provides the existing defaults and independent reviewer constraints. Duplicate a seat configuration without copying its parent, dependencies, groups, channels, job scope or tool pins.
3. Create nested groups and set direct members and group parents explicitly. Each seat has at most one direct membership; a group's channels expand to its descendant seats. Overlapping or empty endpoint expansion, group/reporting/dependency cycles, duplicate channels and self-channels fail validation.
4. Choose endpoints in the connection inspector or drag one endpoint tile onto another to prefill the form. Choose the direction, channel kind and pass-on policy. Use two-way sharing or request + reply-only to generate a pair of directed channels, then adjust each independently. Observe channels are metadata-only. Edit or remove an existing connection explicitly; when removing a paired request, remove its reply first. A seat with group/channel/subscription references cannot be removed until these are resolved. Saving or drawing an arrow does not dispatch work.
5. Select the reporting, dependency, channel or observation layer to reduce visual clutter. Auto-arrange changes only the derived layout (two/three columns), not the underlying topology. The endpoint/connection forms work without drag. Semantic graph edits are validated by the same local assignment preview API before they enter the unsaved draft. Undo/redo covers up to 30 graph-editor edits within the same assignment/revision; it resets if other draft changes would make restoration ambiguous. Ordinary seat editing uses the existing inspector.
6. Save the assignment, then save its team as a named profile if desired. Graph profiles use portable version 5; existing versions 1–4 retain their earlier meaning. The versioned component library supports custom role definitions, rootless team composition and graph pin/restore; use the Architecture editor for directed channels and groups, then pin the resulting named profile. The team template retains typed seat dependencies, graph and role behaviors; task-specific scopes, notes, plan jobs and grants are not portable. Runtime settings remain per seat. Review the exact frozen plan before approval and Start.

## Bind a role to a task

A custom role can add one optional `binding` to its existing allowed behaviors. For example, `{"label": "Risk investigator", "behaviors": ["report"], "binding": "investigate"}` accepts a report with no incoming report content. The planner checks every job assigned to that seat and checks the binding again when validating the frozen routes. Omitting the binding preserves the existing behavior list. A binding never adds a tool, grant or recipient.

| Binding | Required behavior | Job constraint |
| --- | --- | --- |
| `investigate` | report | No disclosed prerequisites, MCP, request gate or request budget, reviewed reply, fresh-action input or structured restart. |
| `implement` | edit | Scoped edit job. |
| `verify` | check | Deterministic tool job under its existing grant. |
| `observe` | observe | Explicit metadata observation with approved subjects. |
| `consolidate` | report | At least two disclosed inputs even at the minimum quorum. No MCP or request budget. |
| `adjudicate` | report | Source-blind acceptance on the existing restricted reviewer route. The human decides delivery. |
| `delegate` | report | Bounded requests with an explicit `max_requests`. Only already approved jobs can respond. |
| `seek-information` | report | Open a bounded request without prior disclosures or continue from a typed reply quorum. |
| `answer-request` | report | Accept an addressed question from the designated requester only. No outgoing request budget. |
| `preserve-context` | report | At least one disclosed input. No MCP or request budget. Saving anything to memory requires separate authority. |

In the role editor, open **Required input and limits**. A role can require one effective input group with `required_input` (`source`, `targeted_retrieval`, `dependency_outputs`, `observer_metadata` or `acceptance_observations`). This checks the approved route. It cannot guarantee that the selected material contains an answer. A dependency requirement must survive the smallest permitted quorum.

A check-only role can pin `check_tool` to an exact version. Restoring the role never grants the tool. Set `max_jobs` from 1 to 500 to count every planned task per seat, including generated and optional slots. With `max_attempts_per_job` from 1 to 3 the plan needs an explicit cumulative contract with an equal or lower attempt limit. Preview rejects an incompatible plan before approval.

For example, a responder for two question rounds can use `{"label": "Check the question", "behaviors": ["report"], "binding": "answer-request", "required_input": "dependency_outputs", "max_jobs": 2, "max_attempts_per_job": 1}`. A third reserved question for that seat exceeds the limit even if the requester stops early.

For each group, optionally set `max_members` and `max_jobs` to integers from 1 to 500. Both include all nested groups. The first bounds assigned seats, including replicas. The second counts every planned job, including optional slots and jobs generated by repeated exchanges. Retry costs and simultaneous work still use the work contract and scheduler limits.

The operator graph returns `execution.views` for assignment, authority, context, repository, observation, candidate, evidence, communication and dependency. Each view reports up to 256 planned edges, its full total and coverage. A repository endpoint is a digest of the baseline and approved path so that readers can compare shared inputs and writes without exposing filenames. The separate observed section shows bounded journal exchanges and references. A planned edge cannot establish that a process read a file, a provider enforced a restriction or a recipient saw a message.

## Graph contract

The optional `team.architecture` object is independent from `nodes[].parent`, `nodes[].needs` and job `needs`. Its version is 1. Seat/group/edge identifiers are lowercase graph identifiers; job IDs retain the existing job ID grammar. The following example assumes `alpha`, `beta` and `watch` are defined seat IDs and `watch` has `custom_role: {"label": "Observer", "behaviors": ["observe"]}`.

```json
{
  "version": 1,
  "groups": [
    {"id":"population","label":"Independent investigators","parent":null,"members":[]},
    {"id":"branch-a","label":"Investigation A","parent":"population","members":["alpha"]},
    {"id":"branch-b","label":"Investigation B","parent":"population","members":["beta"]}
  ],
  "edges": [
    {"id":"ask","kind":"request","source":"alpha","target":"beta","pass_on":"full-authorized"},
    {"id":"answer","kind":"reply","source":"beta","target":"alpha","pass_on":"targeted"},
    {"id":"watch-population","kind":"observe","source":"population","target":"watch","pass_on":"none"}
  ],
  "observers": [
    {"seat":"watch","mode":"advisory","cadence":"final","events":["attempt-failed","attempt-passed"],"limit":25}
  ]
}
```

| Channel | Implemented behavior |
| --- | --- |
| `share` | Selected approved prerequisite content from origin to recipient. A reverse channel must be configured separately. |
| `request` | A completed ordinary requester report is selected by a preapproved responder job. No live native RPC or session suspension. |
| `reply` | A later ordinary requester job selects the responder's output and identifies the original request job. No independent reverse initiation. |
| `delegate` | An explicit allowed request direction for the fixed-draft external or reviewed managed report proposal route in graph mode; no arbitrary native child dispatch. See [local delegation](local-delegation.md). |
| `observe` | Subject-to-observer metadata subscription. No raw source, report content or implicit global visibility. |

`none` denies content; `full-authorized` allows explicitly selected existing authorized output, subject to the seat context and artifact checks; `targeted` additionally requires an ordinary report job's `retrieval_query`. Neither an edge nor a role label changes tool or file grants. Expanded channels are bounded to 2,000 and group nesting to 16. No automatic forwarding, information-flow noninterference claim, or native host sandbox is implied.

## Request and reply in a plan

Graph-mode ordinary jobs disclose no prerequisite outputs by default. An approved job can wait for a prerequisite without seeing its output. To select content, list exact prerequisite job IDs in `disclose` and configure matching channels. `routes` maps selected job IDs to `share` (default), `request`, or `reply` with the original request job ID. Source-blind acceptance retains its fixed evidence channel and requires corresponding allowed graph sharing; tool jobs do not consume graph message content.

This plan excerpt assumes the graph above, eligible ordinary report seats, and an approved native report route. It does not launch work; use the normal [plan and approval workflow](run-engine.md).

```json
{
  "jobs": [
    {"id":"ask-job","seat":"alpha","kind":"harness","instruction":"Ask for a targeted investigation.","paths":[]},
    {"id":"respond-job","seat":"beta","kind":"harness","instruction":"Investigate the request and report evidence.","paths":[],"needs":["ask-job"],"disclose":["ask-job"],"routes":{"ask-job":{"kind":"request"}}},
    {"id":"read-reply","seat":"alpha","kind":"harness","instruction":"Inspect the selected response.","paths":[],"needs":["respond-job"],"disclose":["respond-job"],"retrieval_query":"evidence","routes":{"respond-job":{"kind":"reply","request":"ask-job"}}}
  ]
}
```

The planner resolves exact routes, validates a real prior request and unique correlated reply, and freezes `graph_routes` with the ordinary job manifest. Approval and execution recompute these records and verify seat context. Both Setup and Office plan previews expose the selected exchanges. Trace annotates validated prepared/dispatched handoffs with channel policy and correlation; it does not infer actual model attention or native data exposure. Internal report exchanges may be predeclared DAG handoffs or the separately approved deferred managed-report path below; external fixed-draft requests are also supported. Communication configuration may contain cycles; mandatory execution prerequisites may not. The bounded external delegation reply can additionally carry an operator-released evidence excerpt (see [local delegation](local-delegation.md#progressive-evidence-requests)). The bounded in-run quorum/request protocol below additionally supports deadline and addressed-message handling. No general live mailbox, arbitrary generated child task or native suspend/steer is implemented.

## Inspect observers and candidates

An observer is optional. One or multiple observer seats can subscribe to explicit subjects/groups using separate observe channels. The configuration supports passive or advisory inspection, live or final cadence, an event allowlist and per-inspection limit (1–100). The operator can inspect the real event projection from Office's planned collective architecture or headlessly:

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --collective
python -I orchestrate.py run RUN_ID --project PROJECT --collective --observer watch
python -I orchestrate.py run RUN_ID --project PROJECT --collective --observer watch --after CURSOR --through WATERMARK --limit 25
```

The first command shows configured relationships only. Observer pages are derived from the recorded trace at the specified cursor/watermark. Final cadence returns no observations until a terminal state at that watermark; pages may contain no matching events. Advisory mode may emit deterministic inspection proposals on failure/interruption/blocker events. The operator projection itself never invokes a model, changes another seat's instructions, admits an action, accesses raw artifacts or automatically intervenes. Observation of a seat with no jobs does not create fictional activity. The operator-only view is not delivery to a native observer session. A separate explicitly scheduled observer job is described below.

For independently approved combined-candidate runs with the same project, base, goal, criterion definitions and protected deterministic evaluator, compare the verified handoffs:

```sh
python -I orchestrate.py run RUN_A --project PROJECT --compare-candidate RUN_B
```

Repeat `--compare-candidate` for up to eight total runs. The Office also offers a comparison form on reviewed candidate runs. The existing review engine reconstructs the candidate and validates evidence, eligibility, criterion states, supersession and any recorded human verdict. Duplicate eligible trees count once. No eligible tree produces no recommendation; one eligible tree can be identified; multiple distinct eligible trees cause abstention. Changed evaluator contracts are rejected. This comparison is read-only: no selection verdict, patch application or automatic promotion is performed. Candidate lifecycle operations are separate exact-preview actions below. Human review and exact verified export still own final delivery. When the selected pool contains independently reconstructed completed passing and failing receipts for the same exact Git tree and pinned protected check, comparison records the conflict and holds every copy of that tree from recommendation. The exact run/job/attempt/receipt identities are inspectable; no check output is redistributed. An excluded run or preference ballot cannot hide that counterexample within the selected pool. Stale, superseded, invalid or non-completed process evidence is not a verified contradictory exit. This does not globally reject the tree, automatically rerun a check or waive normal review.

## Follow-up: topology starters and bounded execution

The built-in Profile library now includes eight `Graph / ...` starters: Focused solo, Fresh refinement, Independent challenge, Discovery, Maker-checker, Hierarchical handoff, Competing populations and Bounded hybrid. They are editable topology/role templates, not executable plans, model recommendations or grants. Save a custom version, select exact tasks and permissions, and review its effective plan. Legacy built-ins and existing user-defined names retain their selection precedence. A configured population is not evidence of independent native sessions or an isolated candidate workspace.

### Schedule a metadata-only observer

The existing restricted report route supports a static observer activation with custom `observe` behavior and explicit `observe_jobs`. Its exact passing ordinary prerequisites must match live observer channels and subscriptions; its cumulative work contract reserves an ordinary activation. For example, with a configured `watch` observer and a live channel from `alpha` to `watch`, a job can select `ask-job`:

```json
{"id":"inspect-ask","seat":"watch","kind":"harness","instruction":"Assess the selected lifecycle events only.","paths":[],"needs":["ask-job"],"disclose":[],"observe_jobs":["ask-job"]}
```

Configure the observer seat without optional context, source, tools or guidance. It receives only allowlisted bounded lifecycle metadata for selected passing attempts, not their raw events, reports or source. No candidate/edit, native MCP, source-blind check, retry/restart context or amendment carry-forward is permitted by this narrow path. Prepared/dispatched evidence records the observation digest, selected jobs and event counts. The existing restricted adapter must be qualified before actual native use; the fixture uses local synthetic subprocesses. This is not live interruption, failed-subject dispatch, an intervention grant or a claim of native sandboxing.

An observer might occupy a seat that also owns the task. Check [the recipient preview](readiness.md#read-the-preview-status) before approval. A metadata-only job must stay outside the owner's private messages, selected notes and decisions. The [observer fixture](../tests/test_collective_runs.py) compares the preview to the prompt for this case.

For an optional isolated metadata observer, add `"observer_trigger": {"events": ["attempt-failed"], "minimum": 1}` to its job alongside `observe_jobs`. All selected distinct subjects must settle under the one-claim contract; the observer runs only if the subscribed terminal events meet the threshold. Its dependencies are metadata waits, not report disclosure. The exact decision is retained for operator review; the model sees only subscribed event metadata, matched subject IDs and the threshold summary. Unmatched observers skip without a claim. Required failures remain failures. This is a single settled-subject trigger, not repeated polling or context-pressure monitoring.

### Compare and preserve explicit candidate decisions

See [decision safeguards](decision-policies.md) for shared sources, minority objections, minimum margins and reversed presentation checks.

Use the Office comparison inspector or a JSON decision document with `alternatives` (other reviewed run IDs), `policy` and optional `parent` (prior saved decision digest). `policy.method` is `evidence-only`, `preference` (plurality) or `ranked`. The latter two take operator-declared ballots with `voter`, `source` (a 64-character cited digest), `ranking` and `veto` (ordered candidate run IDs); `required_voters`, `veto_voters`, `minimum_sources` and `excluded` are optional controls. Exclusion affects the recommendation view only; restoring an alternative in a successor decision retains all canonical evidence. For the evidence-only method, a document can be as simple as `{"alternatives": ["OTHER_RUN_ID"], "policy": {"method": "evidence-only"}}` with the real run ID substituted.

```sh
python -I orchestrate.py run RUN_A --project PROJECT --candidate-decision decision.json
python -I orchestrate.py run RUN_A --project PROJECT --candidate-decision decision.json --save-decision PREVIEW_DIGEST
python -I orchestrate.py run RUN_A --project PROJECT --decision-id SAVED_DIGEST
```

Eligibility comes from the same protected reviewed candidate reconstruction before preferences. Duplicate eligible trees cannot increase preference weight; repeated identical cited preferences count once, conflicting reuse or insufficient distinct cited preferences abstains, required voters must be present, and authorized vetoes apply across copies of a tree. Claimed source digests are **operator declarations**, not independently authenticated model votes or proof of statistical independence. Saved records are immutable project-local advice with optional parent lineage and revalidation; stale advice remains historical. No recommendation approves, exports, prunes or merges source.

### Advance a bounded retry rule

An ordinary plan with a cumulative `work_contract` can optionally pin `retry_policy`:

```json
{"mode":"rule","jobs":["check-job"],"max_retries":2,"cooldown_seconds":0,"repeat_failure_limit":2}
```

`jobs` is an ordered list of ordinary report/check leaves; edits, observers, protected candidate/acceptance and native-tool jobs are excluded. `propose` mode only previews. `rule` mode permits an explicitly advanced, exact preview-bound retry using the existing admission path. `automatic` mode must be frozen at plan approval; the foreground scheduler can advance an eligible ordinary failed leaf only after its own exact terminal settlement. Correlated waits, gated slots, managed replies, fresh actions and structured restart are excluded from automatic retry. Changed revisions, verdicts or unavailable authority stop the controller; no timed background work is scheduled. No pending launch, supersession or human verdict may exist; current inputs, protected capacity and revision are checked again. Accepted manual retries count toward the same step bound, even if launch is uncertain. The repeat circuit breaker compares observed failure/receipt fingerprints, not semantic progress. Optional `cycle_window` (integer 2–8) additionally holds repeated alternating terminal-failure patterns across eligible leaves; it does not infer semantic regressions or roll back source. A positive cooldown stops the foreground controller; it does not poll or schedule future work.

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --policy
python -I orchestrate.py run RUN_ID --project PROJECT --advance-policy PREVIEW_DIGEST
python -I orchestrate.py run RUN_ID --project PROJECT --run-policy PREVIEW_DIGEST
```

Use one of the last two commands, not both against the same preview. `--run-policy` is an explicitly invoked bounded foreground sequence using the same scheduler, not a background controller. A successful control invocation means the step was admitted, not that the task passed. Office exposes inspection and one-step advance. Automatic settled-leaf retries carry their policy proposal and scheduler origin in the trace. There is no automatic expansion, broader intervention, budget grant, native continuation or rollback of source changes.

## Candidate checkpoint lifecycle and checked merge

An operator can capture the current independently passing reviewed candidate handoff into a project-local checkpoint catalogue, prune its availability, or restore the same still-valid candidate. Every operation previews a digest and saves an exact successor with the prior checkpoint ID (`parent`); 64 revisions per run are allowed. Capture and restore reconstruct and revalidate the current handoff, protected evaluator, base, patch and tree. Pruning removes eligibility from this catalogue, not source files, original run artifacts or historical evidence. This is not native session rollback. A changed handoff cannot replace the captured snapshot within this run's catalogue; create a new independently reviewed run for a new checkpoint identity.

Create `capture.json` containing `{"action":"capture"}`. For subsequent transitions use `{"action": "prune", "parent": "CURRENT_CHECKPOINT_ID"}` or `{"action": "restore", "parent": "PRUNED_CHECKPOINT_ID"}` in a new document, using the actual IDs. Office's Candidate checkpoints inspector also supports the exact preview/save sequence.

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --candidate-checkpoint capture.json
python -I orchestrate.py run RUN_ID --project PROJECT --candidate-checkpoint capture.json --save-checkpoint PREVIEW_DIGEST
python -I orchestrate.py run RUN_ID --project PROJECT --candidate-history
```

A current active checkpoint with the exact human-approved handoff can be exported as a portable Git fork artifact. The bundle contains only `refs/heads/apollo-candidate`, requires its exact original base commit and is limited to 16 MiB. The preview binds the current run, attempt and receipt identities for every fresh passing protected check on this tree. A carried result alone cannot authorize export. Generate a new preview if an earlier digest lacks these identities. Apollo builds the bundle in a disposable repository, reopens the exact bytes in a second one and verifies the ref, commit, sole parent and tree against the approved candidate. This step neither checks out nor executes candidate code. Inspect the preview, then redirect binary stdout to a new file. Import into a separate repository that contains the required base if desired; no existing branch, working tree, budget, permission or session is changed or transferred by Apollo.

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --candidate-fork CHECKPOINT_ID
python -I orchestrate.py run RUN_ID --project PROJECT --candidate-fork CHECKPOINT_ID --fork-approve PREVIEW_DIGEST > candidate.bundle
git bundle verify candidate.bundle
git bundle list-heads candidate.bundle
```

For two to eight distinct active checkpoints, prepare `merge.json` with `{"checkpoints": [{"run": "RUN_A", "checkpoint": "CHECKPOINT_A"}, {"run": "RUN_B", "checkpoint": "CHECKPOINT_B"}]}`. Use the first run as the anchor. Both parents must be current, have independently passing protected evidence, share the exact base, goal, criterion definitions and protected evaluator, and have disjoint compatible paths (including case and path-prefix collisions). Same-path changes are refused, not heuristically resolved. The preview reconstructs the combined tree and records its target and source provenance; it cannot be exported as a verified delivery.

```sh
python -I orchestrate.py run RUN_A --project PROJECT --candidate-merge merge.json
```

Office also previews this operation and shows the merge job fragment when the text edit fits existing source, output and write bounds. To execute, prepare a **fresh ordinary plan** on the same base with one eligible edit seat and the same goal, criteria and protected candidate checks. Copy the exact preview `write_paths` into `paths` and `write_paths`, copy `new_paths`, and attach `merge: {"checkpoints": [...], "approval": "PREVIEW_DIGEST"}` to that edit job. The normal JSON import/plan editor preserves pinned parents and destinations. No additional ordinary work, prior-result satisfaction, amendment, native tool use or delegation is supported on this deterministic route. Preview and approve the whole new plan, then explicitly start it. The scheduler revalidates active parents, reconstructs the exact edit proposal locally without native preflight or dispatch, and runs fresh protected checks on the combined candidate. No parent passing receipt can satisfy the new checks. The new candidate requires its own human verdict before export. A pruned/stale parent blocks future reconstruction; a separately completed and verified child retains its own evidence. Larger merges may have a valid unverified preview but be ineligible for execution under these bounds.

### Exact candidate rechecks and evidence-directed decisions

To recheck one active, independently passing reviewed checkpoint rather than merge several, use the same `--candidate-merge` preview with `{"recheck": true, "checkpoints": [{"run": "RUN_A", "checkpoint": "CHECKPOINT_A"}]}`. Copy its exact job fragment including `recheck: true` and approval digest into a fresh plan. Keep the original baseline, goal and all original protected criteria; add separately authorized pinned distinguishing checks if needed. This deterministic reconstruction must produce the original exact target tree. It cannot regenerate an edit or inherit a passing receipt. Repeat independently for every originally eligible tree. A failing fresh check is useful discriminating evidence, not authorization to export that candidate.

A candidate decision can then use `{"alternatives": ["RUN_B"], "policy": {"method": "distinguishing-checks", "investigations": ["RECHECK_A", "RECHECK_B"]}}`. These investigations must be distinct from the original candidate runs, have matching expanded evaluator contracts and cover every originally eligible distinct tree with fresh verified checks. At least one new pinned check is required. Exclusions cannot hide a counterexample. Contradictory retained evidence, incomplete coverage or more than one passing tree holds or abstains; a unique passing tree yields advice only. The Office comparison inspector and decision record show the exact check matrix, observations and conflicts. Human review and the original mandatory checks still control acceptance/export. This is a deterministic discrimination route, not automatic acquisition or a claim of statistical independence. See the [integrated fixture](../tests/test_collective_integrated.py).

With a saved preference as parent, you can [measure that choice against separate checks](decision-policies.md#measure-a-saved-choice-against-additional-checks). The default assessment requires the preference and protected recommendation to agree.

## Observer-attributed bounded retry

An advisory observer with an explicit subject subscription to the current failed attempt's lifecycle event can propose the already pinned retry rule. Passive, unrelated or stale observations cannot do so. This is an operator-confirmed control, not independent observer authority or an instruction to a native session. Use the Office observer inspector or:

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --observer-retry OBSERVER_SEAT
python -I orchestrate.py run RUN_ID --project PROJECT --observer-retry OBSERVER_SEAT --observer-approve PREVIEW_DIGEST
```

The exact observer proposal binds its observation event, failed attempt, run revision and current ordinary retry proposal. The same existing capacity, step, cooldown and repeated-failure protections are checked again at admission. The accepted control retains observer attribution in Trace; an earlier accepted control cannot be relabeled. A retry admission is not a task-success claim. No other interventions, native steering or automatic permission change are provided by this route.

## Optional result quorum and preapproved in-run requests

A typed ordinary report continuation can wait for all required dependencies and a threshold of optional ordinary reports without claiming a process or holding a native session. Add the following to its existing job specification (with matching graph grants and `disclose`/`routes` as appropriate):

```json
{"needs":["required","fast","late"],"quorum":{"members":["fast","late"],"minimum":1}}
```

Use a cumulative `work_contract` with `participation: "minimum"` or `"adaptive"`, explicit required jobs including the continuation and all hard prerequisites, `max_attempts_per_job: 1`, and a total reserve for every required job **and** every quorum member. Members are distinct ordinary report seats and cannot be mandatory review evidence, another job's hard prerequisite, another quorum's member or a protected check. A member's prerequisites must be required. A continuation may have other required dependencies; their failure still blocks it. By default, the threshold selects the first N verified passing member reports in journal order at the claim. Typed replies can [require named sources](#require-a-specific-reply). The selected attempt/event/digest is pinned; late and unselected reports cannot enter that continuation's input or scoped memory. A failed/skipped/blocked/cancelled optional member does not invalidate a passing continuation; uncertainty about process ownership still blocks settlement. Optionally set `quorum.timeout_seconds` (integer 1–1800). The durable wait starts at the last hard prerequisite passing, or at run-started without hard prerequisites. Its wall-clock UTC deadline survives pause/recovery. Only result events at or before that deadline are eligible; if insufficient, block the continuation and atomically close never-admitted pending member slots. A running attempt settles normally and its late report remains retained but excluded. The timeout is not a process kill or a relaxation of required prerequisites. Optional jobs may continue running after the reader starts. The run still settles all admitted work before final review. A missing or changed selected report blocks dispatch; review reconstructs the selection rather than accepting an asserted result. This is not independent confirmation of report truth.

Optionally set `quorum.max_parallel` to an integer from one through the number of members. It limits admitted concurrent optional members in that group, in addition to the frozen workspace, project, run and seat limits. Unconfirmed ownership remains occupied; a saturated group does not prevent unrelated eligible jobs from dispatching. Review reconstructs occupancy from claim/terminal events and attempt records. The editor and effective preview expose the limit, and Office reports group-capacity waits.

An operator can withdraw an unstarted optional member from an approved, paused or running plan using the exact current run revision:

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --withdraw MEMBER_JOB --revision EVENT_ID
```

Office exposes the same confirmed action on eligible pending jobs, and the local control API accepts `action: "withdraw"` with `job` and `revision`. A request-gated slot must already have been selected by its exact verified requester report. Withdrawal records the member, reader, request correlation and message digest (when applicable), exact accepted control and its replay receipt. It is final for that frozen plan; no claim is refunded, no running process is stopped, no reply is fabricated, and the approved threshold is unchanged. If the remaining members cannot satisfy it, the continuation blocks. Active, mandatory, unselected or stale requests are refused. The withdrawn member cannot retrieve private request content. A separate exact-revision control requests cancellation of an **already admitted ordinary optional slot** while its run has owned running execution:

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --cancel-slot MEMBER_JOB --revision EVENT_ID
```

The Office job inspector offers Cancel active optional slot; the local control API uses `action: "cancel-slot"` with `job` and `revision`. The accepted control pins the attempt, quorum owner and selected request correlation/digest where applicable. Replay of the same revision returns the same receipt; a second new cancellation, mandatory job, unstarted slot, stale revision or uncertain admission is refused. The control is intent, not exit proof: the existing worker polls it and uses ordinary managed process cleanup, and the slot and activation remain occupied/charged until verified exit. If a result races the control, the journal transaction rejects it as an eligible candidate; a result already settled before the control cannot be cancelled retroactively. Unconfirmed process exit retains the lease; recovery settles the exact cancellation only after proving exit. Unrelated work continues, no threshold is reduced, and no new permission or native request is created. Review reconstructs both the control and the terminal cancellation; trace distinguishes the two. The discarded result is not available as candidate evidence. Existing raw attempt storage is not a secure-erasure boundary. This is restricted cancellation within the frozen optional-slot protocol, not a general dynamic mailbox or cross-descendant resource manager.

For bounded active information acquisition, an optional quorum member can additionally declare `request_gate: "request-source-job"`. Configure a required ordinary requester job, a directed request content grant to the responder, and a correlated reply route from that responder to the required continuation on the original requester seat. Include the requester as a hard prerequisite of both responder and continuation. The source receives the exact approved slot IDs and must return one strict bounded JSON object, for example:

```json
{"version":1,"requests":["fast"],"report":"Investigate the approved question."}
```

Only the named approved slots can execute; unselected slots are recorded as skipped with the source attempt, candidate digest, correlation and decision. Invalid/duplicate fields, unknown targets, stale artifacts and mismatched routes fail closed. A declined or unclaimed responder cannot retrieve the requester report through scoped lookup. The preapproved task instructions, tool/file authority, threshold, and activation reserve never change. If too few selected reports pass, the continuation blocks, including when the requester declines every needed slot. The requester settles before responder dispatch; the continuation is a fresh activation, not a resumed native session. No extra approval is needed inside the already approved plan. The editor exposes the quorum and request gate, and Live Office projects the recorded selection metadata. Review validates the actual source report and historical selection; the metadata-only trace alone is not a proof of report content. See [quorum and request fixture](../tests/test_quorum.py).

A continuation can itself request another preapproved round. Each round has distinct frozen job/correlation IDs, required prerequisites and reserved optional members. For per-recipient input, set `request_payload: "addressed"` on **every** request-gated slot from the same source. The route must be full-authorized with no recipient lexical transformation; the requester returns version 2:

```json
{"version":2,"requests":[{"job":"fast","message":"Check only the approved question."}],"report":"Requester findings retained for review."}
```

Each selected responder receives only its own nonempty message (up to 1024 UTF-8 bytes), not the enclosing report or other responders' messages. The event binds the message digest/size to the source candidate, and review reconstructs the exact delivered bytes. Scoped retrieval applies the same projection. This is recipient-scoped input, not a promise that a model cannot deliberately repeat a fact into another authorized message. Version 1 remains available with full approved report disclosure.

For explicit missing-information exchange, set `"reply_format":"status-v1"` on the continuation's `quorum`. All members must be addressed request-gated slots, with full-authorized correlated reply routes. Exactly those members are disclosed to the continuation; lexical retrieval/transformation is not allowed on this route. The responder receives an `approved_reply` containing the exact correlation and SHA-256 of its own UTF-8 question. Return one strict JSON object (including its envelope, at most 1024 UTF-8 bytes):

```json
{"version":1,"kind":"request-response","correlation":"<approved correlation>","request_sha256":"<approved question digest>","status":"unavailable","text":"The allowed sources do not contain the requested evidence."}
```

Allowed reported statuses are `available`, `unavailable`, `denied`, `unknown`, and `stale`. By default, every well-formed correlated reply counts toward the **response** quorum. The threshold alone cannot establish independent verification. `available` is a proposed answer; no status changes permissions or establishes truth. A continuation can seek complementary evidence in another preapproved addressed round or report incomplete evidence. Invalid binding, oversize or malformed responses fail. Exact response bytes and status proof are retained and reconstructed from the source request, candidate and terminal event. Operator trace and scoped lookup distinguish status from report text. Late/cancelled/excluded responses do not enter a reader's selected inputs. See the [typed reply fixture](../tests/test_typed_replies.py).

### Generate follow-up work in the same run

Use one addressed, typed exchange as the template. Make the requester and continuation required jobs of the same seat. Give the requester an explicit `max_requests`. Each optional member needs and receives only this request through its own request grant. The continuation needs the requester and all members, discloses only their correlated replies and has a `status-v1` quorum with `timeout_seconds`. No other job may read a requester report. Keep the original continuation ID for downstream dependencies and review.

For example, `ask` can ask `catalog` which file holds the evidence. If the reply reports an unknown answer, `assess` can seek a date from `archive`. Add this field to the plan specification alongside `jobs` and `work_contract`.

```json
{
  "exchange": {
    "requester": "ask",
    "continuation": "assess",
    "rounds": 2,
    "kinds": ["clarify", "investigate"],
    "wait": "all-requested",
    "rules": [
      {"when":"initial","member":"catalog","kind":"clarify","message":"Which file holds the record?"},
      {"when":"unknown","member":"archive","kind":"investigate","message":"What date was it recorded?"}
    ]
  }
}
```

Choose one to four rounds. The planner expands the entire schedule before approval. This example reserves seven claims for two members and two rounds. The first reader `assess-r1` issues the second round to `catalog-r2` or `archive-r2`. The final reader remains `assess`. Preview rejects duplicate IDs, missing directional grants, insufficient activation or group budgets, and excessive depth. The planner never raises limits. Every round is required. With the example rules, a first answer other than `unknown` leaves no allowed second question and blocks completion. Include alternatives for every status you intend to handle.

Each requester produces a version 3 report of at most 8192 UTF-8 bytes including the full envelope. For the first round use `null` as the evidence basis.

```json
{"version":3,"requests":[{"job":"catalog","kind":"clarify","message":"Which file holds the record?","basis":null}],"report":"Awaiting the record location."}
```

For follow-ups, cite the `candidate` digest of a selected reply supplied to this requester. Allowed kinds are `clarify`, `investigate` and `challenge`. Optional `rules` restrict each question to an exact recipient, kind, text and reported status. They use first-round member IDs. Without rules the requester can author new text, so use rules when free-form redisclosure would be inappropriate. Only the encoded kind and message reach that responder, up to 1024 bytes together. The runtime question cannot change standing instructions, expose another route or authorize tools.

Each work ID binds the approved run, source attempt and report, recipient seat and job, and exact question digest. The responder uses this ID as its reply correlation. Replay checks source reports, selected evidence and actual dispatch records for each direction. Dispatch records show what Apollo Cast supplied. They cannot prove what a native model read or retained.

By default the first eligible replies meeting the approved minimum close the wait. Optional `"wait":"all-requested"` raises the threshold to the actual number of requests independently each round. Existing required participants, availability policy and deadline still apply. Waiting holds no live process. Unselected slots are skipped and new work cannot start on a closed wait. A late result cannot change a frozen selection. Active work remains charged through settlement. Use the same optional withdrawal, cancellation and recovery controls described above.

The [offline exchange tests](../tests/test_exchange.py) cover two rounds sharing one slot, variable waits, refusal of forged evidence and stale correlation, and detection of altered disclosure. Capacity is reserved for all possible recipients. Declined or closed slots cannot fund new work. Open-ended delegation, new seats, native-session suspension, retrying this route and a general action controller remain outside this policy.

### Select questions in rule order

Set `exchange.selection` to `"rule-order"` to have Apollo choose the exact list of questions. Keep the approved `rules`, `max_requests` and quorum limits. For example, to ask the archive only when the catalog reports that a record is missing, use this follow-up rule.

```json
{"when":"unavailable","from_member":"catalog","member":"archive","kind":"investigate","message":"Is there an earlier copy?"}
```

`from_member` refers to the first-round job ID of the previous round's respondent. It is optional for later questions and invalid on an initial question. A matching status from a different respondent cannot substitute. Only replies actually selected and supplied to the requester can match. Without `from_member`, any supplied respondent may qualify.

Apollo takes the first matching rule per recipient. It puts required recipients first, preserving rule order within each group, and stops at the approved request limit. When several replies match one rule, the smallest candidate digest determines the basis. The requester still produces a report and must return the exact ordered list. A missing required question, an altered recipient, a dropped question or an unreachable minimum fails the round. Without `selection`, the requester chooses among allowed questions. Neither mode grants additional access. The respondent receives only its own approved question and kind.

### Require a specific reply

When a particular worker holds evidence that others cannot supply, choose **Correlated typed responses**, **Only reported available responses**, then **Replies that must be available**. Select the jobs whose answers are essential. For example, an export change might need the compatibility checker's answer and any one other report.

```json
{
  "quorum": {
    "members": ["compatibility", "implementation", "examples"],
    "minimum": 2,
    "reply_format": "status-v1",
    "selection": "reported-available",
    "required_available": ["compatibility"]
  }
}
```

This is the continuation's quorum field. Keep the addressed request and correlated reply routes above. Each named job takes one place within the minimum. The earliest other eligible replies fill the remaining places. Omit `required_available` when all replies are interchangeable.

Preview checks the request limits across every continuation that shares a requester. Each requester sees only the required targets among its own approved slots. A missing request, refusal, cancellation or late reply from a named member blocks the continuation. A different worker cannot substitute. The scheduler records the replies it considered and the ones it actually selected. Trace and review reconstruct that choice. A worker's claim of availability still needs independent verification. See [named reply tests](../tests/test_required_replies.py).

## Deferred managed requests and reviewed replies

To stop a reviewed set of descendants, open **Inspect attempts and usage** on a root with a child allowance. Select **Preview descendant cancellation**, inspect the listed runs, then confirm. A changed selection requires a fresh preview. Apollo keeps the root and existing grants unchanged. Recheck active attempts after cancellation. See the [control contract](live-office-api.md#status-replay-and-controls).

A managed ordinary report may emit one strict bounded JSON object selecting an already saved child job. An operator issues a grant bound to the exact source run/job and either a directed `delegate` or a directed peer `request` with correlated reply. Collect only the current human-approved source report; each source job can be collected once, even across replacement grants. The report is not an authorization. The caller's bearer cannot initiate a managed proposal. The existing child plan preview, digest confirmation, explicit start and independent review still apply. See [managed request commands](local-delegation.md#reviewed-managed-requests).

To continue in a fresh activation, prepare an ordinary report job owned by the original requester (also the result recipient), with `paths: []`, no prerequisites, tools or guidance, and the following additional field:

```json
{"managed_reply":{"proposal":"PROPOSAL_DIGEST","query":"RELEASED_QUERY_DIGEST"}}
```

Omit `query` for verified references only; if included, the selection must already be explicitly released by the operator. The one-job reviewed plan needs `work_contract: {"max_activations": 1, "max_attempts_per_job": 1}`. Use an isolated role-instructions-only seat on the currently supported restricted report route. Preview displays the exact redacted selection; normal status and Trace project its identity/coverage, not text. The new plan requires separate approval and explicit start. The frozen source, grant, child admission and reviewed evidence are checked again at dispatch. Replacing the saved draft after child admission does not invalidate the immutable child proof for this operator-side path; an old external credential remains bound to its original live draft. Revoked/expired grants or changed evidence block new delivery. This is a settled-report/fresh-activation lifecycle: the original attempt is not held open and no native session resumes, no automatic recursive requests. An explicitly configured root `managed_child_limit`, depth and optional `managed_child_max_parallel` protect cumulative child and grandchild approvals and active descendant capacity; `--admit-on-collect` permits a single exact operator confirmation for collection plus child approval. Start remains separate; no live native wait or unrestricted spawn. Descendants share the cap across separately started runs; an uncertain exit retains occupancy.

## Report-backed candidate ballots

Use the candidate comparison inspector or prepare the exact metadata-only voter instruction:

```sh
python -I orchestrate.py run RUN_A --project PROJECT --ballot-input RUN_B
```

Each voter is a distinct configured seat running an ordinary report with that exact instruction, no source, dependencies, guidance or native tools, a single-attempt exact activation contract, and an independently reviewed report. The report returns the prescribed strict JSON `version`, `kind`, `pool`, `ranking`, `veto` object. Use the comparison's existing preference or ranked policy with `report_ballots: [{"run": "VOTER_RUN", "job": "VOTER_JOB"}]` instead of declared `ballots`. The pool and all report proofs are revalidated on preview, save and load. A changed pool, duplicate voter/source or tampered report is refused. Identical effective preferences over eligible trees are conservatively deduplicated, even from distinct activations or different JSON formatting. Voters receive candidate metadata, not hidden tests, candidate code or other ballots; actual independent reasoning is not attested. Advice may abstain and cannot bypass protected checks or supply a human verdict.

## Executable workflow starters

Select one of the eight named Graph profiles and configure its actual seats/runtime and grants in Setup. The Plan tasks workflow starter generates an editable ordinary specification; it never chooses a model, saves, approves or starts. Headless equivalent: `python -I orchestrate.py plan ASSIGNMENT --project PROJECT --workflow options.json`. For example `options.json` may contain `{"preset": "Graph / Discovery", "goal": "Investigate the issue", "paths": [], "query": "evidence"}`. Targeted routes require an explicit lexical query; Maker-checker requires exact edit paths and an already registered, granted protected check. The bounded hybrid optionally pins one propose-only retry. Other settings and authority remain those of the saved assignment; a changed graph or incompatible route requires manual editing. The final generated plan follows the existing draft/approval/start workflow. The eight starters are tested for valid plan generation; Discovery additionally executes and reconstructs its actual reviewed evidence. This does not qualify every starter on native inference or assert comparative performance.

## Separate fresh actions

Office's **Prepare fresh action** inspector or `python -I orchestrate.py run RUN_ID --project PROJECT --fresh-action options.json` generates an editable one-job report specification with `fresh_action: {"kind": "replicate", "run": "RUN_DIGEST", "job": "ORIGIN_JOB"}`. Options select `kind`, `job`, `target` and optional `instruction`, `paths`, `query`. `replicate` preserves exact original explicit task, paths and query; `investigate`, `escalate-fresh` and `reassign-settled` require an explicit new task and cannot widen the original source scope. Reassignment is limited to an unsuccessful settled origin; none of these actions alters its attempts or claims. Use a different eligible configured seat, same assignment and source revision, isolated report route, no inherited report, tool, dependency or native state. Origin metadata, terminal event, revision, job digest and consumed claims are pinned and rechecked at approval and dispatch. Import, preview, approve and start separately with its own single-activation/attempt review contract. No automatic stronger-model selection is inferred. Existing retry, pause/cancel, evidence release and candidate actions retain their independent admission paths.

## Position nodes and inspect reported sessions

In Builder, choose a diagram endpoint and use **Move earlier** or **Move later**. **Auto-arrange** resets the view and switches the column count. These controls only affect positioning for the current assignment in the open page. They do not reorder the team, change group membership or mark a saved profile as edited. Choose two diagram nodes by click, tap, Enter or Space to fill in Source and Target. Inspect the content policy before adding the connection. The list remains available when the diagram is filtered.

A group can opt into `require_session_ref: true`. This requires an original cumulative contract and ordinary Codex reports. Nested groups inherit the requirement. Each passing report needs one run-scoped reference recorded after dispatch, before settlement, and distinct from earlier openings. Missing, ambiguous or repeated references block that result. The attempt stays charged. Replay checks the evidence again. Leaving this off retains the previous handling of missing identifiers.

In Office, open **Job and evidence graph** and expand **Reported sessions**. Compare dispatches with distinct, unknown and reused references. A reused reference flags every dispatch sharing that reference, including the first. Nested totals overlap. An opening identifies a reported session. It cannot establish host isolation, simultaneous execution or provider behavior.

## Narrow an observer subscription

In **Observer subscriptions**, choose **Selected channels only** to pin incoming observation edge IDs in `edge_ids`. A channel to an ancestor group is eligible. Empty, repeated, missing and unrelated IDs are refused. Omitting the field selects all authorized incoming observation channels. Workflow composition remaps the IDs. A narrower selection can invalidate an existing observer job or retry proposal.

For the operator view, enable `decisions: true` with start or skip events. Only the conditional trigger type and selection outcome accompany matching lifecycle records. Private reports, other votes and advice content remain outside the subscription. This option does not alter native observer prompts.

## Inspect relationships and exchanged text

Office separates planned organization, membership and disclosure from recorded dispatch, disclosure, observation, decision and settlement events. Check the event position before comparing views. A configured channel alone tells you nothing about a particular delivery.

Use `exchange.limits` to cap text for one or more first-round respondents. For example, `{"fast": {"question_bytes": 80, "reply_text_bytes": 160}}` applies to fast and its later round copies. Each limit is 1–1024 UTF-8 bytes after decoding. The encoded request and entire typed reply still have their own 1024-byte bounds. Invalid fixed questions fail validation. Overlong generated questions or replies fail the attempt before further disclosure. Use exact question rules to constrain content.

## Run conditional stages in order

An adaptive series may name up to 32 distinct `milestones`. Each stage must return a JSON object such as `{"milestones": ["scope"], "report": "Checked the file list"}` within 8192 bytes. The controller holds later stages on malformed claims, lost progress, no additions or completion. These are reported milestones. Independent checks still determine acceptance.

In Builder, create conditional observer or adaptive report jobs. Choose **Run conditional stages in order** and select two to eight jobs in the order they should run. The order appears below the choices. Each job keeps its own subjects, thresholds, permissions and seat. Preview adds a scheduling dependency on the previous stage. This dependency carries no extra report content. A stage still needs its own approved inputs.

For example, add this field to a specification with three conditional jobs. Reserve all three jobs and their required subjects in the cumulative contract, even if the series permits only two starts. Set `max_attempts_per_job` to 1.

```json
{
  "series": {
    "jobs": ["inspect-first", "inspect-second", "investigate"],
    "max_activations": 2,
    "stop_on_repeat": true,
    "rearm_below": 3
  }
}
```

With a reset value, each stage needs the same resource condition and comparable windows. For example, use a minimum of 5 reported input tokens. Measurements of 10, 2 and 10 allow starts at stages one and three if their other conditions pass. A second reading of 3 or an unknown reading keeps the third stage on hold. These small values illustrate the rule. Choose thresholds that fit the work.

Set `cooldown_stages` to 1 to skip the next stage after each start. This counts stages, so it works without a wall clock. With `stop_on_increase` enabled, a higher resource reading than the immediately preceding reading stops the remaining series. It requires comparable gates. Missing usage breaks the comparison. This measures resource pressure only. It cannot grade a candidate or restore an earlier one.

The reset and repeat rules are optional. A failed stage stops further starts. A skipped stage uses no claim. With repeat detection, Apollo compares retained report bytes across successful stages. A repeated digest stops subsequent starts. Different wording can hide repetition, so this test cannot establish useful progress. Every decision is replayed against the earlier journal records. A changed report or inconsistent decision blocks the dependent stage.

Open **Inspect job and evidence graph** in Office to see stage order, prior starts, decisions and event IDs. Missing or altered records can leave a decision unavailable. The controller cannot invent jobs, change permission grants, edit a candidate or roll back a workspace. [Decision safeguards](decision-policies.md) apply separately to candidate recommendations.

## One-shot preapproved adaptive report actions

The original single-origin gate remains compatible. Reserved conditional stages can now be chained; each individual job still has at most one claim.

A separate optional isolated report job may specify `"adaptive_gate": {"kind": "investigate", "source": "origin-job", "events": ["attempt-failed"]}` and `needs: ["origin-job"]`. The source is an ordinary required report or earlier reserved adaptive report stage, the action a distinct approved report seat. The task, permitted paths and selected terminal events freeze before approval. The action receives exact settled origin metadata, not its report. `replicate` preserves the original task/paths/query; `reassign-settled` accepts only unsuccessful terminal events; `investigate` and `escalate-fresh` use a preapproved explicit task without widened source scope. A nonmatching action skips. Each gate is a protected one-claim optional stage. It cannot add another gate or grant, waive required failure, become required check/review evidence, or satisfy a hard prerequisite of ordinary work. Its settled decision is independently reconstructed in review. It shares the existing run envelope, rather than creating a new run. Conditional decisions are visible in the effective plan and trace. See [work contracts](cognitive-foundation.md#bound-nested-groups-and-managed-descendants). General iterative policy, free-form runtime instructions, arbitrary new jobs and rollback across the action catalogue remain open.

### Multi-stage thresholds, veto and advisory councils

A gate can additionally watch distinct ordinary report seats, require a threshold (including the primary source) and veto on other terminal events. It may require scoped observer advice. For example, the following job fields belong to an already approved optional report stage, not a runtime request to create a job:

```json
{
  "needs":["origin","peer","advisor-a","advisor-b"],
  "adaptive_gate":{
    "kind":"investigate","source":"origin","watch":["peer"],"minimum":2,
    "events":["attempt-passed"],"veto_events":["attempt-failed"],
    "council":{"advisors":["advisor-a","advisor-b"],"minimum_support":1}
  }
}
```

All watched subjects and advisors are exact dependencies and settle before a decision. Each council seat must be a distinct conditional advisory observer with a scoped subscription to the exact same subject set; an advisor may advise one exact action only. A separately configured supervisory observer can observe an earlier conditional observer, through its own approved observation edge and metadata-only subscription. Each advisor receives its own subscribed metadata and an `approved_advice` identifying the exact proposed job digest, not the job's task text, peer votes or private reports. It returns:

```json
{"version":1,"kind":"adaptive-advice","action":"next-action","proposal":"<approved proposal digest>","recommendation":"support"}
```

`support`, `oppose` and `abstain` are distinct. Missing, invalid or opposing advice holds the action even if the support threshold is met; abstention contributes no support. The primary subject must match the trigger and any configured veto holds the action. The action receives authorized origin/watched metadata and aggregate support only. Operator-side review and trace pin the actual advisor attempt, report, proposal and dispatched prompt. Advice is not statistically independent merely because seats differ, not a candidate ballot, and never replaces protected checks or human review. A later optional stage can depend on a settled earlier stage; the immutable DAG, cumulative reserve, subject restrictions and exact one-claim cap bound the entire sequence. No runtime grant, new task text, arbitrary repetition, native steering or rollback is implied. See [adaptive workflow fixtures](../tests/test_adaptive_workflows.py).

## Reusable Custom compositions and executable workflows

A saved report workflow may include `series`, `exchange` and `preservation`. Reopen it against the selected assignment and preview the plan again. A composition may remap one ordered series and one exchange template. It counts generated rounds against the original population cap and remaps mandatory respondents, prior speakers, question rules and byte limits. Combining checkpoint policies requires enough capacity for every selected job under the single-claim contract. Competing series, multiple exchange templates and ambiguous checkpoint budgets are refused.

In Builder, open **Reusable components & versions**, then **Compose independent populations**. Choose a saved profile and select **Add population**. Repeat to add another copy or a different profile. You can also paste exact version IDs in order. Preview the combined roster, channels, slots and optional workflow. Changing the list, slots or workflow option clears the preview. Pin the reviewed composition, then restore a named copy for editing. Each instantiated plan still needs approval.

In a bounded graph, a repeated reported session reference within a run or an ambiguous opening disqualifies the affected result. This check happens after observation. It cannot isolate a provider before dispatch or compare unrelated runs. A missing identifier leaves independence unknown. A group with [required evidence](#position-nodes-and-inspect-reported-sessions) refuses that result.

Use the [configuration guide](cognitive-foundation.md#compose-and-pin-reusable-configuration) to preview and save a composition of two to eight existing profile versions. Repeated copies are independent groups with remapped members, channels and observer references. No inter-group channel or inherited tool grant is invented. A portable read-only report workflow can pin the actual approved-specification inputs for existing quorum, retry and conditional observer/action policies, then preview the exact specification against a matching assignment and its current revision. Save/reopen and Start remain distinct. This supports reusable experimental configurations without conferring execution authority.

## G08 continuation

These are opt-in extensions to the same plan and evidence path, not a new engine.

- **Job and evidence graph.** `run RUN --collective --project PROJECT` and Office's **Inspect job and evidence graph** show the frozen job ordering, optional quorum versus terminal-settlement waits, and approved disclosure separately from prepared/dispatched metadata and output references. The journal window and each edge/reference list are bounded (256 entries per list); partial coverage is explicit. Report bodies and native host access are not exposed or inferred.
- **Available-only continuation.** Add `"selection":"reported-available"` to an addressed `status-v1` quorum to wait for enough timely replies reporting `available`. A valid denied, stale, unknown or unavailable response no longer counts under that opt-in rule; a passing responder is not an independently verified answer. The exact considered status proofs and selected first eligible reports are revalidated at claim, dispatch/review and scoped lookup. Other replies remain undisclosed to the continuation. Existing default response-count semantics stay unchanged. A new question still needs an approved request slot or separately admitted action.
- **Measured pressure.** An `observer_trigger` or `adaptive_gate` may include `"resource_gate": {"metric": "dispatch_elapsed_ms", "minimum": 1000}`. Alternatives are `reported_input_tokens` and `reported_output_tokens` with positive integer thresholds up to one billion. The existing terminal threshold, veto and council rules still apply. Every scoped origin must have a verified retained measurement; missing data holds the stage. Elapsed is a sum of observed dispatch-to-settlement durations, not union wall time or compute. Tokens are the matching retained completed-turn report fields, not a verified native total or bill; zero and missing differ. Worker prompts receive the aggregate only. This is not a hard resource limit or rolling policy.
- **Compose the workflow as well as the team.** Use `profile --project PROJECT compose PROFILE_A PROFILE_B --slots 2 --include-workflows` and repeat with the exact preview digest to pin. Both the source team and the explicit one-claim read-only report workflow are independently remapped, with review criteria, source participation and nested/resource-group limits retained under the new population envelope. No inter-population edge or local grant is invented. Source prose is not automatically rewritten; inspect the full preview and approve an instantiated plan separately. Incompatible depth policies, retry/restart controllers, external grants, committed-file review and nonportable mechanisms are refused. Without the option, existing composition is unchanged.

### Recover a retained candidate

Use **Candidate checkpoints → Preview retained candidate recovery** from an unsuccessful candidate run, with one to seven active alternative checkpoint pairs. Headless: write a JSON request containing `{"checkpoints": [{"run": "RUN_ID", "checkpoint": "CHECKPOINT_ID"}], "recheck": true, "rollback_from": "FAILED_RUN_ID"}` and use `run FAILED_RUN_ID --candidate-merge REQUEST.json --project PROJECT`. The failed current tree must have a fresh, undisputed protected counterexample, and the alternatives must have a compatible evaluator/base. By default recovery requires one distinct eligible retained tree.

When several trees qualify, supply an optional saved decision ID in Office or set `recovery_decision` in the request. Save the decision with the failed run first and the retained runs in checkpoint order. Apollo rechecks the evaluator, candidate evidence and selected run against that exact pool. An abstention, changed order, excluded run or stale checkpoint blocks reconstruction. The decision cannot waive a failed check. Review the returned job fragment; its `merge` request retains the entire pool, `rollback_from`, `recheck:true` and exact preview approval. The ordinary planner and readiness/materialization rebuild and revalidate the same pool, receipts and chosen tree before reconstructing it with no model. All original protected criteria must run again and a fresh human review is required for export. Pruning or staling a parent invalidates the pending recovery. The old failed run, spent claims, Git working repository and native sessions remain unchanged. This is bounded fresh-plan recovery, not automatic in-place rollback.

See [continuation tests](../tests/test_collective_g08.py) for no-account scheduler fixtures covering composition, available-only selection, unknown/zero measurement and tamper/retention refusal.

## Inspect thresholds and decisions

For an `observer_trigger` or `adaptive_gate`, set `event_window` to count only the latest N scoped subject settlements in journal order. All watched jobs must settle first. N must cover the event minimum and fit the number of watched jobs. The proof lists the jobs considered and those that matched. The action's primary source must still match its trigger, and a veto anywhere in the full watched set still holds the action. Council votes are separate from the settlement window.

To check context size, add `"resource_gate": {"metric": "prompt_bytes", "minimum": 8192, "window": 2}` to the same trigger. This example requires at least 8192 UTF-8 bytes across the latest two dispatched report prompts. Apollo reconstructs ordinary report prompts and checks their digests against dispatch, result and settlement evidence. The observer receives the aggregate measure. Prompt text, source and report bodies remain outside the metadata subscription. Missing proof or an unsupported subject such as another conditional observer gives unknown coverage and holds that stage. This measure cannot establish model utilization, native context size or cost. Use a preapproved series for repeated evaluation with bounded activations.

For a resource gate, set `window` to sum the latest N distinct watched settlements in journal order. Add `minimum_drop` to require a decrease from the previous N settlements as well as the current range check. Include enough jobs for both windows. Missing measurements hold the action. The gate checks a fixed set once and cannot enforce a provider spending cap.

Request `diagnostics: true` when comparing candidate ballots to inspect common sources, the result after removing each source and the effect of reversing ballot order. Review the surviving evidence before acting. Shared preferences do not prove copying, and stable results do not prove independence.

## Evidence and remaining scope

[Graph contract tests](../tests/test_collective_graph.py) exercise rootless/forest and nested graphs, compatibility, version round trips, cycles, behavior and directional/correlation restrictions. [Collective runtime tests](../tests/test_collective_runs.py) execute actual local fixture report handoffs with a planted private fact, two distinct scoped observer projections over real local check attempts, and independently reviewed candidate runs including a failing and tampered candidate. The [HTTP tests](../tests/test_run_api.py) and [editor tests](../tests/graph-editor.test.mjs) exercise the existing authenticated API, channel presets and history; [browser scenario](../tests/builder-browser.mjs) requires actual save/reload on a reachable local browser. Verification results belong in the [audit ledger](project-history/apollo-audit-ledger.md).

This is not full G08 acceptance. The [integrated fixtures](../tests/test_collective_integrated.py) cover reviewed addressed and selected multi-target child requests, exact-tree distinguishing checks, independent profile composition, saved conditional workflow execution and bounded alternating failure detection. [Managed report and ballot fixtures](../tests/test_managed_collective.py) cover a completed report/collected request/independently reviewed child/fresh requester sequence, separate evidence release, private-context exclusion, tamper, stale/revoked access, deduplicated preferences and abstention. [Workflow starters](../tests/test_workflow_starters.py) compile all eight variants and execute the Discovery handoff and review reconstruction. [Fresh actions](../tests/test_fresh_actions.py) exercise replication and reassignment and bounded investigation/escalation previews. The [follow-up contract and policy tests](../tests/test_collective_followup.py), [delegation fixture](../tests/test_delegation_mcp.py) and [lifecycle and evidence fixtures](../tests/test_collective_completion.py) retain the earlier retry, external request, reviewed fork/merge and observer controls. Remaining requirements include native population/session isolation; richer native workspace/session fork, restoration and checked merges; managed requests and waits beyond the approved recipient, question and round policies, dynamic child cancellation and broader dynamically admitted work beyond the bounded approved descendants; repeated/rolling and context-pressure observer activation, resource enforcement and wider evidence/intervention policies; a general versioned rule controller beyond frozen conditional stages, including wider rollback and no-progress safeguards; full visual layout/group/room/evidence UX, accessibility and browser/native vertical slices. Earlier G01–G07 blockers remain. G09 may evaluate eligible implemented mechanisms, not treat missing ones as implemented or replace their acceptance gates.
