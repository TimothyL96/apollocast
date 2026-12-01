# Live Office local API

Start the loopback UI and select the project before making requests. Each browser page stays bound to its chosen project. [Project setup](user-guide.md#set-up-a-project) · [Editor workspaces](user-guide.md#switch-between-prepared-projects)

Use the address and fragment token printed by `ui`. Send JSON to `POST /api/runs-<action>` with `Content-Type: application/json` and `X-Builder-Token`. The host and browser origin must match the loopback server. An authenticated `POST /api/projects` with an empty JSON object returns the project names, their opaque IDs and the current project ID. Send that project's ID in `X-Builder-Project` for subsequent requests. A server with several projects requires this header on run requests. CLI commands read and write the same project databases without a running server.

For an admitted delegated run, the existing plan projection optionally includes `delegation` with proposal ID, hashed correlation, requester, target, recipient, assignment/draft identity and authority metadata. This is operator-visible run metadata, not a new permission or evidence grant. External MCP clients use the separate [stdio capability interface](local-delegation.md), never this browser token. Pending proposals remain CLI-only.

| Action | JSON fields | Result |
| --- | --- | --- |
| `projects` | `before`, `limit` optional | Bound `project` with `name` and `path`, plus saved `assignments` with revision and title. |
| `setup` | `selections` optional array | Local executable discovery, marker status and process lifecycle availability. An explicit selection also returns its file preview and `digest`. Harnesses remain `unverified` at this stage. |
| `setup-apply` | `selections`, `digest` | Applies the exact previewed `prepare` selection to the bound project. Choices are `workspace`, `codex`, `claude`, and `copilot`. It creates only prepared paths and markers. |
| `integrations` | Empty object | Local native route discovery and schema-v1 `capability_manifest` per route; no process launch. |
| `integration-version` | `harness`, `stamp`, `approved: true` | Exact executable revision-bound version diagnostic; no readiness claim. |
| `integration-capabilities` | `harness`, `stamp`, `approved: true` | Trusted ACP initialize-only diagnostic, sanitized fixed advertisements and timestamp; no model prompt or grant. |
| `native-catalog` | Empty object | Project-bound partial native configuration/guidance observations, provenance, freshness, provider declarations and operator-confirmed gateway groups. No new source reads or process launch on uninspected sources. |
| `native-catalog-inspect` | Listed `source`, `approved: true` | Bounded local metadata projection of that source; replaces its observation. No native command, endpoint probe or permission grant. |
| `native-catalog-forget` | Listed `source`, saved `revision` | Removes only the matching observation. Stale revisions conflict. |
| `native-catalog-group` | `connections` (2–8 distinct current declaration IDs, different harnesses), `approved: true` | Operator-confirmed shared-gateway relationship; distinct connections, no merged accounts, configuration or authority. Drift/reinspection makes confirmation historical. |
| `native-catalog-ungroup` | Existing `group` ID | Removes that confirmation from the bound project. [Native resources guide](tools.md#inspect-native-capabilities) |
| `mcp-inventory` | Empty object | Lists supported configuration sources, executable detection, saved MCP observations, freshness and schema-v1 `capability_manifest`. |
| `mcp-inspect` | Listed `source` ID, `approved: true` | Inspects that file and scope once. Replaces its prior server and check observations. |
| `mcp-check` | Listed `source`, `server`, exact credential-free `endpoint`, saved inspection `revision`, `approved: true` | Matches the current declaration and inspection revision; rejects historical/stale observations. Performs one bounded MCP handshake and tool listing. Returns the timestamped result in the inventory. |
| `mcp-forget` | Listed `source` ID and its inspection `revision` | Clears the exact saved observation for the selected project. A stale revision preserves the newer observation. [MCP inventory guide](tools.md#find-mcp-servers-by-harness) |
| `shared-guidance` | Empty object | Registered local references, source roots, file metadata, current/stale state and authoring support. Reads only previously selected files. |
| `shared-guidance-inspect` | `root`, `kind` (`instruction` or `skill`), `name`, ordered `files` (relative text paths), `approved: true` | Metadata and registration digest; no registration or native change. |
| `shared-guidance-register` | Same fields plus exact `digest` | Registers that inspected source revision; rejects drift and conflicting registration changes. |
| `shared-guidance-author` | `kind`, `name`, `files` (relative path to exact text object, `SKILL.md` first for skills), `ref`, `revision` (both null for new), `approved: true` | Creates a private new owned revision; POSIX only. No external overwrite or script execution. |
| `shared-guidance-view` | `ref`, exact `revision`, `approved: true` | Exact selected text for local review; rejects changed sources. |
| `shared-guidance-forget` | `ref`, exact `revision` | Removes the registration without deleting original or owned files. |
| `shared-guidance-setup` | `ref`, exact `revision`, `harness`, `scope` (`user` or `project`), `approved: true` | Read-only native target preview. `apply_supported: false`; effective precedence unknown. |
| `mcp-setup-preview` | `source`, `server`, current inspection `revision`, different listed `target`, `approved: true` | Read-only mapping to another native registration target, declared filter and possible conflict. No native apply or connection. |
| `list` | `assignment`, `before`, `limit` optional | Approved `runs` for the bound project. Both collection actions return an optional `next_before` for the older page. |
| `plan` | `assignment`, saved `revision`, optional `spec` or `draft_revision` | Previews an explicit specification or the saved plan draft. Returns the plan digest, a plan overview, and per-job `readiness`. |
| `approve` | Planning fields and preview `digest` | Freezes the exact plan and returns run status. Approval leaves dispatch pending an explicit control. |
| `prepare-job` | Planning fields, `job`, `plan_id`, optional `digest` and `selection` together | Previews a scoped grant or applies the selected change against its exact preview digest. [Job readiness](readiness.md) |
| `status` | Run `id`, `after` and `limit` optional | Current journal snapshot and recorded events. |
| `trace` | Run `id` with optional `after`, `through`, `limit`, `timezone`, `utc_offset_minutes` | A page of trace events with the selected run's progress and usage. `after` is exclusive and `through` is an inclusive journal cursor. |
| `collective` | Run `id`; optional `observer`, `after`, `through`, `limit` | Planned topology or scope-filtered recorded lifecycle metadata and advisory inspection proposals. Operator-only, no native dispatch. |
| `candidate-compare` | Run `id`, `alternatives` (1–7 distinct other run IDs) | Revalidates same-project compatible protected evaluator and reviewed candidate evidence, reports eligibility/abstention. No approval, merge or export. |
| `candidate-ballot-input` | Run `id`, `alternatives` | Exact metadata-only instruction for separately reviewed voter jobs. No execution or ballot acceptance. |
| `managed-inbox` | Source run `id` | Latest scoped bound grants/proposals and child admission references. No bearer credentials or report text. |
| `managed-collect` / `managed-child` | Source run `id`, `grant`; optional `approval` | Preview/confirm exact reviewed request collection or child plan approval; no execution. |
| `fresh-action` | Origin run `id`, `options` (kind, job, target; optional instruction, paths, query) | Generate editable, separately budgeted report spec with pinned settled origin; no save, approval or start. |
| `candidate-decision` | Run `id`, `alternatives`, `policy`; optional `parent`, `approval` | Exact candidate preference preview or digest-confirmed immutable advice save. No human verdict, grant, export or merge. |
| `candidate-decision-load` | Run `id`, `decision` digest | Revalidates a saved decision and labels current versus historical advice. |
| `candidate-history` | Run `id` | Immutable candidate availability revisions and current evidence validity. Original artifacts remain retained. |
| `candidate-checkpoint` | Run `id`, `action` (`capture`, `prune`, `restore`); optional `parent`, `approval` | Exact preview or digest-confirmed successor; no source mutation or human verdict. |
| `candidate-fork-preview` | Run `id`, `checkpoint` | Inspect the exact human-approved Git bundle export. Actual binary export is CLI-only. |
| `candidate-merge` | Run `id`, `checkpoints` (2–8 exact run/checkpoint pairs) | Compatible disjoint reconstructed tree and bounded edit scope; explicitly unverified until a new approved plan runs fresh protected checks. |
| `observer-retry` | Run `id`, `observer`; optional `approval` | Preview current scoped advisory retry or confirm exact digest through existing detached admission; no observer-granted authority. |
| `policy-preview` | Run `id` | Inspect the frozen optional retry rule against settled current run and capacity. |
| `policy-apply` | Run `id`, preview `digest` | Explicit exact-preview advance through ordinary retry admission; unavailable in propose-only mode. |
| `control` | Run `id`, `action`, observed run `revision`, `job` for retry, withdraw or cancel-slot, optional `allow_attempt_progress` for pause or cancel | Current status and `control` with outcome, reason, and journal event ID. Actions are `start`, `pause`, `resume`, `cancel`, `retry`, `recover`, `withdraw`, and `cancel-slot`. Withdrawal is exact revision-bound, only for an unstarted optional quorum slot; a gated slot must already be selected. Cancel-slot targets one admitted ordinary optional attempt under the owned running admission. An accepted control is cancellation intent; capacity remains occupied until verified exit and the quorum threshold does not change. Status distinguishes `cancellable_slot` and `cancellation_pending`. Neither action can create new work. |
| `review` | Run `id` | Revalidates the frozen handoff and returns criteria, evidence references, issues, current `handoff_id`, and any verdict. In run status, `plan.review` indicates a checkpoint and `plan.reviewer` gives the evidence seat ID when configured. |
| `verdict` | Run `id`, exact `handoff` digest, `verdict`, `by`, `note`, optional `jobs` and `dispositions` | Records an independent human `approved` or `changes-requested` decision. `jobs` lists jobs returned for retry. `dispositions` maps finding IDs to review notes for approval. |
| `amendment-preview` | Run `id`, exact `handoff` digest, optional `spec` | Previews a revised saved draft or explicit specification against the reviewed candidate. |
| `amendment-apply` | Amendment fields and preview `digest` | Creates the approved successor and records what carries forward. [Amend a reviewed candidate](run-review.md#amend-a-reviewed-candidate) |
| `export-handoff` | Run `id`, exact approved `handoff` digest | Revalidates the current approval and returns the shareable Markdown record as UTF-8 in `summary`. |
| `export-patch` | Run `id`, exact approved `handoff` digest | Returns the exact reviewed combined patch as UTF-8 in `patch`, with base and target tree identities in its header. |
| `evidence` | Run `id`, `kind`, `sha256`, and `attempt` or `path` | Verifies and previews the exact recorded evidence reference. |

Graph-mode plan previews/status include `collective` (planned-only topology), `custom_role` per configured seat and frozen `graph_routes` per job. Validated trace handoffs may include `approved_route`. A deterministic merge edit additionally projects its pinned merge preview, parent checkpoints and locally reconstructed proof, not a native dispatch. Observer-linked retry controls retain the validated observation identity. These are distinct from observed native execution or exposure. [Typed collective execution](collective-execution.md).

Capability manifests are descriptive evidence only; they do not admit work or grant permissions. ACP attempt details may contain `native_capabilities` (selected sanitized advertisements, executable revision and timestamp). Legacy MCP inspections without a file locator/revision must be re-inspected before endpoint checks.

Planning and approval also accept `workspace`, `workspace_slots`, and `project_slots`. Workspace selection is limited to the selected project or a containing directory of that project, and the existing workspace registration and slot policy still apply. A changed assignment revision or plan digest conflicts with the preview. The plan overview shows approved scope, dependencies, commit, seat settings, permissions, and input references. Committed source contents and complete tool inputs are available through the existing headless workflow.

Optional `guidance` arrays of local resource IDs on a team, seat or ordinary harness/edit job select shared text. The preview contains exact content for the local operator, ordered selections, source revisions and delivery method; normal status projects metadata only. The frozen plan retains exact private content for repeatable replay. Approval and dispatch recheck registered sources; changed or unresolved resources block. No task-level `guidance` is permitted for tools or source-blind acceptance. `guidance_delivery` in the trace proves the metadata was bound to dispatch, not native recognition. Redacted partial ACP tool notifications and `acp-permission`/`refused` observations do not establish execution or a complete tool inventory. Refusals alone are not counted as tool calls. Shared guidance requests are bounded to 192 KiB; the content limits are enforced separately.

Before approval, `plan.review_checkpoint` describes the review included in the plan digest. It lists author job and seat IDs, the reviewer seat when configured, criteria and their cited job IDs, and committed candidate paths, blob IDs, SHA-256 digests, and byte counts. The `observations` map resolves each cited job to its seat, kind, and tool and input digests when applicable. Requested observations and displayed paths filter recognized sensitive patterns and flag redaction. The checkpoint preview contains evidence requirements and file identities. Actual observations come from run attempts.

## Provider access

`POST /api/providers-status` takes an empty JSON object and returns provider metadata for the explicit `X-Builder-Project`. Every provider action requires the builder token and an explicit project. Saving and removal also require the exact loopback browser origin and the current `expected_revision` from status. A stale revision returns a conflict. Refresh before retrying.

- `POST /api/providers-save` takes `provider` set to `anthropic`, `approved` set to `true`, `expected_revision` and the write-only `key`. For a first save, use a null revision.
- `POST /api/providers-forget` takes the same approval, provider and saved revision. It removes the saved project key.

Both actions return metadata. Provider settings requests make no model or MCP calls. [Provider access guide](harness-qualification.md#provider-access)

## Status, replay, and controls

The snapshot uses journal data as of `captured_at`. `capacity` gives active and configured slots for workspace, project, and run. A pending job's `queue` gives the observed dependency, seat, satisfaction check, capacity scope, or run condition holding dispatch. A job without a known blocker can show `dispatch`. That state gives no scheduling or start-time guarantee. The event list preserves recorded `id`, `cursor`, `kind`, `at`, job, attempt, and allowed details. Dependency handoffs refer to the exact incoming attempt and receipt or report digest.

Start replay with `after: 0`, copy the returned `cursor` into the next request, and repeat while `has_more` is true. An empty page returns the requested cursor so polling can resume there. The status endpoint returns up to 100 events by default and accepts a `limit` from 1 to 500. The `jobs` and `capacity` fields describe the current snapshot even when a page contains older events. `started_at`, `ended_at`, and `elapsed_ms` come from recorded timestamps. An active clock uses `captured_at`. Run elapsed time includes the time between executions.

Harness attempts can include `attempt-progress` events with a fixed `stage`, optional mapped `advice`, and typed `usage`. Current attempts expose the milestones in `progress`, with their observation times. Progress events advance the cursor without changing the control revision. A missing clock or unobserved token count is `null`. Claude Code can supply an optional `usage.reported_cost_usd` estimate. Billed cost stays `null` in `usage.cost`.

Use `revision` from the latest status for a control press and inspect `control.outcome` for `accepted`, `rejected`, or `unknown`. Duplicate presses reuse their recorded control reply. `start`, `resume`, and `retry` record the intent before launching the detached local scheduler and set `launch_pending` in status. While the launch is pending, the prior run state, jobs and review handoff remain available. A competing launch, new verdict or amendment approval must wait for the pending intent to settle. At admission, the scheduler verifies the current inputs and applies queued changes. On a pre-admission failure, poll for `run-launch-failed` and the current reason. The same accepted press can recover an interrupted launch while its revision remains current. Once admitted, work remains governed by workspace concurrency, cancellation and recovery even after the UI closes. `recovery_blocker` reports a known admission integrity problem. Review verdicts bind separately to the exact handoff digest.

When pausing or cancelling an active run, Live Office sends `allow_attempt_progress: true`. The confirmation stays valid while attempts in that execution start, finish, or hand off work. A change of run state or a new scheduler admission requires a fresh observation. Other controls use the exact revision.

## Page through a trace

Request `trace` with the run ID for its first page. To read the rest of that same frame, repeat the request with the original `through` and the returned `next_after` as `after`. Stop when `next_after` is null. An explicit `through` also fixes the summary and usage to that point. Inspect each metric's coverage before comparing totals across runs. [Reading the trace in Live Office](live-office.md#read-a-run-trace)

## Cognitive foundation inspection and reusable versions

The same authenticated, project-selected loopback API accepts `runs-foundation` with `{"id": "RUN_DIGEST"}`, and `runs-context-map` with `{"id": "RUN_DIGEST", "job": "REPORT_JOB"}` and optional `query` and `checkpoint`. Both are read-only operator inspections; the context map is restricted to currently approved source and selected retained evidence. It is not an agent tool or a native continuation handle.

Derived views: `runs-memory` (`id`, `job`; optional `query`, `checkpoint`), `runs-memory-save` (`id`, `job`, `approval`, `claims`; optional `query`), `runs-memory-load` and `runs-memory-remove` (`id`, `job`, `view_id`). Save binds the current redacted scoped archive to exact human-selected evidence lines. Load revalidates the origin; remove deletes only the derived view. These are authenticated operator actions, not agent access or native session restoration.

Profile actions: `profile-pin` (`name`), `profile-version` (`version_id`), `profile-put` (`definition`, containing `kind` and `definition`), and `profile-restore` (`version_id`, `name`), `profile-versions` (optional `after`, `limit`), `profile-default` (no `version_id` to read, a digest to select, null to clear), and `profile-retire` (`version_id`). Writes stay inside the existing project profile store. Versions are immutable; restore materializes a new ordinary profile and returns workflow defaults for explicit application. An explicit `configuration_version` in the plan specification pins the matching grant-free component lineage; retirement prevents new selection, not replay of an approved plan. No grants or native credentials are conferred. [Supported definitions, execution constraints and inspection limitations](cognitive-foundation.md).

## Evidence references

Use an attempt's `evidence` link with the parent run `id`, the attempt `id` as `attempt`, and the supplied `kind` and `sha256`. The endpoint ties `receipt` and `candidate` to a recorded finish event and the exact approved attempt. Use `kind: "committed"` with a review candidate's project-relative `path` and `sha256` to preview that file from the frozen commit. Inspection is limited to the bound project and accepts no arbitrary filesystem path.

For a combined delivery, use `kind: "combined"` with the candidate `id` as `sha256`. The preview returns the base and target along with the patch excerpt. The review response binds each project check and source-blind report to this same candidate.

`preview` contains `text`, `redacted`, and `truncated`. Render `text` as plain text. The preview is capped at 12 KiB and filters recognized secrets, private sections, and local path patterns. Arbitrary sensitive text cannot be recognized reliably. Use the loopback inspector for local review. A preview is a display derivative of the verified evidence. The digest refers to the full original evidence, and the redacted review response is unsuitable as a portable handoff file. Use the CLI for canonical handoff verification or reviewed candidate export.

The authenticated `POST /api/plan-draft-workflow` action accepts `assignment`, saved `revision`, and `options` (preset, goal, optional paths, query, maker-checker write/new paths and check, or hybrid retry). Returns an editable generated specification without saving or approving. Managed reply and fresh action plan previews bind their exact inputs; normal status omits the released selection text. Candidate decision policies may use `report_ballots` instead of operator-declared `ballots`; sources and pool are revalidated. See [collective execution](collective-execution.md#deferred-managed-requests-and-reviewed-replies) for constraints and separate approval requirements.

## Research Lab

`POST /api/research-<action>` uses the same Host, origin, builder token and selected project requirements. Requests are bounded to 192 KiB. The selected project owns the registry, and trial references must resolve only to the editor's explicitly exposed projects. `catalogue`, `get`, `put`, `preview`, `register`, `execute`, `inspect`, `subset`, `export` and `reuse` share the CLI contracts in the [Research Lab guide](research-lab.md#headless-parity). Start requires the exact registered digest and fresh ordinary approved local-check plans; historical protected-candidate comparison never launches work. Opening the page does not start an experiment.
