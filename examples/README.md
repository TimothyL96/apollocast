# Apollo Cast examples

Choose a path by what you want to learn.

| Exercise | What it proves | Access |
| --- | --- | --- |
| [First check](#run-your-first-check) or [command line](#run-the-first-check-headlessly) | You can preview, approve and start work, then recover a receipt. | Local Git and Python |
| [Correction and restart](#follow-a-correction-through-a-restart) | A changed instruction and a question survive a restart and close separately. | Local test with a simulated model |
| [Small team](#investigate-with-a-small-team) | A reviewer receives selected findings after two reports. | Qualified report route for new work, or a synthetic exercise |
| [Reviewed delivery](#deliver-a-small-reviewed-patch) | A recorded patch reproduces the intended Git tree. | Local reproduction, separate authorization for a new live run |

Run commands from the Apollo Cast checkout. Replace uppercase arguments with the values from your own output. For operating system requirements see [platform support](../docs/platform-support.md).

## Run your first check

Follow the [quick start](../README.md#quick-start) through workspace preparation and open the UI in the Apollo Cast checkout. Git and Python are sufficient; no native harness, sign-in, API key or paid call is needed. The example checks the three member IDs in the committed [sample CSV](check-only/members.csv).

1. Select this checkout in **Setup**. If an assignment is open, choose **New goal**. Select **Try a sample**.
2. Review **Done when** and the local CSV result. Expand **members.csv · 3 expected IDs · Edit** to see the path, column and IDs. Keep **Checks only** and select **Plan tasks**.
3. In **Team & work**, open **Task settings** to inspect `check-1`. Use **Preview plan**, then **Review plan in Live Office**. The frozen plan names the current commit and CSV inputs. Preview and approval do not execute the check.
4. Approve the exact plan. The run should be **Approved** with no attempts yet. Choose **Start** and confirm the separate execution action.
5. Expect **Completed**, a passed check, and one attempt. Expand **Recent activity** and open the receipt. The observed IDs are `m01`, `m02`, `m03`, and the missing, unexpected and duplicate lists are empty. Switch to **Work dependencies** or **Run trace** and inspect the recorded attempt; replay does not rerun it.

If the sample path is missing, check that the selected project is the Apollo checkout with the example committed at HEAD. If the plan changes, preview and approve it again. A failed check is a real outcome, not an approval failure; inspect its receipt before changing the inputs. See [the concepts and guided journey](../docs/user-guide.md#guided-goal-and-work-journey). The [browser fixture](../tests/builder-browser.mjs) checks the recorded IDs.

## Run the first check headlessly

Run these commands in the prepared Apollo checkout. The [CLI specification](check-only/plan.json) uses `check-members` for the same CSV criterion. Substitute `python3` or `py -3` where appropriate. If using a separate specification file, store it outside tracked source.

```sh
git rev-parse HEAD
python -I orchestrate.py assignment create --profile "Checks only" --title "Check the member export" --criteria "The CSV contains m01, m02, and m03 exactly once each."
```

Copy the full commit printed by Git and the `id` from the assignment response. Save a copy of [check-only/plan.json](check-only/plan.json) as `first-check.json` (for example, in the prepared, ignored `.orchestrate` directory). Replace `FULL_COMMIT_ID` in your copy with that commit; use its path in the commands below. In these commands, `ASSIGNMENT_ID` is the saved assignment ID and `PLAN_DIGEST` is the top-level `id` returned by the preview.

```sh
python -I orchestrate.py plan ASSIGNMENT_ID --file .orchestrate/first-check.json
```

Compare the preview with the committed file, criterion, tool version and permitted paths. If they match your intent, approve the exact digest and check that the job still has no attempts.

```sh
python -I orchestrate.py plan ASSIGNMENT_ID --file .orchestrate/first-check.json --approve PLAN_DIGEST
python -I orchestrate.py run PLAN_DIGEST --status
```

Start the approved run and inspect the result.

```sh
python -I orchestrate.py run PLAN_DIGEST
python -I orchestrate.py run PLAN_DIGEST --status
```

Expect `completed` and a passed `check-members` job. Copy `result.receipt.id` from the attempt.

```sh
python -I orchestrate.py tool receipt RECEIPT_ID
```

The receipt lists all three observed IDs and empty missing, unexpected, and duplicate lists. In the browser, open **Live Office**, select **Check the member export**, and inspect its receipt. The automated [baseline example test](../tests/test_baseline_journey.py) exercises these CLI operations, pre-approval refusal, stale digest rejection, a repeat invocation without a second attempt, and the recorded patch example in disposable projects. [CSV check inputs](../docs/tools.md#check-a-committed-csv) · [Follow a run](../docs/live-office.md)

## Follow a correction through a restart

A developer changes a proposed retry limit from three to two and asks why three is no longer correct. The committed file still says one. **The proposal, the approved candidate and the working file have three different meanings.**

Reproduce this case in a disposable project without an account. The runner prints the test outcome. The [fixture and assertions](../tests/test_direct_task_lifecycle.py) contain the event sequence.

```sh
python -I -B tests/verify.py --pattern test_direct_task_lifecycle.py
```

1. The fixture saves one message with a work request and a question. It selects a planning note proposing three attempts and a constraint to preserve the public interface.
2. A separate CLI process restarts the task. The old note is forgotten. The stale plan cannot start, and the fresh plan contains the surviving note and both parts of the correction.
3. A simulated model proposes invalid syntax, observes the failure and repairs the candidate. A separate project check reads the resulting bytes. The original working file still says `limit = 1`.
4. The fixture rejects self-review. After a separate review decision, linking the passed check marks the work `verified`. Publishing a reply marks the question `answered`. The reply explains that the new instruction superseded the proposed three.
5. A queued follow-up leaves the approved export available. A new correction to the limit invalidates that export.

This exercises real local scheduling, evidence and review with simulated model events and a scripted verdict. It cannot tell you whether a particular live model would make the repair. [Try the controls](../docs/workflow.md#follow-ups-and-blockers) · [Read an owner brief](../docs/run-engine.md#task-continuity-and-recurring-work)

## Investigate with a small team

For the export example, assign one agent to trace how rows enter the filter and a second to inspect the expected IDs in the fixture. Give each the relevant committed paths. Ask the reviewer to cite the first missing ID and the filter condition responsible, or say which evidence is missing. In **Work dependencies**, make the review task wait for both reports and explicitly select the two outputs. [Compare the team and task views](../docs/workflow.md#2-team-and-work).

Use a committed, non-sensitive fixture and a genuinely qualified report route (see [native qualification](../docs/harness-qualification.md)). Create a **Recommended** or **Custom** report goal, such as "Explain why the release export omits published entries." Use the Delivery profile, choose a qualified runtime on each participating seat, and explicitly add two report jobs with distinct source paths and instructions. A reviewer can depend on both jobs and receive only their selected outputs. A reporting parent is not itself a task dependency or proof of independent isolation. Save, preview the exact inputs, approve, then Start.

Expect two report attempts and the dependent reviewer only after its required jobs settle successfully. Inspect the individual findings, recorded handoffs and any refusal or unavailable runtime state in Live Office. For a deterministic demonstration of selected handoff and withheld content, run the [targeted handoff fixture](../tests/test_foundation_followup.py) from the checkout.

```sh
python -I -B tests/verify.py --pattern test_foundation_followup.py
```

The fixture uses a synthetic harness, not a live inference or proof of complete native isolation. Directed static request/reply, approved request slots and deferred managed requests are implemented within their graph, scope and admission contracts; arbitrary live peer messages and general dynamic job admission remain open. See [typed collective execution](../docs/collective-execution.md#g08-continuation).

## Deliver a small reviewed patch

In **Tool catalog**, [register the reviewed project check](../docs/tools.md#run-a-project-owned-python-check) at the chosen commit. In **Plan tasks**, give the author one scoped edit and bind the registered check to the combined candidate. Choose a separate reviewer. Compare the changed paths with the approved scope, open the receipt and inspect the candidate diff before accepting. If the check fails, request changes and review the successor using its own evidence.

Start with the [release-notes trial](0006-release-notes/README.md#verify-the-recorded-export). Recreate its committed fixture, verify the existing reviewed patch against that exact base with `patch-check`, then independently apply it and execute the included check. This is a no-paid reproduction of a historical export, not a new native review. The baseline example test automates the same steps, including refusal after the base changes.

To create a new reviewed patch, use a qualified edit route, exact writable destinations, a pinned independent candidate check and a review checkpoint. In Live Office inspect the candidate and observations, return deficient work when necessary, and approve the exact handoff before export. [Review and amendment](../docs/run-review.md) explains the approval boundary. A completed edit does not by itself authorize export or applying the patch to your project.

## Recorded delivery trials

Both live trials used disposable Windows projects and Codex CLI with ChatGPT sign-in. Human review decisions apply to the fixtures. [Harness support and observed usage](../docs/harness-qualification.md)

| Trial | What to inspect |
| --- | --- |
| [Filtered CSV delivery](0005-csv-export/README.md) | Concurrent signed-in Codex edits, independent execution of the candidate, restricted acceptance, and a verified patch. A separate synthetic harness fixture shows targeted rework carrying forward a verified edit. |
| [Release notes delivery](0006-release-notes/README.md) | Issue intake, live edits, two selective amendments, replay, and byte-identical browser and CLI exports. A committed baseline and recorded patch reproduce the approved Git tree. |

A tool-only archive-restore trial used a local issue, scope and actual `--help` checks, and two independent reviewer observations. A fixture barrier showed two jobs overlapping. Selective retry retained three unaffected attempts, and the approved summary omitted criterion prose and reviewer labels. [Issue and export workflow](../docs/issue-intake.md)

Recorded archive-restore run

```text
70166e0c888fdc636aaaa67bcbfa75c591024eb5df7799b05fb3724215df6ee1
```

Use the [example crew profile](../docs/personas.md) if you want a reusable cast with optional role instructions.
