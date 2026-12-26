# Running a team without reading every update

**Design for [3D](../TODO.md#batch-3d-everyday-workflow) · 26 December 2026.** [Try the offline concept](assets/design/team-decisions.html) in a browser. New task and Team task use fictional data and fixed outcomes.

[Current capabilities](feature-map.md#boundaries-before-2f-and-3d) · [Screen evidence](#what-the-current-screens-show) · [Interaction rules](#from-goal-to-review) · [Research](#what-to-copy) · [Human comparison](human-verification.md#everyday-work-after-2f-and-3d)

A developer returns to a task with 12 helpers. Eight need the same choice between two already allowed CSV examples. Another needs temporary access to a schema. Three can continue. The developer should see **two decisions**. Show what changed since the last visit, who owns the task and where one answer will go.

| Needs you (2) | Waiting | Action |
| --- | --- | --- |
| Which example defines empty fields? | 8 helpers | Choose example |
| Let the checker read schema.csv once? | 1 checker | Review access |

One answer settles the example choice. Access stays separate. Show **5 included · 2 finishing tools · 1 needs a new attempt** when an installed agent cannot take new input. Keep the delivery open for a reviewed continuation. Reuse the saved answer.

The proposed advantage is the connection from one correction to **who received it, what can still be trusted and what needs another check** across mixed runtimes. Decision inboxes, agent teams and steering all have precedents.

## What the current screens show

Visual inspection of [Builder](../tests/builder-browser.mjs) and [Office](../tests/office-browser.mjs) at `4e6fc4b`, using [isolated browser fixtures](verification/SKILL.md#3-browser-journey-and-capture). The projects and states differ. These observations identify possible mistakes to test. They do not measure how often users make them.

| Step and capture | What works or gets in the way | Change first |
| --- | --- | --- |
| 1 · `apollo-cast-guided-goal.png` | A selected CSV example makes the outcome concrete. Several levels of navigation and configuration come before the goal. | Keep project and goal together. Put setup behind the prerequisite that needs it. |
| 2 · `apollo-cast-guided-goal-mobile.png` | At 390 px the field starts near the bottom. The next action is below the first screen. | Put the goal and next step ahead of sample details. |
| 3 · `apollo-cast-guided-review.png` | Files and permissions are visible. Digests compete with readiness. “Review & start” compresses several distinct decisions. | Say **Review plan**. Show changed permissions before technical evidence. |
| 4 · `apollo-cast-office-durable.png` | Vega is waiting for Rook, who owns the next step. Several occupancy rows compete with that explanation. | Say **Waiting for Rook · No action needed**. Expand limits when one actually blocks progress. |
| 5 · `apollo-cast-office-500-seats.png` | Search narrows the roster. Visible seats repeat the same wait for Start. The 500 planned jobs have two execution slots. | Give one **Start approved run** action at task level. Keep individual details searchable. |
| 6 · `apollo-cast-office-mobile.png` | List selection is visible. Details follow the roster on the phone. | Bring the selected action into reach and provide a return to the same row. |
| 7 · `office-review-evidence.png` | A passing check has receipts. The review decision shares space with long identifiers and tightly adjacent controls. | Put the human decision, remaining risk and supporting diff together. Keep a link to each receipt. |
| 8 · `office-changes-requested.png` | The run header says “Completed” while the reviewer has returned two jobs. | Lead with **Changes requested · 2 jobs returned**. Put the previous attempt in history and explain retry versus amendment. |

## From goal to review

| Moment | Visible first | Available on demand |
| --- | --- | --- |
| Begin or return | Project, editable goal, valid saved team, **Plan tasks** or **Resume draft**. Show one fix for a missing prerequisite. | Issue intake, checks only, CSV example, team editor, Custom graph, provider settings and project defaults. A clean project can try local checks without a provider account. |
| Review plan | What changed, revision, affected files, recipients, access and expiry, runtime, payer, limits, unknown cost and unresolved checks. **Approve plan** then separately **Start**. | Edit team, regroup waiting input, exclude context and inspect each recipient’s selection reasons and size. Keep exact tool inputs, graph and digests available before consent. |
| Run or return | Current owner, changes since last visit, next decision and [composer](harness-design.md#what-the-developer-sees). Name the target and show the active send mode beside Send. Keep Stop reachable. | Team, dependency path, capacity, [room and list](live-office.md), replay and raw events. One action opens the exact blocker, diff or held check. |
| Review | Request, answer owed, changed lines, failed or missing check, contrary evidence and candidate revision. **Accept this candidate** or **Request changes** with scope and note. | Criterion receipts, cited source, reproducible decision, [memory controls](code-graphs-and-memory.md#what-the-cast-remembers), selected Markdown export and reviewed import. |

Preserve drafts per project, filters, selection, focus, pending work and the last decision across navigation, reload and a missing or invalid profile. Recheck before restoring a send target. Identify a draft from another project. Restoring preferences grants no permissions. CLI, issue intake, Builder, Office and a [calling agent](agent-callable-teams.md#proposed-call-and-return) should resolve the same task and decision IDs. A caller sees only authorized results.

### Which actions belong together

| Intent | Fast path | Boundary |
| --- | --- | --- |
| Find what needs help | **Needs you** contains decisions the viewer can make. **Working** includes waits owned by another worker, an external party or an automatic retry. **Activity** retains evidence. | An overdue wait with a real recovery choice can become a decision. Name the owner, target, last observation and safe action. Include missed occurrences, overlapping work and quota risk. A passive warning does not inflate the count. |
| Answer, correct or defer | Reply in place, add a note or choose another option. Show affected tasks and recipient count. Preview an inferred group and allow removal or splitting. Keep **Queue next** editable and **Use now** discoverable. | Default to the task owner. Opening a worker for inspection must never redirect Send. Explicit targeting wins. A refusal, a deferral, an expired choice and a lost connection have different outcomes. |
| Delegate or change team | A lead can propose a subteam with roles, input, cost, exclusions and expected check. Show changes from the approved plan. | Work already covered by bounded grants can proceed. New authority, disclosure, payer or scope needs explicit review. Keep independent reviewers isolated. Do not send them the author's argument. |
| Manage many items | Allow selection, filtering, marking seen and deferring informational updates. Offer a shortcut to the next decision. | Seen does not resolve a decision. Never bulk grant, approve a changed plan or repeat uncertain writes. Keep separate grants individually inspectable even if visually grouped. |
| Pause, stop or recover | Label the scope on the control. Show impacted descendants for a proposed change. **Stop task** immediately fences new work. | Do not delay Stop for a dialog. Keep [Pause, Cancel run and individual slot controls](live-office.md#read-a-run-trace) distinct. Report unresolved effects, parked messages and confirmed exits. Reconcile before retry. |
| Return a diff | Anchor feedback to lines or a failed criterion. Preview the jobs to revisit, checks retained with reasons and added cost. | [Retry returned jobs](run-review.md#inspect-and-decide) only for unchanged approved inputs. Amend changed inputs. Block stale, irrelevant, missing or disputed evidence and unknown effects. |

## How to count decisions

Build a view over the [existing journal and routing records](harness-design.md#consolidate-before-scheduling). Incoming messages and outgoing requests for a decision have opposite directions. A burst can revise several jobs. Many workers can depend on one answer.

1. **Filter before counting.** Resolve visibility and who can decide. Group only references to the same open, typed question at the same project, root, owner generation, revision, audience policy, allowed options, effect and payer. Each grant keeps its own identity, resource and expiry. Absent or conflicting keys stay separate. Shared wording is insufficient.
2. **Index the waiters.** Map the decision key to a set of authorized waiting job IDs and maintain the reverse mapping. Replay each event once by ID. A move removes the old edge. A resolved question leaves the active view. Rebuild on a missing sequence. Expected constant time for one set change, proportional to affected edges for a correction.
3. **Keep order stable.** Put immediate risks first, then decisions holding the most distinct eligible jobs. Promote aging items and break ties by first event. Preserve a focused row while typing. Announce new urgent items separately. Batch routine changes at a natural break and show the delta since the last seen event. An empty, filtered, stale or replayed inbox must explain which it is.
4. **Recheck at submit.** Bind the decision, authorized recipients, expected versions and a request ID. A changed recipient or target requires a refreshed preview. Concurrent answers can settle the same version once. Show skipped, expired and unknown outcomes separately. Preserve each original message and outstanding question through a reset. [Recheck dependent evidence](agent-callable-teams.md#cache-the-evidence-behind-a-decision) before claiming success.

**Counterexample.** Observe eight shared waits and one independent grant three times. That gives 27 observations, nine waiting jobs and two decisions. Grouping by a shared title would yield one. With 500 shared waits plus the grant, 1,503 observations still represent two decisions. A different payer or revision must split the group. Keep every distinct grant visible even when hundreds are pending. These synthetic counts are separate from the browser fixture.

## First use and visual design

**Start from a sentence.** Someone who writes “Check that this export contains each member once” should see a suggested local check, the file and one editable definition of success. If the identity column is ambiguous, ask **Which column identifies a member?** with a small allowed preview. Give a reason and a way to change it. For a code repair, propose the smallest capable team, edits and checks. Ask about missing access only for the chosen route. Never read unapproved files or imply a model has analyzed the project before consent.

| Apollo can already know from authorized state | Ask only when needed | Leave in details |
| --- | --- | --- |
| Selected checkout, available local checks, saved draft and valid user defaults | Which project when ambiguous, desired outcome, unresolved choice of inputs | Profile, graph, seat, MCP and adapter terminology |
| Last reviewed revision, outstanding questions and captured receipts | Whether to amend scope, spend, disclose, restart or accept a particular result | Raw digests, per-worker trace, cache statistics and setup inventory |

Use a clear example on an empty project, **Continue draft** on return and **See what changed** after a run. A beginner should never need a glossary to choose a next action. Label a blocked state with cause, consequence and remedy, for example “The file changed. Review the new version before starting.” Keep the submitted goal when recovery fails. The [configuration modes](design-research.md#6-product-interaction-guided-not-menu-driven) remain editable through **Change team** and **Advanced**. Let experienced users reach their saved workflow directly.

### Visual language

[Builder](../team_builder/web/builder.css) currently uses warm tan, brown and a 15 px base. [Office](../team_builder/web/office.css) switches to plum, a dark header and a 16 px base. Their brand marks, control shapes and heading sizes change at handoff. [Shared steps](../team_builder/web/journey.css) inherit each host’s palette. Use one shared set of styles for setup, work, review and Lab. Keep the warmth, cast portraits and illustrated room. Reserve the richest color and motion for the room.

| Element | Proposed rule |
| --- | --- |
| Navigation | One consistent Apollo mark, project switcher, **Tasks** and **Needs you** with count. Settings and Lab stay reachable. Show progress inside the active task. Use a short step label on phones. Avoid stacked navigation bars. |
| Type | System UI sans throughout. Task title 28/36 px at weight 650, 24/32 on phones. Section 20/28 at 600. Body and inputs 16/24. Actions and row labels 14/20 at 600. Secondary metadata 13/18. Implement in rem. Use tabular figures for counts and monospace for code or paths only. |
| Surfaces | Warm background `#F8F7F4`, white work area, ink `#282430`, secondary text `#655F69`. Plum `#5E3776` for the one primary action with white text. Selected row `#F2EDF7` with a text or icon cue. No nested panels or decorative gradients behind work. |
| State | Amber `#724000` on `#FFF0D7` for a decision, green `#146447` for verified success, red `#A22C36` for failure or destructive action. Use text and shape with each. Label unknowns. Give controls a `#867E8B` edge where a boundary is needed. Separate keyboard focus with a 3 px `#215AB4` outline and light gap. |
| Space | Use 4, 8, 12, 16, 24 and 32 px steps, 8 px control corners, a reading width near 65 characters and one aligned action column. Give the title the widest track. Keep owner and status aligned. Use dividers between decisions. Collapse secondary metadata before shortening an action. |
| Interaction | Prefer 44 px touch controls. Support keyboard-only operation, visible focus, zoom, reduced motion and text spacing overrides. Announce meaningful state changes once, without moving focus. Return focus after closing details. Preserve equivalent room and list actions. Wrap long paths. Keep the composer clear of the focused control and on-screen keyboard. |

[WCAG text](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) and [control contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) guide the palette. Check rendered [targets](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html), [focus](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html), [announcements](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html) and [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) on desktop and at 390 and 320 CSS px. Keep existing narrower fixtures, prevent page overflow and update [illustrations](workflow.md) and browser coverage with each implementation.

## What to copy

| Evidence | Product decision |
| --- | --- |
| Paperclip’s [decision queue](https://docs.paperclip.ing/guides/day-to-day/decisions/) supports proposed options, stale-target checks, partial outcomes and decision history. [Blocked](https://docs.paperclip.ing/guides/day-to-day/blocked-inbox/) explains who can unblock work. | Adopt the human decision as the unit of work. Keep one authoritative answer visible from the affected task. Give agent-owned waits a quieter home. Keep the [earlier source review](design-research.md#minimal-interface-for-everyday-work) for layout. |
| Paperclip reports on [restarting after setup](https://github.com/paperclipai/paperclip/issues/2127) and [approvals under an unrelated task](https://github.com/paperclipai/paperclip/issues/16265) | Test reopening without repeating setup and exact parent links. These are reported incidents, with no prevalence estimate. |
| [Linear’s redesign](https://linear.app/now/how-we-redesigned-the-linear-ui) and [Inbox](https://linear.app/docs/inbox), [Carbon type hierarchy](https://carbondesignsystem.com/elements/typography/overview/) | Quiet navigation, align dense rows, use a small type scale and keep keyboard triage. Allow reminders for informational items while keeping material blockers visible. |
| [Claude Code and Codex delivery](harness-comparison.md#why-a-burst-can-feel-reliable-or-disappear), [GitHub agent steering](https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/manage-and-track-agents), [Cursor’s agent and diff views](https://cursor.com/blog/cursor-3) | Show when input will take effect, whether the route can steer, what it costs and how the result changed. Keep review close to the diff. |
| [Recognition](https://www.nngroup.com/articles/recognition-and-recall/), [progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/), [GOV.UK check answers](https://design-system.service.gov.uk/patterns/check-answers/) and [Microsoft human–AI guidelines](https://www.microsoft.com/en-us/research/publication/guidelines-for-human-ai-interaction/) | Suggest editable choices, explain limits and let the user fix one field without repeating the journey. Keep consequential terms visible at the decision. |
| [Parasuraman et al.](https://www.sift.net/sites/default/files/publications/ParasuramanIEEE2005.pdf) found benefits and some extra workload with flexible delegation in a robot simulation. [Bailey and Konstan](https://doi.org/10.1016/j.chb.2005.12.009) studied interruption timing. | Offer group and individual control, defer routine notifications to breaks and measure missed risks alongside speed. Transfer to coding teams remains a hypothesis. |
