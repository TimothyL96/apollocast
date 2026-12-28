# Use the tool catalog

Open **Tool catalog** in Team Builder to inspect a registered check and verify its fixtures. A **pin** identifies an exact tool version, such as `csv-rows@1.0.0`. Select a seat, open **Seat options → Permitted tools**, choose its pins, and save the assignment. For a grant that applies to one planned job, use [job readiness](readiness.md).

The inventory and managed native tool calls below are distinct from [Apollo as an outbound local MCP server](local-delegation.md), which accepts scoped external proposals and returns reviewed evidence references. No inventory entry grants access to that server.

## Choose the permission you need

| Goal | Boundary |
| --- | --- |
| Check a file with a fixed rule | Use a pinned [CSV check](#check-a-committed-csv) or [reviewed project check](#run-a-project-owned-python-check). Approve the operation and inspect its receipt. |
| Let an installed agent request a specific check | Use an [eligible native grant](#grant-one-native-codex-check). An advertised server cannot authorize the call. |
| Ask Apollo for a review from another client | Use [local delegation](local-delegation.md). The operator still reviews, approves and starts the plan. |
| Read or stage a candidate with the direct route | Use the [built-in direct operations](run-engine.md#direct-api-execution). A registered external tool does not expand this set. |

## Find MCP servers by harness

Open **Setup → More options → MCP inventory** for the selected project. **Inspected servers by harness** groups saved observations under Codex, Claude Code and GitHub Copilot CLI. Select a server to see its source and tools. To add observations, choose a configuration source and **Inspect source…**. Each inspection needs your approval for that file and scope. Opening or refreshing the inventory displays saved observations. You can inspect a project configuration even if its harness executable is missing from `PATH`.

| Question | What to look for |
| --- | --- |
| Which servers are configured? | An inspected source shows its server names, transport and any explicit tool filters. An uninspected, missing or unreadable source leaves that part of the inventory unknown. Other config layers, managed policies, built-in servers and account connectors can affect what the harness actually loads. |
| Is a server reachable? | For an eligible Streamable HTTP server, enter its exact credential-free address and approve one check. Apollo Cast matches the address to the selected server and exact saved inspection revision before connecting. Reinspect after configuration changes. A reachable HTTP endpoint may still require authentication or fail the MCP handshake. Read the reason and **checked at** time. |
| Which tools does it offer? | A successful MCP handshake and tool listing show the names the server advertised to this unauthenticated check. Configured filters describe the harness’s selection. A partial listing or authentication requirement can leave tools unknown. |
| Can a seat use one? Did it? | Each job still needs a supported route and its own grant. A completed native MCP call appears in the job’s [receipt](#see-mcp-usage-in-live-office). |

The check supports public HTTPS hostnames and numeric loopback endpoints. It sends MCP initialization and tool-list requests without configured headers or credentials. Stdio, legacy SSE and Codex remote-executor entries keep an unknown reachability status. The inspection and any check results are saved locally for this project. Refresh checks the file metadata of previously consented sources (without reading their contents). Changed, missing or legacy observations are historical and cannot establish current availability or authorize a probe. File metadata is a drift check, not protection from a malicious same-user process. **Forget observation** clears that source’s saved metadata. Inspecting it again replaces the previous observations.

Model credentials have their own page under **Setup → More options → Provider access**. Saving a provider key grants no MCP server or tool access. [Manage provider access](harness-qualification.md#provider-access)

Supported file layouts and discovery semantics are described in the [Codex MCP guide](https://developers.openai.com/codex/mcp/), [Claude Code MCP guide](https://code.claude.com/docs/en/mcp), [Copilot CLI MCP guide](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers), and [MCP tool-list specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools).

## Inspect native capabilities

Open **Setup → More options → Integrations** and expand a native route's capability details. Schema-v1 manifests separate implemented Apollo route controls, native catalog coverage, and six availability dimensions: configured, enabled, connected, model-visible, authorized and observed. Eligible means the route may be checked, not ready to run. Unsupported refers to the Apollo route, not every possible standalone native feature. Unknown does not imply absence. A detected executable or configured pin is not account or model readiness.

For eligible ACP candidates, **Check ACP advertisement** requires explicit approval of a local process launch bound to the executable revision. It performs initialize only in a disposable environment; no model prompt or native account/extension inspection is requested. Native startup may still perform its own actions; this is a trusted executable diagnostic, not a sandbox or native qualification. It does not request authentication. Only fixed advertisement flags are retained. Successfully completed admitted ACP reports record selected initialize/session option-presence flags, lifecycle advertisements, bounded choice counts for recognized select categories and whether an active-turn usage update was observed. Raw native session IDs, option names/values, usage amounts, provider credentials and effective model/account claims are not retained. These flags do not enable session resume, close, prompt override or additional directory access.

MCP effective availability preserves distinct source registrations and possible same-harness name conflicts. Native precedence remains unknown; a matching name does not establish shared identity. Endpoint tool-list observations are unauthenticated and separate from native connection, model visibility and managed calls. External inventory remains non-attachable. A route reference is not an observed provider account or gateway. **Native resources & provider connections** adds a separate, consented, partial configuration/guidance catalog. Choose a listed source, then approve **Inspect selected source**. Refresh rechecks only metadata for previously inspected sources. Forget removes the exact saved observation; reinspection or source drift makes dependent gateway confirmations historical. No directory-wide home discovery, vendor command, marketplace, endpoint connection or inference is performed. Configuration sources use bounded streaming projections. Instruction files and one-level `SKILL.md` manifests are identified by file metadata only (POSIX and local Windows drives). Known identifiers are retained, not arbitrary configuration values, URL fields, credentials, helper commands, or instruction text. As with MCP identifiers, do not use secrets as resource names.

| Selected source coverage | Evidence retained (not effective native inventory) |
| --- | --- |
| Codex user/project TOML, optional native home override | Configured model/provider selection, selected reasoning effort, provider/plugin declarations and policy-field presence. Project-local provider declarations cannot be grouped as native connections. |
| Claude user/project/local JSON, optional native config directory | Configured model, plugin flags, selected policy-field presence, and custom endpoint declaration presence (no URL). |
| OpenCode user/project JSON/JSONC and selected override paths | Configured provider/model declarations and plain plugin identifiers, selected settings presence. |
| Selected Codex, Claude, Copilot and OpenCode guidance roots | Known instruction filenames and one-level skill manifest presence. No recursive import, installed-plugin inspection or effective precedence. |

Use **Confirm selected gateway group** only when you know two or more current declarations from different harnesses refer to the same gateway. The confirmation is the operator's assertion, not observed account or gateway identity. Separate native connection records remain; billing, model entitlement, account, rate limits and execution authority are unknown. No comparison of secrets, URLs or labels establishes identity. Confirmations are local to the project and tied to exact observations. Remove a confirmation to regroup. The catalog is not admission input and does not expand any supported execution route.

Sources and field semantics: [Codex configuration](https://learn.chatgpt.com/docs/config-file/config-reference), [Claude settings](https://code.claude.com/docs/en/settings), [OpenCode configuration](https://opencode.ai/docs/config/), [Copilot skills](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills), [ACP session setup](https://agentclientprotocol.com/protocol/v1/session-setup) and [session config options](https://agentclientprotocol.com/protocol/v1/session-config-options). Source-specific native process catalogs remain unqualified: a native list command is not automatically a safe metadata operation. For example, [Codex MCP JSON list fixture](https://github.com/openai/codex/blob/main/codex-rs/cli/tests/mcp_list.rs) demonstrates configuration values in output, and [OpenCode MCP documentation](https://opencode.ai/docs/mcp-servers) describes a connection-checking list operation. Do not use either as passive discovery. Connector/account catalogs, complete installed and managed/plugin inventories, actual native precedence, and qualified model visibility/usage/lifecycle remain open.

Profile previews show requested runtime settings, Apollo instruction sources, tool pins and unknown native policy/availability. Compare with another saved or built-in profile without applying either profile or copying native credentials. The preview grants no job permissions.

## Shared guidance and native setup

Open **Integrations -> Shared setup**. Select one specific existing local root and list the relative text files to inspect. An instruction is one Markdown or text file. A skill starts with `SKILL.md` with name and description front matter, followed by explicitly selected supporting text files. Apollo does not search the rest of that root or execute a supporting script. Inspect, then register the exact revision. Refresh/reinspect if files change. The local metadata includes provenance, paths, file sizes and hashes; the exact selected text is shown at plan preview. Do not select secrets or private information you do not want to send to the chosen native account. Known sensitive patterns are rejected, not every possible secret.

On [supported hosts](platform-support.md), author an instruction or skill and supporting text in Apollo's private project state, or revise an owned resource into a new directory. Originals and earlier revisions are retained. Forget removes the registration, not the files. External sources are never overwritten. Windows supports native target inspection on local drives. For private writes on Windows, Apollo checks CPython support for private directory creation and local volume access controls. Use an external reference if unavailable. Selected resources are limited to 12 files and 24 KiB each; each managed job can receive up to eight distinct resources and 24 KiB total. Binary files, symlinks, hard links and path traversal are rejected. A plan may freeze at most 2 MiB of selected guidance bytes.

Use team defaults, a seat's Context & instructions dialog, or the task editor to select the resources. Review the order (team, seat, task), hashes, exact text and permissions in the plan preview. Identical content and relative paths within a kind are deduplicated; conflicting same-kind names with different contents block planning. Existing role Add/Replace controls affect role text only. No parent-private guidance or authority is inherited. Tool and source-blind acceptance jobs do not receive these resources. Imported profiles with unresolved local references must be repaired before planning. External file or owned revision drift invalidates the frozen approval. Replay uses the original frozen content without rereading the source.

The current delivery method is `approved-user-turn-text-v1`: selected text in an approved ordinary managed prompt. It is not native skill activation, system-prompt append, tool registration or evidence of model attention. Existing native execution restrictions and mandatory policies remain. Selected files are kept in the local frozen plan, not portable profiles or diagnostic events. See [native qualification](harness-qualification.md#shared-guidance-and-native-extension-qualification).

**Preview native setup** maps a resource to a selected user/project scope in a harness. It shows a possible default path, the observed status and how to sign in or reload. The status can be missing, conflicting, linked, unknown or unsupported. A link is only a path observation, not proof the native harness recognizes the skill. Environment overrides and effective precedence remain unknown. MCP inventory also offers a source-revision-bound preview of one registration in a different listed native target, without copying raw endpoint, command or credentials or connecting to the target. Existing names are possible conflicts, not equivalent registrations. MCP setup remains preview-only. Managed text delivery does not require a permanent native setup change.

For a persistent Claude project instruction on POSIX, choose an Apollo-authored Markdown instruction, Claude and project scope. Select **Preview native setup**, then **Review project link**. Check the instruction revision and destination before selecting **Create CLAUDE.md link**. Apollo requires an absent project `CLAUDE.md` and checks for competing `CLAUDE.local.md` and `.claude/CLAUDE.md` files. The link route rejects any `@` character to exclude possible native imports. The project and every component down to the selected file must belong to the current user and deny group and other writes. Apollo creates a relative symlink to one owned revision under `.orchestrate/shared-guidance/`. Keep this link out of commits. Future native sessions may read the instruction. Apollo does not launch the harness or verify loading.

Apollo checks the reviewed content when creating the link. A later edit or replacement at the linked path can change the instructions that native sessions read without further approval. Saving an edit through Apollo creates a new revision at a different path. The link continues to point to the previous revision even if you forget its registration. For managed undo, preview the same resource before revising or forgetting it. **Remove managed CLAUDE.md link** checks the project, revision, relative target and a private hard link to the original symlink inode. Replaying creation leaves an identical managed link alone. A replacement link to the same file has a different identity and stays untouched. Unsupported filesystems and links without a matching receipt require manual inspection.

## G03 reconciliation

After inspecting two sources, choose the second source and **Compare sources** to see matching counts and differences between the projected declarations. Reinspect stale sources first. This comparison leaves both registrations and their permissions unchanged.

Current native declarations retain harness, surface, scope, source identity and observation revision. Differing selected model/provider IDs in the same harness can be competing declarations even when their names differ. Current name overlaps and historical MCP overlaps are shown separately; neither is proof of effective native precedence or authority.

In **Context & instructions**, choose **Inspect guidance composition** to check the selected team and seat revisions, order and deduplication before saving. Task additions are included in the exact plan review, or can be supplied explicitly to the same headless composition operation. This preview is metadata-only; it reuses the existing frozen guidance manifest and does not change its format, register a resource, grant a tool or start a run. For example, save an explicit JSON request as `composition.json` (replace empty lists with registered local resource IDs as needed):

```json
{"team": [], "seat": [], "task": [], "approved": true}
```

```sh
python -I orchestrate.py capability --project PROJECT shared-guidance-compose --file composition.json
python -I orchestrate.py capability --project PROJECT native-catalog
python -I orchestrate.py capability --project PROJECT mcp-inventory
```

`capability --help` lists the existing catalog, shared-guidance and MCP metadata/registration actions. Actions with fields require an exact JSON request; explicit consent and revision checks are identical to HTTP. Register/author/forget/group actions can modify Apollo's local records or owned text, not native configuration. The headless command does not expose the network endpoint probe or start native executables. Use the existing separately approved diagnostic path for those operations.

Task readiness distinguishes catalog pins, exact prepared or saved grants, a pending plan's exact native input, unavailable native routes, omitted seat tools and additional Apollo authority. Native connectivity, ambient capabilities and model visibility remain unknown unless separately evidenced. A prepared grant is not dispatch. Shared setup previews recheck source identities, show target observation freshness and selected-file coverage, and warn that directory links would expose unselected files. Recursive dependency discovery and verified native activation remain unavailable. Metadata rechecks close ordinary observed drift, not atomic filesystem races.

Live Office distinguishes reported permitted activity from a receipt linked at the current replay cursor. A duplicate permitted observation for a single-use grant is unclassified and partial; a settled attempt with an unmatched receipt remains partial rather than verified native use. See the existing [native qualification gates](harness-qualification.md#shared-guidance-and-native-extension-qualification).

## See MCP usage in Live Office

In **Live Office**, select the run and the job's seat. Under **Assigned work**, find the job and choose **Inspect attempts**, then **Open receipt** on the attempt you want to inspect, if available. For a job carried forward by an amendment, use **Original receipt** on the job. [Find a member in Live Office](live-office.md#follow-active-work)

If a review checkpoint binds the job to a criterion, return to **Whole office** and choose the handoff action shown, such as **Open review handoff** when the run is ready for review. Under **Verified observations**, find the criterion and choose **Receipt for** followed by the job ID, when present. [Review a run](run-review.md)

In **Tool receipt**, **Native MCP call** identifies the completed call for that attempt. **Refused calls** lists any recorded refusals.

In the documented trial, the first request supplied two booking IDs and the server refused it. The next request used the three approved IDs. The receipt shows all three under `observed` and none under `missing`, `unexpected`, or `duplicates`. Apollo Cast matched the server audit with the completed Codex event. [Recorded trial](harness-qualification.md#codex-native-mcp-trial)

**Permitted tools** shows what a seat may use. **Task readiness** shows which prerequisites Apollo Cast could verify before launch. For evidence that a harness actually called a tool through MCP, look for the call on the attempt’s receipt. A scheduled **Tool check** can also produce a passing receipt.

## Decide when to enable a tool

| What does the job need? | What to choose |
| --- | --- |
| The agent can answer from its approved inputs. | Assign the report to a seat with no tool pins, or exclude native tool calls from that seat's context. |
| The same check should run every time and the agent needs its result. | Schedule a **Tool check**. Make it a prerequisite and include its result in the receiving seat’s context. |
| The agent needs to invoke the check during its report and interpret the response. | Grant the owning seat the exact tool version and approve the inputs for that job. Apollo Cast supports one native CSV check on an eligible Codex report. [Grant one native Codex check](#grant-one-native-codex-check) |

A pinned seat that includes **Approved native tool call** blocks an ordinary report without an exact job grant. To keep the pins for scheduled checks, open the seat's **Context & instructions**, choose **Replace default** under **Context**, and select the inputs you need with **Approved native tool call** cleared. Choose **Apply to draft** and save the assignment. Every report on that seat shares the context setting. Use a separate seat if another report needs native MCP. [Choose what each seat receives](user-guide.md#choose-what-each-seat-receives)

## Run a check independently

From the Apollo Cast checkout, run the commands below against a [prepared project](user-guide.md#set-up-a-project). To target another checkout, insert `--project PATH` immediately after `tool`.

```sh
python -I orchestrate.py tool list
python -I orchestrate.py tool show change-scope@1.0.0
python -I orchestrate.py tool test change-scope@1.0.0
python -I orchestrate.py tool run change-scope@1.0.0 --input scope.json
python -I orchestrate.py tool receipt RECEIPT_ID
```

For `scope.json`, replace the two placeholders below with full Git commit IDs, for example from `git rev-parse HEAD~1` and `git rev-parse HEAD`. The check reads committed changes, including both paths of a rename. A trailing slash selects a directory.

```json
{"base":"FULL_BASE_ID","head":"FULL_HEAD_ID","allowed":["src/export/","docs/export.md"]}
```

A **receipt** records the pinned version, seat, attempt, revision, input digest, outputs, and pass or fail disposition. Copy the receipt ID from the output or open the receipt from the attempt in Live Office. Scheduled receipts bind to the frozen run plan. Repeating identical inputs in the same context gives the same ID. For a standalone check, exit code 0 means the check passed, 2 means it found a failure, and 1 reports an invalid invocation or setup.

To join receipts outside a run review, take the expected seat, tool, attempt, revision, and input digest from the approved work. Use `tool digest --input scope.json` for the digest. Run `tool run evidence-join@1.0.0 --input join.json` with the following shape. The join reads the named receipts from the project and reports missing, unexpected, duplicate, stale, or failing evidence. A reviewer decides whether the change meets the criteria.

```json
{"expected":[{"seat":"local","tool":"change-scope@1.0.0","attempt":"manual","revision":"FULL_HEAD_ID","input_sha256":"EXPECTED_INPUT_DIGEST"}],"received":["SCOPE_RECEIPT_ID"]}
```

This example uses a standalone operator run. For assigned work, use the actual seat and attempt, and give each seat its own session for the same assignment and plan revision.

## Check a committed CSV

`csv-rows@1.0.0` checks that each expected identity occurs exactly once, with no unexpected identities. Choose the project-relative CSV path, an identity column, and the exact expected IDs. Use the [first check specification](../examples/check-only/plan.json) for an inline `input`, or commit the following contents as `checks/member-criteria.json` alongside the CSV.

```json
{"path":"examples/check-only/members.csv","column":"id","expected":["m01","m02","m03"]}
```

In **Plan tasks**, select a **Tool check**, choose the CSV pin, and set **Tool inputs → Use a committed JSON file**. In a JSON specification, set `"tool": "csv-rows@1.0.0"` and `"input_file": "checks/member-criteria.json"` on the job in place of an inline `input`.

During preview, Apollo Cast reads the criteria file from the plan's Git commit and fills in `commit` when the file omits it. The resolved arguments, criteria file and CSV identity are bound to the plan. An explicit `commit` has to match that same Git commit. Inline inputs, standalone checks and native MCP calls take an explicit full commit ID.

## Prepare a reusable check

In **Tool catalog**, enter “List removed CLI options” and choose **Preview**. Inspect the proposed version, contracts, and fixtures. **Prepare candidate** saves it for this project. **Approve this version** checks the fixtures again and registers that exact digest. A failing example should catch a removed option and a passing example should accept an addition.

```sh
python -I orchestrate.py tool propose --instruction "List removed CLI options"
python -I orchestrate.py tool prepare --instruction "List removed CLI options"
python -I orchestrate.py tool candidate CANDIDATE_DIGEST
python -I orchestrate.py tool approve CANDIDATE_DIGEST
python -I orchestrate.py tool run removed-cli-options@1.0.0 --input options.json
```

For example, `{"before":["--format","--quiet"],"after":["--quiet"]}` produces a failed receipt listing `--format`. The instruction first searches registered checks. The shipped “list removed …” recipe compares two supplied lists in memory. Other instructions need a matching check or a separately reviewed recipe. To test your own expectations, pass `--fixtures FILE` to preparation using the fixture array shown in the preview. A version is immutable once approved.

## Run a project-owned Python check

In **Setup → More options → Tool catalog → Register a project Python check**, enter a versioned name such as `verify-export@1.0.0`, a description, the committed script path and one candidate path per line. Choose **Use latest commit** or paste the full reviewed commit. Inspect the four resource limits. Choose **Preview project check**, inspect the script identity and exact definition, then **Register this exact version**. Editing any field clears the pending registration. Registration checks the definition without running the script.

Select the registered version in the task editor for the combined candidate. The selected paths control which files Apollo supplies. Python runs under your account. Review imports and any executable candidate code before trusting the check. The CLI below uses the same registry and digest.

Executing a project-owned Python check requires its approved platform runtime: Windows Job Objects or the trusted macOS/Linux process-group lifecycle. New definitions default to the local runtime; existing approved definitions do not silently migrate. Register a new reviewed version for another runtime. Commit a reviewed Python script in the target project. The script receives the directory containing its selected candidate files as its first argument, runs with that directory as its working directory, and returns exit status 0 on success. Use the standard library and the selected committed files as dependencies. The [CSV export check](../examples/0005-csv-export/checks/export_csv.py) imports the candidate table module, opens its CSV result and verifies both the filtered export and adjacent filtering behavior.

Save the definition below as `export-check.json` in a project with that script at `checks/export_csv.py` and the two application modules shown. Set `commit` to the full commit ID of the reviewed script. Use literal candidate paths or directory paths ending in `/`.

```json
{
  "ref": "export-csv@1.0.0",
  "description": "Check the filtered table and CSV export",
  "commit": "REVIEWED_SCRIPT_COMMIT",
  "script": "checks/export_csv.py",
  "paths": ["table.py", "query.py"],
  "limits": {"timeout_seconds": 10, "output_bytes": 4096, "work_bytes": 65536, "work_entries": 16}
}
```

```sh
python -I orchestrate.py tool prepare-project --definition export-check.json
python -I orchestrate.py tool candidate DEFINITION_DIGEST
python -I orchestrate.py tool approve DEFINITION_DIGEST
python -I orchestrate.py tool show export-csv@1.0.0
```

Preparation and approval pin the script's Git blob, the candidate paths, the runtime, and the limits. `tool test export-csv@1.0.0` validates the pinned definition. To observe behavior locally, save `{"commit":"CANDIDATE_COMMIT"}` in `check-input.json` with a full commit ID, then run `python -I orchestrate.py tool run export-csv@1.0.0 --input check-input.json`. The receipt records the check process's own exit status. The CLI exits with status 2 when the check fails.

To check combined edits, select the pinned version for the check's owning seat or approve the local job grant. Add a catalog job to the execution specification with `candidate` set to `true`, `input` set to `{}`, and `needs` listing every edit job. The scheduler supplies the combined candidate's commit after the edits pass scope and integration checks. A scheduled receipt binds the run, seat, attempt, check definition, exact commit and Git tree. The check's bounded stdout and stderr, exit status and stop reason are stored with that receipt.

Both runtimes use a fresh working directory populated from approved regular UTF-8 Git files. Windows uses `isolated-python-windows@1` (Job Objects); macOS/Linux uses `local-python-posix-group@1` (ordinary group lifecycle, not a security sandbox). Before starting, the runner applies `work_bytes` to the combined size of the reviewed script and selected candidate files. It applies `work_entries` to files and directories, including the script and the candidate and scratch directories. It monitors both limits during execution and stops for an observed overrun. The working-directory check is sampled, so a burst between samples can exceed the limit. The runtime caps captured output and stops the managed job/group at its approved time limit. Deliberately detached POSIX descendants are outside that guarantee. It starts the check with a minimal environment and scratch home. The Python code, including imported candidate modules, runs with the local account's filesystem and network permissions. Use this route for project code you trust to run locally. The ordinary MCP tool grant cannot invoke this recipe.

## Grant a local MCP session

The operator supplies a session file outside the seat's writable area. Use `assignment show ASSIGNMENT_ID` to find the seat and the assignment’s current numeric `revision`. Copy that number into `plan_revision` for this session. The separate `revision` field below identifies the Git revision. The saved seat must allow the pinned tool. Check for `native_tool` in its effective context after overrides. Removing it blocks that grant even if the tool is still pinned. [Session tests](../tests/test_tool_catalog.py) Set the attempt and bind the approved inputs. A scope grant requires `base` and `allowed`. A join grant requires `expected`.

```json
{
  "assignment": "t-EXAMPLE",
  "plan_revision": 2,
  "seat": "worker-2",
  "attempt": "first",
  "revision": "FULL_HEAD_ID",
  "grants": {"change-scope@1.0.0":{"base":"FULL_BASE_ID","allowed":["src/export/","docs/export.md"]}}
}
```

For a local scope check, use `tool run change-scope@1.0.0 --input scope.json --session session.json` with input matching the grant. A compatible MCP client can invoke the same pinned subset over stdio. Configure its command as Python and pass these separate arguments with your own absolute paths.

```json
["-I","/path/to/orchestrate.py","tool","--project","/path/to/project","mcp","--session","/path/to/session.json"]
```

The client can list and call the pinned subset granted to its seat. Saving a newer assignment revision invalidates that session. The API enforces grants on its own calls. Filesystem and shell access granted separately by the harness require separate controls. [MCP stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

## Grant one native Codex check

Select `csv-rows@1.0.0` under **Permitted tools** for a Codex seat. If you customized its context, include **Approved native tool call**. Save the assignment. In the plan editor, open its **Harness response** job and select **Verify one committed CSV through Codex MCP**. Enter the committed CSV path, identity column, and expected IDs. Check the exact commit, file, and input digest in the preview before approving. The optional per-attempt grant allows one completed native call with those arguments.

The JSON specification uses the job's `mcp` object. `FULL_COMMIT_ID` must be the plan's commit. The report's `paths` field supplies its committed report context. The local tool receives the exact CSV listed in the approved call.

```json
{
  "mcp": {
    "tool": "csv-rows@1.0.0",
    "input": {"commit":"FULL_COMMIT_ID","path":"reservations.csv","column":"booking","expected":["b-104","b-105","b-106"]}
  }
}
```

A missing completed call or a failed CSV check fails the job. Review checks the exact file, pin, input, attempt, and event bindings again. [See MCP usage in Live Office](#see-mcp-usage-in-live-office)
