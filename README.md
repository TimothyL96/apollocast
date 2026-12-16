<div align="center">

# 🚀 Apollo Cast

<p><sup><i>Evolved from <a href="https://github.com/TimothyL96/cursor-orchestration">cursor-orchestration</a>.</i> 🌱</sup></p>

<p>
  <strong>Your AI. Your architecture.</strong>
  <br>
  An intelligence-first AI harness for software engineering, from a single agent to entire networks.
</p>

<p><sub><i>Inspired by Apollo, the Greek god of light and leader of the nine Muses: illuminating new paths to intelligence.</i> ☀️</sub></p>

[Explore Apollo](#why-apollo) · [Get started](#quick-start) · [Documentation](#explore-further) · [Roadmap](TODO.md)

</div>

<p align="center">
  <img src="docs/assets/design/readme-intelligence-patterns.svg" width="950" alt="Five intelligence patterns: hierarchy, peer network, hybrid coordination, competing teams with separate selection, and a scoped observer outside the reporting hierarchy">
  <br>
  <i>Shape your crew, instructions, context and connections.</i>
</p>

<br>

## Why Apollo?

**Intelligence is more than the model.** Context gets lost, work gets repeated, and more agents can mean more overhead, not better answers.

We're building Apollo as a **fully customizable and adaptive system** to get more out of the AI you already have.

| Capability | What it unlocks |
| --- | --- |
| 🧠 **Context Engine** | Recover context and reuse knowledge and evidence across sessions. |
| 🕸️ **Intelligence Graph** | Shape teams, branches, observers and knowledge flow. |
| ⚡ **Adaptive Engine** | Opt into live adaptation: activate specialists, redirect work and reallocate compute. |
| 🛰️ **Apollo HQ** | Follow agents, decisions, evidence and costs in a live visual workspace. |
| 🔬 **Research Lab** | Run experiments, measure outcomes and discover better strategies. |
| 🎛️ **Make it yours** | Mix models, harnesses, tools, roles and instructions in reusable profiles. |

<br>

## Meet Apollo

**Imagine a stubborn bug.** (Target workflow)

One team reproduces it; another challenges the diagnosis. An observer spots missing evidence. With adaptation enabled, Apollo brings in a specialist. An independent reviewer checks the fix.

Start with a ready-made or saved profile, or design your own. Keep the team fixed or opt into the supported bounded adaptive policies. Work from your terminal or follow recorded progress in Apollo HQ.

<p align="center">
  <img src="docs/assets/design/readme-live-office.webp" width="850" alt="Apollo HQ concept art: a creative AI engineering studio with individual workstations, collaborative tables, and an observer on the mezzanine">
  <br>
  <i>Apollo HQ · Live Office concept</i>
</p>

<br>

## 🔬 Beyond orchestration

**What happens when intelligence learns to organize itself?**

Compare single agents, fresh sessions and entire teams under controlled conditions. Measure quality, reliability, cost and time to discover better strategies.

<p align="center">
  <img src="docs/assets/research/23_quality_cost_pareto_frontier.svg" width="420" alt="Illustrative quality and compute tradeoffs among alternative configurations">
  <br>
  <i>Illustrative tradeoffs, not measured Apollo results.</i>
</p>

**🧬 Inspired by nature. Engineered with science.**

Neuroscience, biology and evolution inspire how Apollo explores, remembers and adapts.

Computer science, classical AI, information theory, decision theory and mathematical optimization turn those ideas into testable mechanisms.

Collective intelligence, swarm behavior and organizational principles guide how independent minds specialize, collaborate and converge.

<br>

<a name="quick-start"></a>

## 🚀 Quick start

**Try the current checkout.** Requires Git and Python 3.8+; no AI account is needed for the first local check. Use `python3` on macOS/Linux or `py -3` on Windows (or `python` if it resolves to a supported Python).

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
