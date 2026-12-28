# Work limits, reusable configuration and evidence

Use [work contracts](#freeze-a-bounded-work-contract) to bound attempts, [versions](#compose-and-pin-reusable-configuration) to preserve a configuration and [structured restart](#structured-restart) to start a report with selected context. For ordinary chat preferences, use [memory in chat](run-engine.md#memory-in-chat).

These optional controls build on the assignment store, plan, scheduler, journal and review engine. The G07 checkpoint covers part of P09 and P11. See [original requirements](project-history/apollo-audit-ledger.md#dependency-ordered-delivery-packets) for the acceptance criteria and [collective inference](collective-inference.md) for the target architecture.

## Freeze a bounded work contract

Add this optional top-level object to an ordinary execution specification, or select **Work contract** in the existing plan editor:

```json
{
  "work_contract": {
    "participation": "exact",
    "max_activations": 4,
    "max_attempts_per_job": 2
  }
}
```

This is a fragment, not a full runnable specification; include the existing `jobs` array. `exact` means every listed job is required, including the listed verification jobs. It does not mean every seat must run. `max_attempts_per_job` defaults to three; `max_activations` defaults to the number of jobs multiplied by that cap. Limits must reserve at least one claim for each required job. The plan freezes the goal, assignment and source revisions, configuration, evaluator and job manifest digests. Approval and dispatch validate the frozen contract. The existing scheduler checks cumulative journal reservations in its admission transaction. A deferred, uncertain or failed claim still counts, so it cannot be accidentally refunded and reused. A retry may not consume capacity reserved for a required job's first claim. Cancellation/failed prerequisites may leave required work incomplete; the contract does not imply completion.

A journal claim is not an inference request, token count, billable unit or guaranteed successful attempt. Actual usage is distinct and may be unknown. Hard token, cost and process runtime limits remain unsupported.

An exact, fixed plan without delegation can amend instructions while preserving the protected evaluator, scopes, assignment, limits and original deadline. Inspect the preview before applying. Each successor pays for all previous claims, including failed attempts. The scheduler reserves capacity for required work and refuses a successor that cannot fit. In the foundation view, use `reservation.claimed` for cumulative consumption. The top-level claim count covers the selected run alone.

Open **Inspect attempts and usage** in Office. Required seats and tasks are separate counts. A seat can pass one task and still owe another. The `accounting` section totals claims across verified amendments. `subtree_resources` covers a managed root and its approved descendants. Do not add these overlapping views together. Cancellation preserves the charge for each start. An uncertain process keeps its slot until recovery confirms exit. A reported zero is a measurement. Missing or conflicting usage remains unknown. Reported USD amounts can cover only part of the run and cannot enforce a billing limit.

For a complete run with one admission and one passing attempt per task, `bottlenecks.observed_path` follows the latest prerequisite to settle back from the last completion. Each step shows wait time, active time and ties. Retries, missing timestamps or incomplete records leave this path unknown. Overlap uses the observed dispatch intervals of the same pinned tool version. It cannot identify an internal tool queue. `exposure` lists up to 256 dispatched handoff references and identifies partial coverage. Receipt of a prompt does not establish how a provider used it.

All bounded work contracts reject conditional satisfaction skipping. Existing plans without the object retain their prior semantics and serialized form.

### Limit native work

Set `work_contract.max_native_parallel` to cap simultaneous native jobs and `max_native_activations` to cap their total claims, including retries. Both are optional. For example, two independent reports can run serially with one extra retry under `{"max_native_parallel": 1, "max_native_activations": 3, "max_activations": 3}`. Run and team limits still apply. An uncertain exit holds its slot. A settled claim stays charged. Apollo reserves required work, approved quorum members, conditional stages and protected checks before admitting discretionary claims.

These limits cover harness and edit jobs, excluding deterministic merge reconstruction. They cannot be combined with managed descendants or delegation. They count attempts, so provider token, cost and time limits require separate enforcement.

### Stop admitting attempts at a deadline

Set **Start new attempts before** in the plan editor or add `"claim_before": "2030-01-31T16:00:00Z"` to the work contract. Use an absolute UTC timestamp with whole seconds. Preview and approve the revised plan. The scheduler checks the clock when reserving an attempt. At the deadline, it blocks new claims, including retries. Managed children use the earliest cutoff in their approved lineage. A pause does not extend it. Work already admitted can continue, including preparation and dispatch. A new deadline needs a new approval.

The admission check and the start event use one clock reading. Replay compares them at journal precision (milliseconds) and rejects a changed timestamp or missing proof. Earlier deadline records written with separate clock readings can fail this stricter check if they crossed a millisecond boundary. Preserve those records as historical evidence and inspect the failed replay before relying on the run. Plans without a deadline keep their previous behavior.

Use **Inspect attempts and usage** or `--foundation` for the effective cutoff. Replay checks each recorded admission against its cutoff. This relies on the local clock and retained journal. Under `bottlenecks.occupancy`, busy time counts each interval once, overlap counts intervals with at least two active attempts and time at capacity counts intervals with all run slots occupied. These figures exclude idle gaps and are unknown for incomplete intervals. They cannot establish provider concurrency or prove that work was queued.

### Reserve verification capacity

The follow-up adds optional `verification_reserve`, a map of local check or source-blind acceptance job IDs to **total** protected claims (1 to the per-job cap), including the first claim. A reserve cannot be borrowed by unrelated jobs even after a check passes. `max_depth` bounds the static prerequisite graph depth including its root (1). These are deterministic admission constraints. For example, with required `work` and `check` and an optional ordinary report leaf `extra`:

```json
{
  "work_contract": {
    "participation": "minimum",
    "required_jobs": ["work", "check"],
    "max_activations": 3,
    "max_attempts_per_job": 2,
    "verification_reserve": {"check": 2},
    "max_depth": 2
  }
}
```

`minimum` and `adaptive` currently freeze the same static eligible/required envelope; neither dynamically creates new work; bounded approved request slots may be declined. Optional jobs must be ordinary report leaves or explicitly reserved conditional report stages, never ordinary hard prerequisites, native tool calls, edits, acceptance checks or review evidence. Conditional stages may wait on earlier reserved conditional stages within the frozen acyclic graph. The explicit [optional quorum and request-slot protocol](collective-execution.md#optional-result-quorum-and-preapproved-in-run-requests) is a narrow exception: preapproved optional members can gate a required continuation, with one claim per frozen job and a separate conservative reserve. The route allows multiple frozen rounds, optional durable quorum deadlines and per-recipient addressed request messages with opt-in correlated typed response status. Response counts are not verified fact counts. Operator-only optional-slot cancellation never refunds a claim or lowers the quorum threshold; the existing process lifecycle and recovery retain capacity while exit is uncertain. Ordinary settled-leaf retry can be explicitly automatic under a separate approved retry policy; that does not permit new claims outside the frozen envelope. A declined request slot can skip without dispatch; ordinary optional leaves can skip for exhausted protected capacity. A failed quorum member remains failed; only a passing continuation satisfying its approved threshold permits the run to proceed despite an unselected optional member failure. In the example, the required work and two check claims consume all available capacity. This deliberately conservative allocation is not an adaptive optimization algorithm. The plan editor exposes these fields, and the foundation projection reports required participation, optional skips and reserve consumption.

### Bound nested groups and managed descendants

A typed architecture can constrain its organizational subtrees independently of its communication edges. The following fields are optional additions to the existing `work_contract` (not a complete plan):

```json
{"group_limits":{"private-team":{"max_activations":3,"max_parallel":1}},"managed_child_limit":2,"managed_child_max_depth":2,"managed_child_max_parallel":1}
```

The planner freezes the exact descendant job membership for each group. Every claim counts against all applicable ancestor limits; occupied attempts, including uncertain leases, consume concurrency until verified exit. Protected initial claims cannot be borrowed by ordinary retries. A full group does not block unrelated eligible jobs. The root `max_activations` must include the protected child allowance as well as required and other protected claims. A managed child approval consumes one of that root's reserved claims permanently, even if unstarted; child runs use exactly one claim and do not mint additional allowance. Depth defaults to one and can be explicitly bounded through four. Explicit zero prohibits managed children; omitted limits preserve legacy behavior. Separate child approval and Start remain mandatory. Group limits constrain jobs in the frozen run. Optional `managed_child_max_parallel` separately caps active attempts across all managed descendants of the root, including uncertain leases, while unrelated workspace/project work retains its existing limits. The scheduler checks this under the same claim transaction and records root identity and occupancy for review; the root projection reconstructs the sequence across the shared journal. These are claim/occupancy limits, not token or spend guarantees. Conditional observers and preapproved report actions also reserve their single claims before optional work is admitted; unmatched conditions skip without a claim.

## Compose and pin reusable configuration

The project-local profile store accepts immutable content-addressed components: `role`, `agent`, `team`, `workflow` and `profile`. Roles bind a supported existing role behavior to instructions; agents refer to a role version and select runtime/context settings; teams refer to agent versions with existing reporting relationships and slots; workflows contain participation and a per-job cap and may pin a portable read-only report specification; profiles refer to a team and workflow. Reusable versions do not grant tool access, carry native credentials or create execution authority.

```sh
python -I orchestrate.py profile --project PROJECT pin 'Delivery'
python -I orchestrate.py profile --project PROJECT version VERSION_ID
python -I orchestrate.py profile --project PROJECT put --file component.json
python -I orchestrate.py profile --project PROJECT restore PROFILE_VERSION_ID --name 'My restored team'
python -I orchestrate.py profile --project PROJECT versions --limit 50
python -I orchestrate.py profile --project PROJECT default --version-id PROFILE_VERSION_ID
python -I orchestrate.py profile --project PROJECT default --clear
python -I orchestrate.py profile --project PROJECT retire VERSION_ID
```

`pin` materializes effective runtime choices from the named saved/built-in profile. Its pinned team retains seat identifiers, next seat counter, names, reporting and effective role guidance. It intentionally omits tool grants, local guidance references, assignment notes/scope and job dependency selections. Credentials are not a supported field; do not paste sensitive values into free-text instructions. Original legacy exports remain unchanged. `restore` writes a new ordinary named profile and returns workflow defaults for explicit application in a plan; it does not apply them automatically or overwrite an existing profile. Definitions are local, not portable references to another project's store.

A component input has two fields, for example:

```json
{
  "kind": "role",
  "definition": {
    "base_role": "worker",
    "instructions": "Investigate the approved source and cite retained evidence."
  }
}
```

Agent definitions use `role` (role version digest), `settings` and optional `context`; team definitions use `slots`, optional `next_id` and `nodes` with `id`, `parent`, `agent` (agent version digest), optional `name`/`name_mode`. A workflow definition uses `participation` (`exact`, `minimum` or `adaptive`) and `max_attempts_per_job` (1–3); optional `spec` pins a portable read-only report plan with matching contract values. A profile definition uses `team` and `workflow` version digests. Cross-kind/unknown references and unrecognized fields are rejected. Editing a definition produces a new version; existing approvals still freeze their original effective inputs. `versions` lists a page of immutable definitions and their retirement status, using `next_after` with `--after`. Select a project-local default profile version explicitly; newly created assignments without a named profile use its team, while existing assignments and explicit named profile selections are unchanged. Default selection does not apply workflow limits or grant authority. Retirement preserves historical definitions and references, rejects new selection and cannot invalidate the current default without clearing or changing it first.

Set `configuration_version` to an explicit profile version digest at the top level of an execution specification (or in the plan editor). Apollo checks the assignment's grant-free materialized configuration against that version and pins the transitive component lineage and workflow. Apply the workflow defaults explicitly; no grants, local guidance selections or native credentials are imported. Retired components cannot be newly selected; an already approved plan retains its immutable lineage. Builder exposes [reusable components and versions](user-guide.md#guided-goal-and-work-journey). Check each version in the destination project. Portable templates omit local permissions.

To compose independently reusable subgraphs, preview `profile --project PROJECT compose PROFILE_A PROFILE_B --slots 2` and repeat with `--approval PREVIEW_DIGEST`. Two to eight existing profile versions (including repeated copies) are accepted within the normal graph bounds. The saved version retains exact composition provenance, with remapped seats/groups/edges/observer identities. No cross-copy edge or tool grant is inferred; source profiles can later retire without deleting the composed copy. Builder's version library offers the same preview/save. Optional `--include-workflows` composes explicit one-claim report workflows, remaps structured job/review/policy references and preserves independent population envelopes. See [G08 continuation](collective-execution.md#g08-continuation) for limits and the required fresh plan approval.

For an executable reusable workflow, use `profile --project PROJECT put --file component.json` with a workflow definition containing `spec`, then link its version to a team in a profile definition. The spec may use existing bounded read-only report dependencies, quorum, observer/council and adaptive or retry settings. Local paths, tool grants, native tools, external request origins and managed descendant authority are not portable and are refused. Preview `profile --project PROJECT workflow PROFILE_VERSION --assignment ASSIGNMENT --revision REVISION` (or load the version in the plan editor) against the matching grant-free team and assignment revision. The pinned specification must match exactly; to edit it, remove the version binding or save a new version. Normal plan approval and separate Start still apply. Legacy default-only workflow versions keep their behavior. See the [integrated fixture](../tests/test_collective_integrated.py).

## Separate work ordering from disclosure

Ordinary report and scoped edit jobs can optionally specify `disclose`, a list of job IDs chosen from their resolved prerequisites (including prerequisites inherited from seat dependencies). The plan editor offers **Prerequisite content**. For example, a job fragment:

```json
{
  "needs": ["private-investigation", "public-findings"],
  "disclose": ["public-findings"]
}
```

The job still waits for both prerequisites. Only the selected prerequisite output is eligible for prompt delivery, subject to the saved seat context policy. `disclose: []` creates order-only dependencies; omitting the field preserves the existing context behavior. Unknown IDs, excluded dependency-content policies and unsupported job routes fail validation. Source-blind acceptance retains its independent observation contract. A native harness's host visibility is not guaranteed by this prompt selection. No observer, new communication transport or permission is introduced.

Ordinary source-enabled reports can additionally set `retrieval_query` to a nonempty literal query of at most 128 characters. This opt-in replaces full source snapshot delivery and selected ordinary dependency bodies with bounded, redacted lexical excerpts (up to 24 matching lines across inputs, four per artifact, 512 bytes per line, and 32 KiB for dependency selection bodies). Source remains the approved Git revision; selected dependencies are still verified against the journal. Match line/column coordinates refer to the redacted view, not raw source. Missing, truncated and exhausted results are explicit. The trace distinguishes transformed handoff bytes from raw report delivery. Source-blind acceptance, edit, candidate and native-tool routes do not support this mode. In a [direct report](run-engine.md#direct-api-execution) the targeted prompt has no follow-up file tools. To inspect more, review a new scope. These filters cannot isolate an installed agent from its operating environment.

An ordinary reader shares a 32 KiB handoff allowance across reports in scheduler order. Withholding an earlier report during inspection does not give the next report a larger allowance. If inputs are pending or unsupported, lookup cannot reconstruct that combination. Check `handoff_selection` or `targeted_selection` for the dispatch phase. A saved view created under older limits may require rebuilding.

The `evidence_lookup` field lists visible holders and matching line numbers, plus known gaps. An empty search with incomplete coverage cannot establish that a fact is absent. In the [two-assignment fixture](../tests/test_scoped_claims.py), an instrumented reader combines a fact from a source with one from a report. The fixture tests disclosure and utilization in that reader. Actual provider utilization remains unknown.

## Inspect identities, evidence and scoped context

```sh
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --foundation
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --context-map REPORT_JOB --query 'symbol'
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --context-map REPORT_JOB --checkpoint CHECKPOINT_DIGEST
```

`--foundation` returns a bounded projection of the retained journal, including run-bound stable logical seat and task identities, distinct attempt IDs, manifest digest, participation, activation reservation and outstanding attempts, retained event references, observed elapsed/preparation/execution times and existing usage coverage. The follow-up also shows configuration lineage, known/unknown timing distributions, observed ready-to-claim delays, peak concurrent reservations, blocked prerequisites and a dependency-weighted path of observed claim durations. These are journal-derived measurements, not a measured wall-clock critical path or a provider queue estimate; satisfaction/gate waits can be included in ready-to-claim timing. Incomplete durations and unobserved contention stay unknown. Native session IDs, native resume/compact/fork/steer and unknown charges are not invented. Coverage is partial when the retained trace window or attempt reconciliation is incomplete. This projection does not itself adjudicate task or mechanism acceptance.

### Find a symbol or inspect a reviewed edit

Use `--context-map REPORT_JOB` for a report's approved committed files and selected, verified prerequisite evidence. Apollo reads Git objects and checks the current assignment, HEAD, guidance and journal checkpoint. Cancelled, superseded or interrupted runs cannot supply a current view. Edit, candidate-check and native MCP handoffs remain unavailable to ordinary report lookup.

For a targeted report, lookup reconstructs the frozen task query using the same dependency-first allowance as the prompt. A second search can narrow those excerpts. It cannot reveal excluded source lines, raw symbol names, or unselected report text. Blank lines and leading spaces preserve coordinates in the redacted view. Partial lines are ineligible for citations. Withholding a handoff does not give another artifact a larger selection budget. Full approved inputs remain in the underlying audit stores.

Check `targeted_selection.phase` to distinguish inputs still pending, an approved selection and a recorded dispatch. A recorded dispatch requires the exact dependency communication digests and reconstruction of the approved prompt digest. It does not prove the recipient read or used a fact. The lookup omits the static symbol index for excerpts to avoid disclosing other source lines.

With `--query`, inspect `repository.lookup` for matching Python symbols, calls and imports involving matching files. For example, searching for a protocol class can show which approved modules import its file. The analyzer recognizes literal `Protocol` and `ABC` base names as hints. It cannot prove interface conformance, dynamic dispatch or runtime use. It skips symbol extraction when redaction could change source references. Check incomplete files, unresolved edges and omitted counts before interpreting an empty result. Lexical excerpts cover up to four matches per artifact and 24 overall.

To inspect the version produced by an edit, use its current active candidate checkpoint after a human has approved the exact handoff.

```sh
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --context-map EDIT_JOB --map-candidate CHECKPOINT_ID --query 'symbol'
```

This read reconstructs the sealed candidate in a temporary Git repository. It selects only the edit's approved replacement and new paths, subject to the snapshot limits of 64 paths and 64 KiB. A pruned checkpoint or changed evidence blocks inspection. The result gives the operator evidence about the candidate. It grants no model access and cannot start or resume work.

Each lookup rechecks access and reads the current authorized blobs before reusing static metadata. The process cache holds up to 64 analysis entries of at most 64 KiB each. Keys include the analyzer version, run, job, permissions, source revision, path and content identity, plus the exact checkpoint and tree for a candidate. Closing the process clears this cache.

### Reconcile historical claims and report resource coverage

Every bounded work contract replays start, uncertain-exit and terminal events against the frozen job/seat ownership, cumulative reserve, group and run concurrency limits. Scheduler admission and review both check this evidence. An uncertain exit keeps its claim occupied until reconciliation; no claim is refunded. `claim_replay` distinguishes pass, fail and not-applicable. A failed replay makes foundation coverage partial and prevents further admission on that evidence; it need not invalidate an independently verified task receipt. For managed descendants, the inspection reads the root and verified children in one journal transaction, with a subtree claim total, outstanding count, reserved child approvals, protected unclaimed child claims and per-run coverage. This does not authorize additional descendants.

`resource_observation` separates known zero from missing provider-reported token fields and records per-field coverage; cache and reasoning fields can overlap other counts. No normalized cross-provider total, billable cost or quota is inferred. `admission_time` reports the sum of observed scheduler admission intervals, excluding gaps between admissions; interrupted/incomplete intervals remain unknown or partial. This is not provider wall time, CPU time or an enforced time budget. The Office foundation view exposes these observations.

### Preserve selected findings and contradictions

```sh
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --query 'symbol'
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --save-memory VIEW_DIGEST --claims claims.json
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --list-memory --memory-limit 20
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --list-memory --memory-after LAST_DIGEST
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --load-memory DERIVED_DIGEST
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --search-memory DERIVED_DIGEST --query 'symbol'
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --remove-memory DERIVED_DIGEST
```

### Inspect approved inputs and claim relationships

In Live Office, open **Inspect task inputs** or the collective **Job and evidence graph**. Expand a report and search for text. Results show the source file or sending task and seat, redacted line numbers, omitted ordering dependencies and checkpoint. Search is read-only. Revalidate before reusing a result after a revision change. Loading a saved view also returns `relationships` keyed by claim digest, with source files, handoff holders and opposing claim IDs. These links describe the operator’s selected evidence. They do not settle contradictions.

The view references canonical approved Git blobs and retained handoff evidence. Its redacted archive is capped at 8 KiB per artifact and 32 KiB total. `claims.json` is an array of operator-selected `finding`, `hypothesis`, `counterexample`, `unresolved` or `alternative` records. An alternative requires `alternative_to`, the digest of an earlier claim in that view. Alternatives need not contradict the earlier claim. An unresolved item cites the lines that leave the question open. Each includes `evidence` (1-8 `{"artifact": "ARTIFACT_ID", "line": 1}` references to nonblank complete redacted-view lines) and `opposes` (IDs of earlier claims in the same record, or an empty array). IDs are content digests of the normalized claim without its `id` field. The system validates references, not truth or logical contradiction. Save uses the exact inspected view digest; read revalidates the current scope, source, artifact content and journal watermark. Stale or foreign views are rejected. The metadata-only catalog lists exact run/job records by digest (1-50 per page, `next_after` for continuation) as `current`, `stale-or-unavailable` or `invalid-record`. It never returns stale evidence bodies; a current listing is not a replacement for load-time scope and origin validation. Removal deletes only the derived record, leaving canonical audit evidence in place. Stored records do not become prompts or cross-run memory automatically. Redaction is bounded and pattern-based; do not put secrets into selected inputs.

A loaded view and its citation search include `coverage` with the source revision, excluded ordering dependencies, unavailable or withheld inputs, truncation, redaction and any targeted delivery phase. Search returns unresolved claim references separately. No match in the selected lines leaves the underlying fact unknown.

The local `memory-search` action accepts `include_related: true` to retrieve one hop of cited counterevidence or alternatives, including lines that lack the search term. It returns up to 24 related excerpts of 512 bytes each and reports omitted links. Each retains its own claim ID, evidence location and source or sending seat. Ordinary search returns matching citations alone. Both reads recheck that the saved view is still present and visible after rebuilding its evidence.

Use **Search saved citations** in the task input search, then choose a current view. Expand **Claim references** to compare alternative and opposing claims. Loading a view groups identical complete, unredacted text in `repeated_text` and preserves each artifact ID. Equal text alone says nothing about independent verification.

Use `--search-memory` to find which file or sender supplied a cited line. The search revalidates the saved view and returns up to 24 matching citations, their claim IDs and opposition links. A missing match says only that no cited line matched.

### Withhold one artifact from operator lookup

Run `--memory REPORT_JOB` and inspect the returned view ID and archive. To permanently withhold one artifact from that run and job's memory and committed context map, pass the view ID and the chosen archive artifact ID.

```sh
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --memory REPORT_JOB --redact-memory VIEW_DIGEST ARTIFACT_ID
```

**This deletes every saved derived view for that run and job.** Each saved manifest binds the entire archive. Previously issued view IDs and checkpoints become stale. Use `--remove-memory` instead to delete only one saved view. Redaction leaves the underlying Git objects, journal, review evidence, other jobs and approved dispatch inputs intact. It cannot revoke a grant, recall a previously delivered prompt or erase copies already exported.

### Retire an ordinary report

Preview the loss of a passing report in a settled run before review. Check the attempt ID, digest, size and counts of affected records. Confirm only if losing the report and its review evidence is intentional.

```sh
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --retire-report JOB
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --retire-report JOB --confirm-retirement PREVIEW_DIGEST
```

Confirmation permanently blocks reads of the attempt, drops saved memory views across that run and retires its checkpoint documents. Capture costs remain spent. A changed preview requires fresh confirmation. ApolloCast verifies the retained file before removing it. If a lock prevents removal, release the lock and retry the same confirmation. Restoring a copy does not restore access.

The journal keeps the attempt identity. The project store keeps the retirement record. If the file changes during isolation, cleanup stops and preserves the unexpected bytes in the attempt’s retirement directory. Previously delivered inputs and external exports cannot be recalled. Review and replay that need those bytes will fail. The command refuses inherited reports, superseded or reviewed runs, delivery and delegation runs, and reports with managed tools or special acceptance.

### Follow imported Python calls

For an approved Python file, the repository map can link a direct imported name or module alias to a unique top-level function or class in another approved file. Look for `inferred_definition` on a call or search for its name in Office. The path and line are a static hint. Dynamic dispatch, rebinding and reflection remain unresolved. Version 5 of the analyzer includes inferred callers in definition searches even when a local alias changes the name. It suppresses hints for ambiguous bindings such as a reassigned import, a shadowing parameter or a wildcard import. The lookup reports an incomplete index for unsupported, redacted or partial files and bounded result sets. The cache is keyed by the selected revision, approved scope and blobs. Invalidation also prevents an in-progress parse from restoring a retired cache entry. See the [scoped evidence fixtures](../tests/test_scoped_claims.py).

### Preserve report checkpoint metadata

An approved execution specification may include `preservation` with `jobs` naming ordinary report tasks, `max_captures` between one and eight and `fallback` set to `settlement`. This freezes a shared capture budget for the approved lineage. After an eligible report attempt settles, the scheduler attempts one scoped metadata checkpoint. It records the validated attempt history, journal prefix, source revision and authorized artifact references without starting a model or copying report text into a prompt. The same attempt cannot consume the budget twice. Failed, blocked and successful settled attempts are eligible when their scoped evidence remains valid. Cancellation, incomplete lifecycle or changed source may prevent a checkpoint.

Inspect the remaining budget and checkpoint IDs with `python -I orchestrate.py run PLAN_DIGEST --project PROJECT --preservation-status JOB`. Revalidate one historical record with `python -I orchestrate.py run PLAN_DIGEST --project PROJECT --verify-preservation JOB CHECKPOINT_DIGEST`. Verification checks current scope, retained artifact identities, the captured journal prefix, settled history and non-regressing claims. It returns metadata rather than the captured source text. A changed or withheld artifact invalidates its historical checkpoint.

Version 2 records also bind goal and contract digests, unfinished requirements, attempt and control events, and exposure references. Optional `minimum_prompt_bytes` skips capture below a verified dispatched prompt size. Unknown size falls back to settlement under the same budget. Omit the threshold for every eligible settlement or omit preservation to disable capture.

Context pressure is **unknown** because this route has no qualified live context-window measurement. A missed capture gets one more chance when the scheduler has no jobs in flight. A failed capture leaves the report outcome intact. The approved settlement fallback does not measure pressure. Preservation cannot change the settled attempt or stop scheduling. Status shows the shared budget, checkpoints for the selected job and settled attempts without a checkpoint. A missing checkpoint has an unknown cause. Budget exhaustion and stale evidence are possible causes. These records do not guarantee recovery or native resume. They contain metadata and references, not canonical evidence bytes. Current scope, retained report bytes and provenance must be checked before reuse. The existing structured-restart checks remain authoritative. An exact cumulative amendment must keep the preservation policy unchanged. Earlier captures count against the successor's budget. Status shows the inherited count and lists only the selected run's checkpoints. Withholding a source removes the derived checkpoint documents for that job and retains a spent marker so a later callback cannot recreate them. A separately approved new run has its own budget.

### Structured restart

On 17 December 2026, two live restricted Codex CLI 0.166.0 reports compared cold and structured retries. Each disposable plan allowed two activations and two attempts. Both used the same committed synthetic inventory and an injected failure before the first provider launch. Each retry returned the exact missing ID. Only the structured retry recorded a checkpoint. This verifies a fresh process on that route. It establishes neither a quality advantage nor native session portability.

Set `restart_context: "structured"` on an ordinary report job with a cumulative work contract. Retry one explicit root at a time. Descendants restart cold. The retry records settled attempts, evidence references, selected dependency origins, approved goal, source, contract and job digests, and cumulative claims.

In Office, open **Inspect resource envelope** and expand **Task identity and attempts**. Choose a task to compare its attempts. The logical task and seat stay fixed within the approved run. Each attempt has its own ID. The role version identifies the portable role definition. The team snapshot includes assignment-specific settings. A role digest does not establish that a profile was saved or grant access. Checks without a roster have no role. The agent version covers the portable role, settings and optional context. Setting sources show the winning layer for each key in team, role and seat order. Office also shows instruction and context defaults and whether the assignment adds to or replaces them. A second session opening makes the reference ambiguous and removes it from the task summary. For supported CLI opening events, Apollo hashes the run, provider and reported session identifier into a reference. A repeated reference within one run can flag possible reuse. It does not establish session continuity or independent work. An unobserved session remains unknown.

New version-3 checkpoints bind this identity, including the saved profile when present. Apollo checks it against the frozen plan before admission and again before fresh dispatch. Recomputing the checkpoint digest after changing a role or seat cannot authorize a different task. Version 2 retains the original run and journal checks. Both versions pin the retained journal prefix by cursor, count and content digest, up to 4,096 events and 16 MiB. Apollo revalidates selected dependency contents and origins, previous successful report bytes and claim counts. Version 1 is historical only and needs a newly approved continuation before dispatch.

The fresh turn receives bounded retained metadata and the ordinarily authorized context. It receives no failed raw output or hidden reasoning. Trace records a checkpoint digest. Missing lifecycle evidence blocks restart and claims remain charged. Native resume, compact, fork and steer still require route-specific verification.

No general semantic index, active agent lookup service, proactive memory agent or procedural memory, cross-run/team retrieval, verified native fork/restore, general deletion of other canonical artifact types or broader repository access has been shipped by this checkpoint.

## Run a paired no-paid fixture

The headless `trial` command compares already approved runs of built-in local scope/CSV checks. Set up distinct prepared fixture Git project roots under one existing workspace, with the same committed source revision, assignment goal and evaluator pin. Approve each plan using the ordinary plan approval procedure, with an exact work contract. This route deliberately rejects native harnesses, arbitrary check scripts, reviewed candidates and amendments. It neither selects a model nor claims native qualification.

Example trial specification (replace the run digest placeholders with actual approved plan IDs):

```json
{
  "version": 2,
  "max_activations": 2,
  "pairs": [
    {
      "repeat": "repeat-1",
      "baseline": {"project": "baseline-fixture", "run": "BASELINE_PLAN_DIGEST", "evaluator": "scope"},
      "treatment": {"project": "treatment-fixture", "run": "TREATMENT_PLAN_DIGEST", "evaluator": "scope"}
    }
  ]
}
```

```sh
python -I orchestrate.py trial --project WORKSPACE --file trial.json
python -I orchestrate.py trial --project WORKSPACE --file trial.json --approve MANIFEST_DIGEST
python -I orchestrate.py trial --project WORKSPACE --file trial.json --record --expect-manifest MANIFEST_DIGEST
```

Preview freezes the variant grouping, distinct local project identities and approved run IDs, source/goal/evaluator pins, declared activation budget and limited environment metadata. Version 2 additionally pins job specifications, configuration lineage, run slots, interpreter implementation, architecture and Git version, and excludes native/external authority and retry policies. No model/sampling/seed setting is invented for built-in checks. Version 1 manifests remain readable; all new dispatches, including version 1, must meet the strict no-external-authority/no-retry contract. The optional `--expect-manifest` record argument requires exact manifest equality, not merely a matching trial filename. Exact digest approval is necessary before execution. Every variant must be fresh at admission; reused project roots, overlapping roots, repeated runs and insufficient budgets are rejected. Dispatch uses the ordinary scheduler, sequentially, with fresh admission rechecked inside its transaction; cancellation or a refused dispatch stops subsequent dispatch. Start output includes exact dispatch and settlement receipts and separate attributed counts (`attributed_count`, `attributed_task_pass`, `attributed_mechanism_pass`), distinct from all retained observations. `--record` reads retained observations and does not start work or recreate an earlier dispatch receipt. A new repeat needs fresh separate projects and runs, not a retry. Current replay requires the original pinned source and assignment still to be available and current. JSON output records task outcome separately from the applicable limited mechanism criteria (journal claim bounds, verified evaluator receipt, retained journal coverage and required job claims). Missing/invalid evidence remains unknown or a failure rather than becoming a pass. A failed evaluator may coexist with a functioning mechanism; a passing evaluator does not waive a mechanism failure. This local fixture is not a controlled native model comparison, exhaustive isolation qualification or proof of superiority. Version-2 observations include per-field resource coverage, scheduler admission intervals, retained attempt references and summed claim durations when complete (not wall time). The existing [Research Lab](research-lab.md) provides a broader registry and analysis on eligible routes; full environment capture, native isolation and causal/statistical qualification remain open.

## Inspect elapsed time and export events

In `run ID --foundation`, `bottlenecks.wait_overlap` measures time from run admission or the last observed prerequisite completion, whichever came later, to each claim. It separates time with the same seat occupied, all run slots occupied, both or neither. Concurrent waiters contribute separately. Missing settlements or inconsistent occupancy leave totals unknown. These intervals alone cannot explain a delay.

Use `run ID --trace-otlp --limit 50` to print an offline OTLP JSON page. Repeat with `--through` fixed to the first page's upper bound and `--after` set to the previous `apollo.next_after`. Stop when that attribute disappears. Each event becomes a point span. The export hashes job and attempt references and omits authored content. Timestamps and repeated references can still reveal activity. Page coverage is partial for a tail or a truncated page. Summary coverage describes the retained history separately.

Use `run ID --trace-retain --through N` to save a metadata page locally. Optional `--after` and `--limit` select the page. Use `--trace-pages` to list up to 64 pages per run, `--trace-load PAGE` to revalidate one against the journal and `--trace-remove PAGE` to delete that copy. Each page is limited to 128 KiB. Removing the copy leaves the canonical journal and any exports intact.

When a terminal event includes an explicit `request_id`, the stream records a digest scoped to the run and adapter. Repeated identical usage counts once. Conflicting reports for the same ID withdraw the corresponding totals. Every attempt still consumes its claim. Sessions, messages and transport IDs cannot establish request identity. Adapters may supply no request ID.

Trace events link admission, claim, dispatch and settlement. A parent may precede the current page. Missing milestones stay unknown. Duplicate usage withdraws the ambiguous total, and late progress cannot change a settled attempt. The foundation view separates reported charges, unknown estimates, local receipts and observed native calls. Neither a subscription nor a zero reported cost establishes personal billing. The contention view counts a wait only while the same seat runs the same pinned tool. Failure links identify failed mandatory prerequisites at the time of blocking.

Reviewed candidate searches attach a citation to complete, unredacted matching lines. Repeat the search against the active checkpoint and compare the citation ID. It binds the edit, base, target, blob, path and displayed line. Pruning the checkpoint prevents reuse.

## Recheck a review

Choose **Recheck evidence** in Live Office or run `run ID --progress-receipt`. Save the returned ID and supply it with `--checkpoint DIGEST` to detect changes. Apollo rebuilds the handoff and binds the receipt to the source, assignment, evaluator, candidate and observation digests. A missing tool receipt prevents a passing result. Version 2 names the origin run, logical task, agent and attempt for each check and records the combined candidate commit and edit references when available. Rebuild older digests before comparing. The human decision is recorded separately and changes the receipt. Only the ordinary review and export controls can release a candidate.
