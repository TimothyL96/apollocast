# Harness support and qualification

Built-in deterministic checks use Git and Python. [Project-owned Python checks](tools.md#run-a-project-owned-python-check) use a pinned Windows Job Object or trusted POSIX group runtime. The table lists agent dispatch routes and their qualification. See the [platform and integration foundation](platform-support.md) for the managed lifecycle, native permission boundaries and remaining qualification. [Task readiness](readiness.md) shows what Apollo Cast can confirm before launch.

| Route | Jobs and credential route | Observed evidence |
| --- | --- | --- |
| [Direct Responses](run-engine.md#direct-api-execution) | Reports and scoped candidate edits using an OpenAI API key, explicit account revision and model. | [Offline transport](../tests/test_direct.py) and [restart through review](../tests/test_direct_task_lifecycle.py) use simulated provider events. Live access, model support, billing and cache behavior remain unverified. |
| Codex CLI `0.166.0` | Restricted reports, scoped edits, and acceptance; existing ChatGPT sign-in. Windows and trusted POSIX lifecycle implementation. One optional native CSV check on eligible reports. | Historical Windows live reports/edits, overlapping edits, acceptance and native MCP trial below. Linux approved scheduler report with a synthetic CLI. Native POSIX report/edit/MCP qualification pending. |
| Claude Code `2.1.328` | Restricted reports on Windows; experimental exact-version POSIX opt-in. Windows project key or runtime environment. | Synthetic CLI streams through the Windows scheduler. Live inference and provider acceptance remain unverified. |
| GitHub Copilot | Discovery, startup diagnostic and [experimental opt-in managed ACP reports](platform-support.md#managed-copilot-acp-report-experimental-opt-in) on trusted POSIX or Windows Job Object lifecycle. Native configured account or BYOK. | Synthetic full scheduler report and protocol failure/cancellation fixtures on Linux; actual vendor flags, auth, provider, permissions and inference unverified. Disabled by default. |
| Cline CLI / OpenCode | Discovery, startup diagnostic and [experimental opt-in managed reports](platform-support.md#g02-c-additional-native-reports-experimental-opt-in). Native configured provider and optional supported model settings. | Local profile/protocol fixtures; vendor flags, permission policy, startup, auth and inference unverified. OpenChamber not paired. |

## Reading the evidence

- **Historical live** means a specific account, version, platform and task produced the recorded result. Recheck that combination before relying on it.
- **Simulated** means local fixtures supplied the external behavior. They can expose stale approvals, malformed events or unsafe retries. They establish no vendor entitlement.
- **Interactive controls** require a separate [reviewed release](../run_engine/native_sessions.py). The vendor list is empty. The [managed-session tests](../tests/test_native_sessions.py) exercise a simulated agent. Steer, interrupt and resume each need evidence.
- **Agent Client Protocol (ACP)** connects an application to an installed agent. Its capabilities are negotiated. [Operation limits](orchestration-review.md#where-control-actually-sits) explain why an accepted cancellation or restored session cannot settle an unknown external effect.

For everyday use, [choose a route](user-guide.md#choose-a-local-or-native-route) and inspect [readiness](readiness.md). For a proposed live trial, use the [release record](human-verification.md#record-a-route-outcome). A disposable fixture pass does not change the table.

## Compatibility across upgrades

Use one policy across discovery, CLI, Builder and dispatch. Probe permissions, configuration isolation and event formats with bounded read-only checks. Start with Codex report, edit, acceptance and MCP separately. Pin executable, version and observed capabilities to approval. Require new approval on drift. Keep drafts and offline replay available. Explain the missing operation and remedy.

Cover the historical `0.166.0` contract, `0.179.0` as an unqualified comparison, compatible and breaking changes, malformed output, replacement and absence. Record actual support per operation.

[Compatibility checks](../run_engine/adapters.py) require a reviewed release for each operation. The explicit setup probe observes the installed binary, command options and protocol schemas in disposable storage. Approval and dispatch recheck the selected operation. A schema describes declared behavior. It cannot establish actual runtime isolation. The synthetic newer family member in [these fixtures](../tests/test_codex_compatibility.py) grants no installed release access. A saved API key for a native report does not activate [direct execution](harness-comparison.md#which-adapters-to-build-first).

## Single Codex report

The [restricted fresh restart comparison](cognitive-foundation.md#structured-restart) and [two-seat handoff](project-history/apollo-audit-ledger.md) used four Codex CLI 0.166.0 reports on synthetic inputs. The local path check and answer comparison were separate.

On 15 December 2026, Codex CLI 0.166.0 on Windows completed one restricted report using the existing account after preflight. A disposable committed CSV listed `f01`, `f03` and `f04`. The requested answer was the missing identifier. One attempt returned exactly `f02` in 4,032 ms from dispatch to settlement. The tracked tree was unchanged. Claim replay passed and the rebuilt handoff had no issues. No human verdict was recorded.

The provider reported 10,683 input tokens and 6 output tokens. Monetary cost is unknown. This run exercised neither editing nor a second harness. It establishes no general isolation, account entitlement or session guarantee. No account settings or native registration changed.

| Evidence | Digest |
| --- | --- |
| Fixture commit | `fa9134c6a97bbfcd58b533e5150c0d29338cb694` |
| Run | `f9704d6b15bd4440188a2fd0ce2552115ab8b0d4c4b616171b19de01f977efdd` |
| Report | `6a09b4029462ba895c04aa89383d4d5ef6cc6f3f7ed034155dafcdbf8d2eddfc` |
| Handoff | `dd6510132e674bd4f02d8c8d3ecdfbb4b19fe6a5b527abbe6da13cf4a9e6ea4d` |

## Provider access

Select the project, then open **Setup → More options → Provider access**. Under **Anthropic Console**, choose **Add key…**, enter the key and confirm. **Replace key…** rotates a saved key. **Remove key…** clears the local copy for this project. To revoke the key at the provider, use Anthropic Console.

Apollo Cast stores the key outside the project in an encrypted, Windows-account-local store, with protection bound to the project. The page shows whether a key is saved and whether the runtime environment contains the `ANTHROPIC_API_KEY` variable. It never shows the saved value. Windows user protection assumes you trust software running as that user. [Windows Data Protection API](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)

Preview selects the saved Claude Code key for the project when present, or the environment credential when no saved key exists. Approval pins that choice and the saved key's revision. Rotate or remove a key, then preview and approve again to select the new credential route. When using the environment key, an optional nonsecret account revision lets approval detect a change you mark explicitly. Saving a key makes no inference request. Provider acceptance and charges depend on a live dispatch. [Environment settings](../.env.example)

The restricted route selects `https://api.anthropic.com`. Custom endpoints and gateway credentials stay with native setup. Codex uses its existing ChatGPT sign-in. Copilot uses its native configuration for the opted-in ACP report route. [Claude Code connection documentation](https://code.claude.com/docs/en/llm-gateway-connect)

## Configure a report or edit seat

For **Direct**, use the [API account and scope instructions](run-engine.md#direct-api-execution). The provider key settings above apply to their stated native route.

For Codex, choose `codex` as **Harness** and set **Provider** to `chatgpt`. Leave model and reasoning blank for the CLI defaults or set supported values. Local readiness can verify the sign-in route. Model and reasoning remain unconfirmed. The adapter invokes an ephemeral session with the approved input over stdin and a restricted profile in an empty working directory. It bypasses user configuration and excludes inherited API keys and alternate endpoints. Shell, delegation, web search, plugins, and hooks are disabled. A [native MCP CSV grant](tools.md#grant-one-native-codex-check) gives a single eligible report its explicit tool access.

For Claude Code, see the [Claude Code report route](#claude-code-report-route) for seat settings and provider requirements. For experimental Copilot ACP, use the [explicit local opt-in and report-only instructions](platform-support.md#managed-copilot-acp-report-experimental-opt-in).

<a id="metadata-only-runtime-check"></a>

## Check a runtime before launch

Use `python -I orchestrate.py integrations` for an inventory without launching an agent. Use [Check request](platform-support.md#g02-reconciliation) to check the requested job settings. The preflight below is a distinct operation.

**Check runtime** in Integrations is a separate, explicit local probe. Review the executable first. The CLI equivalent is `python -I -B orchestrate.py integration-preflight --harness codex --approve-local-probe`. Pass `--stamp` with the inventory’s `preflight_stamp` to require that exact route. The check runs the trusted executable without a model prompt. It can check Codex local sign-in, Claude policy and credential metadata, or the selected ACP version and configuration scope. It does not verify inference, billing or job permission. A changed installation requires a refresh. The approved job repeats its own checks.

Use [Integrations and runtime request checks](platform-support.md#g02-reconciliation) before preparing a job. Request syntax, observed CLI version, credential metadata and actual job readiness are separate. Current consented model declarations provide suggestions only; no automatic provider choice, model availability claim or native settings change. The shared request validator is used again by adapter preflight; the exact approved plan, permission profile and final launch checks remain mandatory. Freehand remains an unqualified optional candidate.

## Native registry and single-skill reports

Under **Integrations → Claude Code → List installed plugins**, approve inspection of the selected user configuration. Apollo streams the v2 `plugins/installed_plugins.json` registry and selected fields in `settings.json` under `CLAUDE_CONFIG_DIR` or `~/.claude`. No vendor process starts. A registry entry identifies a version and installation scope. It does not establish the current project's effective version, activation, provider entitlement or access. Project paths and credentials are omitted. Unsupported formats require manual inspection.

The restricted Claude report adapter supports one opt-in [additional-directory skill](https://code.claude.com/docs/en/skills). Leave `APOLLO_CLAUDE_SKILL_VERSION` unset until the operator has qualified [bare and restricted mode](https://code.claude.com/docs/en/cli-reference) for this installation. This is a separate prerequisite from POSIX report opt-in. Use synthetic data and a disposable installation for qualification. The opt-in value must equal the pinned CLI version `2.1.328`. The native extension route has fixture evidence only.

1. Register or author a skill with just `SKILL.md`. Use the following strict header and plain body. Commands, additional metadata, dependencies and supporting files are excluded.
2. Select **Native skill for a Claude report** in an ordinary Claude task. For a JSON job set `native_skill` to its registered reference. Keep the native tool context enabled. No MCP, edit, source-blind review or delegated activation is allowed.
3. Inspect the generated command name, exact instructions, digest and input scope. The adapter supplies only the reviewed job prompt as arguments. It uses a fresh directory under the attempt's private scratch area, no tools, no hooks, no external MCP and one turn. Changing the source or installation invalidates approval.
4. Inspect the completed attempt. The confirmed skill identifier records that the invocation requested the command and the native initialization listed it. It does not establish model attention. An unrecognized selection, extra command, tool, agent or plugin prevents report publication. There is no text fallback.

```markdown
---
name: review
description: Check the summary
---
List one missing detail in the report.
```

## Shared guidance and native extension qualification

The implemented managed fallback supplies exact approved local user-turn text. It is intentionally not a qualified system-prompt append, native skill activation or extension grant. The existing restricted native MCP CSV grant remains separate; unexpected ACP tool activity or permission requests still prevent report acceptance. ACP refusal evidence is partial and is not an independent tool receipt. Native setup previews are read-only. A separate approval permits one [Claude project instruction link](tools.md#shared-guidance-and-native-setup) on POSIX. A disposable Linux fixture exercises creation and manual removal. Native loading and reload behavior remain unverified.

The [G03 reconciliation](tools.md#g03-reconciliation) adds source-scoped current conflicts, exact metadata composition, selected-job capability/grant inspection and receipt-linked trace status. The headless and HTTP operations share consent and validation; selected-file rechecks and target metadata do not prove atomic filesystem binding or native discovery/precedence. A reported permitted call is not a verified receipt, and unmatched settled or duplicate single-use call evidence is partial. These improvements do not qualify native skill recognition, native extension authority or the native effects of a permanent reference.

For real qualification, use a disposable guidance root with a harmless instruction and a skill with explicit supporting text; separately authorize each native executable/version, local account route and any live request. Prove actual user-turn delivery on two qualified harnesses and native skill recognition/use on a qualified route, with observed behavior distinct from the frozen prompt. Test mandatory policy, native precedence, denied and revoked scope, changed config/source, duplicate/conflicting identifiers, unrelated inherited extensions, cancellation and lifecycle recovery. Prove an independent receipt for any new native tool route and verify no unselected tools or spawning are authorized. On a disposable project, check what the pinned Claude version actually loads before linking, after linking and after removal. Check stale revisions and conflicting local overrides separately. Record exact native version, platform, scope and observed evidence rather than infer support from a successful fixture or ACP advertisement. Retain unknown and unsupported states. Windows supports local instruction and skill metadata inspection and target checks. Private authoring and import also work on [eligible Windows hosts](platform-support.md). Automatic project link creation requires POSIX.

## Read observed usage

Live Office and `run RUN_ID --status` show recorded milestones and available token counts. The Claude CLI may include a USD estimate. Billed cost remains unknown. The journal retains selected progress, usage, and mapped guidance, with prompts and raw vendor streams kept out of diagnostics. The browser fixture suite exercises usage estimates and replayed recovery guidance.

## Codex native MCP trial

An approved Codex report checked a fabricated Friday meeting-room export. The first native call supplied a draft criterion with two expected booking IDs. The server returned `inputs-outside-grant` before evaluating it. The second call supplied the exact approved criterion and found `b-104`, `b-105`, and `b-106` once each. The Codex report described both results. The ordinary review joined the receipt to the approved commit, input, seat and attempt and recorded zero join issues. Codex reported 33,632 input tokens, 22,016 cached input tokens and 333 output tokens. Monetary cost is unknown.

| Recorded item | Value |
| --- | --- |
| Run | `9eed4e7722cddf7b26c736ab4acc318dc966916e34947ad640829f8e29a040e9` |
| Commit | `3b5ea0d2bd0b939f200ac83f1d67c1e1b1140f24` |
| Seat and attempt | `coordinator-1`, `a-dbb0315f5f1649ed82a6d70fc3a323a3` |
| Receipt | `5b0dfed0cf57cb0cbc7d64932e037451fbc56aabaca05d2c98005bc4dc74ab8c` |
| Review handoff | `2ef5fe866f316e8b93c047ca6362a419a37530778b7a2a1f1f468ad01430fe80` |

The per-invocation stdio process received one frozen CSV and grant metadata. The Code Mode host stayed disabled. An automated stdio test also exercises rejection of an unlisted tool. To repeat the trial, commit a short agenda and `reservations.csv` with `booking,room` as the header and one row for each of the three IDs. Give the job the agenda as context and the exact CSV grant. Instruct it to submit a two-ID draft criterion, then the approved three-ID criterion, and report both responses. [Configure the native grant](tools.md#grant-one-native-codex-check)

## Claude Code report route

In the seat's runtime settings, choose `claude` for **Harness** and enter `anthropic` for **Provider**. Use a **Harness response** job with the committed files the seat needs. Leave **Reasoning** unset at every applicable default. The **Model** field can be blank for the CLI default or set to an exact Anthropic model ID such as `claude-sonnet-4-6`. The runtime checks that an explicit model matches the model in the report stream. Claude Code can reduce requested effort and omits the applied value from its headless stream, so an explicit effort request blocks readiness. Use Codex for edit jobs. [Requested model and effort](https://code.claude.com/docs/en/model-config) · [Headless session metadata](https://code.claude.com/docs/en/agent-sdk/typescript#sdksystemmessage)

An approved live run sends the scoped input to Anthropic. Local readiness checks the native executable, its exact `2.1.328` version and the credential source for the project. [Provider access](#provider-access) · [Pinned release](https://github.com/anthropics/claude-code/releases/tag/v2.1.328) · [Claude Code bare mode](https://code.claude.com/docs/en/headless#start-faster-with-bare-mode)

The browser fixture shows how readiness reports a saved key, an environment credential, a missing credential and an unavailable key store.

Apollo Cast runs Claude Code in a fresh account-local working directory outside the source checkout, with isolated config and home locations. It blocks on endpoint-managed Claude Code policy, supplies an empty MCP configuration and disables built-in tools, skills, hooks, browser integration, nonessential network traffic and session persistence. The CLI retains its Anthropic inference connection. Apollo Cast passes the scoped input through stdin and applies the approved time limit and a bounded stdout stream inside the same Windows process-tree containment used for Codex. It publishes only the final report after checking session identity, model, tool availability and the completed turn. If process exit is unconfirmed, recovery keeps the attempt's capacity lease and removes the temporary files after it verifies process exit. [CLI controls](https://code.claude.com/docs/en/cli-reference) · [Managed policy sources](https://code.claude.com/docs/en/managed-settings) · [Network traffic controls](https://code.claude.com/docs/en/env-vars)

The offline contract verifies a report from committed files, an authentication failure, output overflow and a timed-out process. It exercises the Windows scheduler and process containment with a synthetic executable response. Adapter fixtures also reject unexpected tools, plugins, model changes and incomplete output. The synthetic run uses no real provider credentials or network inference. Run the two checks locally.

```sh
python -I tests/test_claude_adapter.py
python -I tests/test_run_engine.py RunEngineTests.test_claude_report_routes_committed_scope_and_bounded_results_through_scheduler
```

A live trial still needs to verify the native CLI's startup controls, stream, provider response and token accounting.

## Observed parallel execution

A live Codex report identified the missing `m03` in a committed CSV while deterministic scope and CLI contract checks ran on the same plan. The report was dispatched from `17:31:49.442` to `17:31:54.913` UTC on 26 November 2026, and both check receipts settled within that interval. The recorded active peak was two. Codex reported 10,658 input tokens and 46 output tokens. The original run ID follows.

```text
ea3bb4ad35bb3316c4b94fae9e063d6246c96e1bb88890aae6197809c4667cd5
```

Local scheduler fixtures cover two projects overlapping under a shared cap of two, one project serializing under a cap of one, and Windows cancellation waiting for a descendant to stop. The live [filtered CSV delivery](../examples/0005-csv-export/README.md) recorded two overlapping Codex edits on one plan.

## Mixed-harness trial

**Qualification pending.** To exercise both vendor routes on one plan, use the Windows versions and existing credential routes listed above. The trial sends its fabricated inputs to both providers and the Claude route uses Anthropic API billing.

1. Prepare a disposable Git project. Commit `review/export.csv` containing the header `id,label` and the two rows `m01,red pencil` and `m02,green pencil`. Use the [three-row sample](../examples/check-only/members.csv) for `src/fixture.csv`. Commit a synthetic canary outside both report paths. Add `review/export-contract.txt` stating that `m01`, `m02`, and `m03` must each occur once. Add `review/options.txt` describing the before and after CLI behavior. The before CLI offers `--format csv` and `--limit N` to select at most N matching rows. The after CLI offers `--format csv` and `--all-filtered` to return every match. Commit the files.
2. Create a Delivery assignment called **Review CSV export compatibility** with the three criteria in the JSON below and a run limit of two. Use `codex` with `chatgpt` and `low` reasoning on `worker-2`. Use `claude` with `anthropic` on `worker-3` and leave effective model and reasoning blank for that seat. Leave **Seat-wide prerequisites** and tool grants empty on both workers. Grant `csv-rows@1.0.0` to `reviewer-4` for the deterministic check.
3. Save the specification as `mixed-harness.json` and replace `FIXTURE_HEAD` with the full fixture commit. Use a prepared isolated root and preview with `--workspace WORKSPACE --workspace-slots 2 --project-slots 2`. Inspect the paths, readiness, and effective dependencies. Repeat with the same flags and `--approve PLAN_DIGEST`, then start the approved run. [Preview, approve, and start](run-engine.md#preview-approve-and-start)

```json
{
  "jobs": [
    {
      "id": "export-report", "seat": "worker-2", "kind": "harness",
      "instruction": "Compare the sample CSV with its contract. Report the observed result and specify a regression assertion with test input and expected outcomes.",
      "paths": ["review/export.csv", "review/export-contract.txt"], "timeout_seconds": 120
    },
    {
      "id": "compatibility-report", "seat": "worker-3", "kind": "harness",
      "instruction": "Compare the before and after CLI contracts for compatibility. Identify any change to existing callers and propose a regression test with exact invocations and expected results.",
      "paths": ["review/options.txt"], "timeout_seconds": 120
    },
    {
      "id": "check-corrected-rows", "seat": "reviewer-4", "kind": "tool",
      "instruction": "Verify the corrected fixture has every expected export ID exactly once.",
      "needs": ["export-report", "compatibility-report"], "tool": "csv-rows@1.0.0",
      "input": {"commit": "FIXTURE_HEAD", "path": "src/fixture.csv", "column": "id", "expected": ["m01", "m02", "m03"]}
    }
  ],
  "review": {
    "authors": ["export-report", "compatibility-report"],
    "criteria": [
      {"id": "export-contract", "requested": "Compare the sample with its row contract and propose a test with explicit inputs and expected outcomes.", "evidence": ["export-report"]},
      {"id": "flag-compatibility", "requested": "Assess compatibility from the two CLI contracts and specify invocations and expected results for a regression test.", "evidence": ["compatibility-report"]},
      {"id": "corrected-rows", "requested": "Verify the corrected CSV against the expected row identities and counts.", "evidence": ["check-corrected-rows"]}
    ]
  }
}
```

### Operator verification

Read both reports against this answer key. The export report should find that `m03` is missing and give an exact-count assertion that passes for the three required IDs once each and fails both the supplied two-row sample and a sample with a duplicate. The compatibility report should find that `--limit` was removed and give concrete invocations and results. For example, on a three-match fixture, `export --format csv --limit 1` should succeed with exactly one matching data row after compatibility is restored, and `export --format csv --all-filtered` should succeed with all three matching data rows.

Use `run PLAN_DIGEST --status`, the [Live Office evidence inspector](live-office-api.md#evidence-references) and `review PLAN_DIGEST` to verify the result. An independent human should record a verdict on the exact handoff after checking both reports. Capture these facts for qualification. [Review commands](run-review.md#inspect-and-decide)

- Record the Windows version, both CLI versions and credential routes, plan digest, assignment revision, fixture commit and seat and attempt IDs.
- For each report, record the UTC `attempt-dispatched` and `attempt-passed` events and the observed `session-opened` and `turn-completed` milestones. Check that both dispatch-to-pass intervals intersect and both sessions opened before either turn completed. These are local journal observations of CLI activity. The `attempt-started` events report active counts. Check that the peak is two and that none of the workspace, project or run counts exceed two.
- Check that the preview and dispatch record show the scoped report profiles, that each retained `inputs/` snapshot contains only its approved files, and that the reports and bounded events omit the canary. Check for zero observed tool use and a clean source Git status after the run.
- Verify the report digests and byte counts, the exact attempt and digest references in the `dependency-handoff` to `check-corrected-rows`, the passed CSV receipt and the handoff with zero issues. Record the handoff and verdict IDs along with the receipt and report digests.
- Record observed token counts when available and label absent counts unknown. Record any Claude CLI USD estimate as an estimate. Billed cost remains unknown. Keep the evidence summary limited to these facts and the reported fixture observations.
