# Project memory across sessions and models

[Current memory controls](run-engine.md#memory-in-chat) · [Index options](orchestration-review.md#retrieval-and-memory-are-different-decisions) · [Design and evidence](harness-comparison.md#how-long-conversations-survive)

**Available today.** A [recipient brief](run-engine.md#task-continuity-and-recurring-work) can show decisions, waits, prior runs and answers due. A [Markdown bundle](run-engine.md#project-note-exchange) supports reviewed note exchange. The richer return view below is a design example. No connector watches an external vault or automatically transfers a native session.

Apollo Cast should let a developer close the laptop, change models tomorrow and pick up the same engineering decision. The project keeps the reasoning, the evidence and the unfinished work. One owner stays responsible even when the developer asks other agents to investigate.

[Long-session context](harness-design.md#building-the-next-context) explains how to carry exact corrections and waiting work through compaction, a cold cache or a change of route. The [source comparison](harness-comparison.md#how-long-conversations-survive) separates session history from durable project knowledge.

## Coming back to work

Imagine you paused a change to an event producer. On Monday you reopen the task and select a different eligible model. The planned **Resume** view starts with this brief.

> **Keep older consumers working**
>
> The producer now writes both formats. We kept the old field because the billing consumer still reads it. See the migration decision and the reader at Friday’s revision.
>
> **Changed since Friday** · The consumer has moved to a new revision. Its compatibility is unknown.
>
> **Next** · Inspect the new reader before removing the old field. No changes have been sent.

Open the decision to see who made it, the affected revision, the exact source lines and the dissenting finding. If the consumer moved outside your allowed scope, Apollo withholds its details and flags the gap. You can keep the same owner, ask for an independent investigation or switch the execution route. Before approval, see exactly what each recipient will receive and remove an irrelevant note. A new model gets the authorized brief and can follow its citations. It needs no access to the former model's private session.

## What the cast remembers

[Saved preferences](run-engine.md#memory-in-chat) are available now. The broader decision and evidence model below describes the intended experience. See the [feature map](feature-map.md#agent-operations-and-everyday-use) for implemented boundaries.

| Layer | What persists | What the developer controls |
| --- | --- | --- |
| Task history | Goal, constraints, attempts, actions, receipts, open questions and uncertain effects | Inspect the timeline, resume or transfer ownership. A missing receipt stays unresolved until reconciled. |
| Project decisions | Rationale, alternatives, supporting and opposing evidence, applicable revisions and responsible owner | Pin, correct, supersede, retire or export a decision. A correction creates a new version with a link to the earlier one. |
| Code relationships | Cited definitions, references, likely dependents and tests tied to a snapshot | Follow a link from a decision to code. See where a trace becomes inference, where coverage ends and what changed. |
| Agent experience | Role-specific observations and proposed ways of working, with conditions and counterexamples | Keep a finding scoped, share it with selected members or approve a reusable procedure. Roll back a bad recommendation. |
| Next session | A short selection of currently relevant, permitted material | See why each item was selected, who will see it and what it costs in context. Exclude it once or retire it from reuse. |

**Sharing is deliberate.** Helpers contribute separately attributed findings. The owner proposes a synthesis and keeps disagreements visible. Concurrent edits to the same decision require reconciliation. An independent reviewer gets a separate view that withholds proposed answers. Project switches, access changes and redactions invalidate affected selections. Editing a summary cannot rewrite a receipt or grant an agent permission.

**Learning has a visible outcome.** After several migrations, Apollo might suggest “Check old readers before removing a field” and show the runs that motivated it. The developer can edit its applicability, accept it for this project or dismiss it. Consolidation can prepare suggestions within an enabled schedule and budget. Ordinary resume works without background model calls.

## Product choices

Build **portable project memory, scoped retrieval and a readable handoff** into Apollo. Keep evidence in the existing journal and memory lifecycle. Use a compact brief by default, then reveal signatures, source excerpts, callers and tests on demand. Let developers exchange selected decisions as linked Markdown. A full graph viewer, a wiki server and a particular model are unnecessary for this workflow.

| Influence | Product choice |
| --- | --- |
| Codebase Memory MCP | Optional local provider for broader impact discovery alongside SCIP and reviewed IntelliJ results. Keep provenance visible. |
| GitNexus | Design reference for showing each cross-service hop and ambiguous endpoint. |
| jCodeMunch | Design reference for progressive reading and explicit excerpt boundaries. |
| Obsidian | Support the plain Markdown folder convention. The app, sync and plugins remain optional. |
| CodeGraph | Adopt the distinction between when a decision applied and when it was recorded. Keep storage replaceable. |
| Anthropic | Keep searchable evidence beneath summaries. Curate the small portion loaded on resume and give each contribution a clear owner. |

See [task continuity](run-engine.md#task-continuity-and-recurring-work) for 2F.2, [the return path](swarm-ux.md#from-goal-to-review) for 3D.1 and 3D.3, and [reviewed lessons](research-lab.md#reusable-lessons-from-task-feedback) for P11.4f. R03 covers optional provider expansion.

## What Apollo already knows

| Question | Current evidence | Remaining uncertainty |
| --- | --- | --- |
| Where is this JVM symbol used? | [Navigation](../run_engine/navigation.py) freezes a scoped SCIP lookup for definitions, references or recorded implementations. An inspected IntelliJ query can instead supply name matches or incoming caller files. | A missing edge can mean incomplete coverage. Caller files alone cannot establish an exact call site or runtime binding. Wider IDE inspection requires separate consent. |
| What changed around this task? | [Repository map](../run_engine/repository_map.py) builds static hints from selected files and can inspect an approved candidate checkpoint. | Partial calls and imports cannot establish cross-service delivery. A committed index can miss candidate edits. |
| Why did a previous attempt choose this approach? | [Memory](../run_engine/memory.py) captures bounded context, saves cited claims, searches visible evidence and supports retirement and redaction. [Lifecycle fixtures](../tests/test_memory_lifecycle.py) cover conflicting claims, stale saves and reuse after authorization. | A saved observation can outlive its source. Sharing a role or model gives no entitlement to another attempt's evidence. |

[Navigation fixtures](../tests/test_navigation.py) cover scope, drift, duplicate requests and replay. A direct MCP session can see different state from a [reviewed report input](code-intelligence.md). Apollo freezes one query over 1–64 committed inputs and checks the binding and scope. Preserve restrictions on delegated and source-blind reports. Tool availability gives no permission to execute it.

## Upstream evidence and rights

Links pin the reviewed source revisions. Obsidian publishes living help pages. These are source and terms observations, with no installation, benchmark reproduction or clearance of dependencies, model weights or redistribution bundles. Recheck applicable rights before internal commercial trials, embedding or distribution. An MCP boundary alone grants no license.

### Codebase Memory MCP

The [project guide](https://github.com/DeusData/codebase-memory-mcp/blob/989b0bb76410ef0a421e2e6316c914ab47510542/README.md) describes indexed snapshot comparisons, change impact and related tests. Its [Java resolver](https://github.com/DeusData/codebase-memory-mcp/blob/989b0bb76410ef0a421e2e6316c914ab47510542/internal/cbm/lsp/java_lsp.c) implements overload selection in C using argument counts and type hints without running javac. The parity target in the comments is an aspiration. An overloaded interface method, injected Spring bean or dynamically selected consumer can defeat a static match.

**Try first for structural discovery.** Request a small ranked list of affected files and tests with paths explaining each hop. Check JVM identity against pinned source and SCIP or an authorized IDE observation. Skip automatic watchers, IDE setup and a second graph UI. The [MIT grant](https://github.com/DeusData/codebase-memory-mcp/blob/989b0bb76410ef0a421e2e6316c914ab47510542/LICENSE) permits commercial reuse subject to notice retention. Inspect the actual packaged components before bundling.

### GitNexus

The [cross-repository fixture](https://github.com/abhigyanpatwari/GitNexus/blob/0e4f6203dba700801f7623ba62771656cf44c46d/gitnexus/bench/cross-repo-trace/README.md) describes analysis of two generated repositories, HTTP contract extraction, group synchronization and a trace through the MCP tool. It separates method and route matches and documents ambiguity cases that need synthetic inputs. This is a useful test design. It provides no assurance for arbitrary Spring profiles, broker subscriptions or production traffic.

**Reuse the questions.** Show which two endpoints matched, on which revisions, by what rule and where the trace stops. Distinguish a matching topic string from a confirmed consumer. Keep the implementation out of the commercial default. [PolyForm Noncommercial 1.0.0](https://github.com/abhigyanpatwari/GitNexus/blob/0e4f6203dba700801f7623ba62771656cf44c46d/LICENSE) limits permitted purposes and the [maintainer](https://github.com/abhigyanpatwari/GitNexus/blob/0e4f6203dba700801f7623ba62771656cf44c46d/README.md) offers separate commercial terms. Do not assume internal business use qualifies.

### jCodeMunch

[Symbol retrieval](https://github.com/jgravelle/jcodemunch-mcp/blob/ed147c25333f15a7660440ca92cf78ecc8d275e0/src/jcodemunch_mcp/tools/get_symbol.py) distinguishes checking a cached body against its own recorded hash from checking against Git. Verification is optional. Neither establishes that a dirty working copy matches. The [outline tool](https://github.com/jgravelle/jcodemunch-mcp/blob/ed147c25333f15a7660440ca92cf78ecc8d275e0/src/jcodemunch_mcp/tools/get_file_outline.py) provides a starting point for narrow reads.

**Reuse the reading sequence.** Start with paths and signatures, then reveal the selected body, callers and tests. Expand to enclosing source if ambiguity remains. Show truncation and charge every expansion to the same budget. Bind the full source digest even when showing a slice. [Dual-Use v1.3](https://github.com/jgravelle/jcodemunch-mcp/blob/ed147c25333f15a7660440ca92cf78ecc8d275e0/LICENSE) limits redistribution and commercial use. Its freelance license excludes employer work and organizational systems. Skip code reuse or deployment without appropriate rights.

### Obsidian vaults

[Vaults](https://obsidian.md/help/data-storage) are local Markdown folders with separate application settings. [Graph view](https://obsidian.md/help/plugins/graph) visualizes links between notes. A backlink can explain a decision but cannot prove a code dependency. [Commercial support](https://obsidian.md/help/teams/license) is optional for app users. This does not establish redistribution rights for the app or plugins.

**Keep the format portable.** Offer a human-reviewed projection of one decision, rationale, alternatives, affected revision, owner and allowed citations. Treat an edited note as a new proposal. Require explicit selection and preview in both directions. Ignore settings, plugins and embedded instructions. Never follow links outside scope or silently export to synced folders. External copies may survive redaction. Keep the journal authoritative and require no app.

### CodeGraph and graph memory

Here CodeGraph means [codegraph-ai/CodeGraph](https://github.com/codegraph-ai/CodeGraph/blob/ae4b2e54fc8ce1c074523943fc750b20f68bf8aa/README.md). Its [temporal metadata](https://github.com/codegraph-ai/CodeGraph/blob/ae4b2e54fc8ce1c074523943fc750b20f68bf8aa/crates/codegraph-memory/src/temporal.rs) separates when a statement applied from when it was recorded or superseded and includes optional Git metadata. Those fields alone cannot detect invalidation across branches or guarantee that search removes retired material. The [Apache 2.0 license](https://github.com/codegraph-ai/CodeGraph/blob/ae4b2e54fc8ce1c074523943fc750b20f68bf8aa/LICENSE) allows commercial reuse with applicable license, notice and modification obligations.

**Reuse the distinction.** A decision recorded today may apply only to an earlier release. Show both dates and the exact source revision. Preserve competing explanations until evidence resolves them. Defer a graph database, embedding service and autonomous promotion of learned rules.

## What the research adds

Anthropic’s [The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory) describes organizing past sessions into notes, linked knowledge and selected context. In one evaluation, search plus a curated wiki reached 61% of graded criteria, search alone 53% and the wiki alone at best 48%. In a separate contract exercise, agents overwrote shared facts. Giving each contract its own page and preserving exact terms together improved coverage from 72% to 100%. Those changes were combined, so the result cannot isolate ownership alone. The practical lesson for Apollo is to keep the original evidence reachable and protect separate contributions. Generating a large wiki in the background carries a cost and showed uneven value across tasks.

[jCodeMunch reports](https://github.com/jgravelle/jcodemunch-mcp/blob/ed147c25333f15a7660440ca92cf78ecc8d275e0/README.md) **96.3% fewer tokens per lookup on average** across 15 lookups on Express, FastAPI and Gin versus grep and read. This excludes Apollo's existing navigation advantage and says little about end-to-end correctness, indexing cost or missed callers. GitNexus describes fixture assertions. Resolver targets and feature lists supply no comparable outcome measure. No head-to-head result against Apollo was established.

## Proposed evidence flow

For a change to an event producer, let the owner ask which consumers may break. Return a short chain of cited declarations, configuration and possible subscriptions. Label each link as recorded, inferred or unresolved. If a reviewer lacks access to a repository, withhold even its path and counts. Report incomplete coverage without exposing protected details. Delegate a bounded investigation only when it can resolve an ambiguity independently.

Keep source relationships, reviewed decisions, working context and execution history distinct. Attach repository, revision or approved candidate digest, provider version, query, permitted audience, locations, coverage and observation time to each derived result. Recheck visibility and source identity at retrieval and before reuse. Invalidate affected excerpts and cached summaries on drift, revocation or redaction. Preserve a contradiction as such. A suggestion may influence a plan only through existing review and approval. Keep hidden evaluation data and competing candidates isolated.

## When an optional provider earns its place

Prefer the existing map, cited memory and scoped navigation wherever they answer the question. A provider should uncover a missed dependency or reduce reading while preserving accuracy, access boundaries and revision freshness. Count confident mistakes and stale results before token savings. [Shared remote discovery](scientific-research.md#shared-graph-discovery-with-spannercg) remains a separate option.
