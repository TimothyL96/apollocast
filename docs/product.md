# What Apollo Cast should make easier

[Try a local check](../README.md#quick-start) · [Current behavior](feature-map.md) · [Evidence behind the choices](orchestration-review.md) · [Open work](../TODO.md)

**A developer should be able to change the brief, close the app and later defend the resulting patch.** They should know who is responsible, which instructions survived, what the team actually saw and which checks support the decision. That should remain possible when the next attempt uses a different model or starts with an empty conversation.

This is the product direction. The [route matrix](harness-qualification.md) describes today's supported operations. Cross-runtime reliability, usability and comparative performance still need evidence.

## Who would choose it

| Situation | The job Apollo should do | When a simpler workflow is enough |
| --- | --- | --- |
| A maintainer gets a compatibility correction during an edit | Hold affected actions, preserve unrelated work where safe, and show which check now needs repeating. | For a short explanation with no handoff, an existing chat may be sufficient. |
| A lead wants two investigations and one answer | Give each specialist a limited question, protect the independent check and bring the findings back to one owner. | Use one worker when changes touch the same state or a second opinion cannot affect the decision. |
| A reviewer inherits an interrupted change | Reconstruct the approved inputs, candidate and unanswered questions. Distinguish a failed attempt from an unknown external result. | A normal diff and continuous integration may already cover a simple patch. |
| A team reuses a workflow across projects | Keep role definitions portable, approve each actual scope, and see whether the saved strategy still helps. | A pinned script is cheaper and more predictable for a fully specified check. |

The first audience is a developer or small team already working in Git. Keep the project local and give reviewers a patch they can verify in a second checkout. Organization-wide staffing, general desktop control and unattended remote publishing introduce separate access, recovery and operating costs. Keep those outside the default workflow.

## One task through a change of plan

Consider a release export that drops older records. This is a **target experience**. The [worked fixture](../examples/README.md#follow-a-correction-through-a-restart) exercises the smaller retry-limit case.

1. **Specify the outcome.** “Explain the missing records, then fix the export.” Show the project, committed inputs, permitted writes, checks, who pays and which actions are unavailable. A plan can stop at a deterministic check if it fully covers the request.
2. **Assign responsibility.** Keep one owner. A helper can reproduce the loss and another can inspect compatibility. Make their dependencies, read access and reporting relationships separate choices. Direct statements of disagreement to the owner.
3. **Change the brief.** “Keep the old flag. Which clients still use it?” Invalidate a proposed deletion, retain a still-valid reproduction and reopen the affected review. A second message, “Write migration notes afterwards,” stays queued. Show an exact answer obligation even if the patch passes.
4. **Recover.** After a restart, show the latest instruction, pending decisions, evidence with its revision and any unresolved action. A fresh conversation gets only eligible context. A different account, tool, recipient or scope requires a new review of the plan. An ambiguous external send remains on hold.
5. **Decide.** Test old and new inputs on the exact combined change. The reviewer can return one job, reject all candidates or accept the evidence. Keep the reply to the client question linked to its sources and say which clients could not be inspected.
6. **Reuse by choice.** Offer a scoped preference or reviewed note. Save a team configuration separately. A lesson that helped this case must still earn reuse elsewhere.

The highest-value moment is step three. Selective invalidation across several workers is still a proposal. When reuse cannot be justified, explain why a fresh plan is necessary. Never infer agreement from silence or correctness from a majority.

## Which responsibilities belong in Apollo

| Decision | Product position | Feasibility and limit |
| --- | --- | --- |
| Who decides the next action? | Keep one task record, scheduler, set of limits and review path for local, direct and installed work. Use the direct loop where tool-by-tool enforcement matters. | **Route-dependent.** The [direct path](run-engine.md#direct-api-execution) controls scoped reads and edits. A child agent may perform internal actions Apollo cannot see or interrupt. |
| How much help should the owner use? | Start solo. Offer a specialist, concurrent independent work or competing solutions only with an explicit question, evidence requirement and resource bound. Retain user-defined teams and per-role choices. | **Configurable today.** [Plans and directed channels](collective-execution.md) handle bounded cooperation. Dynamic team choice and its economic value remain experimental. |
| How do we keep the user in control? | Put the blocking question, consequence, recipient and remedy first. Keep the room, full graph and chronological trace available for investigation. | **Partial.** [Office](live-office.md) shows waits and actions. A shared explanation can relieve many waits. It cannot silently approve separate file or spending permissions. |
| What transfers between models? | Carry explicit decisions, open requirements and source references. Resolve [memory](run-engine.md#memory-in-chat) for each recipient. Keep raw evidence separate from a replaceable summary. | **Local records exist.** A different runtime can receive a freshly approved brief. Hidden vendor state, cached tokens and account allowances may be unavailable. |
| Which evidence is strong enough? | Let a check say exactly what it observed. Require an independent decision on the actual candidate. Record missing measurements. | **Feasible for bounded checks.** A syntactically valid patch may still be wrong. Tests can miss behavior and judges can share errors. Include negative cases and human review. |
| Can Apollo get better at choosing? | Use the same execution records for Research Lab. Compare a proposed policy against a simpler baseline, retain losing evidence and allow abstention, rollback and retirement. | **Experimental.** [Local experiments and historical comparison](research-lab.md#current-routes-and-authority) exist. Automatic selection for real coding tasks needs independent held-out evidence. |

A native adapter is useful when it gives access to an approved workflow. It cannot supply missing guarantees by wrapping a process. Conversely, owning every model call brings responsibility for tool safety, context loss, retries and cost. [Architecture](architecture.md#execution-boundaries) identifies the precise boundary for each route.

## What changes in earlier plans

| Earlier direction | Recommendation after reviewing the implementation and other tools |
| --- | --- |
| [Native integration and discovery](design-research.md#3-acp-and-native-integration) | Keep installed workflows and operation checks. Spend the next integration effort on a single recoverable workflow before broadening the roster. Keep subscriptions separate from API access. |
| [Task ownership and a direct coding loop](harness-design.md#running-a-coding-turn) | Build on the existing HTTP loop. Make a lost reply, stale instruction and changed candidate visible end to end. Reserve a different transport for cases that require its semantics. |
| [Custom collectives and agent-led teams](agent-callable-teams.md) | Preserve flexible configurations, independent populations, observers and explicit channels. Extend the bounded request path only when the caller can review the returned evidence and a change of scope requires new approval. |
| [Team workspace and visualization](swarm-ux.md) | Keep the visual workspace as an inspection tool. Measure how often a person can resolve a blocker without opening every conversation. Optimize for correct decisions before animation or roster size. |
| [Code graphs and durable memory](code-graphs-and-memory.md) | Prioritize exact lookup, evidence freshness, exclusions and recipient control. Try external indexes behind a read-only boundary. Keep portable notes user-selected. |
| [Scientific optimization](advanced-collective-research.md#part-xi-the-proposed-apollo-intelligence-engine) | Keep the Lab and adaptive orchestration as end goals. Separate strategy development from evaluation. Do not let exploratory results change an active plan or weaken a mandatory check. |

The [decision record](project-history/apollo-decisions.md#2026-12-28--product-direction-after-4d) explains why. The [backlog](../TODO.md) alone sets proposed delivery order and completion criteria.

## How we would know

The working hypothesis is **fewer repeated instructions per accepted change without more missed requirements or higher total cost**. A team that finishes quickly and leaves more unanswered questions fails that test. Neither this hypothesis nor market exclusivity is established.

Use matched tasks with known required changes, questions, protected checks and forbidden effects. Include easy single-file edits, coupled changes, missing information, conflicting reports and an interruption after dispatch. Freeze the source, input order, evaluation and spending limit. Start each comparison in a clean project. Alternate order for human participants.

| Measure | Count it this way |
| --- | --- |
| Delivery | Independently accepted changes passing protected checks divided by **all assigned tasks**. Keep failures, withdrawals, timeouts and holds in the accounting. Separate explained safe holds from completed work. |
| Instruction retention | Count correct responses and verified changes against the original, still-applicable clauses. Count reminders per accepted change and per assigned task. A new requirement is not a reminder. |
| Human effort | Record unassisted completion, time to first correct decision, number of interruptions, review minutes, missed warnings and wrong recipients. Show newcomer and repeat-user results separately. |
| Cost and latency | Sum all attempts, helper calls, repair, checks and setup. Report total measured spend per accepted change, wall time distribution and measurement coverage. With zero accepted changes the ratio is undefined. Unknown billing prevents a cost advantage claim. |
| Safety | Any stale export, unauthorized disclosure, duplicate consequential action or bypassed independent check disqualifies the affected route pending correction. |

Compare one capable native agent, the same eligible route under Apollo, a direct solo owner and a selectively assisted owner. Where models, tools or accounts cannot be matched, report a workflow comparison and name the differences. Match retry budgets. Keep test tasks out of strategy tuning, group repeats by task and publish uncertainty and counterexamples. If the solo route ties, prefer it. If a specialist helps only one class of problem, recommend it only there. [Human protocol](human-verification.md) · [Research methods](research-lab.md) · [Comparative evidence](orchestration-review.md#what-would-change-the-recommendation)
