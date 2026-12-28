# Check job readiness and prepare a grant

Open a [saved plan preview](user-guide.md#plan-jobs-in-crew-portrait) and select **Review blocked tasks** when approval is held. In **Task readiness**, each job shows its owner, prerequisites, scope, tool pins, and the runtime settings Apollo Cast could confirm. CLI discovery and local credential checks leave live inference unverified. [Harness routes](harness-qualification.md)

The file count includes direct task inputs, the CSV read by an approved native MCP call and the pinned project check script. Expand each task to inspect the paths and digests. Candidate paths appear separately because a directory can contain multiple files.

For a restricted Claude report, the route requires explicit version opt-in. A selected skill shows its digest and whether it is blocked or awaiting plan approval. Eligibility alone grants no access. The shared text guidance status describes a separate input.

## Read the preview status

| Status | What it means |
| --- | --- |
| **Ready at preview** | The job passed the current checks. Approval, Start and prerequisite receipts still matter. |
| **Checks pending** | Apollo will check a condition at approval or Start. Read the listed check before proceeding. A pending credential check cannot establish live access. |
| **Held** | Read the reason and proposed remedy. Fix the prerequisite or revise the plan before relying on this route. |

For a [direct job](run-engine.md#direct-api-execution), check the endpoint, billing account type, account revision and credential reference. Review the maximum calls per attempt, bytes per request and output tokens per response. These limits do not predict the final bill.

Inspect **Direct local tools** before approving. Compare the names to the [operations for this job](run-engine.md#direct-api-execution). A targeted query uses [selected excerpts](cognitive-foundation.md) and should show **None**. The model cannot request more file content. A changed or unverified tool list calls for a fresh preview.

For a task with saved context, inspect **Owner jobs receiving this context**. A matching seat alone is insufficient. If no job qualifies, review the owner and job type before approving the plan. A job listed here is a proposed recipient. Check delivery history for actual receipt.

## Understand the hold

| If you see… | Next step |
| --- | --- |
| A missing grant for an exact tool | Follow the preview below. Check the affected files and version before granting access. |
| A missing or unsupported agent operation | Inspect [qualified routes](harness-qualification.md). Choose a supported job or connection and preview the changed plan. A grant for a local check cannot enable native access. |
| A waiting prerequisite | Follow the earlier job in [Work dependencies](workflow.md#2-team-and-work). Inspect its receipt or failure before retrying downstream work. |
| Changed context, owner or commit | Review the [current brief](run-engine.md#task-continuity-and-recurring-work), then create a fresh preview. |
| An uncertain previous action | Check [recovery evidence](architecture.md#action-reconciliation). Keep the action on hold if its outcome cannot be established. |

## Resolve a missing job grant

1. Open **Preview scoped grant** on the held catalog job. Review the exact seat, job, registered pin, input digest, Git commit and paths. An unregistered version has to go through the [tool catalog](tools.md) before it can be granted.
2. Select **Approve and apply grant** to record that one scope in the project's `.orchestrate/builder.sqlite3` database. The grant binds to this exact frozen plan.
3. Select **Recheck grant** to confirm there are no pending changes. You can then approve the frozen plan in Live Office. A changed plan requires a fresh preview and approval.

The grant applies to the named deterministic job in this plan. A harness job can depend on the tool job and receive its validated receipt. To make a pin available to the seat for future plans, use **Seat options → Permitted tools**. [Tool catalog](tools.md)

### What changes after a grant

Compare the [held job and its proposed scope](assets/workflow/apollo-cast-job-grant-preview.png) with the [same job after rechecking](assets/workflow/apollo-cast-job-grant-ready.png). The change-scope check is now **Ready at preview**. The CSV job still needs its prerequisite receipt. Neither has permission to start until the plan is approved and started.

*The [Office fixture](../tests/office-browser.mjs) used fictional inputs on Windows with Chromium 159 and source `88019eb`.*

## Use the CLI

Replace `ASSIGNMENT_ID`, `JOB_ID` and `PREVIEW_DIGEST` with the values from the saved assignment, plan and `preparation.digest`. The CLI uses the saved draft by default. Add `--file execution.json` to each invocation to use the same explicit specification instead.

```sh
python -I orchestrate.py plan ASSIGNMENT_ID --prepare-job JOB_ID
python -I orchestrate.py plan ASSIGNMENT_ID --prepare-job JOB_ID --grant grant-tool --apply-grant PREVIEW_DIGEST
python -I orchestrate.py plan ASSIGNMENT_ID --prepare-job JOB_ID
```

The second command records the selected grant. On recheck, `preparation.changes` is empty and `readiness[JOB_ID].ready` is true if the pin, scope and inputs still pass. To approve, use the separate top-level plan `id` with `plan ASSIGNMENT_ID --approve PLAN_DIGEST`. Apollo Cast checks the grant again at dispatch.
