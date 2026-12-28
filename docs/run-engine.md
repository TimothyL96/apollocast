# Plan and run an assignment

An approved plan freezes a saved assignment revision, a Git commit, and the exact work, input scope, and review obligations for each job. Use a [prepared Git project](user-guide.md#set-up-a-project) and a saved assignment with observable criteria. To plan in the browser, use [Plan tasks in Crew Portrait](user-guide.md#plan-jobs-in-crew-portrait).

[First check from the command line](../examples/README.md#run-the-first-check-headlessly) · [Owner and messages](#tasks-and-project-agents) · [Memory](#memory-in-chat) · [Direct API](#direct-api-execution) · [Recover a run](#pause-retry-and-recover)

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

## Tasks and project agents

An approval links the run to a task. An explicit owner takes priority. Otherwise Apollo prefers the first eligible edit author, then an ordinary report seat, then the first job's seat. Local checks can run alone. To choose an owner in advance, use **Task owner and history** in Setup or the headless commands below. Use the saved seat ID, or `local-check` for a checks-only team. Supply `--project PROJECT` to each command when outside the project.

```sh
python -I orchestrate.py task create --title "Keep the existing flag" --assignment ASSIGNMENT --agent SEAT
python -I orchestrate.py agent list
python -I orchestrate.py task status TASK
python -I orchestrate.py task send TASK --conversation CONVERSATION --client-request draft-1 --mode queue --text "Check the previous version too"
python -I orchestrate.py task inbox TASK
```

Use `--task TASK` when previewing the next plan for this task. Review [the recipient list](readiness.md#read-the-preview-status). Only ordinary report or edit jobs for the owner can receive private task messages, selected context and decisions. Merge, acceptance, observation, managed reply and fresh action jobs are excluded even when using the owner's seat. Saved preferences additionally require `assignment_note` in the job's selected context. [Recipient rule](../run_engine/tasks.py) · [Preference filter](../run_engine/task_memory.py)

Review the exact recipient and inputs. Approval and Start remain separate. `agent` names a seat in the plan. `agent_id` identifies the project agent across assignments. Use `--agent-id ID` when creating a task or transferring it to an existing agent. Creating an agent on another assignment does not merge identities by display name.

For a task transfer, use `task transfer TASK --assignment ASSIGNMENT --agent SEAT --rationale TEXT --revision REVISION`. Inspect the replacement and repeat with `--approve DIGEST`. Transfer and restart change the conversation and invalidate the old ownership. A paused owner blocks dispatch. An active attempt or unknown external effect may require reconciliation. `agent rename ID --alias NAME --revision REVISION` changes the displayed name without changing the approved role. Retirement is permanent.

Use a distinct request ID for each send. Retry uncertain sends with identical fields and the original ID. `--mode steer` fences new actions for a fresh plan. `--mode queue` leaves this turn eligible. Refresh the inbox before changing a waiting message. Editing text creates a new message version. Moving between Queue and Steer changes the queue revision and preserves the message version. Use the displayed values for each action. If a correction has already replaced a requirement, send a linked correction to change it.

| Intent | Command after `python -I orchestrate.py` |
| --- | --- |
| Edit waiting text | `task inbox-edit TASK --message MESSAGE --version VERSION --action edit --text TEXT` |
| Withdraw it | `task inbox-edit TASK --message MESSAGE --version VERSION --action withdraw` |
| Move a queued request to Steer | `task inbox-edit TASK --message MESSAGE --version VERSION --action promote --queue-revision QUEUE_REV` |
| Put a correction back in the queue | Use `--action defer` in place of `--action promote` with the current queue revision. |
| Reverse two waiting messages | `task inbox-reorder TASK --queue-revision QUEUE_REV --messages SECOND FIRST`. Include every waiting queue ID exactly once. |

`task stop TASK --conversation CONVERSATION --client-request stop-1` requests cancellation separately. It cannot undo a completed side effect. See [delivery semantics](harness-design.md#what-the-developer-sees).

**Collect fragments** gives rapid sends a shared queue ID while preserving each receipt. The composer finishes the group after 250 ms of quiet, one second from the first fragment, 16 messages or 24 KiB, whichever comes first. **Finish group now** ends it earlier. In the CLI give consecutive `--mode queue` sends the same `--collect ID` for one task. Each send needs its own request ID. The owner still needs a reviewed group and plan.

One approved owner turn can carry up to 64 current Steer messages in saved order, within a combined 24 KiB budget for their text and attachment references. Reviewable follow-up groups still contain at most 16 messages. A transport retry keeps the original receipt, and a deliberate repeat with its own request ID remains in the turn.

Use `task inbox TASK --waiting` to see related follow-ups. An explicit reply, a shared reference or overlapping terms can suggest a group. Apollo keeps the original messages in arrival history. **Use together** or `task use-together TASK --approve DIGEST` moves that exact group to Steer and requires a new plan. Editing a member or changing the queue invalidates the proposal. Repeats stay independent. A shared phrase cannot erase a correction or close an answer.

Use `task attention` to return to a blocker or `task requirements TASK` to inspect the source, timing, state and evidence of each request. In **Requests and answers**, each answered clause links to its reply span. After an independent approval, use **Link a reviewed check** to select the passed criterion that addresses a work request. Reopen the handoff to inspect the candidate and checks. The person making this link judges relevance. Apollo rechecks the exact handoff, task, version and criterion.

For a local answer, submit `task answer TASK --revision REV --steering-revision NUMBER --client-request ID --text TEXT --parts FILE`. The file is an array of `{id,version,start,end}` records. Each range uses Unicode code point offsets into the answer, starting at zero and excluding the end. Cover each currently due question once. Use the same client request ID and content to recover an uncertain acknowledgement. This operation publishes locally within the project.

To publish a bounded subset of due answers, pass `--partial` or set `partial: true` on the answer request. Only the cited versions are closed, so a large answer set can be completed in several publications. An explicit Steer answer clause may include `before_work: true`. Obvious wording such as “tell me why first, then add the note” also sets this order. While that answer is due, keep using read-only reports and publish the answer before approving or performing edits, merges or native tool actions for that task. A queued clause takes effect after promotion.

## Memory in chat

Type “Remember that older readers still use the original flag” in Office. **Remember in this chat** saves the preference in one click. **Save elsewhere** lets you choose a wider audience. Confirmation clears the exact memory command without sending it as work. Anything you type while it saves stays in the composer. Ordinary messages and tool output never become preferences on their own.

| Choose | Available to |
| --- | --- |
| This chat | The current owner and conversation, including after reopening the app. Restarting the task or transferring ownership starts a different conversation. |
| Folder | Eligible owner jobs in this project with approved file or edit paths beneath the exact folder. `src/api` matches `src/api/v1/routes.py` and excludes `src/api-old/routes.py`. |
| This project | Eligible owners across this project's chats, including new tasks. |
| All projects | Eligible owners in any project on this local OS account. Keep secrets and project details out of this scope. |

**Memory updated** confirms a local write. An exact repeat returns **Memory already saved**. Open **Memory** to inspect, edit or forget entries. Its count includes available folder notes. **Preview for this chat** uses the saved assignment draft and keeps the current conversation. The plan shows exactly which notes apply and who would receive them. Approval and Start remain separate. A save never injects text into an active request.

Apollo chooses up to 16 memories within 16 KiB of encoded data for a plan. Chat preferences come first, then deeper matching folders, project and general preferences. Recent versions win ties. Equal text is sent once per job. The preview reports omissions. Current instructions take priority. Recall requires an owner report or edit with assignment notes enabled. Delegated plans, other seats, reviewers, acceptance, merges, observers and local checks receive no automatic memory.

```sh
python -I orchestrate.py context save TASK --revision REVISION --scope folder --folder src/api --text "Keep both response formats"
python -I orchestrate.py context show TASK --scope auto
python -I orchestrate.py context forget TASK --revision REVISION --scope folder --note NOTE --version 1
```

Use `session`, `folder`, `project` or `general` when saving. To correct a memory, repeat `save` with its scope, `--note` and `--version`. Use `plan --task TASK` to continue that chat. The saved plan pins references. A correction or removal blocks further use of a stale version. Forget clears every local body for that note and prevents reconstructing past prompts from it. A prior recipient, output or backup may still hold a copy.

## Project notes and compact context

Use **Private notes and context** for a decision you want to select manually for one project agent. Search and select notes, then preview the recipient, text, covered instructions and size. Save the context for the next plan. The [automatic memory controls](#memory-in-chat) are separate.

```sh
python -I orchestrate.py context show TASK
python -I orchestrate.py context save TASK --revision REVISION --text "Read both formats while the older consumer is active"
python -I orchestrate.py context compact TASK --selected NOTE
python -I orchestrate.py context compact TASK --selected NOTE --approve DIGEST
python -I orchestrate.py context forget TASK --revision REVISION --note NOTE --version 1
```

Use `context save` with `--note` and `--version` to correct a note. `context compact TASK` without a selection previews a checkpoint with no notes. The local checkpoint stores exact message references, current ownership and up to eight recent attempt references. Older history stays in the journal. Later instructions are read from their current versions on every plan. A race during preview requires a fresh preview. This does not compact the provider's internal session.

Private notes are scoped to an agent. Search uses literal matches and adds an in-memory FTS5 ranking from 16 notes when available. Only IDs and rank keys enter the ranking cache. Editing or forgetting a selected note invalidates that context. Forget removes text across local note versions and keeps audit hashes. It cannot erase copies from past recipients, outputs or backups. Use a fresh checkpoint to continue. A fresh conversation requires a new manual selection.

Historical review checks the original prompt proof against the approved checkpoint and its exact note versions. Later selections and edits can leave that proof verifiable while the original note bytes are retained. Forgetting a note keeps the recorded digest and prevents reconstruction. A new dispatch requires approved current context.

## Shared account limits

Use `python -I orchestrate.py quota --project PROJECT` to see the current project identifier, configured windows, pending capacity and provider holds. This is account-wide local policy. It cannot observe other applications or launches before this version began recording them.

For example, save this JSON as `rules.json` to limit one installed route across workspaces. In a fixed hour allow ten launches, keep two starts for source-blind acceptance and allow at most two launches at once.

```json
[{"name":"reports","routes":["native/codex"],"seconds":3600,"starts":10,"reserve":2,"parallel":2}]
```

Preview the full replacement with `python -I orchestrate.py quota --file rules.json`. Inspect the previous rules. Repeat with `--approve DIGEST` to apply exactly that change. An empty array removes local caps. This never approves or starts work. Rules can overlap. Limit a rule to a `project` identifier or exact `model` label and set `alert_percent` (default 80). Use a broad account rule alongside narrower rules so a change of model cannot bypass the total. Windows align to Unix time. Pending reservations count through a reset. Each protected check launched in the current window uses one of its reserved starts. A still-pending check from a previous window consumes capacity without reducing the new reserve.

Usage windows and provider holds share the local Apollo operator registry across its workspaces. A route can use different provider accounts over time. Those launches share the local route pool, while exact provider billing account identity remains outside these totals.

The scheduler reserves at dispatch. A refused attempt is blocked and can be retried after capacity returns. Failed launches still consume starts once dispatched. Missing usage stays unknown. Internal requests, provider balance and monetary caps cannot be enforced inside a native session. Direct request bounds require a controlled adapter. A provider authentication, billing or rate-limit failure can hold the route. After checking its status, use `python -I orchestrate.py quota --clear ROUTE --version VERSION` with the current hold version. Clearing a hold sends nothing.

Use `quota --from-epoch START --to-epoch END` for the selected project and half-open Unix time range. Each group identifies the route, model, agent, purpose and retry status. `observed` sums only fields that arrived. `missing` counts calls without each field. Keep provider cache fields separate because an input count may already include cached tokens. Pending reservations are commitments, never observed spend.

A plan preview distinguishes bounded direct calls from installed-agent launches. Inspect a helper’s prerequisites, shared reads, overlapping writes, capacity warnings and [call history](../run_engine/resource_history.py). History groups up to 32 recent calls by project, role version, purpose, route, model, job type, committed source size class, direct settings and policy revision. The preview compares first calls only. A longer continuation has its own history. For each token field it needs at least eight complete observations. A greater than twofold shift in the median between halves with a one-token floor hides the range. A real zero remains visible. The range describes past calls. It cannot guarantee cost, model quality or remaining provider quota.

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

Open an attempt's **Source patch** in Live Office or from its recorded replay event. The CLI writes that attempt's verified patch bytes to standard output with `run RUN_ID --project PROJECT --patch ATTEMPT_ID --sha256 RECEIPT_ID`. Find the attempt and `result.patch.id` with `run RUN_ID --status`. For a reviewed combined delivery, use the [approved patch export](issue-intake.md#export-an-approved-handoff).

### Direct API execution

**Implemented with simulated provider coverage.** The [route matrix](harness-qualification.md) records live qualification separately. This is an API connection. An installed agent's sign-in does not supply this key.

| Job | Local operations the model can request |
| --- | --- |
| Ordinary report | `read_lines` for up to 200 lines, `search` for up to 32 literal matches and `lookup` for possible definitions or callers within the approved files. |
| Report with `retrieval_query` | No local tools. The model receives the approved, redacted selection in the prompt. An unexpected tool request fails the turn. |
| Scoped edit | Ordinary report reads plus `stage_file` for complete text at an approved destination and `check_candidate` for Git patch scope and Python syntax on the exact revision. |

The edit's own check is an early repair signal. Include the edit among the review authors and require a separate seat's pinned candidate check in the review criteria. The direct route excludes native skill and MCP calls, source-blind acceptance, managed replies and quorum jobs. Choose a supported route for those operations. [Tool definitions and limits](../run_engine/direct.py) · [Offline repair walkthrough](../examples/README.md#follow-a-correction-through-a-restart)

Set the seat harness to `direct`, provider to `openai`, and specify an exact model ID. Set `APOLLO_OPENAI_API_KEY` only in the launching environment. Give that account setup a nonsecret `APOLLO_OPENAI_ACCOUNT_REVISION` label and change the label when changing accounts or rotating this credential. Apollo stores the label's digest in the approved plan and reads the credential during Start. The fixed Responses API endpoint uses the API account's billing. [OpenAI Responses streaming](https://developers.openai.com/api/docs/guides/streaming-responses)

Preview the job and approve the exact plan before Start. A job can supply `direct` limits in its execution specification. Defaults are six model calls, 256 KiB per request, and 4,096 output tokens per response. The existing job timeout bounds the turn. Shared output and request limits apply to every call. A configured hard input-token limit holds a call when only the encoded input byte count is known.

The direct adapter reveals only scoped reads, lookups and permitted candidate operations. It buffers tool arguments until the provider completes the response, records each result, and sends only complete tool exchanges into the next request. New steering, Stop or a revoked selected note closes admission. The adapter rechecks before sending each request body, after connecting. If a scoped local operation already started, its late result is withheld from the next request. Edits stage exact paths and bind the patch bytes to the checked candidate. A separate pinned candidate check and human review protect delivery. An interrupted send or dropped stream can leave a charge uncertain and place the route on hold. The original request needs reconciliation before replay.

Direct requests reuse a stable prefix and request cache key for the exact approved scope, instructions, account, model and tool schema. Changing those inputs produces a different key. Each attempt also memoizes repeated scoped reads on the same source and candidate revision. Staging a change invalidates those local reads. When a request reaches its byte budget, older whole exchanges are dropped with the omission count recorded. The required instructions and newest complete exchange must still fit. Call receipts record reported cache tokens, elapsed time and time to first text when observed. Provider caching uses normal retention and sends no separate warm-up request. [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)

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

**Interrupted direct calls.** After recovery, inspect both the job and the [task action](architecture.md#action-reconciliation). An interrupted job can have a settled action. That means the recorded provider calls match their account receipts. The unpublished report or edit is still missing. Decide whether to retry the job under current permissions and limits. If a receipt is missing, inconsistent or uncertain, keep the action on hold. A stored intent alone cannot prove delivery or justify another charge.

Recovery retains capacity while process ownership or exit is uncertain. A Windows harness is contained in a named, noninheritable Job Object. Recorded scheduler identity and process containment determine whether recovery can release the lease. On macOS the [process reader](../run_engine/process.py) uses [libproc and boot-session identity](../run_engine/darwin_identity.py). If identity cannot be established, recovery after a crash can leave capacity held even for a built-in check. See [platform qualification](platform-support.md#current-capability-boundary). Elapsed time alone never releases capacity. [Local state boundary](architecture.md#local-state)

For different approved inputs, open an [amendment](run-review.md#amend-a-reviewed-candidate) against the closed review handoff. The successor has a new plan digest and collects evidence against its own candidate.

The optional graph-mode metadata observer job (including conditional terminal thresholds), immutable candidate advice, bounded foreground retry policy and bounded chained preapproved report actions with distinct-subject thresholds, terminal vetoes and scoped advisory councils are described in [typed collective execution](collective-execution.md#follow-up-topology-starters-and-bounded-execution). They use the existing approval, journal, review and retry paths; they confer no new authority.

## Task continuity and recurring work

To attach an approved source reference, add `--references FILE` to the [full send command](#tasks-and-project-agents). Supply a JSON list. An attachment object uses `kind: "attachment"` and the exact `project`, `run`, `commit`, `path` and `blob` shown in the task's current approved source manifest. Send it to that task only. The composer saves the reference without reading the file. A subsequent plan using the attachment must have the same owner generation and authorize that exact committed file for its receiving job. A matching path alone is insufficient.

`task inbox-detach TASK --message MESSAGE --version VERSION` removes the attachment from future task input and retains the original receipt and any earlier delivery. Use it when a changed owner or source revision requires a new reference. Approval and Start remain separate. Attachments do not accept uploads, URLs or paths outside the approved committed scope.

Open **Continuity and recurring work** in Live Office for the selected run. The recipient brief shows verified revision references, decisions visible to the current owner, answers owed, waits, and unresolved actions. A replacement owner receives the decisions explicitly shared with that audience. An independent-review brief withholds proposed answers and owner material. Preview a fresh continuation when the revision, recipient or required input changes. Restart preserves history and opens a new conversation without reviving a native session.

`python orchestrate.py task brief TASK` reads the owner brief. Use `--recipient independent-review` for the separate reviewer projection. To record a decision for the original owner, use `task decision TASK --revision REV --summary TEXT --rationale REASON`. Select `--visibility current-owner` only if the decision should follow the role across transfers.

Use `task wait TASK --revision REV --wait-operation set --reason REASON --next-action ACTION` to explain a hold. Add `--target TASK_ID` for a task dependency. To ask for human review or clear a resolved wait, use `task wait TASK --revision REV --wait-operation escalate` or `task wait TASK --revision REV --wait-operation clear`. Check the latest revision before each change. Cycles and exhausted review limits hold new admission.

`task reconcile-effect TASK --revision REV --effect ACTION` previews reconciliation against the original action and attempt. The supported retained local MCP audit can establish an exact pinned read even when the native reply disappears. Apply the reviewed digest with `--approve` to record that result once. Missing or mismatched evidence keeps the effect uncertain. Reconciliation never launches the original action.

An opt-in recurrence records its local start, time zone, interval, UTC expiry, occurrence limit and missed-run policy. Preview it in Office, or use `task schedule-configure TASK --revision REV --rule FILE`. Review and enable the returned digest separately. The local **Check for due work** control and `task schedule-tick TASK` check the clock and record occurrences without starting a run. A repeated wakeup cannot create a second occurrence for the same schedule version and due time. An ambiguous autumn local time uses its first UTC instant. A nonexistent local time is recorded as a calendar skip. UTC is always available and other zones require the host's IANA time-zone database.

Select an eligible occurrence in Builder or follow its **Review occurrence** link in Office. The CLI equivalent is `plan ASSIGNMENT --task TASK --occurrence OCCURRENCE`. Approve that exact plan and Start it separately through the ordinary run controls. Owner changes, schedule cancellation, expiry, unsettled effects and ordinary permission or capacity checks can block admission. `task schedule-control TASK --revision REV --schedule-operation pause` also accepts `resume` and `cancel`. There is no background service installation.

When refreshing in Builder, check that the same task and due time are still selected. If the refresh fails or the occurrence is no longer eligible, refresh again or choose an eligible occurrence explicitly. Clearing the selection deliberately returns to a plan without that occurrence.

A revised schedule can replace a pending occurrence. A due time that already started on that schedule keeps its original run. Check for due work again to refresh a hold on an enabled schedule. The check can still record expiry while paused. Moving the clock back cannot revive a recorded expiry. See [schedule tests](../tests/test_task_schedule.py) for the boundary cases.

### Project note exchange

In Office, open **Continuity and recurring work** and **Project note exchange**. Select the exact note versions to export from the current owner's project notes. The export displays a Markdown bundle with internal links to literal note bodies. Copy it to any location you choose. To import, paste a bundle, expand the proposed note bodies for review, and choose **Save import proposal**. The proposal is private to the receiving task and owner. Source IDs in the document are unverified references. Saving a proposal does not add it to memory, select context or change execution authority.

`task note-exchange TASK` lists current note IDs and versions. Put the selected entries in a JSON file as an array of objects with `id` and `version`, then use `task note-export TASK --revision REV --selected FILE` to write Markdown to standard output. `task note-import TASK --revision REV --markdown FILE` previews the receiving proposal. Repeat with the reviewed digest as `--approve DIGEST` to save it. Use `--markdown -` to read UTF-8 from standard input. A changed owner or revision requires a current preview.
