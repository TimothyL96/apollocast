# Code graphs and durable project memory

**Reviewed 2026-12-23** · Apollo baseline `6317bb8` · Static source review · Optional [R03](../TODO.md) research

**Recommendation.** First find out whether a task owner misses affected code or spends too much context rediscovering it. For missed dependencies, try Codebase Memory MCP on a public fixture. For oversized reads, first try shorter excerpts using existing evidence. For lost decisions, try a reviewed Markdown note. Each solves a different problem. No provider, background indexing, vault import or new batch is approved here.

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

## Reported results and limits

[jCodeMunch reports](https://github.com/jgravelle/jcodemunch-mcp/blob/ed147c25333f15a7660440ca92cf78ecc8d275e0/README.md) **96.3% fewer tokens per lookup on average** across 15 lookups on Express, FastAPI and Gin versus grep and read. This excludes Apollo's existing navigation advantage and says little about end-to-end correctness, indexing cost or missed callers. GitNexus describes fixture assertions. Resolver targets and feature lists supply no comparable outcome measure. No head-to-head result against Apollo was established.

## Proposed evidence flow

For a change to an event producer, let the owner ask which consumers may break. Return a short chain of cited declarations, configuration and possible subscriptions. Label each link as recorded, inferred or unresolved. If a reviewer lacks access to a repository, withhold even its path and counts. Report incomplete coverage without exposing protected details. Delegate a bounded investigation only when it can resolve an ambiguity independently.

Keep source relationships, reviewed decisions, working context and execution history distinct. Attach repository, revision or approved candidate digest, provider version, query, permitted audience, locations, coverage and observation time to each derived result. Recheck visibility and source identity at retrieval and before reuse. Invalidate affected excerpts and cached summaries on drift, revocation or redaction. Preserve a contradiction as such. A suggestion may influence a plan only through existing review and approval. Keep hidden evaluation data and competing candidates isolated.

## Small comparison before adoption

1. **Freeze six public or synthetic cases.** Use an overloaded JVM method, conditional Spring binding, changed caller after indexing, two services sharing a route with different HTTP methods, an ambiguous event subscription and a superseded decision. Include an out-of-scope decoy and a revoked note. Independently label required and forbidden evidence, acceptable uncertainty and expected decisions before running.
2. **Pair each case twice in reversed order.** Use one strong owner with fresh sessions, identical model, budget, allowed sources and acceptance checks. Start from the current scoped map, cited memory and pinned SCIP where applicable. Record reviewed IntelliJ separately when available and hold it constant within each pair. Mark unavailable routes explicitly. Change one factor per pair. Compare local graph hints on structural cases, excerpt ordering on lookup cases and equivalent linked Markdown on the decision case. Keep the same evidence available on both sides. Use hand-prepared examples for interface trials and report these separately from real provider runs.
3. **Score blind.** Count correct task decisions, required links found, false links, justified abstentions and unsupported claims presented as certain. Score stale answers separately. Reject any unauthorized disclosure, approval bypass or stale evidence presented as current. A confident new error blocks adoption pending investigation.
4. **Measure cost second.** Record cold build and incremental refresh separately from warm queries, then total time, tool calls, input and output tokens, retries and reviewer corrections. Include failed runs. Advance only a variant with repeated gains in coverage or effort and no observed quality regression to a larger held-out comparison. Six cases can expose failures but cannot establish general superiority.

This fits optional R03 and the existing [matched solo protocol](research-lab.md#comparing-orchestration-with-a-strong-solo-agent). Keep [shared remote discovery](scientific-research.md#shared-graph-discovery-with-spannercg) separate. No change to the implementation sequence or human qualification gates.
