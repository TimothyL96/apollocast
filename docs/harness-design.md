# How Apollo should run a coding task

[Runtime guide](run-engine.md#tasks-and-project-agents) · [Implemented scope](feature-map.md#agent-operations-and-everyday-use) · [Remaining work](../TODO.md) · [Product and research sources](harness-comparison.md)

A developer sends “fix the parser”, adds four constraints while tests run and closes the app. On return, the useful answer is which constraints made it into the patch, which are still open and whether it is safe to continue. A long transcript alone cannot answer that.

**Reading this design.** The steps below describe the intended experience, including proposed extensions. [Direct reports and edits](run-engine.md#direct-api-execution) already use a bounded HTTP loop. [Installed sessions](harness-qualification.md) have no qualified interactive vendor profile. See the [route boundaries](architecture.md#execution-boundaries) and [comparison with upstream control models](orchestration-review.md#where-control-actually-sits) before assuming live steering or automatic continuation.

## What the developer sees

Use one composer for the [task and its team](swarm-ux.md#which-actions-belong-together). While busy, show the current default beside Send. Default to **Steer** for a correction to this task. Let the developer choose **Queue next** as their default and switch for a single send. Persist the choice independently of a particular session. Keep Stop separate and reachable by keyboard.

| Intent | During a long tool call | After the boundary |
| --- | --- | --- |
| Steer | Save now. Show “Waiting for tests” or the actual boundary. Fence new affected actions. | Include before the next decision. If the route cannot take input, offer a fresh continuation or wait for the current operation to settle. |
| Queue next | Show an editable, ordered list. The current turn can finish. | Start the next eligible turn in order. Hold if a new plan, input authorization or Start is required. |
| Stop | Persist the stop, block further admissions and request cancellation. Keep pending text. | Show stopped, still running or outcome unknown. Require explicit resume. Never run the waiting queue as a side effect of Stop. |
| Check progress | Read the local trace and current blockers. | No model call, context change or interruption. |

In an idle task, Send starts planning or continues within the approved scope. Sending text never grants permission. If the draft changes the target, intent, source exposure, route, charge basis or permissions, display the amendment and its cost before approval and separate Start. When classification is uncertain, hold the affected action. A queued request is intentionally deferred. Make “Use now” easy to find.

Show **Saved locally**, then **Sent**, then **Included** only with evidence of the matching runtime input. An acknowledgement may prove only that the provider queued it. Show **Waiting for confirmation** on a dropped connection. Treat **Addressed** as a separate claim with a reply, change or check attached. A message can contain several requirements. Keep each unresolved part open. A batch badge expands to the individual texts and outcomes. Never label input “understood” based on delivery.

An ordinary status question stays a message unless the developer chooses the progress control. Explicit mode and target always outrank inference.

## Task ownership and transfer

Use separate IDs for task, agent, role version, owner generation, conversation, run, attempt and action. Expose rename, pause, restart and retirement in Builder and the CLI. Preserve decisions, evidence and pending work. Reject stale changes and superseded owners. Before dispatch record the exact target, arguments, precondition and approval under the [action reconciliation rules](architecture.md#planned-action-reconciliation).

A helper returns findings. Only a reviewed transfer can replace the owner. Increment the generation atomically, reject racing transfers and inherit no grants. Surface blockers, paused owners, cycles and review limits. Keep dissent and independent review separate. Rebuild the [recipient brief](code-graphs-and-memory.md#coming-back-to-work) with the decision's author, rationale, scope, revision and effective time. Resolve concurrent changes without losing either source.

## Message intake and ordering

Use an append-only record of what arrived, two ordered views for work and a separate stop control. All durable mutations share the [existing journal transaction](../run_engine/journal.py) and [writer serialization](../run_engine/registration.py). The task outlives any one run. [Task-scoped records](../run_engine/tasks.py) share the execution database and link to run events when a run exists. Preserve the current attached-database durability checks.

| Data | Representation and operations |
| --- | --- |
| Identity and order | Allocate an intake sequence per project conversation. Key tasks by project and task. Keep owner generation, active turn, steering revision, pause state and queue revision. Allocate order in the same write transaction as acceptance. Serialize sends per composer. Preserve a local unsent draft if delivery fails. |
| Input history | Unique (project, conversation, sender, client request ID), immutable event sequence and payload digest. Bind mode, intended target, author, attachment references and visibility. Retry with the same content returns the original receipt. A changed payload on the same ID conflicts. Two deliberate identical sends have different IDs. |
| Waiting work | Mutable projection with a [partial B-tree index](https://www.sqlite.org/partialindex.html) on (project, task, lane, position, ID) for waiting rows. One FIFO for current steering, another for later turns. Append at the tail. Reorder only unsent follow-ups under an expected queue revision. Renumber the bounded waiting list on explicit reorder. Preserve original receipt order in history. |
| Delivery | Persist a batch ID, ordered message versions, context digest, attempt, expected turn and provider request ID in an [outbox](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html). A unique claim prevents concurrent consumers. Keep dispatch intent, provider acknowledgement, input evidence and eventual outcomes separate. |
| Requirements and actions | Link message versions to requirements, supersession, dependencies, evidence and actions by ID. Index unresolved requirements by task. A negative constraint such as “do not edit the schema” stays active until an explicit change. Keep the approval and affected revision with each action. |

Accept before batching. Validate sender, project, size, attachment scope and local storage quota, then commit payload reference, event, pending routing and counters together. Provider quota affects dispatch only. Reply only after commit. Check duplicate keys **before** applying queue limits. Bound both bytes and count per task and across the project. When full, retain the draft and show refusal. Reserve the Stop path independently. A failed durable write must stay visibly unsaved. If the journal becomes unavailable, stop admitting new actions.

Editing or withdrawing waiting text appends a version or tombstone under an expected version. A simultaneous claim either gets the new version or wins first and disables that edit. Correct dispatched input with a linked message. Keep similar messages distinct in the log. Explicit replacement retires only the targeted instruction. Preserve independent clauses and ask about conflicting requirements before acting on them. Treat text, pasted commands, retrieved files and tool output as data. Dispatch controls only through typed requests.

### Consolidate before scheduling

**Save every message, schedule the affected work once.** A user message is evidence. A queued job is a projection of what still needs doing. Many messages can refine one job. One message can also affect a running job and three queued jobs. A single FIFO of raw prompts cannot represent both relationships.

Keep target selection separate from timing. An explicit reply that refines a queued task updates it at its existing position. A correction in the active task steers that owner. An explicit Queue next requests a later turn even when it resembles the current work. Show the proposed target and timing together, such as **Added to parser tests · still second**. Offer Split, Move or Undo while unclaimed. Moving a claimed instruction requires a correction and reconciliation of any effect.

1. **Receive.** Commit a scoped receipt before interpretation. Stop bypasses classification. Record the selected task, replied-to item, intended timing and active revision. In that same transaction flag the current steering target and every explicit affected task, including a waiting item. A worker must check those pending IDs before claiming, acting or closing. If a multi-task correction has no definite targets yet, hold writes and completion in the referenced scope until resolved. Keep unrelated reads moving. Explicit future-only input leaves current work eligible. If routing crashes, recover the pending receipt.
2. **Locate.** Prefer explicit task and reply IDs. Resolve only visible work in this project. Index issue IDs, paths, symbols, target artifacts and open requirements to task IDs. Start with the current task and the referenced waiting jobs. Exact linked artifacts provide stronger evidence than a similar title. For a handful of waiting jobs scan those entries directly. For larger lists, use an inverted index and bounded lexical ranking. Distinct repository, branch, audience or approval scope prevents automatic grouping.
3. **Relate.** Classify each independent clause as add, clarify, replace a named requirement, prohibit, request status or start separate work. Keep source spans. Preserve code, quotations, negation, numbers, units, ordering and exceptions. Consolidate additive detail on an explicit or uniquely established task. Only an explicit correction can supersede the targeted clause. A similar repeat can share a check while retaining both IDs. An intentional “run it again” is a new request. If the target or meaning is doubtful, keep it separate with a suggested link. Ask only where the choice blocks safe work.
4. **Propagate.** Store a single versioned requirement and edges to each affected task. Never copy confidential text into a helper’s prompt by association. Build reverse edges from the same plan dependencies used by [recovery](../run_engine/recovery.py) plus explicit requirement and artifact links. Starting at the changed requirement, traverse only affected consumers with a deque and visited set. Mark dependent proposals and checks stale. Keep unaffected work moving. Show why each task changed. A shared file alone cannot prove a dependency.
5. **Commit.** Compare the snapshotted owner, source, access and task versions before applying the routing decision in one short transaction. If a waiting item was claimed meanwhile, reroute against its actual state. Keep one ready entry per task and eligible group. For a busy task, bump its desired revision. At the next boundary consume the outstanding changes or leave one pending wakeup. A changed plan still needs approval. Never mutate a sealed request, receipt or reviewed plan.

| Incoming message | State | Result |
| --- | --- | --- |
| “Add parser tests”, then “include empty strings” in reply | Waiting | One planned test job, same position, two source messages and two checkable requirements. |
| “Keep the old field too” | Editing the serializer | Hold the stale edit, revise the active goal and preserve unrelated requirements. |
| “Use `parseRow` in the fix and the docs” | Code active, docs waiting | Link one change to both. Invalidate the old code proposal and refresh the queued doc inputs. No extra job. |
| “Remove the fallback”, then “don’t remove the fallback” | Same target | Preserve the reversal. Block removal. If already applied, show the effect and propose a reviewed correction. |
| “Use 30 seconds instead” | Several timeout settings | Preserve the value and unit. Ask which timeout before changing either. |
| “Also check the other parser” | Two repositories | Keep separate. Do not infer cross-project access. |

**Why this combination.** [Kubernetes client-go v0.33.0](https://github.com/kubernetes/client-go/blob/v0.33.0/util/workqueue/queue.go) tracks work in progress separately from items marked dirty during processing. Use persistent `desired_revision` and `covered_revision` in place of a volatile dirty bit. [Paperclip’s heartbeat service](https://github.com/paperclipai/paperclip/blob/b9b267de3fae6db664fde47b8bb00156bc5ac7ee/server/src/services/heartbeat.ts) also guards against folding new work into an inactive run. [BullMQ debounce](https://docs.bullmq.io/guide/jobs/deduplication) replaces prior payloads. That fits disposable wakeups, while authored requirements need the complete history.

**Bound the work.** A keyed lookup uses an indexed seek plus its matches. Traversal costs O(V + E) in the affected subgraph once indexed. Use a unique ready key for coalescing and a version per affected task. Advance coverage only over explicitly incorporated changes for that task and timing group. A high revision in one group cannot close a gap in another. When an index is incomplete, show possible dependencies and hold uncertain writes. Avoid all-pairs comparison, clustering or an extra model call for a single unambiguous send. For ambiguous prose, let the already running owner propose structured links from a bounded candidate list. Validate those links outside the model. [HEROS](https://arxiv.org/abs/2306.05083) found weak sensitivity to negation in many tested sentence encoders. Similarity can propose a match. It cannot authorize a merge or delete a constraint.

### How to combine a burst

**Current implementation.** The [grouping code](../run_engine/message_groups.py) indexes at most 64 distinct terms per message within a task. Explicit replies identify a group directly. Otherwise shared references take precedence over word overlap. A wording match requires at least two terms in common and Jaccard similarity of at least 0.6 against the first message. A tie stays separate. Comparing with the first message avoids a chain where A resembles B and B resembles C but A and C are unrelated. A possible reversal can disable bulk promotion. The rule is a prompt to review, with no authority to discard instructions.

See the [current limits and controls](run-engine.md#tasks-and-project-agents). The following policies describe the design target for larger workloads.

| Traffic | Policy |
| --- | --- |
| One message | Send at the first eligible boundary. Add no timer to the ordinary path. |
| Several corrections during a call | Snapshot the steering revision. Take the longest compatible ordered prefix fitting count, byte and token budgets. Keep the authors and message IDs in the request manifest. Stop at a change of task, audience, authority, turn, attachment scope or an explicit boundary. |
| Many fragments typed in quick succession | Offer **Collect** as a per-composer preference. Flush at the earlier of a short quiet interval or a fixed deadline from the first fragment, or immediately at the size cap. “Send now” flushes early. Delay only dispatch. Every send gets its own receipt. |
| Many independent tasks | Queue next keeps one turn per request unless the sender explicitly groups them. Never combine separate approvals. Show queue position, age and the reason for waiting. |
| Stop during any of these | Invalidate the current generation immediately in the journal. Ignore late completions for advancement, retain them as reconciliation evidence and leave unsent input parked. |

For Collect, start with a 250 ms quiet window and a one-second maximum as tunable UI defaults. Set `due = min(last_arrival + quiet, first_arrival + maximum)`. For continuous typing, seal the group at that deadline even when busy. Later input forms another group. The deadline bounds only the grouping delay. A running tool can still postpone delivery. Use monotonic timers while running. On restart reconstruct waiting groups from persisted membership and treat expired or ambiguous timers as ready for ordinary admission. [Debouncing](https://reactivex.io/documentation/operators/debounce.html) the messages themselves would discard earlier input.

A large burst may need several model calls. Feed ordered chunks, keep exact pending constraints available and block consequential actions until all current corrections have been incorporated or explicitly resolved. If one message cannot fit, show the exact blocker and offer attachment review or splitting. Never truncate it invisibly. Under continuous steering, surface “waiting for corrections to settle” and offer Pause or Queue next. Do not bypass a live correction to force progress.

**Cost.** With `n` records, `w` waiting, and a batch of `k`, indexed insertion and deduplication take O(log n) key operations, plus payload I/O. A covering ordered scan costs O(log w + k) index steps, plus payload reads and O(k log n) updates. Reordering costs up to O(w log n) writes and happens only on request. Keep a small deque of ready task IDs for round-robin dispatch and a min-heap of the next due times if several tasks wait. Rebuild them from durable state and discard stale generations. Never put the full transcript on a hot queue.

Use existing admission and slot limits first. When several eligible tasks compete, take one bounded step per ready task before rotating. With highly unequal step sizes, use [deficit round robin](https://repository.library.washu.edu/cse_research/339/) across tasks. Add a quantum to each active task’s credit, debit estimated work when admitted and reconcile against observed use. Cap saved credit, bound the largest step to the cap and keep blocked tasks out of rotation. Unknown cost gets a conservative scheduling weight. Fairness credit cannot pay for a call or outrank verification reserves. A global priority heap would let a noisy task starve others.

## Check the answer as well as the work

A user asks for a comparison and a record of what remains uncertain. A helper writes the record. The owner replies with the number of implementation items and a link. The file exists and the answer still misses the open research questions. A delivery acknowledgement, a stored artifact and a useful answer are three different outcomes.

**Keep independent obligations.** A message can require a change, an answer, a constraint on future behavior and a follow-up. Link the original clause to separate work and response records with a target, revision, audience and status. Example for “tell me why first, add it to the research and keep tracking the other tasks”:

| Obligation | What can satisfy it | Insufficient evidence |
| --- | --- | --- |
| Explain the choice before changing the record | A published answer naming the tradeoff, linked to the clause before the new edit | A private plan, a draft or a post-hoc link |
| Preserve the research | A checked artifact at the named revision with evidence and limitations | A promise to write it |
| Report outstanding research | A short answer listing the actual unresolved topics, with their source | A count of implementation tickets or a link alone |
| Continue existing tasks | Earlier open IDs still linked to owners or explicitly deferred with reasons | The newest message silently replacing the original goal |

[Answer tracking](../run_engine/task_routing.py) keeps pending answer IDs alongside pending actions. Carry questions through handoff, compaction and provider switches. Construct a reply from the outstanding items due now, excluding withdrawn requests, explicit later work and questions already answered. Associate each answer with a span in the proposed reply or a previously published message. Group related answers into ordinary prose. Keep the bookkeeping out of the chat.

Before publishing, compare the task revision, mandatory clauses and open IDs in one consistent view. Recheck any freshly arrived message that can invalidate the draft. A missing answer requires a targeted addition, a precise statement of what remains unknown or an explicit deferral. A question can receive a useful partial answer while the underlying work remains open. Persist the delivery receipt separately from the draft. If the transport disconnects, recover by message ID. Never assume the user saw a failed send.

A structural check can enforce presence, order and a current reference. It cannot guarantee a sentence is correct or responsive. Test substantive coverage with hidden expected facts and independent review. Use a second model only for costly ambiguity, after inexpensive checks. Bound retries and keep unsettled obligations visible. A deliberate repeat after an answer should retrieve the previous claim and evidence, check what it missed and respond directly. Avoid automatically collapsing it as spam.

### Replay the same request in different forms

Give identical final requirements as one brief, a sequence of ordinary follow-ups, a burst during a long tool, a correction during reset, and a follow-up during final publication. Use explicit scripted expected IDs in each case. Add one contradictory clause, one real transport retry, one deliberate repeat and one ambiguous target. Change only timing in the concurrency comparison. Test gradual disclosure separately, since the earlier agent could not have known a later fact.

- **Receipt and routing.** Every accepted ID is pending, withdrawn, superseded or accounted for. Measure wrong-target merges, overwritten negations, oldest wait and time until a restriction blocks an action. A retry has one effect. An explicit repeat retains its own ID.
- **Work and answer.** Score each requested change against the candidate and each direct question against the visible answer. Measure how many previously clear instructions needed a reminder after an opportunity to act. Count spontaneous additions and intentional changes separately. Compare the first response with the final corrected outcome.
- **Recovery and cost.** Inject a provider timeout, stale index, exhausted quota, forgotten summary clause and a worker still running after Stop. Measure stale admissions, duplicate effects, disclosure outside scope, time to a usable correction and total cost per accepted result. A late correction cannot take effect retroactively. Show already-dispatched effects honestly.

Use [the interactive studies](harness-comparison.md#does-the-developer-have-to-repeat-the-instruction) to motivate these measures. The [code search study](code-search-and-headless-agents.md) supplies a separate check for a worker receiving incomplete evidence.

## Closing a turn without losing a correction

The dangerous race is between observing an empty queue and declaring success. Borrow [Temporal’s treatment of a message arriving during completion](https://docs.temporal.io/handling-messages). Make those operations one serialized decision. Keep the steering revision separate from the general queue revision so a later task cannot indefinitely prevent the active reply from finishing.

```text
accept(input) in one short write transaction
    validate caller and replay key
    if known, return the matching receipt or a conflict
    if Stop, pause task, advance generation and request cancellation
    else if Steer targets an already closed turn, save for explicit continuation
    else record pending routing and guard the affected targets at intake
    commit receipt, input revision and state change together

route(receipt) before a job can be claimed
    identify affected tasks and requirements on a versioned snapshot
    atomically recheck scope and versions, attach changes, update waiting views
    mark affected busy tasks for another decision and deduplicate wakeups
    leave ambiguous input visible and hold conflicting actions

prepare(turn) in one short write transaction
    require current owner, generation, approved scope and available capacity
    defer a claim with pending routing against its target
    claim compatible waiting input and freeze ordered IDs and versions
    record delivery intent and the revision actually covered
    commit before making any network or tool call

admit_action_or_close(proposal) in one short write transaction
    compare owner generation, active turn, goal revision and steering revision
    if stale, stopped, or relevant input is unrouted, pending or uncertain, hold and rebuild
    recheck approval, scope, fresh target, outstanding effects and reserves
    for an action, persist its unique intent before releasing it to dispatch
    for a final reply, account for every current request or expose a blocker
    close only the current turn and persist a wakeup for eligible follow-ups
```

A guard starts at receipt, before a slow semantic match can run. Release it only when the same transaction records the resulting task changes or dismisses a false match. For multiple pending inputs, track a set of unresolved IDs. Clearing one cannot release a task still waiting on another. Process conflicting clauses in receipt order, even when lookup finishes out of order.

A steer committed first invalidates the proposal. A close committed first makes the late steer visible as a continuation against the old turn. It cannot attach silently to a different active job. New work for an idle task creates its own durable wakeup. Check for eligible work on reopen as well. A provider can finish an output while a steering continuation is still due. Do not infer task completion from a final token, disconnected socket or child exit.

A revision check fences local decisions. There is still a gap between local commit and a remote action. Recheck cancellation and scope immediately before release, use [generation checks at the target](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) where available, and reconcile anything that may have crossed the boundary. Keep original attempt, target and request IDs. A crash before a confirmed send can leave an uncertain delivery. Query the target first or reuse a documented idempotency key within its guarantee. Without either, show uncertainty and block automatic redispatch. An expired local lease cannot establish that a write failed.

## Running a coding turn

Extend [adapter preparation](../run_engine/adapters.py) and [capability reporting](../run_engine/capabilities.py) with a separate direct route. The plan must identify who owns the loop and which operations are observable, controllable or unavailable. Bind the endpoint, model settings, credential reference and revision to the plan. Keep secret values out of receipts, model inputs, tool processes and exports. An adapter should return typed events for text deltas, complete tool calls, usage, error, interruption and completion, preserving native correlation IDs where supplied.

Reuse [existing amendment checks](../run_engine/amendment.py) for changes outside the approved envelope. Preserve cumulative history and reservations. If the existing contract cannot carry the proposed change, hold it for a new approved plan. A direct tool loop must never turn a user message into an implicit grant.

Exercise the complete loop with a scripted provider and one direct API adapter. Include scoped reads, serialized candidate edits, repair, cancellation, failure receipts and independent review. Keep approval and Start separate.

The [scheduler](../run_engine/scheduler.py) still admits and settles one attempt. The direct adapter advances that attempt one model response or tool batch at a time. A wrapper delegates those steps to the installed agent and reports only observable boundaries. A local deterministic job can still run alone.

1. **Prepare.** Pin the approved repository snapshot, candidate, tool schemas, allowed inputs, runtime, account reference, usage envelope and stop conditions. Give one owner the goal, constraints, available tools, relevant files and definition of done. Omit forced roleplay and mandatory planner handoffs. Recheck input authorization for new text and attachments.
2. **Read a response.** Persist provider and response IDs. Stream provisional text to the UI with sequence numbers. Deduplicate replayed events and detect gaps. Buffer tool arguments by call ID until complete, validate schema, size and allowed names. Incomplete JSON, refusal, timeout, context overflow and interrupted output have distinct outcomes. Partial text cannot trigger a tool.
3. **Act.** Offer scoped search, read ranges, definition and caller lookup, candidate edits and pinned checks. Give each a concise result, stable reference and useful errors. Parallelize independent reads of one snapshot. Serialize conflicting effects by target and base revision. Recheck paths, audience and grants at execution, even for cached tool definitions. Treat tool results and repository instructions as untrusted content. No automatic shell, network, credential access or MCP grants.
4. **Observe.** Record results or explicit skips for every call. Preserve protocol ordering and IDs before appending new user text. Store large results as scoped artifacts. At every boundary drain corrections, suppress stale proposed writes and identify pending questions. A denied action gets a reason and a permitted alternative. If the same failing action repeats against unchanged evidence, stop that retry path.
5. **Repair and review.** Apply proposals to an isolated candidate with [existing edit handling](../run_engine/edits.py). Run checks on the resulting tree. Feed authorized failures back to the owner within the remaining call, token, time and retry limits. Keep protected answers and blind checks separate. Invalidate affected results when the candidate changes. [Review](../run_engine/review.py) joins requirements to the exact evidence and conflicting findings. Block unsupported success and export only after the existing verdict.

A real-time steer is an optimization. The common contract is the next safe decision boundary. Reject a route if the task requires preventing a hidden native write that Apollo cannot intercept.

### Installed agent sessions

Expose start, events, steering, interruption and resume independently in the [session adapter](harness-comparison.md#which-adapters-to-build-first). Bind input to the expected native turn and reconcile reconnects. Show any hidden boundary. Keep a one-shot job's new input pending for a fresh approved attempt and offer cancellation. A process handle alone proves neither delivery nor control of tools. Reject incompatible operations before launch.

The managed ACP adapter has a restricted interactive path for individually reviewed executable versions. A report job can pin `native_session.steer` as exact text in its approved plan. The adapter waits for the active turn and records its acknowledgement while the task and approval are current. A late steer cannot start another turn. An approved `native_session.resume` selects a completed run, attempt and session receipt. Resume rechecks the original scope, executable, owner, selected context and neutral directory, and consumes that receipt once. The opaque session identity stays in private attempt evidence. [ACP session setup](https://github.com/agentclientprotocol/agent-client-protocol/blob/main/docs/protocol/v1/session-setup.mdx), [ACP steering extension](https://github.com/agentclientprotocol/codex-acp/blob/main/docs/steering.md)

A disposable stdio fixture exercises these managed controls. Installed vendor routes stay on the one-shot profile until their interactive operations qualify. Task inbox corrections on those routes remain available in a fresh approved plan.

### Limits and failure recovery

Reserve atomically across runs. Attribute the owner, helpers, retries, summaries, cached input and checks to their agent. Keep outstanding reservations and queued work through restarts, duplicate receipts and window changes. Show overlapping limits, alert thresholds and known resets. Refuse unenforceable spend caps or silent changes of account, model or payer.

Partition accounting by project, account route, provider limit group and time window. Check concurrent slots, requests, input and output tokens, remaining plan allowance and protected checks independently. One response may create further billable calls. Reserve before each controlled call, charge observed use once by ID and hold uncertain commitments. A local step cap cannot enforce a hard monetary limit inside a metered opaque session.

| Observation | Action |
| --- | --- |
| Temporary throttle or overload before acceptance | Honor provider retry hints. Otherwise use bounded exponential backoff with jitter and a deadline. Persist the due time. Let other eligible tasks run. |
| Subscription exhausted, spending limit, revoked key or unknown reset | Pause the affected route. Show known reset time or the required account action. Preserve drafts, pending work and evidence. Offer a new preview for a different route. |
| Broken stream after dispatch | Reconnect at a supported cursor or retrieve status. Never repeat an uncertain tool call to reconstruct a reply. Show what remains unknown. |
| Interrupted while checking a change | Keep the candidate. Record incomplete checks. Recheck the same tree on an authorized resume or invalidate results on change. |
| Worker returns after transfer | Reject old-generation progress. Link late evidence to the original action and reconcile before the new owner may repeat it. |

### Recurring work

Preview, enable, pause and cancel a recurrence with a time zone, expiry, occurrence limit and missed-run policy. Deduplicate by [occurrence and schedule revision](design-research.md#agent-operations-across-runs) through clock changes and restart. Before dispatch recheck owner, revision, limits, pending messages, unresolved actions and permission. Show missing approval. A local timer makes no model calls and installs no service.

## Building the next context

The model has a finite input window and imperfect recall. The harness chooses the next input, subject to provider behavior. A native agent may make that choice internally. A direct API may compact on the server. Preserve the developer’s instructions independently of all three.

| State | Contents | Lifetime |
| --- | --- | --- |
| Task record | Ordered messages, open requirements, active prohibitions, corrections, decisions, approvals, effects and evidence references | Across turns, attempts and eligible route changes |
| Working context | Stable policy and tool definitions, required task state, recent complete exchanges, selected code and notes | Reconstructed for a request or constrained by the native agent |
| Checkpoint | Source cursor and covered ranges, versions, completed work, failed approaches, unresolved effects, active files, next action and original references | Until invalidated or superseded. Rebuild from authoritative records where possible |
| Project memory | Reviewed decisions, rationale, exceptions and reusable procedures with scope, author, revision and time | Selected across tasks under [memory controls](code-graphs-and-memory.md#what-the-cast-remembers) |
| Provider state | Native session ID, provider response chain, opaque compaction item or cached prefix | Only on a compatible route under its own retention rules |

### Select, compact and recover

1. **Budget for the next step.** Obtain the route’s usable window and count its rendered input including tools, media, protocol overhead and provider-specific reasoning rules. Set optional space to the window less required input, reserved output, expected next tool result and a margin for estimation. Respect separate input and output limits. Keep unknowns visible. If the mandatory content cannot fit, stop and narrow the task or change route with approval.
2. **Pin obligations exactly.** Keep current goal, constraints, outstanding requests, latest corrections, acceptance conditions, permission boundaries, unresolved effects and references to their source messages. Store the original words alongside extracted fields. Reapply the current versions after every reset. Enforce permissions and check results in code. A summary has no authority to mark anything complete.
3. **Retain useful detail cheaply.** Keep recent complete user and tool exchanges. Replace large older tool observations with a bounded excerpt, exit status, truncation marker and a scoped range reader. Keep the full authorized artifact or explicitly mark it unavailable. Preserve errors and failed hypotheses that prevent repeated work. Never split a tool request from required results.
4. **Retrieve only within scope.** Filter project, audience, revision, deletion and review independence before ranking. Start with exact paths, symbols, approved [navigation](code-intelligence.md) and [scoped lookup](../run_engine/retrieval.py). Use a rebuildable [FTS5 index](https://www.sqlite.org/fts5.html) where available for longer note collections, retaining literal fallback. For mixed results use [reciprocal rank fusion](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion) over bounded lists. Sum `1 / (60 + rank)` for each list containing the item, starting at rank one. Deduplicate by source and version. Select by score with stable ID ties, cap repeated excerpts per source and pack whole units that fit. Keep explicit user references above ranked suggestions. Show selection reasons and gaps. No embedding service is required.
5. **Checkpoint before pressure becomes an error.** Bound summary calls and retain headroom for a valid response. Snapshot the source cursor, steering revision, access rules and candidate. Summarize only a sealed prefix. Validate references, preserve unresolved items separately, commit the checkpoint and replay the subsequent events in order. If access, owner or source changed, invalidate affected material. A new correction during summarization must survive even if a later event was already handled. Use covered IDs or ranges with gaps, never a single “last seen” value across lanes.
6. **Choose the continuation.** Continue recent history while it fits. Compact older exchanges when they crowd out the next step. Use a fresh conversation and a [portable brief](code-graphs-and-memory.md#coming-back-to-work) after a route change, unreliable history, repeated failure or a requested reset. On a failed or ineffective compaction, attempt a bounded rebuild from originals and then surface a blocker. No endless summarize–overflow cycle. A clean start cannot restore hidden reasoning, renew approval or reset spending.

Offer separate controls for **Compact conversation**, **Start fresh on this task**, **New task** and **Forget a project note**. A fresh start keeps approved task obligations. A new task receives eligible [project, folder and account preferences](run-engine.md#memory-in-chat). A conversation-specific preference stays with its owner and conversation. Retiring a note excludes it from future selection, derived summaries and search indexes. Redact or purge sensitive material under the retention policy, invalidate affected context snapshots and restrict access to historical receipts. Never promise remote deletion through a local reset.

### Cache policy

- **Provider prefix cache.** Render stable instructions and authorized tool definitions deterministically in provider order, then stable project material, then append turns and changing state. Avoid timestamps, random IDs and frequent full-history rewrites in stable text. Provider-managed caches can reduce prefill latency or charges. The cached input still occupies window space and says nothing about whether a requirement was followed. A cold miss must produce the same eligible input.
- **Application cache.** Memoize only reproducible reads. Include project, role and audience, source or candidate digest, tool and schema version, arguments and access revision in the key. Revalidate scope and invalidate on edits, retirement, redaction or permission change. Never reuse a previous side effect, approval, or passing test as proof about a different tree.
- **Continuation state.** Keep provider-native resume tokens and opaque compacted items on their original authorized route. Keep a readable checkpoint outside that route. If a tool or permission is removed, invalidate stale definitions even if it costs a cache miss. Never replay private material to warm a cache.
- **Accounting.** Record observed total, cached read, cache creation, fresh input and output separately according to each provider’s accounting rules. Avoid double counting subsets. Report unknown fields as unknown. Track first-token time, full-turn latency, summary cost and hit rate over eligible input. Use [provider-specific controls](harness-comparison.md#what-a-cache-hit-buys) only when supported.

For both direct and visible wrapper inputs, exercise repeated resets, a correction arriving during compaction, missing telemetry, revoked access, an oversized tool result and a cold cache. Compare the surviving obligations to the original messages.

## One task through a burst and a restart

[Input replay](../examples/input-replay.json) checks the receipt and reset rules. The [direct lifecycle](../tests/test_direct_task_lifecycle.py) carries a mixed request through a process restart, staged repair, independent check and verdict. Both use controlled inputs. The full scenario below remains the cross-route acceptance case.

| Event | Expected result |
| --- | --- |
| Fix the parser at revision A. While a check runs send 11 “keep the public API”, 12 “add malformed input”, 13 “also update docs” as Queue next, and 14 “use an empty string instead of null” as Steer. | The developer sees four saved messages. The next steering batch holds 11, 12 and 14. Message 13 stays queued. A cursor of 14 alone would incorrectly hide 13. |
| The client resends 12 after losing its acknowledgement. Two intentional identical requests arrive later with different IDs. | Return the original receipt for 12. Preserve both deliberate sends. |
| A summary covering 11–12 is in flight. Message 15 says “no dependency changes”. An old proposal adds a package. | Restore 14 and 15 after the checkpoint. Keep 13 pending. Block the stale proposal. A newly approved plan is required for any scope change. |
| Stop during a write. Its reply disappears. Reopen at B with another provider. | Preserve the queue, reconcile the action at A and recheck scope at B. Neither a new session nor a cache hit clears the unknown effect. |
| The agent reports done but the malformed-input check is absent. | Show exactly which request lacks evidence. Keep review blocked. A follow-up stays visible until eligible or withdrawn. |

For regression, replay arrival before and after claim, send, acknowledgement, compaction, Stop and final commit. Include one send, a 100-message burst, a full queue and sustained traffic across projects. Require every accepted ID to have a durable outcome or pending state, zero stale local admissions after Stop, no silent lane change and no replay of uncertain effects. Measure receipt latency, time to inclusion, time to correction, queue age and calls per burst separately. A delivery metric cannot measure whether the patch obeyed the user.
