# Apollo Cast examples

Start with a three-row CSV check, then follow an approved patch through a recorded delivery trial.

## Run your first check

Follow the [quick start](../README.md#quick-start) through workspace preparation. Run these commands in the Apollo Cast checkout. The example checks the three member IDs in the committed [sample CSV](check-only/members.csv). Git and Python are sufficient.

```sh
git rev-parse HEAD
python -I orchestrate.py assignment create --profile "Checks only" --title "Check the member export" --criteria "The CSV contains m01, m02, and m03 exactly once each."
```

Copy the full commit printed by Git and the `id` from the assignment response. Save a copy of [check-only/plan.json](check-only/plan.json) as `first-check.json` in the checkout. Replace `FULL_COMMIT_ID` in your copy with that commit and leave the file uncommitted. In these commands, `ASSIGNMENT_ID` is the saved assignment ID and `PLAN_DIGEST` is the top-level `id` returned by the preview.

```sh
python -I orchestrate.py plan ASSIGNMENT_ID --file first-check.json
python -I orchestrate.py plan ASSIGNMENT_ID --file first-check.json --approve PLAN_DIGEST
python -I orchestrate.py run PLAN_DIGEST
python -I orchestrate.py run PLAN_DIGEST --status
```

Expect `completed` and a passed `check-members` job. Copy `result.receipt.id` from its attempt and run `python -I orchestrate.py tool receipt RECEIPT_ID`. The receipt lists all three observed IDs and empty missing, unexpected, and duplicate lists. In the browser, open **Live Office**, select **Check the member export**, and open its receipt in **Activity**. [CSV check inputs](../docs/tools.md#check-a-committed-csv) · [Follow a run](../docs/live-office.md)

## Recorded delivery trials

Both live trials used disposable Windows projects and Codex CLI with ChatGPT sign-in. Human review decisions apply to the fixtures. [Harness support and observed usage](../docs/harness-qualification.md)

| Trial | What to inspect |
| --- | --- |
| [Filtered CSV delivery](0005-csv-export/README.md) | Concurrent signed-in Codex edits, independent execution of the candidate, restricted acceptance, and a verified patch. A separate synthetic harness fixture shows targeted rework carrying forward a verified edit. |
| [Release notes delivery](0006-release-notes/README.md) | Issue intake, live edits, two selective amendments, replay, and byte-identical browser and CLI exports. A committed baseline and recorded patch reproduce the approved Git tree. |

A tool-only archive-restore trial used a local issue, scope and actual `--help` checks, and two independent reviewer observations. A fixture barrier showed two jobs overlapping. Selective retry retained three unaffected attempts, and the approved summary omitted criterion prose and reviewer labels. The recorded run digest was `70166e0c888fdc636aaaa67bcbfa75c591024eb5df7799b05fb3724215df6ee1`. [Issue and export workflow](../docs/issue-intake.md)

Use the [example crew profile](../docs/personas.md) if you want a reusable cast with optional role instructions.
