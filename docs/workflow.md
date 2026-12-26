# From a goal to a reviewed result

These screens come from the [Builder](../tests/builder-browser.mjs) and [Office](../tests/office-browser.mjs) browser fixtures. The projects, people, credentials and task inputs are fictional. The screenshots show separate examples at different stages. They do not document a live inference session.

## 1. Goal

Choose **Start guided goal** and a result type. For the [first local check](../examples/README.md#run-your-first-check), select **Local CSV check** and fill the sample inputs. The check compares the expected IDs with committed data. Unsaved CSV edits are excluded.

![The goal form showing the export check, expected IDs and the committed CSV path](assets/workflow/apollo-cast-guided-goal.png)

[See the same form at phone width](assets/workflow/apollo-cast-guided-goal-mobile.png). The CSV fields follow the brief on a narrow display.

## 2. Team and work

For an [investigation](../examples/README.md#investigate-with-a-small-team), select a team member and load their tasks. Check the prerequisites and downstream tasks. **Hierarchy** shows who reports to whom. **Work dependencies** shows what must finish first. Choose which outputs a dependent task can read separately.

![Crew Portrait with Rook selected and the assignment scope and prerequisites visible](assets/workflow/apollo-cast-team-builder.png)

**Resume journey** returns to the saved assignment. The browser remembers the last member, board and task for the matching saved revisions. Changes made in another tab require reviewing the current version. Preview and approval remain separate.

## 3. Review and start

In the guided flow, **Review & start** hides the editing controls. Select **Team & work** to change tasks or **Goal** to revise the brief. Preview the saved changes again before continuing to Live Office.

Read the file and task counts, then open each task to check its exact inputs and permissions. For an edit, include an independent check against the combined candidate. [Register a committed check](tools.md#run-a-project-owned-python-check) if needed. Review any native account use and cost exposure. Resolve blockers before approving. Approval freezes the plan. **Start** launches the approved work.

![Guided review showing the local check, its input file and the link to Live Office](assets/workflow/apollo-cast-guided-review.png)

[Compare a plan with two checks and an independent review criterion](assets/workflow/apollo-cast-plan-preview.png).

## 4. Live Office

In **Offices**, choose a session. If Vega is waiting for Rook, follow Rook to see who can act. The [session counts](live-office.md#follow-active-work) include failed, blocked, interrupted and uncertain work. Some waits resolve when another member finishes.

![Live Office showing Vega waiting for Rook with the dependency and recent receipt in the activity panel](assets/workflow/apollo-cast-office-durable.png)

For a local check, open the receipt. Compare the expected rows with the missing, duplicate and unexpected sets.

![Receipt for the local CSV check showing the three expected IDs and no missing or unexpected rows](assets/workflow/apollo-cast-guided-check-receipt.png)

## Review or request changes

A completed run can still have [changes requested](run-review.md#inspect-and-decide). Check the proposed files, receipt-backed criteria, report-only claims and blockers. **Execution evidence and cost coverage** links to attempts and observed context for the selected session. A provider estimate covers only reporting attempts. Missing prices remain unknown. Review the actual patch before accepting a change. Record findings and request rework if required. A reviewed successor has its own approval and evidence.

![Review handoff showing criterion coverage, evidence links and the human decision form](assets/workflow/office-review-evidence.png)

See the [reviewed patch example](../examples/README.md#deliver-a-small-reviewed-patch) for the export procedure and [human verification](human-verification.md) for acceptance beyond these fixtures.
