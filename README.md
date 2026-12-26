# Apollo Cast

Apollo Cast is a local coding harness for Git projects. Run checks, delegate to supported installed agents and review patches. The [roadmap](TODO.md) adds direct model execution and live steering.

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

Use the [Research Lab](docs/research-lab.md) to compare approved work. See [coordination patterns](docs/assets/design/readme-intelligence-patterns.svg) and [illustrative tradeoffs](docs/assets/research/23_quality_cost_pareto_frontier.svg) for the design behind [planned strategy recommendations](TODO.md#4d-strategy-and-learning).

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

The first check needs no AI account. Before running an installed agent, [check its supported operations](docs/harness-qualification.md#metadata-only-runtime-check). See [current capabilities](docs/feature-map.md) and [release requirements](docs/human-verification.md).

<br>

<a name="explore-further"></a>

## 📚 Explore further

[Documentation index](docs/README.md) · [Research index](docs/research-index.md) · [Proposed experience for running a team](docs/swarm-ux.md)

<br>

<p align="center">
  <img src="docs/assets/design/readme-closing.svg" width="850" alt="The model is only the beginning. The future of intelligence is still unwritten. · Apollo Cast">
</p>
