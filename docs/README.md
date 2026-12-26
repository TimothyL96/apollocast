# Apollo Cast documentation

Working on the repository with a coding agent? Start with [AGENTS.md](../AGENTS.md) for the reading order, authority boundaries, verification and handoff.

Follow the [illustrated workflow](workflow.md) from the first goal to a human decision. For planned changes, see [agent operations](design-research.md#agent-operations-across-runs), [everyday interaction](design-research.md#minimal-interface-for-everyday-work) and the [implementation sequence](../TODO.md#post-g11-closure-sequence).

New to Apollo Cast? The [quick start](../README.md#quick-start) opens the workbench. [Run your first check](../examples/README.md#run-your-first-check) to see how an assignment becomes a plan, a run, and a verified receipt. [Concepts](user-guide.md#a-small-vocabulary) explain the shared UI and CLI terminology.

## 🧭 Work through an assignment

| I want to… | Guide |
| --- | --- |
| Prepare a project, create an assignment, set up its crew, or reuse a team | [Project and Team Builder guide](user-guide.md) |
| Start an assignment from a tracker issue | [Import an issue](issue-intake.md#preview-and-import-one-issue) |
| Try the optional example crew voices | [Example crew voices](personas.md) |
| Design independent teams, directed channels, observers and compare candidates | [Typed collective execution](collective-execution.md) |
| Define job inputs, control parallel work, or run headlessly | [Plan and run an assignment](run-engine.md) |
| Understand why a job is held or grant an exact tool input | [Task readiness and scoped grants](readiness.md) |
| Understand who controls the model loop, context resets and account usage | [Direct connections and installed agents](harness-comparison.md) · [Plan limits, compaction and model performance](harness-control-and-performance.md) |
| Compare code search, IDE indexes, headless agents and graph tools | [Source comparison and local experiment](code-search-and-headless-agents.md) · [What to borrow](research-index.md#what-to-copy-and-where-to-differentiate) |
| See how a calling agent could ask for a team and revise its work | [Agent-managed teams and evidence reuse](agent-callable-teams.md) · [Open research questions](research-index.md#open-harness-questions) |
| Follow corrections, bursts and context resets through a task | [Planned harness behavior](harness-design.md) |
| See how a task should resume across models | [Project memory and developer controls](code-graphs-and-memory.md) (planned) |
| Find symbol references or caller files in a JVM project | [Code intelligence](code-intelligence.md) |
| Prepare a pinned check, inspect a receipt, or use MCP | [Tool catalog](tools.md) |
| Request a bounded Apollo review from a local external session | [Local MCP delegation](local-delegation.md) |
| Find installed AI agents, check versions and open native setup guides | [Integrations and platform support](platform-support.md#detect-your-installed-tools) |
| Find configured MCP servers and their last observed tools | [MCP inventory by harness](tools.md#find-mcp-servers-by-harness) |
| Save or replace an Anthropic Console API key for one project | [Provider access](harness-qualification.md#provider-access) |
| Watch the office, inspect a run's trace, or replay a handoff | [Live Office](live-office.md) · [Run trace](live-office.md#read-a-run-trace) |
| Register benchmark tasks, compare approved runs or reuse an experimental configuration | [Research Lab](research-lab.md) |
| Understand the competitive overlap and proposed everyday workflow | [Paperclip comparison](design-research.md#paperclip-and-live-office) and [interface direction](design-research.md#minimal-interface-for-everyday-work) |
| Review the exact candidate, return jobs, or amend approved inputs | [Review a run](run-review.md) |
| Download a reviewed summary or patch and verify it in a second checkout | [Export an approved handoff](issue-intake.md#export-an-approved-handoff) |

## 🧱 Current implementation and evidence

- [Feature and verification map](feature-map.md) links the actual user entry points, implementation boundaries, checks and known limits.
- [Contributor and regression guide](contributing.md) describes local verification, safe extension and handoff. The [repository-local runtime verification recipe](verification/SKILL.md) is executable guidance for humans and coding agents, not an automatically installed native skill.

- [Optional environment settings](../.env.example) lists the settings read from the process environment.
- [Cognitive foundation](cognitive-foundation.md) documents the optional bounded work contracts, version lineage, scoped retrieval and derived evidence, structured fresh retry and paired no-paid fixture.
- [Architecture](architecture.md) describes the local state and execution boundaries.
- [Live Office local API](live-office-api.md) documents the loopback requests and evidence references.
- [Platform and integration foundation](platform-support.md) explains current platform boundaries, local detection and the structured protocol candidate. [Native capability inventory](tools.md#inspect-native-capabilities) explains the G03-A descriptive manifests, explicit diagnostics, source freshness and profile preview boundaries.
- [Harness support and qualification](harness-qualification.md) records supported routes and evidence from live and synthetic trials.
- [Examples and recorded trials](../examples/README.md) includes reusable fixtures and an approved patch you can verify independently.
- [Open work](../TODO.md#post-g11-closure-sequence) tracks implementation. [Human verification](human-verification.md) covers qualification and release decisions.

<a name="project-history"></a>

## 📜 Project history

- [Decision log](project-history/apollo-decisions.md) explains why key decisions were made.
- [Audit ledger](project-history/apollo-audit-ledger.md) records what changed and how it was verified.

## 🧠 End-goal design and scientific research

New contributor or curious about the complete product? Start with the [product overview](../README.md#meet-apollo), then use the [research and design index](research-index.md) for the four core documents and focused studies. For the work sequence, use the [authoritative roadmap](../TODO.md).

| Reference | Why read it? |
| --- | --- |
| [Design research](design-research.md) | Product experience, native integration, configuration and UI concepts. |
| [Collective inference](collective-inference.md) | Runtime architecture, context, teams, decisions and verification. |
| [Scientific research](scientific-research.md) | Broad scientific foundations and the original diagram atlas. |
| [Advanced collective research](advanced-collective-research.md) | Mathematical optimization, information acquisition, reliability and controlled evaluation. |

### Topic shortcuts and research provenance

- [Design research](design-research.md) records the planned product direction, integration research and design decisions, including [proposed screen concepts](design-research.md#proposed-screen-concepts), [team and dependency views](design-research.md#reporting-hierarchy-and-work-dependencies-are-separate-views), [capability presets and inheritance](design-research.md#everyday-capabilities-consequential-actions-and-instruction-inheritance), [ACP/native capability selection](design-research.md#capability-first-integration-and-fallback), [native instruction controls](design-research.md#native-instruction-controls-are-route-specific), [shared provider identity](design-research.md#one-provider-multiple-harness-connections), [office building and capacity](design-research.md#building-and-room-views-for-concurrent-work-sessions), [managed versus native delegation](design-research.md#managed-team-versus-native-subagent-spawning), and [feature-map/verification guidance](design-research.md#maintain-a-feature-map-and-verification-skill). These are design references, not a statement of current support.
- [Collective inference and adaptive harness architecture](collective-inference.md) consolidates the research rationale, proposed context/decision/runtime architecture, strategy modes, non-LLM decision mechanisms, scientific evaluation, local observability, competitor references and Research Lab. It is a design and research record, not current support or a parallel backlog. The [HQ/Research Lab interaction design](design-research.md#apollo-hq-graph-inspection-and-research-lab) describes planned experiences; [TODO](../TODO.md) owns open implementation work.
- [Scientific foundations and research atlas](scientific-research.md) preserves the detailed scientific synthesis, original 25-vector-diagram package, study-specific results and limitations, algorithm catalogue, reproducible experimental design and links to the runtime/roadmap. New contributors should read the atlas for rationale, the design research for product behavior, collective inference for architecture and TODO for implementation authority. The [original diagram manifest](assets/research/README.md) indexes the supplied SVGs; all are concepts, not shipped screens or benchmark results.
- [Advanced collective-intelligence research](advanced-collective-research.md) preserves the final 30-section focused research pass and 10 additional original SVGs: information loss and acquisition, algorithm portfolios, metareasoning, resource scheduling, raw/procedural memory, calibrated judgment, mechanism reliability, causal experiments and efficient benchmarking. Read after the earlier atlas; its [roadmap crosswalk](advanced-collective-research.md#appendix-a-design-to-roadmap-crosswalk) explains existing task ownership and [source audit](advanced-collective-research.md#appendix-b-source-status-and-corrections) distinguishes checked, reported and withdrawn evidence. No parallel backlog or new mandatory service.
