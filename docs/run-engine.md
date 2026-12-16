# Plan and run an assignment

An approved plan freezes a saved assignment revision, a Git commit, and the exact work, input scope, and review obligations for each job. Use a [prepared Git project](user-guide.md#set-up-a-project) and a saved assignment with observable criteria. To plan in the browser, use [Plan tasks in Crew Portrait](user-guide.md#plan-jobs-in-crew-portrait).

## Preview, approve, and start

Replace `ASSIGNMENT_ID` with the saved assignment ID. The preview's top-level `id` is `PLAN_DIGEST`. Check the commit, ownership, dependencies, effective runtime, scope, pins and [readiness](readiness.md) before approving.

```sh
python -I orchestrate.py plan ASSIGNMENT_ID --project PROJECT
python -I orchestrate.py plan ASSIGNMENT_ID --project PROJECT --approve PLAN_DIGEST
python -I orchestrate.py run PLAN_DIGEST --project PROJECT
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --status
```

By default, `plan` uses the saved execution draft. Add `--file execution.json` to both plan commands to use a JSON specification. `--file -` accepts the specification on standard input. An edited assignment or a moved `HEAD` can invalidate approval or block admission. Preview again if your intended inputs change. Approval records the run with zero attempts until Start.

While a run is active, use `--status` from another terminal. Add `--after CURSOR` to return events after that cursor. The terminal state `completed` means the scheduled jobs produced their outputs. A human verdict on a reviewed candidate is a separate decision. Failed prerequisites hold their dependents while unrelated eligible jobs can continue. [Live Office](live-office.md) · [Review a run](run-review.md)

## Job specification

A specification has a `jobs` array. Each job needs an `id`, `seat`, `kind`, and `instruction`. List predecessor job IDs in `needs`. Inputs configured at the seat level also expand to the jobs owned by those seats. Validated predecessor receipts and reports can become inputs to the dependent job.

| `kind` | Additional fields |
| --- | --- |
| `tool` | `tool`, the exact pin, and either inline `input` or committed JSON `input_file`. A combined candidate check sets `candidate: true` and `input: {}`. With **Checks only** use the `local-check` seat. [Committed CSV criteria](tools.md#check-a-committed-csv) |
| `harness` | `paths` for committed UTF-8 files or directory prefixes ending in `/`, plus optional `timeout_seconds` (default 300). A [source-blind acceptance job](run-review.md#review-a-combined-source-change) supplies `acceptance` instead of source paths. A Codex report can request an [exact native MCP call](tools.md#grant-one-native-codex-check). |
| `edit` | `paths` and optional `timeout_seconds`, plus exact `write_paths` for replacements and/or `new_paths` for additions. |

The [first check example](../examples/README.md#run-your-first-check) supplies a complete tool specification. The [release-notes execution fixture](../examples/0006-release-notes/execution.json) shows two edit jobs, an exact-tree check, and a restricted reviewer. To bind evidence to acceptance criteria, add a [review checkpoint](run-review.md).

### Optional exact work contract and disclosure

See [cognitive foundation](cognitive-foundation.md) for cumulative journal-claim bounds, required/optional static participation, protected verification capacity, component lineage, selected prerequisite disclosure, bounded lexical retrieval, derived evidence views and structured fresh retry. These are opt-in additions to the existing plan and scheduler. Bounded work contracts reject conditional satisfaction skipping. An eligible fixed plan can amend instructions within its original cumulative limits. The structured retry path does not restore native session state.

### Typed graph exchanges

Graph-mode assignments use explicit `disclose` plus optional per-prerequisite `routes` (share, request, or reply with original request ID). Unselected prerequisites are order-only; matching directed channel and seat context are required. The frozen graph route is revalidated at approval and execution. See the [collective plan example](collective-execution.md#request-and-reply-in-a-plan) for exact fields and the static DAG boundary. An ordinary required continuation can declare `quorum` and approved optional members can declare `request_gate` for conditional activation within the same bounded plan. See [optional quorum and request slots](collective-execution.md#optional-result-quorum-and-preapproved-in-run-requests); the journal pins selected passing attempts and the request proof, not a native session. Optional `quorum.timeout_seconds` is a durable logical wait, and `request_payload: "addressed"` selects recipient-only version 2 messages. A continuation can initiate another frozen round. Optional `quorum.reply_format: "status-v1"` requires exact typed replies bound to the addressed question; reported status does not establish evidence sufficiency or authority. Optional `quorum.max_parallel` adds a group-specific concurrency cap; the operator may withdraw only unstarted optional slots with exact revision control, without lowering the approved threshold. The plan may also explicitly opt into automatic settled-leaf retry within its existing approved resource contract.

### Skip work when the criteria already pass

When a deterministic check fully covers the saved criteria, add its job ID to top-level `satisfaction`, for example `"satisfaction": ["check-flags"]`. The scheduler runs those checks first on committed inputs. If all pass, the run is `satisfied` and skips ordinary jobs without probing their harnesses. A failed criterion lets ordinary work proceed. An unavailable check holds the gated work. A change-scope check alone is ineligible for this gate. [Observed satisfaction run](../examples/0006-release-notes/README.md)

## Parallel work

An assignment can have up to 500 seats and a plan can contain up to 500 jobs. In Crew Portrait, set **Capacity & seat counts → Parallel slots** to a value from 1 to 500 to limit how many jobs this run may execute at once. Each seat runs one job at a time. A seat with no assigned work uses no slot.

Give independent jobs to different seats and leave their `needs` empty. At launch, the scheduler admits work up to the smallest available allowance across the run, project, and workspace. For example, a 500-seat team with eight run slots and four project slots can have at most four active attempts. Other runs sharing the project or workspace can reduce the slots available. Waiting jobs use zero slots, and dependencies start only after their validated inputs are ready.

By default, the project is its own workspace with two shared slots. To coordinate several projects, prepare their common root with `prepare --project WORKSPACE --select workspace --apply`. When previewing and approving plans for nested projects, pass `--workspace WORKSPACE --workspace-slots COUNT --project-slots COUNT`. Explicit approval registers the root and fixes those initial workspace and project limits. Each assignment retains its separate run limit.

The workspace and project limits also apply when several processes start runs. Typed nested group limits further constrain claims within a run, and an explicitly bounded root may cap cumulative approvals, depth and active occupancy across its separately started managed descendants. All limits use the existing journal and verified-exit ownership. [Local state](architecture.md#local-state) · [Observed parallel execution](harness-qualification.md#observed-parallel-execution)

## Scoped source edits

For an edit, `paths` selects the approved source context. `write_paths` names exact existing files in that snapshot and `new_paths` names exact additions. At least one destination is required. Replacements and additions share a 32-file limit. Approved input text and proposed output text each have a total limit of 64 KiB. New ancestors must be compatible with the approved Git tree and the other destinations. Additions use Git mode `100644`.

```json
{
  "id": "extend-export",
  "seat": "worker-2",
  "kind": "edit",
  "instruction": "Export all filtered rows and add a test for the full result.",
  "paths": ["src/export.py"],
  "write_paths": ["src/export.py"],
  "new_paths": ["tests/test_export_rows.py"]
}
```

In Crew Portrait, choose **Scoped edit** and fill in the separate fields for replacements and new files. The restricted route sends the approved inputs to Codex and receives complete UTF-8 replacement text. Apollo Cast validates the proposal and writes a local `changes.patch` artifact.

Open an attempt's **Source patch** in Live Office or from its recorded replay event. The CLI writes that attempt's verified patch bytes to standard output with `run RUN_ID --project PROJECT --patch ATTEMPT_ID --sha256 RECEIPT_ID`. Find the attempt and `result.patch.id` with `run --status`. For a reviewed combined delivery, use the [approved patch export](issue-intake.md#export-an-approved-handoff).

## Managed launch and recovery evidence

A managed native attempt rechecks its observed executable revision, selected launch environment and applicable policy/credential state just before releasing the supervised bootstrap. A stale or unavailable input blocks that dispatch; the scheduler does not substitute a different executable or credential route. This is a local pre-dispatch check, not proof of native permissions, active credential revocation or a sandbox. New dispatch events bind the attempt's private lifecycle evidence in the same journal transaction. An interrupted lease can be released only when its retained evidence is consistent and the backend confirms ordinary process cleanup; otherwise it remains occupied. Legacy records remain readable but cannot bypass the lifecycle requirement. [Platform limits](platform-support.md#g01-reconciliation).

## Pause, retry, and recover

Read `run PLAN_DIGEST --status` and include `--revision REVISION` from the response with each command. A stale revision is rejected. Repeating an already recorded control with the same arguments and revision returns its recorded decision.

| Control | Effect |
| --- | --- |
| `--pause` | Stop new dispatch and let active jobs settle. |
| `--resume` | Continue pending work using the approved inputs. |
| `--cancel` | Cancel pending work and stop active harness trees. Earlier verified evidence remains available. |
| `--retry JOB` | Requeue an eligible failed, blocked, interrupted, or returned job. If the reviewer returned multiple jobs, requeue the full return and its dependents. Each job has up to three attempts and two explicit retries. |
| `--withdraw JOB` | Withdraw an unstarted optional quorum slot (selected request only for gated jobs). Requires exact `--revision`; no process cancellation, refund, or threshold reduction. |
| `--cancel-slot JOB` | Request cancellation of one admitted ordinary optional quorum attempt at the exact `--revision`. The activation stays charged, capacity stays occupied until verified exit, and the threshold is unchanged. |
| `--recover` | Verify the interrupted scheduler and work processes have exited. The recovered run pauses for inspection, unless a recorded cancellation settles it as cancelled. |

Recovery retains capacity while process ownership or exit is uncertain. A Windows harness is contained in a named, noninheritable Job Object. Recorded scheduler identity and process containment determine whether recovery can release the lease. On macOS, scheduler identity is reported as unknown, so recovery after a crash can leave the admission and its capacity held even for a built-in check. Elapsed time alone never releases capacity. [Local state boundary](architecture.md#local-state)

For different approved inputs, open an [amendment](run-review.md#amend-a-reviewed-candidate) against the closed review handoff. The successor has a new plan digest and collects evidence against its own candidate.

The optional graph-mode metadata observer job (including conditional terminal thresholds), immutable candidate advice, bounded foreground retry policy and bounded chained preapproved report actions with distinct-subject thresholds, terminal vetoes and scoped advisory councils are described in [typed collective execution](collective-execution.md#follow-up-topology-starters-and-bounded-execution). They use the existing approval, journal, review and retry paths; they confer no new authority.
