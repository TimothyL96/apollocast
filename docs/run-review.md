# Review a run

[Inspect the result](#inspect-and-decide) · [Check the combined change](#review-a-combined-source-change) · [Amend approved inputs](#amend-a-reviewed-candidate) · [Export](issue-intake.md#export-an-approved-handoff)

## Inspect and decide

**Completed** describes execution. **Changes requested** means the reviewer still needs a revision. Read the latest decision before rerunning anything.

Add a review checkpoint when you plan work. It binds saved acceptance criteria to evidence jobs and identifies the authored candidate. A reviewer seat can collect observations. A human reviewer records the final decision against the verified handoff and its exact digest.

1. In Live Office, choose **Open review handoff**. Inspect any verification issues and the candidate files or combined patch. Expand **Evidence** to check each criterion. Open a receipt to inspect the exact check version and inputs. A `passed` criterion has passing tool evidence. A `reported` criterion has a verified report for the reviewer to assess.
2. Enter your name and decision note. Choose **Accept this candidate** when the evidence supports it. Use **Request changes** to describe a problem and optionally return specific jobs.
3. If jobs were returned, use **Retry returned jobs** to run the same approved inputs. If their instructions, paths, or other approved inputs need to change, [amend the reviewed candidate](#amend-a-reviewed-candidate).

**Check the original request as well as the diff.** If the owner promised an explanation, open **Requests and answers**. An accepted candidate may still leave a question open. [Link the reviewed check](run-engine.md#tasks-and-project-agents) to the relevant work and record the response separately. A new correction can make the earlier handoff ineligible for export. [Reproduce the difference between a correction and a queued request](../examples/README.md#follow-a-correction-through-a-restart).

The CLI uses the same handoff. Read the current `handoff_id` before recording a verdict.

```sh
python -I orchestrate.py review RUN_ID --project PROJECT
python -I orchestrate.py review RUN_ID --project PROJECT --verify received-handoff.json
python -I orchestrate.py review RUN_ID --project PROJECT --verdict approved --handoff HANDOFF_ID --by REVIEWER_NAME --note "Verified the candidate and its checks."
python -I orchestrate.py review RUN_ID --project PROJECT --verdict changes-requested --handoff HANDOFF_ID --by REVIEWER_NAME --note "The export omits an approved row." --return-job check-export
```

The reviewer name is a local declaration checked against the author seats. Repeating an identical verdict records one event. After the scheduler admits a retry, the previous decision remains in history and the requeued work needs fresh evidence. A pending or failed launch preserves the current handoff. Approval requires successful verified evidence for the current candidate. [Export an approved summary or patch](issue-intake.md#export-an-approved-handoff)

For [a task with follow-ups](user-guide.md#follow-up-during-a-run), review uses the current owner, the approved order of instructions and any unconfirmed external effects. **Queue next** leaves the current review in place. A new correction in **Steer** holds approval and export. Reopen the handoff and [amend the plan](#amend-a-reviewed-candidate) or choose a fresh plan after an owner change. Recording an answer or linking an independently checked result can close a request without invalidating its evidence. Historical receipts remain available subject to retention.

## Review a combined source change

Assign each edit to one seat and approve its literal replacement or new-file paths. Apollo Cast runs
`change-scope@1.0.0` on each resulting patch against the approved base, then integrates the current
successful attempts in job ID order. File ownership overlaps, file and directory conflicts, and
case or Unicode aliases stop integration. The combined patch must reproduce the expected blobs,
modes and Git tree and pass another scope check. The scheduler seals the result using a disposable
Git index.

[Register a reviewed project check](tools.md#run-a-project-owned-python-check), then plan it on an independent seat using `"candidate": true`, `"input": {}`, and dependencies on every edit job. Name every edit job in the review checkpoint's `authors` and bind each criterion to at least one independent candidate check. A check runs on selected files from the exact combined tree. Its receipt includes the check version, approved limits, exit status, and candidate identity.

For source-blind acceptance, give a Codex reviewer seat a **Harness response** job and select **Source-blind acceptance reviewer**. Specify the exact numeric or boolean fields to take from each candidate check. The editor adds those checks as job prerequisites. This JSON job receives four observations from `check-csv`.

```json
{
  "id": "observe-csv",
  "seat": "reviewer-4",
  "kind": "harness",
  "instruction": "Assess visible and downloaded row counts, exact filtering and adjacent behavior.",
  "needs": ["check-csv"],
  "acceptance": {"check-csv": ["view_count", "export_count", "filtered", "adjacent"]}
}
```

The approval preview shows the fixed reviewer instructions and the exact fields by check. Use only the listed candidate-check jobs as prerequisites. The source-blind prompt contains the approved assignment title and acceptance criteria, the job instruction, and the selected numeric or boolean fields with their evidence references. Reusable role instructions, assignment notes, written seat scope, source files, patch contents, and full receipts are withheld. Keep the assignment brief and acceptance job instruction free of any source text you want to withhold.

The route starts in an empty directory outside the project with a restricted Codex runtime profile and disabled tools. Apollo Cast verifies a complete tool-free turn and a matching final response, then ties the proof to the report, attempt and candidate tree. A human inspects the patch and evidence join before recording the verdict.

Set the seat's context to source-blind acceptance to require this boundary every time the seat runs. The [Example crew profile](personas.md) uses it for Talia. Use a separate seat for a source review or a deterministic check on the candidate. You can change the team in a draft and preview a new plan before approving different access.

[Filtered CSV delivery trial and observed receipts](../examples/0005-csv-export/README.md)

## Amend a reviewed candidate

Save the revised execution specification in Crew Portrait or supply a JSON file. In Live Office,
open the predecessor's review handoff and choose **Amend reviewed candidate**. Preview the
before-and-after instructions, approved paths and tool inputs along with prior evidence, criteria
and open findings before choosing **Approve and create successor**.
Start the approved successor from its own run. The CLI follows the same sequence.

```text
python -I orchestrate.py review RUN_ID --project PROJECT
python -I orchestrate.py amend RUN_ID --project PROJECT --handoff HANDOFF_ID --file revised.json
python -I orchestrate.py amend RUN_ID --project PROJECT --handoff HANDOFF_ID --file revised.json --apply PREVIEW_DIGEST
python -I orchestrate.py run SUCCESSOR_ID --project PROJECT
python -I orchestrate.py review SUCCESSOR_ID --project PROJECT
python -I orchestrate.py review SUCCESSOR_ID --project PROJECT --verdict approved --handoff NEW_HANDOFF_ID --by REVIEWER_NAME --note "Checked the revised download." --dispose-finding FINDING_ID "The exact-tree check observed all 33 rows."
```

Omit `--file` to use the current saved draft. The preview binds the exact predecessor handoff,
the revised job inputs and the impact on evidence. An unchanged specification uses ordinary Retry.
Each lineage supports up to three amendments. Repeating an applied preview returns the same successor.

Only verified successful attempts with identical approved inputs and prerequisites can carry forward.
Carried artifacts retain their original run, attempt and receipt identities. Candidate checks,
source-blind acceptance and their dependent work run again against the successor's exact candidate.
Reviewer findings and prior verification issues stay visible. Fresh evidence can resolve an exact
verification issue. Record a disposition for each remaining open finding when approving the successor,
citing the new evidence or documenting the review decision.
Repeat `--dispose-finding` for additional findings.
Recorded reviewer dispositions retain their original handoff and event across retries and later amendments.

The predecessor remains available for inspection and replay. Its verdict is historical from the point
the amendment is approved. Only a new verdict for the successor can authorize an export.

## Review a committed artifact

Add a `review` checkpoint to an execution specification to hand the frozen commit, candidate files and attempt evidence to another person. Use the ordinary preview and approval commands to freeze it with the rest of the plan. The assignment must have saved acceptance criteria.

```json
{
  "authors": ["query-scope", "download-options"],
  "reviewer": "reviewer-4",
  "candidates": ["review/combined.csv"],
  "criteria": [
    {"id": "all-filtered", "requested": "The download contains all 33 filtered members.", "evidence": ["review-export"]},
    {"id": "visible-page", "requested": "The screen still shows the first 25 members.", "evidence": ["review-visible"]}
  ]
}
```

Use planned job IDs in `authors` and `evidence`. Candidate paths are literal, committed UTF-8 files at the plan's approved Git revision. Each criterion names its requested observation and cites one or more jobs. If you specify a reviewer seat, each criterion must cite a job owned by that seat. A direct tool check or a harness response with an approved native MCP check qualifies. Give the seat its own tool grant and declare any author jobs it needs as prerequisites. Review verifies the tool receipt in either route. With no configured reviewer seat, a human can review the verified handoff directly.

In the example, planned jobs `review-export` and `review-visible` use [committed CSV checks](tools.md#check-a-committed-csv) on `review/combined.csv` and `review/visible.csv`. The checks cover the fixture's 33 exported and 25 visible identities. To verify that the application produces those rows, use a [candidate check that runs the code](tools.md#run-a-project-owned-python-check).

The handoff contains the approved assignment revision, Git commit, author ownership, exact candidate digests, criterion requests, and observed job results. Its `join` validates scheduled tool receipts by seat, pin, attempt, input digest, and plan digest. A standalone tool session uses the saved integer assignment revision. Inspect or verify returns exit code 2 for evidence issues and exit code 1 when a supplied handoff differs from the current evidence. [Receipt reference](tools.md#run-a-check-independently)

For older native MCP receipts, the handoff digest still binds the original reviewed evidence. The current CLI and Live Office omit legacy call identifiers outside Codex's bounded identifier format. The CLI can verify the original handoff and its current displayable form against the local evidence.

Use `--export-candidate review/combined.csv` to write the reviewed Git blob as exact bytes. [Export workflow](issue-intake.md#export-an-approved-handoff)
