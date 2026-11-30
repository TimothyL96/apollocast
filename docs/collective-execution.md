# Typed collective execution (G08 checkpoint)

This guide describes the implemented static, manually configured collective path. The [complete architecture target](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels) and [Custom builder design](design-research.md#custom-architecture-builder) are broader. [TODO](../TODO.md) retains their acceptance gates. No additional model, paid service or intelligent picker is required to configure these primitives. Native dispatch still needs its existing qualified account, executable, source and tool permissions; a group is not an OS sandbox.

## Configure an architecture

1. In Setup, select an assignment and open **Architecture** beside Crew Portrait and Hierarchy. Enable typed architecture explicitly. The existing reporting and dependency structure stays intact, but future cross-seat content disclosure becomes opt-in. Review the affected plan again. Legacy teams that are not converted retain their single-root contract and existing approved runs remain unchanged.
2. Use **Add seat** to add any compatibility role, including multiple roots. Select a seat to edit its reporting parent, ordinary seat context/instructions, runtime and task. Set a custom role label with allowed report, edit, check and/or observe behaviors. These restrict execution, not grant permissions; a base role still provides the existing defaults and independent reviewer constraints. Duplicate a seat configuration without copying its parent, dependencies, groups, channels, job scope or tool pins.
3. Create nested groups and set direct members and group parents explicitly. Each seat has at most one direct membership; a group's channels expand to its descendant seats. Overlapping or empty endpoint expansion, group/reporting/dependency cycles, duplicate channels and self-channels fail validation.
4. Choose endpoints in the connection inspector or drag one endpoint tile onto another to prefill the form. Choose the direction, channel kind and pass-on policy. Use two-way sharing or request + reply-only to generate a pair of directed channels, then adjust each independently. Observe channels are metadata-only. Edit or remove an existing connection explicitly; when removing a paired request, remove its reply first. A seat with group/channel/subscription references cannot be removed until these are resolved. Saving or drawing an arrow does not dispatch work.
5. Select the reporting, dependency, channel or observation layer to reduce visual clutter. Auto-arrange changes only the derived layout (two/three columns), not the underlying topology. The endpoint/connection forms work without drag. Semantic graph edits are validated by the same local assignment preview API before they enter the unsaved draft. Undo/redo covers up to 30 graph-editor edits within the same assignment/revision; it resets if other draft changes would make restoration ambiguous. Ordinary seat editing uses the existing inspector.
6. Save the assignment, then save its team as a named profile if desired. Graph profiles use portable version 5; existing versions 1–4 retain their earlier meaning. The versioned component library supports custom role definitions, rootless team composition and graph pin/restore; use the Architecture editor for directed channels and groups, then pin the resulting named profile. The team template retains typed seat dependencies, graph and role behaviors; task-specific scopes, notes, plan jobs and grants are not portable. Runtime settings remain per seat. Review the exact frozen plan before approval and Start.

## Graph contract

The optional `team.architecture` object is independent from `nodes[].parent`, `nodes[].needs` and job `needs`. Its version is 1. Seat/group/edge identifiers are lowercase graph identifiers; job IDs retain the existing job ID grammar. The following example assumes `alpha`, `beta` and `watch` are defined seat IDs and `watch` has `custom_role: {"label":"Observer","behaviors":["observe"]}`.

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
| `delegate` | Valid configuration edge and potential reverse-reply relationship; no dynamic managed delegation dispatch yet. The G05 external proposal route remains separate. |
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

The planner resolves exact routes, validates a real prior request and unique correlated reply, and freezes `graph_routes` with the ordinary job manifest. Approval and execution recompute these records and verify seat context. Both Setup and Office plan previews expose the selected exchanges. Trace annotates validated prepared/dispatched handoffs with channel policy and correlation; it does not infer actual model attention or native data exposure. All messages in this checkpoint are predeclared DAG handoffs. Communication configuration may contain cycles; mandatory execution prerequisites may not. No live mailbox, dynamic request, native suspend/steer, quorum or late-response lifecycle is implemented here.

## Inspect observers and candidates

An observer is optional. One or multiple observer seats can subscribe to explicit subjects/groups using separate observe channels. The configuration supports passive or advisory inspection, live or final cadence, an event allowlist and per-inspection limit (1–100). The operator can inspect the real event projection from Office's planned collective architecture or headlessly:

```sh
python -I orchestrate.py run RUN_ID --project PROJECT --collective
python -I orchestrate.py run RUN_ID --project PROJECT --collective --observer watch
python -I orchestrate.py run RUN_ID --project PROJECT --collective --observer watch --after CURSOR --through WATERMARK --limit 25
```

The first command shows configured relationships only. Observer pages are derived from the recorded trace at the specified cursor/watermark. Final cadence returns no observations until a terminal state at that watermark; pages may contain no matching events. Advisory mode may emit deterministic inspection proposals on failure/interruption/blocker events. It never invokes a model, changes another seat's instructions, admits an action, accesses raw artifacts or automatically intervenes. Observation of a seat with no jobs does not create fictional activity. The operator-only view is not delivery to a native observer session.

For independently approved combined-candidate runs with the same project, base, goal, criterion definitions and protected deterministic evaluator, compare the verified handoffs:

```sh
python -I orchestrate.py run RUN_A --project PROJECT --compare-candidate RUN_B
```

Repeat `--compare-candidate` for up to eight total runs. The Office also offers a comparison form on reviewed candidate runs. The existing review engine reconstructs the candidate and validates evidence, eligibility, criterion states, supersession and any recorded human verdict. Duplicate eligible trees count once. No eligible tree produces no recommendation; one eligible tree can be identified; multiple distinct eligible trees cause abstention. Changed evaluator contracts are rejected. This comparison is read-only: no selection verdict, patch application, candidate fork, merge, prune or automatic promotion is performed. Human review and exact verified export still own final delivery.

## Evidence and remaining scope

[Graph contract tests](../tests/test_collective_graph.py) exercise rootless/forest and nested graphs, compatibility, version round trips, cycles, behavior and directional/correlation restrictions. [Collective runtime tests](../tests/test_collective_runs.py) execute actual local fixture report handoffs with a planted private fact, two distinct scoped observer projections over real local check attempts, and independently reviewed candidate runs including a failing and tampered candidate. The [HTTP tests](../tests/test_run_api.py) and [editor tests](../tests/graph-editor.test.mjs) exercise the existing authenticated API, channel presets and history; [browser scenario](../tests/builder-browser.mjs) requires actual save/reload on a reachable local browser. Verification results belong in the [audit ledger](project-history/apollo-audit-ledger.md).

This is not full G08 acceptance. Remaining work includes reusable complete architecture/policy preset catalogue and richer behavior bindings; true independent population/session and native isolation qualification; candidate fork/restore/prune/merge; runtime durable requests, progressive disclosure, waits, quorum/backpressure and managed delegation; actual observer activation, independent voting and scoped intervention; typed manual action admission and bounded rule controller with protected budgets, rollback and circuit breakers; full visual layout/group/room/evidence UX, accessibility and end-to-end browser/native slices. Existing G01–G07 blockers remain. The ordinary scheduler and reviewed delivery are still the authoritative execution path. G09/G10 do not replace these missing mechanisms.
