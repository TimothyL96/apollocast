# Local MCP delegation

A separately authorized local client can request a review of a saved Apollo draft through Model Context Protocol (MCP). The requester, assigned worker and result recipient are separate choices. Apollo owns execution, review and release of the result.

1. The operator prepares a saved draft and grants one bounded request.
2. The client submits the proposal. The operator reviews the current scope, approves the plan and starts it separately.
3. The operator reviews the evidence and releases only the approved result to its designated recipient.

[Current request sequence](#request-approve-start-review) · [Bounded child templates](#runtime-authored-questions-and-bounded-fan-out) · [Wider team proposal](agent-callable-teams.md) · [Original P08 scope](project-history/apollo-audit-ledger.md#p08--apollo-as-a-local-mcp-server-o11)

A client cannot grant itself tools, start arbitrary workers or reuse an operator's browser session. The logical caller name alone cannot prove which native process made a request.

## Prepare a bounded request

Use the normal [assignment and plan editor](user-guide.md) to save a draft with a review checkpoint and exactly one independent ordinary report job or built-in CSV/scope check. The target must own that job. No edit, combined candidate, source-blind acceptance, native MCP tool grant, structured restart, prerequisite or satisfaction job is eligible. Use a local check for a no-paid exercise; a report may use the normal eligible native route only after separate operator approval and start. Job inputs, guidance, permissions, readiness and workspace/project slot limits remain the ordinary plan contract. The grant pins the saved assignment and draft revisions, Git HEAD, physical project identity, exact base plan and workspace. The route adds an exact single-activation, single-attempt, depth-one contract if none exists; it refuses an incompatible supplied contract.

Run the following from the Apollo checkout, substituting actual project path and IDs. `EXTERNAL_ACTOR` and `RESULT_ACTOR` are operator-selected logical identities, not automatic native-session identities. They can be the same; the target must differ from the requester. Do not put private data in identifiers.

```sh
python -I -B orchestrate.py mcp --project PROJECT grant ASSIGNMENT_ID --requester EXTERNAL_ACTOR --target TARGET_SEAT --recipient RESULT_ACTOR --ttl 3600
python -I -B orchestrate.py mcp --project PROJECT grant ASSIGNMENT_ID --requester EXTERNAL_ACTOR --target TARGET_SEAT --recipient RESULT_ACTOR --ttl 3600 --approve GRANT_PREVIEW_DIGEST
```

Inspect the exact preview, scope and readiness before issuing the grant. Issuance returns a separate one-time credential for each distinct actor. It does **not** approve execution. The project stores only credential hashes and lease identifiers. Protect the one-time output; don't put credentials in prompts, logs, command arguments, repository files, global registration, shared environment settings or versioned profiles. There is no credential recovery/listing operation. Revoke and reissue when necessary, or rotate only the selected actor credential as described under Lifecycle.

## Connect a selected local client

In the Live Office delegation inbox, expand **Connect a local client** on a current grant. Select a participant and client, then **Prepare local stdio settings**. To generate the same preview from the CLI, supply both identifiers.

```sh
python -I -B orchestrate.py mcp --project PROJECT registration --harness codex --grant GRANT_ID --actor PARTICIPANT
```

The arguments bind this launch to the selected client label, grant, participant and current credential. The label is operator supplied. It cannot attest which native app started the process. Inspect the listed tools and lease before connecting. A stale grant, wrong actor or rotated credential invalidates the bound launch. Close an active session first. After an uncertain exit use the existing actor rotation procedure and generate a fresh preview. Registration grants no permission to approve or start work.

For a generic command template without a participant binding, use the following command.

```sh
python -I -B orchestrate.py mcp --project PROJECT registration --harness other
```

The operator preview returns the absolute command, arguments and required environment variable name (`APOLLO_MCP_TOKEN`). Supply that actor's credential privately to the **selected stdio subprocess only** using a supported secure environment-injection mechanism. The server removes it from its environment before doing subprocess work. Never pass the browser token. No HTTP listener, auto-discovery, install or native config write occurs. If the selected client cannot securely scope credentials to this process/session, leave it unregistered. Do not grant shell or broad native tool permissions to make this route work.

The harness selector accepts `codex`, `claude`, `copilot`, `cline`, `opencode` or `other`. Each preview is deliberately marked `manual-unqualified`; its subprocess mapping is identical. These are documentation entry points for inspecting the native registration surface, not tested configuration recipes:

| Selected harness | Native documentation / candidate route |
| --- | --- |
| Codex | [MCP settings](https://developers.openai.com/codex/mcp/) |
| Claude Code | [MCP registration and scope](https://code.claude.com/docs/en/mcp) |
| Copilot CLI | [MCP servers](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) |
| Cline | [CLI reference for MCP servers](https://github.com/cline/cline/blob/main/docs/cli/cli-reference.mdx#mcp) |
| OpenCode | [MCP servers](https://opencode.ai/docs/mcp-servers) |

Select only local stdio, an explicit project/session scope and the exact previewed command/arguments. Verify supported credential injection, effective tool availability, process exit and removal in the installed version before using a native client. A product name or a valid server handshake does not establish native isolation. Use [native integration qualification](harness-qualification.md) for the launched job. Actual native registration and cross-harness inference remain open.

## Request, approve, start, review

The bounded newline-delimited JSON-RPC stdio server negotiates the existing supported MCP protocol version. After initialize/initialized, the actor sees only its authorized tool catalogue. Tool inputs are exact objects, not arbitrary instructions or shell commands.

| Tool | Arguments | Behavior |
| --- | --- | --- |
| `apollo_list_team` | `{}` | Only the scoped target/job, assignment revision, grant limit and recipient. No other team context. |
| `apollo_propose_task` | `{"correlation":"request-1"}` | Request the fixed saved task; requester only. |
| `apollo_request_review` | `{"correlation":"review-1"}` | Request the same bounded draft for review; requester only. |
| `apollo_get_status` | `{"proposal":"PROPOSAL_ID"}` | Scoped proposal/admitted run state; requester or recipient. |
| `apollo_get_result` | `{"proposal":"PROPOSAL_ID"}` | Current human-reviewed evidence references and criterion states; designated recipient only. |

The correlation is retained as a digest, not the caller's raw key. One proposal per grant, with exact replay idempotent; a different kind or correlation cannot create another request. No tool approves, launches, retries, spawns, edits, retrieves arbitrary evidence or changes permissions. The recipient-only actor cannot propose work. No unsolicited result is sent to another agent.

The local operator sees the request and its ownership through `list`, previews the reconstructed exact plan, approves its digest separately, then starts the approved run:

```sh
python -I -B orchestrate.py mcp --project PROJECT list
python -I -B orchestrate.py mcp --project PROJECT proposal PROPOSAL_ID
python -I -B orchestrate.py mcp --project PROJECT proposal PROPOSAL_ID --approve PLAN_DIGEST
python -I -B orchestrate.py run PLAN_DIGEST --project PROJECT
python -I -B orchestrate.py review PLAN_DIGEST --project PROJECT
python -I -B orchestrate.py review PLAN_DIGEST --project PROJECT --verdict approved --handoff HANDOFF_ID --by REVIEWER_NAME --note "Verified the evidence."
```

The proposal-to-run mapping is unique and recorded with the ordinary approval transaction. The approved run is inspectable in Live Office (run details include requester, target, result recipient, correlation and proposal). The normal scheduler owns admissions, resource reservations, execution, failures and receipts. A successful job is not an approved handoff. Result lookup revalidates the current grant, proposal, run ownership and exact approved handoff; it returns attempt/receipt/report references, criterion IDs/states and handoff identity, not source paths, report text, prompts, verdict notes or arbitrary evidence exports. Live Office provides a project-wide **Delegation inbox** even before any run exists. Open a proposal to preview and explicitly approve its exact digest, collect managed requests through the existing reviewed collection action, or open an admitted run. Approval is not Start. The queue is a paged metadata projection (up to 25 grants per page), not an atomic readiness result or general conversation mailbox; exact actions revalidate their inputs. Headless equivalent: `python -I -B orchestrate.py mcp --project PROJECT queue` (optional `--before` and `--limit`). Credential issuance and rotation stay CLI-only.

## Typed graph routing

For a graph-bound requester seat, an explicitly authorized `delegate` channel must reach the target. The result route is separately checked: a reply to the requester requires a full-authorized `reply` edge from the target; a different recipient seat requires a full-authorized `share` edge (the target itself requires no extra route). A denied result channel remains ineligible. A targeted reply to the original requester is eligible only with the explicit report-evidence opt-in below. No other targeted delivery is enabled. Exact expanded channel identities and architecture digest freeze with the grant and proposal and are revalidated at approval. Reporting parent, group membership and channel configuration do not themselves grant the bearer credential or approve work. Legacy external operator-assigned identities keep their prior contract; reissue older unpinned graph-seat grants before new approval. Existing approved work is not silently rewritten. The route remains a single fixed saved task, not an arbitrary live request, child activation or general mailbox.

## Progressive evidence requests

For an ordinary graph-bound report with the original requester also the designated result recipient, explicitly add `--evidence-queries` to both grant preview and issuance. The graph must authorize delegation and a separate reply with targeted or full-authorized pass-on. Existing grants are unchanged; the new flag pins the opt-in in the exact grant/proposal. This is still the same fixed saved task and one activation, not a general task or report lookup. The two additional tools are visible only to that opted-in actor:

| Tool | Arguments | Behavior |
| --- | --- | --- |
| `apollo_request_evidence` | `{"proposal": "PROPOSAL_ID", "correlation": "evidence-1", "query": "public finding"}` | Persist a bounded lexical request; no activation or automatic content release. |
| `apollo_get_evidence` | `{"query":"QUERY_ID"}` | Retrieve the exact currently valid operator-released excerpt, otherwise return no content. |

Queries are bounded to 128 characters and four per grant; do not include private terms or recognized secrets. Correlation is hashed, exact replay is idempotent, conflicting reuse is rejected. The operator can inspect the pending requests and preview a bounded redacted lexical selection from the one original current human-reviewed report. Explicitly approve the exact excerpt digest only if the disclosure is appropriate. Redaction is not a guarantee that every private fact is detected. A request or release does not authorize any new execution.

```sh
python -I -B orchestrate.py mcp --project PROJECT evidence-queries PROPOSAL_ID
python -I -B orchestrate.py mcp --project PROJECT evidence-release QUERY_ID
python -I -B orchestrate.py mcp --project PROJECT evidence-release QUERY_ID --approve RELEASE_PREVIEW_DIGEST
```

The durable query and release identity survive client disconnect/reconnect. The release stores the report reference and selection digest, not another copy of its text. In the Delegation inbox, inspect evidence requests and explicitly approve the same exact release preview. The selection is rebuilt under the existing workspace/project write boundary before recording release; changed handoff or report evidence refuses approval. All reviewed-result routes share admission, ownership and managed collection/origin validation. Every fetch revalidates the actor, grant, project/source/draft, current exact human-approved handoff and report artifact bytes. Revoked/expired grants, stale evidence and changed bytes deny access even if the query had previously been released. Already retrieved text cannot be remotely recalled. No arbitrary artifact search, unsolicited send, additional task, broad managed-peer mailbox or general native qualification is implied.

## Lifecycle and trust boundary

Grants expire (TTL 60 to 86,400 seconds); at most 32 are active per project, one proposal per grant, one live stdio lease per credential, one admitted activation and attempt per proposal. Each tool invocation revalidates the grant, physical project identity, saved draft/assignment revision and source HEAD; reconstructing a plan for approval also verifies its exact base digest. The stdio bridge bounds messages (32 KiB), request rate (10/sec, burst 20) and session lifetime in messages (2,048); rejected calls expose no internal exception details. Normal EOF releases the lease. A crash may leave a credential leased. Rotate the affected actor using the exact preview below, or revoke and reissue; do not manually clear the lease. Strict JSON objects reject duplicate keys and non-finite values. The external session's exit does not cancel an already approved or started run.

```sh
python -I -B orchestrate.py mcp --project PROJECT revoke GRANT_ID
python -I -B orchestrate.py mcp --project PROJECT rotate GRANT_ID --actor EXTERNAL_ACTOR
python -I -B orchestrate.py mcp --project PROJECT rotate GRANT_ID --actor EXTERNAL_ACTOR --approve ROTATION_PREVIEW_DIGEST
```

Rotation replaces only that actor credential and its recorded lease, without extending expiry, broadening rights, creating a proposal or altering an approved run. Its preview binds the previous credential and lease revision; a changed lease invalidates the preview. The replacement is displayed once on the CLI. The old credential fails subsequent checks, and a stale connection cannot clear the new lease. This does not prove the old process has exited, interrupt a call already past its final check or recall previously disclosed material. Browser revocation uses an exact preview/confirmation; it never returns bearer credentials.

Revocation/expiry/staleness deny further MCP access and new approval. Once a human approval has passed its final grant check inside the existing approval transaction, revocation is not a cancellation or rollback of that approval; use normal run controls. Human-approved work is still governed by ordinary plan/readiness/authority checks. No automatic execution occurs at grant issuance or proposal creation. The capability is a bearer secret; logical actor identity is explicitly assigned by the operator, not cryptographically attested to a native process. Like the existing local service, this is not an OS sandbox against a same-account process with unrestricted shell/database access. The credential must be injected into a trusted, appropriately constrained local client. An unqualified native tool route cannot inherit this credential or another agent's permissions.

### Revoke a single actor credential

The operator can revoke only the requester or recipient credential while leaving the other actor's access intact. This operation previews a digest bound to the exact credential and lease, then requires that digest for the mutation. It can clean up expired or stale grants. It does not remove a pending proposal, revoke the overall grant, cancel an approved run or terminate an external process. Use whole-grant revocation when pending approval and all actors must be disabled. If requester and recipient are the same actor, its one credential supplies both roles. A revoked credential cannot be rotated back. Issue a new grant if access must be restored.

```sh
python -I -B orchestrate.py mcp --project PROJECT revoke-actor GRANT_ID --actor ACTOR
python -I -B orchestrate.py mcp --project PROJECT revoke-actor GRANT_ID --actor ACTOR --approve REVOCATION_PREVIEW_DIGEST
```

The digest is not a bearer credential. The preview exposes whether a lease was recorded, without revealing the credential hash or lease ID. A changed lease or grant state requires a fresh preview. The local CLI exposes actor-specific revocation. Office does not yet expose it.

## Reviewed managed requests

The operator may bind the same narrow saved-task grant to a managed source report job. Use an exact directed graph `delegate` edge, or `--request-kind request` for an ordinary peer report request and correlated reply to the original requester. The requester and target must differ. The source's strict JSON object has exactly these fields: `{"version": 1, "kind": "task", "correlation": "request-1", "assignment": "ASSIGNMENT", "target": "TARGET", "recipient": "REQUESTER", "job": "CHILD_JOB"}` (`kind` may also be `review`). All target fields must match the issued grant. No generated child standing instructions or new authority are admitted.

```sh
python -I orchestrate.py mcp --project PROJECT grant ASSIGNMENT --requester REQUESTER --target TARGET --recipient REQUESTER --source-run SOURCE_RUN --source-job SOURCE_JOB --request-kind request --evidence-queries
# Repeat that exact grant command with --approve PREVIEW_DIGEST to issue it.
python -I orchestrate.py mcp --project PROJECT collect-managed GRANT
python -I orchestrate.py mcp --project PROJECT collect-managed GRANT --approve PREVIEW_DIGEST
python -I orchestrate.py mcp --project PROJECT proposal PROPOSAL_DIGEST
```

Source job must be ordinary, current, passing and human-approved before collection. The operator-only managed inbox in Office previews and confirms collection and separate child approval; start the approved child separately. Managed credentials do not advertise or accept proposal-initiation tools. One source job can be collected once on the v1/v2 route, even across replacement grants. Opt-in v3 fan-out has separately bound target/job slots, unique correlations and replay refusal. Origin proof is rechecked on approval, admission, report dispatch and result access. Grant revocation is still not cancellation of an already approved child; altered origin evidence is an integrity blocker. Child result retrieval remains scoped to its exact reviewed handoff. An optional explicitly released evidence query can feed a separately approved fresh original requester report; see [deferred managed replies](collective-execution.md#deferred-managed-requests-and-reviewed-replies). No bearer impersonation, automatic grant issuance or native suspension. A root with explicit `managed_child_limit` and `managed_child_max_depth` may authorize additional independently reviewed descendants against a common permanent allowance (including unstarted approvals). Opt in with `--admit-on-collect` when issuing an exact managed grant; the collect preview then binds both proposal and exact child plan digests, and its explicit approval collects and admits the child. It never starts it. A failed admission can retain the inspectable proposal; repeat approval of the same child is idempotent. An optional `managed_child_max_parallel` caps concurrent attempts across all descendants of the same root; uncertain exits keep occupancy. No arbitrary generated child instructions or automatic child Start.

### Runtime-authored questions and bounded fan-out

A directed ordinary report request may opt in to `--addressed-request`. The v2 report retains all v1 fields, changes `version` to `2` and adds a nonempty `question` (at most 1,024 UTF-8 bytes). The operator reviews the report, then collects and approves the exact proposal. The child receives that text as a distinct `managed_question` input with byte length and SHA-256; the pinned job instruction, guidance, tool grants and scope are unchanged. No question is delivered by collection alone. The inbox and trace expose the binding and digest, not the question body; explicit operator preview exposes the authorized input.

For bounded multi-target requests, issue an individual directed grant per target using `--addressed-request --request-template child.json`. Each JSON file is an explicit operator-selected ordinary single-report specification for the same assignment revision, pinned separately from the editable draft. A protected root `managed_child_limit` is required. A v3 report is an object with `version`, `assignment`, `recipient` (the original requester) and `requests` (one to eight distinct entries of `kind`, `correlation`, `target`, `job`, `question`). For example, with real identifiers substituted:

```json
{"version":3,"assignment":"ASSIGNMENT","recipient":"REQUESTER","requests":[{"kind":"task","correlation":"q1","target":"WORKER_A","job":"inspect-a","question":"Check the first permitted observation."},{"kind":"review","correlation":"q2","target":"WORKER_B","job":"inspect-b","question":"Check the second permitted observation."}]}
```

The entire reviewed report is bounded; duplicates, unselected slots and unrelated grants are refused. Collection verifies its exact source, selected entry and template; the selected child receives only its own question. Each admission needs explicit exact operator approval and is charged to the common root allowance, including approvals not started. Replays do not buy extra capacity. No automatic grant issuance, generated arbitrary job specification, implicit cross-recipient disclosure, native spawn or automatic Start. The [integrated fixture](../tests/test_collective_integrated.py) exercises three selected targets with only two permitted admissions, exact per-recipient exposure, revocation/replay and origin integrity.

## Reproduce the local evidence

```sh
python -I -B tests/verify.py --pattern test_delegation_mcp.py
```

Disposable fixture tests cover real stdio submission/reconnect/result retrieval, local-check scheduling and independent human approval, distinct requester/recipient, duplicate and invalid requests, absent pre-approval run, stale source/draft, revoked/expired and cross-project credentials, lease handling, credential storage and read-only registration previews. They use no external inference or native configuration mutation. Native identity/registration, actual cross-harness review, managed attempt-issued credentials, arbitrary descendant/adaptive requests, richer proposal UX, general result-content transfer beyond the opt-in excerpt route, real crash/platform qualification and retention of grant history are still open. The [progressive disclosure fixture](../tests/test_collective_completion.py) additionally uses a real local report subprocess and reconnects the scoped MCP session, with pre-release denial, private-line exclusion, tamper and revocation cases. General typed graph communication belongs to G08. These tests do not establish P08.3 or full P08 acceptance.
