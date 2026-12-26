# Apollo Cast

Apollo Cast is a local coding harness for Git projects. Give one agent a goal, [add corrections and questions](docs/workflow.md#follow-ups-and-blockers) while it works and return to the same task after a restart. Delegate a second opinion or split work across a team when that helps. Review the patch and independent checks before accepting it.

[Quick start](#quick-start) · [Screen-by-screen guide](docs/workflow.md) · [Examples](examples/README.md) · [Documentation](docs/README.md) · [Open work](TODO.md) · [License](LICENSE)

Apollo Cast is source-available under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE). It excludes Anthropic and other parties defined in Section 2. Independent users may choose their tools subject to the license terms. Redistributors must preserve the notices and exclusion.

![Live Office with four team members, one active attempt and Vega waiting for a prerequisite](docs/assets/workflow/apollo-cast-office-durable.png)

*Live Office during a synthetic export investigation. Select a team member to inspect their task, inputs and evidence.*

## Why Apollo?

When you send “tell me why first, then change the parser and keep the flag”, the explanation and the edit need separate outcomes. Apollo keeps the original messages, the answers still due and the evidence for each change. [Direct model calls and installed agents](docs/harness-qualification.md) use the same task record.

## Meet Apollo

| [Choose a team](docs/workflow.md#2-team-and-work) | [Review the plan](docs/workflow.md#3-review-and-start) |
| --- | --- |
| ![Crew Portrait and the selected member’s assignment](docs/assets/workflow/apollo-cast-team-builder.png) | ![Plan preview listing tasks, access and readiness](docs/assets/workflow/apollo-cast-plan-preview.png) |
| Assign a task, choose a runtime and decide which inputs each member receives. | Check file scope, dependencies and permissions before starting work. |

Try a [local check](examples/README.md#run-your-first-check), [investigate with a small team](examples/README.md#investigate-with-a-small-team) or [review a patch](examples/README.md#deliver-a-small-reviewed-patch). Native jobs require a supported installation and an authorized account. See the [harness matrix](docs/harness-qualification.md) for tested limits.

## Beyond orchestration

Use the [Research Lab](docs/research-lab.md) to compare approved work. See [coordination patterns](docs/assets/design/readme-intelligence-patterns.svg) and [illustrative tradeoffs](docs/assets/research/23_quality_cost_pareto_frontier.svg) alongside [experimental recommendations](docs/research-lab.md#experimental-optimization-g10).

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

Review the setup preview before `--apply`. Keep the terminal open. In **Setup**, choose **Try a sample**. If a draft is open, choose **New goal** first. [Follow the browser-first walkthrough](examples/README.md#run-your-first-check) through preview, approval, Start and the verified receipt. The same workflow works [headlessly](examples/README.md#run-the-first-check-headlessly).

*Apollo coordinates locally. Model and tool access, usage limits and charges depend on your configured connections.*

**What you can use today**

| Workflow | Current boundary |
| --- | --- |
| Task continuity | One owner across attempts, ordered corrections and follow-ups, [reviewed project notes](docs/run-engine.md#project-notes-and-compact-context) and [shared account limits](docs/run-engine.md#shared-account-limits). |
| Model connections | [Installed agents](docs/harness-qualification.md) keep their native loop. [Direct API](docs/run-engine.md#direct-api-execution) uses a separate key and Apollo’s scoped tools. Live direct qualification remains open. |
| Guided checks and delivery | Saved assignments, exact plan approval, separate Start, local checks and receipts; scoped native reports/edits and reviewed patch export on supported routes. |
| Custom teams and Live Office | Typed graphs, nested groups, directed disclosures, bounded request/reply, observers, candidate review and replay. Only explicitly approved adaptive actions and managed descendant allowances can run. |
| Research Lab | Immutable benchmark records, paired/multi-arm/factorial local-check experiments, retained candidate comparisons, screened tasks and experimental strategy advice with reviewed promotion and fallback. |

The first check needs no AI account. Before running an installed agent, [check its supported operations](docs/harness-qualification.md#metadata-only-runtime-check). See [current capabilities](docs/feature-map.md) and [release requirements](docs/human-verification.md).

<br>

<a name="explore-further"></a>

## 📚 Explore further

[Documentation index](docs/README.md) · [Research index](docs/research-index.md) · [Designing the team experience](docs/swarm-ux.md)

<br>

<p align="center">
  <img src="docs/assets/design/readme-closing.svg" width="850" alt="The model is only the beginning. The future of intelligence is still unwritten. · Apollo Cast">
</p>
