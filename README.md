# Apollo Cast

Plan software work in a local Git project, assign tasks to coding agents, and review the evidence before exporting a patch. Start with a CSV check that needs no AI account.

[Quick start](#quick-start) · [Screen-by-screen guide](docs/workflow.md) · [Examples](examples/README.md) · [Documentation](docs/README.md) · [Roadmap](TODO.md) · [License](LICENSE)

Apollo Cast is source-available under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE). It excludes Anthropic and other parties defined in Section 2. Independent users may choose their tools subject to the license terms. Redistributors must preserve the notices and exclusion.

![Live Office with four team members, one active attempt and Vega waiting for a prerequisite](docs/assets/workflow/apollo-cast-office-durable.png)

*Live Office during a synthetic export investigation. Select a team member to inspect their task, inputs and evidence.*

## Why Apollo?

A report can describe what an agent thinks happened. A check can test a specific claim against committed files. Apollo keeps those results separate, records the exact work you approved and lets a reviewer decide whether a change is ready to export.

## Meet Apollo

| [Choose a team](docs/workflow.md#2-team-and-work) | [Review the plan](docs/workflow.md#3-review-and-start) |
| --- | --- |
| ![Crew Portrait and the selected member’s assignment](docs/assets/workflow/apollo-cast-team-builder.png) | ![Plan preview listing tasks, access and readiness](docs/assets/workflow/apollo-cast-plan-preview.png) |
| Assign a task, choose a runtime and decide which inputs each member receives. | Check file scope, dependencies and permissions before starting work. |

Try a [local check](examples/README.md#run-your-first-check), [investigate with a small team](examples/README.md#investigate-with-a-small-team) or [review a patch](examples/README.md#deliver-a-small-reviewed-patch). Native jobs require a supported installation and an authorized account. See the [harness matrix](docs/harness-qualification.md) for tested limits.

## Beyond orchestration

The [Research Lab](docs/README.md) supports controlled comparisons. Broader strategy optimization remains on the [roadmap](TODO.md). The [research index](docs/research-index.md) separates design proposals and illustrative results from shipped behavior. Explore the diagrams of [coordination patterns](docs/assets/design/readme-intelligence-patterns.svg) and [illustrative quality and cost tradeoffs](docs/assets/research/23_quality_cost_pareto_frontier.svg).

The [roadmap](TODO.md) keeps installed coding agents and adds an [Apollo-controlled coding loop](docs/harness-design.md) for direct model connections. Both will let one owner track corrections, queued requests and evidence through a restart. Today Apollo runs local checks and wraps supported agents. Direct model calls and live steering are planned.

The [Batch 4 goal](TODO.md#post-g11-closure-sequence) is to recommend a suitable way to tackle a task and explain the tradeoffs before you approve it. For a small change, one coding agent may be enough. For a risky change, a second proposal or an independent check may earn its cost. [How we would compare these approaches](docs/design-research.md#where-apollo-could-earn-repeat-use).

<a name="quick-start"></a>

## 🚀 Quick start

Install Git and Python 3.8 or later. On macOS or Linux use the commands below. On Windows replace `python3` with `py -3` or a supported `python`. Skip the clone step if you already have the checkout.

```sh
git clone https://github.com/TimothyL96/apollocast.git apollo-cast
cd apollo-cast
python3 -I orchestrate.py doctor
python3 -I orchestrate.py prepare --select workspace
python3 -I orchestrate.py prepare --select workspace --apply
python3 -I orchestrate.py ui --open
```

Review the setup preview before `--apply`. Keep the terminal open, choose **Setup → Team builder → Start guided goal**, select **Local CSV check**, and use **Fill Apollo sample inputs**. [Follow the browser-first walkthrough](examples/README.md#run-your-first-check) through preview, approval, Start and the verified receipt. The same workflow works [headlessly](examples/README.md#run-the-first-check-headlessly).

*Apollo coordinates locally. Model and tool access, usage limits and charges depend on your configured connections.*

**What you can use today**

| Workflow | Current boundary |
| --- | --- |
| Guided checks and delivery | Saved assignments, exact plan approval, separate Start, local checks and receipts; scoped native reports/edits and reviewed patch export on supported routes. |
| Custom teams and Live Office | Typed graphs, nested groups, directed disclosures, bounded request/reply, observers, candidate review and replay. Only explicitly approved adaptive actions and managed descendant allowances can run. |
| Research Lab | Immutable benchmark records, paired/multi-arm/factorial local-check experiments, retained candidate comparisons, screened tasks and experimental strategy advice with reviewed promotion and fallback. |

The first check does not require native inference. To use an installed CLI, [check the selected runtime](docs/harness-qualification.md#metadata-only-runtime-check) before approving a job. Native execution, broader adaptive coordination, procedural learning and full cross-platform/browser acceptance still have [qualification limits](docs/harness-qualification.md) and [open requirements](TODO.md). The illustrations above are concepts, not captured product screens or measured performance. [Current capability map](docs/feature-map.md). The original G01-G11 implementation checkpoints are complete; full acceptance is not. The [remaining work sequence](TODO.md#post-g11-closure-sequence) tracks implementation. [Human verification](docs/human-verification.md) covers manual checks and release review.

<br>

<a name="explore-further"></a>

## 📚 Explore further

[Documentation index](docs/README.md) · [Research index](docs/research-index.md)

| Product & architecture | Science & research |
| --- | --- |
| [Product design](docs/design-research.md) | [Scientific research](docs/scientific-research.md) |
| [Collective inference](docs/collective-inference.md) | [Advanced collective research](docs/advanced-collective-research.md) |

<br>

<p align="center">
  <img src="docs/assets/design/readme-closing.svg" width="850" alt="The model is only the beginning. The future of intelligence is still unwritten. · Apollo Cast">
</p>
