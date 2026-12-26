# Apollo Cast documentation

Working on the repository with a coding agent? Start with [AGENTS.md](../AGENTS.md) for the reading order, authority boundaries, verification and handoff.

Start with the [quick start](../README.md#quick-start), [first check](../examples/README.md#run-your-first-check) or [illustrated workflow](workflow.md). See [the product overview](../README.md#meet-apollo) and [terms used in the UI and CLI](user-guide.md#a-small-vocabulary).

## 🧭 Work through an assignment

| I want to… | Guide |
| --- | --- |
| Prepare a project, create an assignment, set up its crew, or reuse a team | [Project and Team Builder guide](user-guide.md) |
| Start an assignment from a tracker issue | [Import an issue](issue-intake.md#preview-and-import-one-issue) |
| Try the optional example crew voices | [Example crew voices](personas.md) |
| Design independent teams, directed channels, observers and compare candidates | [Typed collective execution](collective-execution.md) |
| Define job inputs, control parallel work, or run headlessly | [Plan and run an assignment](run-engine.md) |
| Resume a task, group pending messages or manage a schedule | [Tasks and ownership](run-engine.md#tasks-and-project-agents) · [Continuity](run-engine.md#task-continuity-and-recurring-work) |
| Trace harness, code search, memory and team decisions to their sources | [Design and research by question](research-index.md#what-to-copy-and-where-to-differentiate) |
| Understand why a job is held or grant an exact tool input | [Task readiness and scoped grants](readiness.md) |
| Find symbol references or caller files in a JVM project | [Code intelligence](code-intelligence.md) |
| Prepare a pinned check, inspect a receipt, or use MCP | [Tool catalog](tools.md) |
| Request a bounded Apollo review from a local external session | [Local MCP delegation](local-delegation.md) |
| Find installed AI agents, check versions and open native setup guides | [Integrations and platform support](platform-support.md#detect-your-installed-tools) |
| Find configured MCP servers and their last observed tools | [MCP inventory by harness](tools.md#find-mcp-servers-by-harness) |
| Save or replace an Anthropic Console API key for one project | [Provider access](harness-qualification.md#provider-access) |
| Watch the office, inspect a run's trace, or replay a handoff | [Live Office](live-office.md) · [Run trace](live-office.md#read-a-run-trace) |
| Register benchmark tasks, compare approved runs or reuse an experimental configuration | [Research Lab](research-lab.md) |
| Explore the proposed first run, visual design and swarm controls | [Interaction guide](swarm-ux.md) · [Paperclip and other precedents](swarm-ux.md#what-to-copy) |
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
- [Implementation status](../TODO.md) links to the current decisions and evidence gaps. [Human verification](human-verification.md) covers qualification and release decisions.

<a name="project-history"></a>

## 📜 Project history

- [Decision log](project-history/apollo-decisions.md) explains why key decisions were made.
- [Audit ledger](project-history/apollo-audit-ledger.md) records what changed and how it was verified.

## 🧠 End-goal design and scientific research

[Research index](research-index.md) · [Open questions](research-index.md#open-harness-questions) · [Diagram manifest](assets/research/README.md)

### Topic shortcuts and research provenance

[Design references](research-index.md#2-reading-routes) · [Maintenance guidance](design-research.md#maintain-a-feature-map-and-verification-skill) · [Source audit](advanced-collective-research.md#appendix-b-source-status-and-corrections)
