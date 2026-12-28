# Live Office

Open Live Office from your [plan preview](user-guide.md#plan-jobs-in-crew-portrait), or choose **Plan a run** in Live Office and select a saved assignment with a plan draft. Select a run. When a member is waiting, follow the named dependency to find the next step. If work has finished, check the [review decision](run-review.md#inspect-and-decide) before treating the result as accepted. Admitted work continues after the browser tab closes.

The office follows the selected run’s local scheduler journal. **Live journal** follows active work. When work settles, the run shows its recorded state. **Last observed state** preserves the last successful update if the connection drops. **Recorded replay** shows an earlier point you selected. Check the timestamp to tell when the displayed state was observed.

Under **Run details and continuity**, **Concurrent attempts** shows occupancy and the run, project and workspace limits. The roster count includes seats with no assigned work. Select a working seat to see whether it is running a local tool or a harness job. Desk movement illustrates recorded activity. [How launch limits work](run-engine.md#parallel-work)

## Follow active work

Open **Tasks needing attention** for a snapshot of the project. Start with unconfirmed actions and blockers. Use **Show** to filter the listed tasks by blockers, messages, review, schedules or approvals. **More tasks** loads the next page. The tab remembers the filter for this project. A failed prerequisite can affect several jobs. Open its run once to inspect the dependent work. Use **Open review** for a verdict or **Open messages** for [follow-ups and answers](user-guide.md#follow-up-during-a-run). An approved run still needs an explicit Start.

Open **Saved sessions** to choose a run from the picker or the session list. Selecting one opens its details. Other sessions show their last listed state until refreshed. Filter listed sessions by approved/in-progress or review workflows/exceptions. Counts describe the listed sessions, not a live global monitor or the number of pending decisions. The four-stage navigation returns to the selected assignment in Setup. A guided review link binds both assignment and saved plan draft revision; an obsolete revision cannot be approved from that link.

- **Studio** shows active and waiting seats. With more than four seats, **Follow activity** brings working seats and recent handoffs into view. Use **Previous seats** and **Next seats** to browse the roster. Select a seat for its job, wait reason, attempts and evidence. **Whole office** closes the inspector.
- **Hierarchy** shows reporting lines, job states and wait reasons. On a large team, use **Find a member** to search by name, role or seat ID. Select a match to inspect its job and evidence. Reduced motion uses stationary poses and the same status labels.
- **Work dependencies** shows the frozen task prerequisites, owner, state, wait reason and recorded input references of the selected run (or replay point). Order-only links are not evidence of content delivery. Unknown or missing artifact references remain explicit; open trace for additional coverage.
- **Recent activity** (or **Work and handoffs** for one member) links to the exact receipt or report passed between jobs. When a check fails, the overview shows its owner and any blocked dependents. **Open failed receipt** opens the recorded check result when available. [See MCP usage in a tool receipt](tools.md#see-mcp-usage-in-live-office)

Open **Inspect attempts** to see available milestones, elapsed time, and provider guidance. [Harness support and observed usage](harness-qualification.md#read-observed-usage)

Use **Pause** to settle active attempts and stop dispatch, **Resume** to continue, or **Cancel run** to request cancellation. **Reconcile** checks ownership after an interruption. A [settled direct call](run-engine.md#pause-retry-and-recover) can still leave an interrupted job if the local result was never recorded. **Retry launch** resends a recorded launch request while admission is pending. If your control was based on a stale run revision, inspect the refreshed state before issuing a new request. [Control and recovery details](run-engine.md#pause-retry-and-recover)

For an admitted [external delegation request](local-delegation.md), open run details to see the requester, target, result recipient, correlation and proposal. Ordinary approval, start, scheduler and review remain separate. Use **Delegation inbox** for project-wide pending proposals, including before a run exists. Page grants, inspect exact proposals, approve without starting, collect reviewed managed requests, inspect/release scoped evidence and revoke with explicit confirmation. Credential issuance/rotation remain CLI-only. The queue is metadata, not a readiness or native identity attestation. Rendered qualification remains open.

### Native child activity

For a restricted managed Codex report or edit, select **Show reported native child activity** when preparing the job, or set `observe_native_children` to `true` in the execution specification. Office records the reported status of correlated child references for that job. The receipt contains no prompts, transcripts, native IDs or child controls. Reported child activity is outside the restricted profile and blocks an otherwise successful result with either display setting. A stream with no observed child activity leaves hidden native behavior unknown. [Codex CLI event types](https://github.com/openai/codex/blob/rust-v0.166.0/codex-rs/exec/src/exec_events.rs)

## Inspect a collective architecture

For approved typed-graph runs, **Approved team group** filters Studio and Hierarchy using frozen group membership, including nested groups. The room follows recorded activity only among those members; choosing an agent outside the current filter resets it. The dependency and trace views still inspect the whole selected run. Group membership is a display filter, not a private access boundary, authority grant or claim of native communication. Switching sessions clears the room filter.

For a typed graph run, the overview exposes its planned channels, observer inspection and (for reviewed candidate runs) read-only candidate comparison. Trace displays actual validated prepared/dispatched handoffs and their correlated route metadata. Planned arrows are not evidence of communication. Observer inspection reads only configured lifecycle metadata; live inspection and candidate comparison are not offered during replay. Candidate comparison can inspect fresh distinguishing-check matrices; checkpoint preview supports an exact-tree recheck. Managed inbox shows selected child-template grants, with exact operator preview before collection/approval and a separate Start. No steering, new authority or human verdict is produced by inspection. See [collective execution](collective-execution.md#inspect-observers-and-candidates).

## Replay from the journal

Choose **Replay run** to step, scrub, or play the recorded event sequence. The office reconstructs the run and attempts at the selected event. Evidence links point to the original attempts, including the progress and usage recorded by that point. Replay and evidence inspection are read-only. Select **Return to current run** to use the live controls again.

## Read a run trace

Choose **Run trace** beside **Studio** and **Hierarchy**. Start with the blocker and next action. Open **Observed routes** to count scheduler dispatches, handoffs between seats, and calls to registered tools. Use **Recorded sequence** to inspect individual attempts. The same trace is available from the CLI.

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --trace
```

The daily summary covers the selected run. Use the displayed date and timezone when comparing activity across midnight. To inspect the same point later, use the trace's `through` cursor.

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --trace --through CURSOR
```

Follow an attempt from its start through dispatch to its outcome. Several attempts can overlap. Preparation time includes work before dispatch. Execution time includes the interval from dispatch to finish. A retry request and a second execution appear separately.

A handoff links the producing attempt to the intended recipient. Inspect the evidence to see which check, report or observed fields supplied the input. A reporting line in Crew Portrait describes team structure. An order-only prerequisite makes a job wait without sending the earlier job's output. Review notes belong to the decision that recorded them. An approved optional quorum shows the selected attempt IDs and threshold at continuation claim; a preapproved request slot shows its selected/declined decision and correlated requester; addressed requests also display the recorded message size, not its private text. Timeout and closure records distinguish an expired wait from a running or late attempt. Optional group limits expose occupied member IDs and a group-capacity wait. The confirmed Withdraw optional slot control applies only before admission, preserves the threshold, and is unavailable in replay; exact withdrawal evidence is retained. A separate confirmed Cancel active optional slot control targets the exact admitted attempt and shows pending cancellation until verified exit; the trace and review distinguish control intent from settlement. Candidate comparison exposes contradictory protected check receipts and holds disputed trees from recommendation. Automatic retry admission records identify the frozen policy origin. The trace is metadata-only; review reconstructs the source report and selection, and scoped lookup refuses unselected members/slots. [Bounded quorum and requests](collective-execution.md#optional-result-quorum-and-preapproved-in-run-requests).

Counts with partial coverage describe only the activity the journal can establish. A recorded zero is different from an unknown count. The [harness usage guide](harness-qualification.md#read-observed-usage) explains the difference between observed tokens, a provider's cost estimate, and a bill.

## Read an incomplete cost report

Open **Attempts and usage**. First check how many attempts have settled and how many remain reserved. Then compare **Reported cost** with **Attempts without cost data**.

![The Attempts and usage panel shows three settled attempts, two without cost data, and a reported amount of 0.01 USD.](assets/workflow/apollo-cast-task-identity.png)

*The [Office fixture](../tests/office-browser.mjs) on Windows with Chromium 159 at `88019eb` uses simulated usage. All three attempts have a record, but only one has a reported cost. The total cost remains unknown.*

An attempt limit bounds launches. It cannot establish the provider's invoice. [Shared account limits](run-engine.md#shared-account-limits) · [Reported usage by route](harness-qualification.md#read-observed-usage)

## Move from execution to review

When a run reaches its checkpoint, open **Review handoff** from the overview. Candidate and verified observations appear before expandable frozen handoff metadata; exact provenance remains available. A request for changes brings the reviewer note, returned job owners, and rework controls into view. **Review decision and exports** opens the approved handoff and verified downloads. [Review and rework](run-review.md) · [Approved exports](issue-intake.md#export-an-approved-handoff)

## Browser verification

A historical 500-seat scheduler run used local catalog checks, not 500 simultaneous native inference sessions. The browser test suite also exercises controls, replay and review with synthetic harness replies. For runs that contacted a model provider, see [harness qualification](harness-qualification.md).

Run `node tests/office-browser.mjs` for runs, replay, and review, and `node tests/builder-browser.mjs` for project switching, profile replacement, and planning. To run both, use Node 24+, Python, Git, and a Chromium browser. See the [browser environment settings](../.env.example) for the executable and optional capture directories.

[Runtime verification recipe](verification/SKILL.md) · [Current feature map](feature-map.md) · [Local API](live-office-api.md)

The effective plan and resource envelope expose frozen group claim/concurrency limits and protected managed-descendant approvals and shared concurrency. Trace shows pinned descendant occupancy at admission and conditional observer and adaptive action decisions with recorded terminal-event identities, council proposal/vote/hold proofs and correlated typed response status (not evidence validity), not inferred motion or new authority. Managed collection can preview and confirm one exact child approval when the grant explicitly opts in; execution still requires Start. Rendered acceptance remains pending.
