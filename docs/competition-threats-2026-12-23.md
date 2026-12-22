# Apollo Cast competitive threats and startup assessment

| Field | Snapshot |
| --- | --- |
| Review date | 23 December 2026 (Singapore) |
| Apollo baseline | [9260179](https://github.com/TimothyL96/apollocast/commit/92601795fd706e00d8070d3990e80669971630a0) |
| Decision | Continue with a focused product trial. Commercial demand remains unproven. |
| Scope | Coding harnesses, swarm managers, context and memory, review, distribution and reuse rights |
| Evidence | Public release records, source, product documentation, community discussions and Apollo’s saved screens. No comparative installations, timed usability study, customer interviews or reproduced benchmarks. |
| Implementation owner | [Canonical roadmap](../TODO.md#post-g11-closure-sequence). This review records findings and hypotheses. |

## What Apollo Cast should do

**Manage a cast of coding agents from one task to one defensible decision.** A developer should be able to use the agents they already have, choose who owns the work, see what each helper knows, and review a result without reading every conversation.

A cast can have one active member. Keep the capable primary owner through delivery. Let the user direct a team explicitly or let Apollo suggest a specialist, parallel work or competing solutions when the expected benefit warrants the quota. The owner integrates findings. Optional delegation never removes a required independent check. Preserve the [four execution modes](architecture.md#planned-task-ownership-and-execution-modes) and the editable graph for advanced users.

**The commercial risk is distribution.** A vendor can add a button to an app its customers already use. Apollo asks them to discover, install, trust and maintain another product. A free plugin can solve a narrow problem before we finish an entire platform. Give developers value inside an existing workflow first. Consider an OpenCode extension or a pull-request integration only if it removes a measured adoption obstacle. Neither is a committed dependency.

## Competitive map

GitHub API counts observed during the review are rounded. [OpenCode](https://github.com/anomalyco/opencode) had about 235k stars, [Paperclip](https://github.com/paperclipai/paperclip) 124k, [Oh My OpenAgent](https://github.com/code-yeongyu/oh-my-openagent) 72k and [Apollo](https://github.com/TimothyL96/apollocast) zero. Stars reflect attention. They cannot tell us active usage, willingness to pay or retention. Private product adoption is unknown.

### OpenCode and its extensions

[OpenCode v2.6.7](https://github.com/anomalyco/opencode/releases/tag/v2.6.7) was the latest stable release observed. [Agents](https://opencode.ai/docs/agents/) combine models, instructions and permissions. Children start with separate context and report back in the background. The [December changelog](https://opencode.ai/changelog) describes two levels of delegation by default, worktree controls and desktop plugins for browser, terminal and review. Users can start in a conversation and customize later.

Distinguish [project instructions](https://opencode.ai/docs/config), [conversation compaction](https://opencode.ai/docs/compaction/) and [third-party persistent project memory](https://github.com/jadmadi/opencode-memory). A compacted conversation is different from a reviewed procedure learned across tasks. [Agent Office](https://github.com/shreyashp47/Agent-Office) visualizes activity. [Oh My OpenAgent](https://github.com/code-yeongyu/oh-my-openagent/blob/dev/docs/reference/configuration.md) adds specialist and concurrency controls. [OpenChamber](https://github.com/openchamber/openchamber) offers up to five alternative runs and Fusion. These are separate projects. Joint compatibility was not tested.

**Threat:** users can assemble much of Apollo incrementally. Compare against this stack as well as a bare CLI. A useful integration would let a developer bring an existing task into review without recreating its team.

### Google Antigravity

[Custom subagents](https://antigravity.google/docs/subagents/) have specialized instructions, model tiers and isolated conversation context, with workspace choices including worktrees. [Swarm](https://antigravity.google/docs/swarm/) is a preview with named workers, a live board and a verifier. [Boost](https://antigravity.google/docs/boost/) routes difficult investigation and implementation through iterative challenge and repair. [Teamwork](https://antigravity.google/docs/teamwork/) adjusts composition and review depth across milestones. At review time the mode comparison listed Boost and Teamwork on paid plans. Neither mode establishes equivalence to independent candidate selection on a fixed evaluator.

[Artifact review](https://antigravity.google/docs/artifact-review/) keeps feedback near the result. Google [describes a knowledge base](https://antigravity.google/blog/introducing-google-antigravity/), and its [migration guide](https://antigravity.google/docs/migration/jules/) documents durable rules and skills. Automatic memory precision and retention remain untested. [Pixel Agents](https://github.com/caavera/antigravity-pixel-agents) is a separate IDE extension.

**Threat:** the closest overlap with automatic swarm coordination. Test whether Apollo helps reviewers catch a wrong answer faster and decide when to avoid paying for another round.

### Paperclip

[Release v2026.1214.0](https://github.com/paperclipai/paperclip/releases/tag/v2026.1214.0) emphasizes operating larger teams. Reporting lines, ownership, budgets, recurring tasks, review stages and [isolated workspaces](https://docs.paperclip.ing/guides/projects-workflow/workspaces/) make persistent operations a strong incumbent capability. [Agent folders](https://github.com/paperclipai/paperclip-docs/blob/main/docs/guides/org/agents.md) can hold notes and files. The [experimental connectors](https://docs.paperclip.ing/connectors/memory-connectors/) distinguish read, write and deletion. The [source](https://github.com/paperclipai/paperclip/blob/29bc22ddac067503d792210435ae724a1485cf2b/packages/shared/src/memory-connectors.ts) lists Mem0, Zep, Supermemory, Cognee and Honcho. Availability says nothing about recall accuracy.

The dashboard and inbox organize decisions. [Agent Pixels](https://github.com/gcampton/Agent-Pixels) adds animated rooms. Our [earlier source review](design-research.md#paperclip-and-live-office) also found evaluation and review machinery. A configured stage alone cannot show who reviewed the result or what evidence they saw.

**Threat:** an organization already using Paperclip has little reason to rebuild its org chart. Show task-specific ownership, which independent checks ran, what changed since approval and which exception needs attention.

### Kiro

[Kiro workflows](https://kiro.dev/docs/workflows/) expose reusable graphs with sequences, loops, parallel branches, user-editable definitions and fresh context per step. Users can tune workflow delegation and inspect the plan tree. [Memory](https://kiro.dev/docs/memory/) includes a read-without-creating preference. [Autonomous mode](https://kiro.dev/docs/web/autonomous-mode/) can plan, delegate and open a pull request. An editable graph and automatic team creation are already competitive features. Compare the continuity of one owner against fresh-step workflows on a tightly coupled repair.

### Other routes to the same customer

| Alternative | What a buyer already gets | Consequence for Apollo |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/agent-teams) and [Codex](https://developers.openai.com/codex/subagents/) | Custom agents and parallel delegation. Claude teams remain experimental. Both document cross-session memory ([Claude](https://code.claude.com/docs/en/memory), [Codex](https://developers.openai.com/codex/memories/)). | A strong existing solo session is the primary baseline. |
| [Cursor](https://cursor.com/changelog/3-0) and [GitHub Copilot](https://github.blog/ai-and-ml/github-copilot/github-copilot-app-for-beginners-run-several-agents-at-once/) | Parallel development in existing workflows. Cursor can also [return visual evidence](https://cursor.com/en-US/blog/agent-computer-use). | Tie evidence to specific acceptance criteria and changes since review. |
| [Conductor](https://www.conductor.build/docs/concepts/parallel-agents), [Paradev, formerly Superset](https://github.com/ParadevAI/Paradev), [Vibe Kanban](https://github.com/BloopAI/vibe-kanban) | Independent coding workspaces and familiar task controls. | Make existing agent access useful before asking for advanced configuration. |
| [Agent Orchestrator](https://github.com/OrchestratorInc/agent-orchestrator), [Symphony](https://github.com/openai/symphony), [North Code](https://cohere.com/blog/introducing-north-code) | Different approaches to issue-driven execution, PR management and governance. | Measure the effort from issue to accepted change, including supervision. |
| [Harbor](https://docs.harborframework.com/core-concepts), [AWS Agent Cost Bench](https://github.com/aws-samples/sample-agent-cost-bench), [Harness²](scientific-research.md#contrastive-harness-refinement) | Independent evaluation infrastructure, cost comparisons or experimental harness refinement. | Reuse suitable evaluation formats. Show how past outcomes improve the next decision. |
| [Entire](https://entire.io/blog/the-entire-cli-how-it-works-and-where-its-headed), [CodeRabbit](https://www.coderabbit.ai/pricing), [AgentProof](https://github.com/RengGyu/AgentProof), [AgentAttest](https://github.com/AuroraAeon/agentattest) | Session provenance, review or requirement-level evidence. The last two are small reference projects. | A receipt alone is easy to imitate. Demonstrate better decisions and fewer missed regressions. |

## Where Apollo stands

The [feature map](feature-map.md) documents a shared scheduler, scoped inputs, editable graphs, controlled exchanges, candidate comparison, delivery receipts and replay. [Saved memory views](cognitive-foundation.md#preserve-selected-findings-and-contradictions) can retain findings and contradictions. [Strategy advice](research-lab.md#experimental-optimization-g10) currently uses constrained local-check evidence. Reliable cross-vendor routing, long-lived task ownership and sustained reviewer savings remain unproven.

The [saved goal screen](assets/workflow/apollo-cast-guided-goal.png) asks for configuration, outcome, success criteria and a starting profile. The [team screen](assets/workflow/apollo-cast-team-builder.png) makes relationships memorable. The [Office](assets/workflow/apollo-cast-office-durable.png) shows who is waiting. Lead with a real repository task, retain the CSV sample as an account-free alternative and let the user open the Cast when useful. Keep the owner, helper scopes, quota, latest evidence and next decision visible through both room and list. Avoid rewarding motion or number of active agents.

### Why compatibility comes first

The [restricted Codex route](../run_engine/adapters.py#L274) checks for exactly `0.166.0`. [OpenAI had released 0.179.0](https://github.com/openai/codex/releases/tag/rust-v0.179.0) by this snapshot. The baseline already rejects that version before live use. Git traces the check to the [initial import](https://github.com/TimothyL96/apollocast/commit/a1aab92), which cannot identify the original designer. [Offline fixtures](../tests/test_harness_adapters.py) simulate versions. They do not require installing the pinned CLI.

The useful distinction is between qualifying an adapter and freezing a particular approved run. A CLI upgrade may change permissions, hooks, structured output or authentication behavior. One equality check across all operations makes routine upgrades unnecessarily disruptive. [2F.0](../TODO.md#batch-2f-agent-operations) will let compatible installations establish support per operation while keeping each approval bound to the executable and behavior reviewed. No new version is qualified by this document.

## User complaints as product hypotheses

In the [2026 Stack Overflow survey](https://survey.stackoverflow.co/2026/ai/data/ai-trust), 48% of 14,304 respondents selected trust conditional on easy verification. This is a signal about verification, not purchase intent. The discussion threads below are anecdotes with selection bias. They identify problems to investigate.

| Reported friction | What the Cast should do | Measure |
| --- | --- | --- |
| [Parallel work floods the review queue](https://www.reddit.com/r/ClaudeCode/comments/1ykzjbf/how_do_you_keep_up_with_parallel_coding_agents/) | Group related changes into one decision with the current diff, evidence gaps and next action. Invalidate stale approval. | Reviewer minutes, interruptions and wrong approvals |
| [Solo work can outperform delegation](https://www.reddit.com/r/opencode/comments/1yaaxpm/should_i_use_subagents_by_default/) | Keep the primary agent active. Explain the specific benefit and cost of adding a helper. | Matched solo success, total cost and unnecessary helper calls |
| [Swarm context loss and quota pressure](https://www.reddit.com/r/google_antigravity/comments/1xstsji/whats_your_experience_with_swarm/) | Preserve a scoped handoff, reveal duplicate investigation, keep independent reviewers blind where required and reserve verification capacity. | Repeated lookups, missed constraints, lost context and quota exhaustion |
| [Maintaining another management system](https://www.reddit.com/r/ClaudeCode/comments/1ycp828/has_anyone_used_paperclip_to_keep_track_of/) | Derive status from real execution events. Recover the task and pending decision after restart without manual status entry. | Setup effort, status corrections and voluntary repeat use |

## Reuse rights and distribution

At the baseline Apollo was public with no tracked project license or recognized GitHub license. [GitHub’s guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository) explains default copyright and the platform rights to view and fork public repositories. Public visibility alone supplies no general permission to redistribute, modify or sell Apollo code. Copyright generally protects expression, while others can independently implement the underlying ideas and methods ([US Copyright Office overview](https://www.copyright.gov/help/faq/faq-protect.html)). Patent, trademark, contractual and jurisdiction-specific questions require separate analysis.

For inbound reuse, [OpenCode](https://github.com/anomalyco/opencode/blob/dev/LICENSE) and [Paperclip](https://github.com/paperclipai/paperclip/blob/master/LICENSE) use [MIT](https://opensource.org/license/mit) at the repository level. Covered code can be used commercially with the required copyright and permission notices in copies or substantial portions. For [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) material, include the license, mark modified files, preserve relevant notices and handle any applicable NOTICE file. Check the exact component, version, dependencies, assets, branding and service terms before reuse. Do not assume a public repository, plugin or proprietary product grants the same rights.

**Decision after the review.** Apollo adopted [MIT + NO CLAUDE (MITNC-1.0)](../LICENSE), based on the [upstream template](https://github.com/the-shop/mitnc/blob/c60939f0d38bcd3368c16680de33d2cf96adb87a/LICENSE). Independent users can reuse and sell covered work subject to the notice and exclusion terms. The exclusion follows redistributions and derivatives. It targets Anthropic and related parties as defined in Section 2. Other eligible competitors may still fork the product. This custom license is source-available and falls outside the [Open Source Definition, section 5](https://opensource.org/osd). Distribution, trust and measured results remain important.

## Commercial test

Start with teams of roughly 5–30 developers already using more than one coding tool. Interview the maintainer who decides whether a patch is safe. Ask them to demonstrate a recent review bottleneck and what they already pay to solve it. A personal tool may struggle to command a premium when [Conductor](https://www.conductor.build/docs/reference/harnesses) is free with separate harness costs. [CodeRabbit](https://www.coderabbit.ai/pricing) illustrates an existing budget for review. Explore a free local entry point, a paid individual tier at USD 15–25 a month and team controls at USD 30–50 per developer per month. These are interview prompts, not validated prices.

Start with ten design partners and a screening set of 30 maintenance tasks. Compare the [matched strong solo baseline](research-lab.md#comparing-orchestration-with-a-strong-solo-agent), each team’s existing workflow and Apollo. Include OpenCode with extensions, Antigravity, Kiro and Paperclip where actually used. Separate unmatched product trials from controlled model comparisons. Measure first useful result, reviewer time, wrong approvals, hidden regressions, cost, quota and repeated use. Validate gains on held-out projects before wider claims.

Proposed decision signals include a first useful task within five minutes, at least five partners choosing Apollo again and three teams willing to pilot at a stated price. Aim for 25% less reviewer time or 20% lower measured cost at comparable correctness. Track a 30% relative reduction in incorrect approvals only with enough failures to estimate it. Report denominators and uncertainty. A small pilot cannot establish safety. If teams prefer the tools they already have and Apollo adds supervision, narrow the product to the one integration or review step they would retain. If none earns repeat use, reconsider further platform investment.
