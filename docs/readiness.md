# Check job readiness and prepare a grant

Open a [saved plan preview](user-guide.md#plan-jobs-in-crew-portrait) and select **Review blocked tasks** when approval is held. In **Task readiness**, each job shows its owner, prerequisites, scope, tool pins, and the runtime settings Apollo Cast could confirm. CLI discovery and local credential checks leave live inference unverified. [Harness routes](harness-qualification.md)

The file count includes direct task inputs, the CSV read by an approved native MCP call and the pinned project check script. Expand each task to inspect the paths and digests. Candidate paths appear separately because a directory can contain multiple files.

For a restricted Claude report, the route requires explicit version opt-in. A selected skill shows its digest and whether it is blocked or awaiting plan approval. Eligibility alone grants no access. The shared text guidance status describes a separate input.

## Resolve a missing job grant

1. Open **Preview scoped grant** on the held catalog job. Review the exact seat, job, registered pin, input digest, Git commit and paths. An unregistered version has to go through the [tool catalog](tools.md) before it can be granted.
2. Select **Approve and apply grant** to record that one scope in the project's `.orchestrate/builder.sqlite3` database. The grant binds to this exact frozen plan.
3. Select **Recheck grant** to confirm there are no pending changes. You can then approve the frozen plan in Live Office. A changed plan requires a fresh preview and approval.

The grant applies to the named deterministic job in this plan. A harness job can depend on the tool job and receive its validated receipt. To make a pin available to the seat for future plans, use **Seat options → Permitted tools**. [Tool catalog](tools.md)

## Use the CLI

Replace `ASSIGNMENT_ID`, `JOB_ID` and `PREVIEW_DIGEST` with the values from the saved assignment, plan and `preparation.digest`. The CLI uses the saved draft by default. Add `--file execution.json` to each invocation to use the same explicit specification instead.

```sh
python -I orchestrate.py plan ASSIGNMENT_ID --prepare-job JOB_ID
python -I orchestrate.py plan ASSIGNMENT_ID --prepare-job JOB_ID --grant grant-tool --apply-grant PREVIEW_DIGEST
python -I orchestrate.py plan ASSIGNMENT_ID --prepare-job JOB_ID
```

The second command records the selected grant. On recheck, `preparation.changes` is empty and `readiness[JOB_ID].ready` is true if the pin, scope and inputs still pass. To approve, use the separate top-level plan `id` with `plan ASSIGNMENT_ID --approve PLAN_DIGEST`. Apollo Cast checks the grant again at dispatch.
