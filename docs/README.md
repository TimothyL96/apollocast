# Apollo Cast guides

**First time here?** [Run the sample](../README.md#quick-start), then [follow the screens](workflow.md). You can reach a verified receipt without an AI account. For a quick introduction to agents, jobs and runs, use the [glossary](user-guide.md#a-small-vocabulary).

[What Apollo is for](product.md) · [What works today](feature-map.md) · [What remains open](../TODO.md) · [Research and comparisons](research-index.md)

## Work through an assignment

| I want to… | Start here |
| --- | --- |
| Learn by doing | [Local CSV check](../examples/README.md#run-your-first-check) · [Headless example](../examples/README.md#run-the-first-check-headlessly) · [Correction after restart](../examples/README.md#follow-a-correction-through-a-restart) |
| Use my own repository | [Project setup](user-guide.md#set-up-a-project) · [Switch projects](user-guide.md#switch-between-prepared-projects) · [Import an issue](issue-intake.md#preview-and-import-one-issue) |
| Choose how the work runs | [Local, direct or installed](user-guide.md#choose-a-local-or-native-route) · [Platform support](platform-support.md) · [Supported versions and evidence](harness-qualification.md) |
| Add a specialist or design a team | [Team Builder](user-guide.md#configure-seats-in-crew-portrait) · [Reusable profiles](user-guide.md#save-and-reuse-a-team) · [Optional crew voices](personas.md) |
| Decide who sees what | [Seat inputs](user-guide.md#choose-what-each-seat-receives) · [Channels, observers and dependencies](collective-execution.md) · [Work limits and evidence](cognitive-foundation.md) |
| Review the plan or fix a blocker | [Plan and run](run-engine.md) · [Job readiness and grants](readiness.md) · [Shared limits](run-engine.md#shared-account-limits) |
| Follow or redirect active work | [Live Office](live-office.md) · [Steer or queue](workflow.md#follow-ups-and-blockers) · [Pause, retry and recovery](run-engine.md#pause-retry-and-recover) |
| Return to a task | [After an interruption](workflow.md#return-after-an-interruption) · [Tasks and owners](run-engine.md#tasks-and-project-agents) · [Scheduling](run-engine.md#task-continuity-and-recurring-work) |
| Control what carries forward | [Memory in chat](run-engine.md#memory-in-chat) · [Private context](run-engine.md#project-notes-and-compact-context) · [Reviewed Markdown exchange](run-engine.md#project-note-exchange) |
| Decide whether to accept a change | [Compare candidates](decision-policies.md) · [Review or request changes](run-review.md) · [Export a handoff](issue-intake.md#export-an-approved-handoff) · [Verify a recorded patch](../examples/0006-release-notes/README.md#verify-the-recorded-export) |
| Compare approaches | [Research Lab](research-lab.md) · [Experimental advice](research-lab.md#experimental-optimization-g10) · [Success measures](product.md#how-we-would-know) |

## Connect tools and agents

- **Model access.** [Direct API settings](run-engine.md#direct-api-execution), [installed tools](platform-support.md#detect-your-installed-tools), [native project key](harness-qualification.md#provider-access) and [optional environment variables](../.env.example). Each connection has its own account and limits.
- **Checks and navigation.** [Tool catalog](tools.md), [project-owned checks](tools.md#run-a-project-owned-python-check) and [JVM symbol references and callers](code-intelligence.md).
- **Model Context Protocol (MCP).** [Inspect configured servers](tools.md#find-mcp-servers-by-harness), [grant a specific check](tools.md#grant-one-native-codex-check) or [accept a bounded proposal from a local client](local-delegation.md). These are separate permissions.

## Current implementation and evidence

| Question | Authoritative guide |
| --- | --- |
| What is implemented and where are the tests? | [Feature map](feature-map.md) links mechanisms, entry points and coverage. [Architecture](architecture.md) explains data and execution boundaries. [Loopback API](live-office-api.md) documents the web interface. |
| How should I contribute or reproduce an example? | [Contributor guide](contributing.md) · [Verification recipe](verification/SKILL.md) · [Agent instructions](../AGENTS.md) |
| Which routes have actually been tried? | [Qualification matrix](harness-qualification.md) distinguishes historical live runs, local fixtures and unsupported operations. [Human verification](human-verification.md) owns release acceptance. |
| What is proposed? | [Product direction](product.md) defines the goal. [Open work](../TODO.md) is the single backlog. Research suggestions alone authorize no changes. |

## End-goal design and scientific research

Start with the [current comparison](orchestration-review.md) or [research index](research-index.md). Follow the topic links to [harness design](harness-design.md), [interface studies](swarm-ux.md), [team requests](agent-callable-teams.md) and the [original scientific diagrams](assets/research/README.md). Dated studies describe the revision under review. Use the feature map for current behavior.

### Topic shortcuts and research provenance

[Reading routes](research-index.md#2-reading-routes) · [Reference maintenance](design-research.md#maintain-a-feature-map-and-verification-skill) · [Source corrections](advanced-collective-research.md#appendix-b-source-status-and-corrections) · [Study limitations](research-index.md#3-shared-interpretation-rules)

## Project history

- [Decision log](project-history/apollo-decisions.md) records why a choice was made and later changes in direction.
- [Audit ledger](project-history/apollo-audit-ledger.md) preserves dated results, blockers and [original acceptance criteria](project-history/apollo-audit-ledger.md#dependency-ordered-delivery-packets).
