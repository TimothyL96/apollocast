# Research and design index

Start with [the product goal](product.md) and the [primary-source review](orchestration-review.md). For current behavior use the [feature map](feature-map.md), for dated results the [audit ledger](project-history/apollo-audit-ledger.md) and for implementation proposals [open work](../TODO.md).

| I am deciding… | Read first | Deeper evidence |
| --- | --- | --- |
| Whether to build or connect an agent loop | [Who controls the next tool call](orchestration-review.md#where-control-actually-sits) | [Harness comparisons](harness-comparison.md) · [Access, quota and cost](harness-control-and-performance.md) |
| How a team should respond to a correction | [Workflow alternatives](orchestration-review.md#the-closest-workflow-alternatives) | [Caller-led teams](agent-callable-teams.md) · [Turn design](harness-design.md) · [Interface study](swarm-ux.md) |
| Whether to add a graph or vault | [Index and memory choices](orchestration-review.md#retrieval-and-memory-are-different-decisions) | [Local lookup study](code-search-and-headless-agents.md#what-the-current-call-limit-hides) · [Evidence and rights](code-graphs-and-memory.md#upstream-evidence-and-rights) |
| How to test an advantage | [Outcome definitions](product.md#how-we-would-know) | [Engineering comparison](scientific-research.md#proposed-engineering-comparison) · [Lab limits](research-lab.md#current-routes-and-authority) |

## What to copy and where to differentiate

Follow a correction across [intake](harness-design.md#consolidate-before-scheduling), [context](harness-control-and-performance.md#choosing-the-next-context), [affected workers](agent-callable-teams.md#when-the-user-changes-the-brief), [cached evidence](agent-callable-teams.md#cache-the-evidence-behind-a-decision) and [the answer owed](harness-design.md#check-the-answer-as-well-as-the-work). Individual mechanisms have precedents. The question is whether their combination reduces reminders and cost per accepted result across runtimes.

[Claude Code, Codex and neighbors](harness-comparison.md) · [Code search and headless agents](code-search-and-headless-agents.md#what-to-borrow-and-what-to-leave-out) · [Team competitors](agent-callable-teams.md#what-to-take-from-competing-systems) · [Swarm UX and visual design](swarm-ux.md) · [Earlier market and licensing review](competition-threats-2026-12-23.md)

### Decisions grounded in the comparison

| Precedent | Choice in Apollo | What could go wrong |
| --- | --- | --- |
| [Claude Code, Copilot and Pi](harness-comparison.md#queue-designs-worth-copying) | [Save each send before grouping](harness-design.md#how-to-combine-a-burst). Preserve a question separately from a requested edit. | Similar wording can reverse the instruction. Show both originals and require a decision. |
| [Installed and direct context controls](harness-control-and-performance.md#who-decides-to-reset) | [Keep obligations outside the model window](run-engine.md#project-notes-and-compact-context). Recheck scope and reserve space for the latest exchange. | A summary can omit a constraint. A cache hit can reuse stale input. |
| [Paperclip](design-research.md#paperclip-and-live-office) and [agent-led teams](agent-callable-teams.md#what-to-take-from-competing-systems) | [Show the blocking decision](workflow.md#follow-ups-and-blockers) and keep a single responsible owner across handoffs. | One shared answer can reach the wrong people. Keep grants separate and verify recipients. |
| [Search and indexing](code-search-and-headless-agents.md#what-to-borrow-and-what-to-leave-out) | Use committed or explicitly inspected evidence for [navigation](code-intelligence.md). | A stale or partial graph can turn “not indexed” into “unused”. Show the revision and missing coverage. |

## Open harness questions

These are gaps in the evidence. IDs trace back to the original scope and do not describe active batches. A historical implementation result can coexist with a missing live test or an unresolved product choice.

| Evidence | Still unknown | Related work |
| --- | --- | --- |
| [Subscription access](harness-control-and-performance.md#can-a-direct-loop-use-a-subscription) | Distribution eligibility under this license, available models, grants and limits on background or caller-initiated use | 2F.0, .6, .8 |
| [Shared quota](harness-control-and-performance.md#when-five-workers-share-one-allowance) | Observable limits, reset signals and reserve needed with other clients active | 2F.3, .4, P11.4b |
| [Message grouping](harness-design.md#how-to-combine-a-burst) | Lost clauses, wrong merges, latency and starvation under bursts, reconnects and Stop | 2F.1, .5, .9, 3D |
| [Continuity](harness-control-and-performance.md#who-decides-to-reset) | Adapter receipts, constraint retention after resets and isolation across transfers and branches | 2F.2, .7, .8 |
| [Caller-managed teams](agent-callable-teams.md#proposed-call-and-return) | Which proposed roles, grants and independent assignments justify another worker | 2F.1, 3D.2, P11.4a, .4d |
| [Changing an assignment](agent-callable-teams.md#five-mechanisms-and-their-nearest-precedents) | Whether the caller can identify reopened decisions, surviving work and missing evidence | 2F.7, .9, 3D.3, P11.2c |
| [Cache reuse](agent-callable-teams.md#cache-the-evidence-behind-a-decision) | Invalid reuse on real traces, reconsideration cost, sibling delay and prefix savings by route | 2F.7, P11.4b–f |
| [Repeated corrections](harness-comparison.md#does-the-developer-have-to-repeat-the-instruction) | Reminders needed after [equivalent messages](harness-design.md#replay-the-same-request-in-different-forms) arrive during tools, reset or publication | 2F.5, .9, 3D.2–3, P11.2b–c |
| [First use and team decisions](swarm-ux.md#how-to-count-decisions) | Can a newcomer start unassisted and handle a busy team with fewer interruptions, no missed decisions and no misdirected actions? [Comparison](human-verification.md#everyday-work-after-2f-and-3d) | 3D.1–3 |
| [Optional integrations](code-graphs-and-memory.md#when-an-optional-provider-earns-its-place) | Which remote IDE, edit, worktree, review, browser, MCP or provider connections add coverage beyond existing CLI and Office controls? | R03 |
| [Index selection](code-search-and-headless-agents.md#what-the-current-call-limit-hides) | Task correctness, warm and cold costs, freshness, JVM overloads and headless availability | 2F.7, P11.2b–d, R03 |
| [Graph discovery](code-search-and-headless-agents.md#spannercg-graphql-and-local-graphs) | Verified cross-service edges, overlay accuracy and scale needed for compact graph storage | P11.2a–d, R03 |
| [Model and harness comparisons](harness-control-and-performance.md#a-fair-luna-and-astra-comparison) | Where a smaller model meets acceptance at lower total cost with retries, escalation and team overhead included | 4A–4D |

<a id="1-the-four-documents"></a>

## 1. The four foundational studies

| Document | Owns | Read for |
| --- | --- | --- |
| [Design research](design-research.md) | Product and interaction direction | [Paperclip and Live Office](design-research.md#paperclip-and-live-office), [agent operations](design-research.md#agent-operations-across-runs), [early interface study](design-research.md#minimal-interface-for-everyday-work), native integrations, capability discovery, agent customization, profile library, guided setup, Crew Portrait, HQ, Office, Research Lab and opportunity register. |
| [Collective inference](collective-inference.md) | Proposed engineering architecture | Execution contracts, logical identities, strategies, custom roles, teams, graphs, permissions, context, memory, evidence, observers, candidate selection, adaptive execution and evaluation. |
| [Scientific research](scientific-research.md) | Broad scientific rationale and evidence | Neuroscience, biology, evolution, classical AI, distributed systems, graph algorithms, optimization, empirical comparisons, experimental foundations and the 25 supplied diagrams. |
| [Advanced collective research](advanced-collective-research.md) | Detailed scientific optimization and evaluation methods | Distributed information, communication fidelity, algorithm portfolios, metareasoning, information acquisition, resource scheduling, calibrated judges, procedural learning, causal experiments, mechanism reliability and the 10 supplied diagrams. |

## 2. Reading routes

| Question | Starting point |
| --- | --- |
| What are we building, and what is the end goal? | [Product direction](product.md), [earlier executive direction](collective-inference.md#1-executive-direction), [full capability first](collective-inference.md#12-full-capability-first-optimal-selection-later), [scientific identity](scientific-research.md#1-what-apollo-is-actually-building). |
| How should the user configure, inspect and operate it? | [First use and visual design](swarm-ux.md#first-use-and-visual-design), [interactive concept](assets/design/team-decisions.html), [configuration library](collective-inference.md#31-reusable-configuration-library). |
| How do native harnesses, tools and instructions work? | [Native integration](design-research.md#3-acp-and-native-integration), [extensions and provider access](design-research.md#4-harness-owned-extensions-and-provider-access), [effective configuration](scientific-research.md#4-the-foundation-and-effective-configuration). |
| How are roles, teams, information and authority represented? | [Custom architecture and channel contract](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels), [Custom graph builder](design-research.md#custom-architecture-builder), [Composable policies](collective-inference.md#4-one-runtime-composable-orchestration-policies), [independent populations](collective-inference.md#5-independent-populations-role-composition-and-controlled-exchange), [separate graphs](scientific-research.md#5-separate-the-organization-graph-from-work-and-information-flow). |
| How are context and memory preserved? | [Context engineering](collective-inference.md#6-context-engineering-as-an-independent-subsystem), [memory foundations](scientific-research.md#7-context-and-memory-as-an-optimization-surface), [lifelong learning](advanced-collective-research.md#part-viii-memory-lifelong-learning-and-reusable-experience). |
| How do we avoid groupthink and missing complementary facts? | [Information theory and collective reasoning](advanced-collective-research.md#part-i-information-theory-and-collective-reasoning), [active information acquisition](advanced-collective-research.md#part-v-active-learning-knowing-what-to-investigate-next), [collective judgment](advanced-collective-research.md#part-vii-collective-decision-making-and-the-reliability-of-judges). |
| How do we make runtime decisions and allocate computation? | [Algorithm portfolios](advanced-collective-research.md#part-ii-algorithm-portfolios-an-established-solution-to-strategy-selection), [metareasoning](advanced-collective-research.md#part-iii-rational-metareasoning-deciding-how-much-to-think), [scheduling](advanced-collective-research.md#part-vi-distributed-systems-operations-research-and-scheduling), [intelligence engine](advanced-collective-research.md#part-xi-the-proposed-apollo-intelligence-engine). |
| How can we scientifically evaluate Apollo? | [Experimental foundations](scientific-research.md#11-scientific-experimentation-how-to-test-apollos-advantage), [architecture experiments](collective-inference.md#10-experiments-prove-advantage-rather-than-count-agents), [harness reliability and causal evaluation](advanced-collective-research.md#part-ix-scientifically-proving-apollo-is-better), [Research Lab](advanced-collective-research.md#part-x-apollo-research-lab-turning-research-into-a-product). |
| Where are the original scientific diagrams, evidence and limitations? | [Scientific diagram atlas](scientific-research.md#appendix-a-original-diagram-atlas-and-provenance), [advanced figure provenance](advanced-collective-research.md#appendix-c-original-diagram-provenance), [advanced source audit](advanced-collective-research.md#appendix-b-source-status-and-corrections), [research references](collective-inference.md#12-research-and-implementation-references). |
| How do minimal harnesses and runtime assurance affect the design? | [December 2026 research reconciliation](advanced-collective-research.md#27a-december-2026-update-model-directed-harnesses-and-runtime-assurance): Freehand, Keycard and all 35 Agent Baseline control IDs, with limitations and existing roadmap ownership. |
| How does the research become implementation work? | [Implementation path](collective-inference.md#11-implementation-path-and-decisions-still-open), [opportunity register](design-research.md#8-refined-opportunity-register), [advanced design-to-roadmap crosswalk](advanced-collective-research.md#appendix-a-design-to-roadmap-crosswalk). |

## 3. Shared interpretation rules

Use [the product direction](product.md) and [current scope](feature-map.md) to interpret proposals. Preserve study conditions and limitations. Keep proposals, measured results, illustrative examples and withdrawn claims distinct.
