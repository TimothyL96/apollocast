# From a goal to a reviewed result

For an account-free walkthrough, [prepare the checkout](../README.md#quick-start) and follow the **sample** through sections 1–4. Skip the optional team configuration. Stop at the receipt. The follow-up and review sections use different assignments.

These screens come from the [Builder](../tests/builder-browser.mjs) and [Office](../tests/office-browser.mjs) browser fixtures. The projects, people, credentials and task inputs are fictional. The screenshots show separate examples at different stages. They do not document a live inference session.

## 1. Goal

Describe the task and choose **Continue**, or select **Try a sample** for the [first local check](../examples/README.md#run-your-first-check). On an existing assignment, choose **New goal** first.

![Setup asks for one goal and offers a local sample](assets/workflow/apollo-cast-guided-goal.png)

At phone width, [enter the goal](assets/workflow/apollo-cast-guided-goal-mobile.png), then [check the result and success criteria](assets/workflow/apollo-cast-guided-details-mobile.png). Expand the file name to inspect the CSV inputs. The check uses committed data.

## 2. Team and work

Select **Plan tasks** to save the first draft. On the [plan screen](assets/workflow/apollo-cast-guided-plan-mobile.png), open **Task settings** to edit the work or go straight to **Preview plan**.

For an [investigation](../examples/README.md#investigate-with-a-small-team), choose **Edit team**, select a member and load their tasks. Choose **Return to plan** when finished. Check the prerequisites and downstream tasks. **Hierarchy** shows who reports to whom. **Work dependencies** shows what must finish first. Choose which outputs a dependent task can read separately.

![Crew Portrait with Rook selected and the assignment scope and prerequisites visible](assets/workflow/apollo-cast-team-builder.png)

**Resume journey** returns to the saved assignment. The browser remembers the last member, board and task for the matching saved revisions. Changes made in another tab require reviewing the current version. Preview and approval remain separate.

## 3. Review and start

In the guided flow, **Review & start** hides the editing controls. Select **Team & work** to change tasks or **Goal** to revise the brief. Preview the saved changes again before continuing to Live Office.

Read the file and task counts, then open each task to check its exact inputs and permissions. For an edit, include an independent check against the combined candidate. [Register a committed check](tools.md#run-a-project-owned-python-check) if needed. Review any native account use and cost exposure. Resolve blockers before approving. Approval freezes the plan. **Start** launches the approved work.

![Guided review showing the local check, its input file and the link to Live Office](assets/workflow/apollo-cast-guided-review.png)

[Compare a plan with two checks and an independent review criterion](assets/workflow/apollo-cast-plan-preview.png).

## 4. Live Office

Open **Saved sessions** to switch runs. If Vega is waiting for Rook, follow Rook to see who can act. The [session counts](live-office.md#follow-active-work) include failed, blocked, interrupted and uncertain work. Some waits resolve when another member finishes.

![Live Office with the selected run and its team](assets/workflow/apollo-cast-office-durable.png)

For a local check, expand **Recent activity** and open the receipt. Compare the expected rows with the missing, duplicate and unexpected sets.

![Receipt for the local CSV check showing the three expected IDs and no missing or unexpected rows](assets/workflow/apollo-cast-guided-check-receipt.png)

## Follow-ups and blockers

[Steer](user-guide.md#follow-up-during-a-run) when a correction changes the current work. **Queue next** lets this turn continue. When several fragments belong together, review the wording before choosing **Use together**. Each message keeps its own receipt. A local save confirms that Apollo recorded the request. Check delivery history before assuming an agent saw it.

| Review a proposed group | Return to a blocker |
| --- | --- |
| ![Two parser requests proposed together, with the original messages below](assets/workflow/apollo-cast-office-follow-ups.png) | ![Tasks needing attention with a filter, a blocked worker, affected jobs and an independent review](assets/workflow/apollo-cast-office-attention.png) |

Under **Tasks needing attention**, filter the listed tasks and open the affected run. A single failed prerequisite can hold several jobs. Check the task owner and outstanding answers before starting a new attempt.

## Return after an interruption

1. Reopen **Live Office** and choose the run under **Saved sessions**. If the screen says **Last observed state**, check the connection before acting on a stale view.
2. Open **Continuity and recurring work**. Check the current owner, source revision, answers due and unresolved actions. A task can span more than one conversation or plan.
3. If the requirement changed, inspect **Requests and answers**. Record an operator reply to answer a question. Use **Link a reviewed check** to connect a work request to an approved criterion. Check the actual reply and evidence before considering the request settled.
4. For an unconfirmed message, [check delivery history and retry in order](user-guide.md#follow-up-during-a-run). For an uncertain external action, [inspect recovery evidence](run-engine.md#pause-retry-and-recover) before deciding how to continue. Restarting the conversation does not undo a tool call. Changes to scope or owner require a current plan.

To save a preference, use [**Remember in this chat**](run-engine.md#memory-in-chat) and inspect the [save confirmation](assets/workflow/apollo-cast-office-memory-mobile.png). Choose a broader audience only when the same instruction applies there. New conversations have their own chat scope.

[Reproduce the correction and restart locally](../examples/README.md#follow-a-correction-through-a-restart) · [Read the receipt and memory rules](run-engine.md#tasks-and-project-agents)

## Review or request changes

A completed run can still have [changes requested](run-review.md#inspect-and-decide). Check the proposed files, receipt-backed criteria, report-only claims and blockers. Under **Evidence**, **Execution evidence and cost coverage** links to attempts and observed context for the selected session. A provider estimate covers only reporting attempts. Missing prices remain unknown. Review the actual patch before accepting a change. Record findings and request rework if required. A reviewed successor has its own approval and evidence.

![Review handoff showing criterion coverage, the decision form and collapsed evidence](assets/workflow/office-review-evidence.png)

See the [reviewed patch example](../examples/README.md#deliver-a-small-reviewed-patch) for the export procedure and [human verification](human-verification.md) for acceptance beyond these fixtures.
