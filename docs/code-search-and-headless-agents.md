# Which code should a running agent see?

**Research · 26 December 2026 · Baseline `aed5b41`** · [Existing operations](code-intelligence.md) · [Message handling](harness-design.md) · [Team design](agent-callable-teams.md) · [Pending evidence](research-index.md#open-harness-questions)

**Give the owner the smallest set of current evidence that can change the next decision.** Start with an exact lookup when there is a symbol, a stack frame or a literal. Add semantic search when the vocabulary is unknown. Use a compiler or IDE to distinguish references. Bring in another agent for an unresolved investigation. Two agents reading the same stale map can agree on the wrong patch.

## A concrete decision

A user asks to rename a JVM method. During indexing they add “keep the old client working”, ask “which services still call it?” and queue documentation for later.

1. Save the three messages immediately. Attach compatibility to the active change, open a question about consumers and amend the later documentation job. Block the proposed removal even while its original worker is still busy.
2. Resolve the exact overload against the approved project, build and revision. Inspect implementations and callers, including old client fixtures. Check changed files separately. A shared main-branch graph can suggest other repositories. For each one, record the last indexed commit and whether the caller is verified, plausible or unknown.
3. If the old method must remain, propose a compatible forwarding implementation. Keep the unaffected consumer inventory. Reopen the breaking patch and any dependent review. Recheck the exact candidate with an old client and a new client. A successful compile of the new client says nothing about a released binary.
4. Answer the question with the confirmed services and any gaps, even if the patch is still running. After review, update the queued documentation with the actual supported contract. Never mark a question answered just because a worker attached a report.

## What exists in Apollo

| Source at the baseline | Actual boundary | Consequence |
| --- | --- | --- |
| [Foundation](../run_engine/foundation.py), [repository map](../run_engine/repository_map.py) | Approved source, bounded Python syntax, static imports and call hints, a small run/job-scoped cache and a separate reviewed candidate view. Suppresses uncertain bindings. | Useful navigation. File-order truncation and unsupported languages can hide real calls. See the [local experiment](#what-the-current-call-limit-hides). |
| [Navigation](../run_engine/navigation.py), [SCIP reader](../run_engine/scip.py), [IntelliJ adapter](../run_engine/intellij.py) | An approved report can use a pinned symbol lookup or an inspected saved-project query. Caller results are scoped files. The IDE route checks a clean snapshot and compatible operations. | No general IDE control, automatic indexing, unsaved-buffer coverage or open-ended agent query loop. A reviewed result remains tied to its revision. |
| [Retrieval](../run_engine/retrieval.py), [memory](../run_engine/memory.py) | Bounded lexical excerpts, captured context, saved claims, visibility checks, redaction, removal and preservation records. | Good sources for a fresh handoff. A claim that was true last week still needs a current premise. |
| [Proposals](local-delegation.md), [execution](collective-execution.md), [installed adapters](../run_engine/adapters.py) | Existing headless runs and reviewed delegation have grants and limits. External callers request saved work. Managed requests have a separate bounded path. | A lead inventing arbitrary roles or launching unrestricted tools would exceed the current contract. |
| [Issue import](../issue_intake/sources.py) | Accepts a saved Linear GraphQL response. | A file parser supplies no live GraphQL client or code graph. |

## What to borrow and what to leave out

### Copilot and Cursor

**Copilot.** [VS Code workspace context](https://code.visualstudio.com/docs/agents/reference/workspace-context) combines literal search, semantic retrieval and file reads. [Repository indexing](https://docs.github.com/en/copilot/concepts/prompting-and-context/repository-indexing) amortizes work. Local changes and excluded files need explicit coverage. External ingest can upload eligible files, so use it only on an authorized route. Show where an answer came from and how current it is. A failed or disabled remote index should leave an honest local search path.

The [Copilot Chat repository](https://github.com/microsoft/vscode-copilot-chat) points to the main VS Code tree. The [chat model](https://github.com/microsoft/vscode/blob/main/src/vs/workbench/contrib/chat/common/model/chatModel.ts) inserts steering ahead of queued work, keeps pending IDs and supports serialization. Borrow the two visible timings. Apollo also needs per-clause outcomes when an instruction changes several jobs. The UI queue cannot prove that a native worker obeyed it.

**Cursor.** [Index synchronization](https://cursor.com/blog/secure-codebase-indexing) uses a Merkle tree to locate changed subtrees and reuses matching material across similar copies. [Dynamic context discovery](https://cursor.com/blog/dynamic-context-discovery) keeps large observations available on demand. [Cursor's semantic search study](https://cursor.com/blog/semsearch) reports a 12.5% average accuracy improvement for its questions. Treat that as a vendor result about retrieval. It does not predict a 12.5% increase in accepted patches.

Borrow change detection and short excerpts with a reader for more lines. Use existing Git tree and blob identities for committed files. Track uncommitted bytes, deletions and renames separately on an approved candidate. A similar checkout can help locate a candidate entry. Recheck access and exact content before reuse. Never infer sharing rights from similarity.

### JetBrains indexing, with or without an editor

[File indexes](https://plugins.jetbrains.com/docs/intellij/file-based-indexes.html) derive per-file data from that file's inputs. [PSI stubs](https://plugins.jetbrains.com/docs/intellij/indexing-and-psi-stubs.html) compactly represent externally visible declarations. [The platform API](https://github.com/JetBrains/intellij-community/blob/master/platform/indexing-api/src/com/intellij/util/indexing/FileBasedIndex.java) exposes indexing state and rebuilds. Separate parse fragments from project resolution. A Java file can stay byte-identical while a dependency version changes which overload resolves.

| Route | What it supplies | Decision |
| --- | --- | --- |
| [Bundled IntelliJ MCP](https://www.jetbrains.com/help/idea/mcp-server.html) | Queries in an existing IDE project. | Keep the current reviewed read path. Pin the project and server schema. A user's unsaved IDE view may differ from the approved tree. |
| [IDE Index MCP plugin](https://github.com/hechtcarmel/jetbrains-index-mcp-plugin) | A separate plugin advertises paginated hierarchy traversal, symbol IDs and headless automation alongside refactoring tools. | Borrow stable IDs and bounded breadth-first pages. Its tool names and permission surface require a separate adapter. Do not inherit refactoring authority. |
| [Shared indexes](https://www.jetbrains.com/help/idea/shared-indexes.html) | Prepared index artifacts for compatible IDEs. | Useful for cold starts. Producing files alone does not create a query service. Include IDE and index versions in compatibility checks. |
| [JetBrains IDE CLI](https://blog.jetbrains.com/blog/2026/12/15/redefining-the-ide-intelligence-delivered-everywhere/) | The December announcement describes company trials beginning with Java and Kotlin. [Netflix](https://blog.jetbrains.com/ai/2026/10/how-netflix-made-ai-coding-agents-more-efficient/) built a daemon around a headless engine and reported typical 20–30% efficiency gains in its JVM study. | Borrow one warm process per compatible workspace, a readiness check, a bounded idle lifetime and cancellation. Public availability and redistribution terms for Apollo remain unconfirmed. |
| [SCIP Java](https://github.com/scip-code/scip-java), [Eclipse JDT LS](https://github.com/eclipse-jdtls/eclipse.jdt.ls) | A reproducible build index or a live Java language server. | Keep pinned SCIP for reviewed results. Compare JDT LS for interactive edits where allowed. Include build execution, classpath, generated sources, warm-up and memory in the comparison. |

**Headless has two independent meanings.** An agent can run without an interactive terminal. A language engine can run without an open editor. Either can exist without the other. [Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/automate-copilot-cli/run-cli-programmatically), [Claude Code](https://code.claude.com/docs/en/headless), [Codex](https://learn.chatgpt.com/docs/non-interactive-mode) and the [Cursor CLI documentation route](https://cursor.com/docs/cli/headless) describe unattended execution. The last route currently redirects to another CLI's documentation. Check the installed command's actual capabilities. A print-mode command gives no general promise of mid-turn steering, stream recovery or access to a live IDE index. Bind tool permissions before launch. Retain exit status and completion events separately.

### SpannerCG, GraphQL and local graphs

**SpannerCG.** The [current repository](https://github.com/cloudspannerecosystem/spannercg) describes a publisher that indexes once and many consumers querying through MCP. It also describes a single-machine Spanner Omni backend. [Omni editions](https://docs.cloud.google.com/spanner-omni/editions-overview) distinguish development and production use. This makes a local comparison possible without treating a database deployment as a prerequisite. [Google's benchmarks](https://cloud.google.com/blog/products/databases/cut-ai-coding-agent-token-costs-with-code-graphs-on-spanner) report up to 50% fewer tokens and 65% fewer calls against file search. Apollo already has SCIP, so compare with SCIP plus reviewed IDE queries too.

Borrow a repository catalog with exact indexed commits, source limits and explicit gaps. Ask which consumer depends on an interface before cloning a fleet of repositories. Check the [pinned router, resolver and event synthesis analysis](scientific-research.md#shared-graph-discovery-with-spannercg). A Spring event name is a lead. Proving delivery can require active configuration, topic mapping and runtime evidence. A denied repository must reveal neither its name nor its source.

**GraphQL.** A [typed selection](https://graphql.org/learn/queries/) requests fields from an existing service. It supplies no indexer, symbol resolution or storage engine. Use it where a provider already has a suitable schema, for example pull request head, changed files, reviews and status. Use [cursor pagination](https://docs.github.com/en/graphql/guides/using-pagination-in-the-graphql-api), constrain query cost and depth, and respect [provider limits](https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api). Recheck the head after the final page. Never equate errors, missing pages or denied fields with zero references.

Borrow [DataLoader](https://github.com/graphql/dataloader)'s request-scoped batching and key-to-result alignment for concurrent reads. A single nested query can still cause a separate backend lookup per child. Bound that work and never share a loader across incompatible audiences. [Sourcegraph](https://sourcegraph.com/docs/code-navigation) separates search-based navigation from precise indexed results. Its [GraphQL debug API](https://sourcegraph.com/docs/api/graphql) is a poor foundation for a mandatory production interface. Keep Apollo's internal operations small, such as definitions, callers and change impact. Expose a graph query language only when a real client needs it.

**Local alternatives.** [GitNexus](https://github.com/abhigyanpatwari/GitNexus) already offers change detection and upstream impact. [Zoekt](https://github.com/sourcegraph/zoekt) narrows literal search with trigrams. [Tree-sitter](https://github.com/tree-sitter/tree-sitter) incrementally parses syntax. [clangd](https://clangd.llvm.org/design/indexing) layers a dynamic file index over wider indexes. Start with the layered view and existing map. Add a service only for a measured miss, scale problem or language gap. Keep [earlier provider and licensing comparisons](code-graphs-and-memory.md#upstream-evidence-and-rights) in scope.

### Three projects called GraphZero

The name is ambiguous. These sources address different problems. None establishes an existing Apollo integration.

| Source | What it does | Transfer to Apollo |
| --- | --- | --- |
| [GraphZero Agent](https://ijsrem.com/download/graphzero-agent-monte-carlo-graph-search-as-reasoning-as-a-service-for-general-agentic-systems) | Proposes Monte Carlo search over a graph of reasoning states. Similar states can merge and successful trajectories can inform later searches. | Borrow the idea of recognizing two investigations that reach the same observable state. Require matching revisions, remaining goals, effects, privileges, evidence and budget before sharing a result. Embeddings may suggest candidates. Similar wording cannot establish equivalence. No independent Apollo performance evidence. |
| [KrishSingaria/graphzero](https://github.com/KrishSingaria/graphzero) | C++ and Python graph processing with memory-mapped compressed sparse rows and disk-backed features. | A possible storage pattern for very large, mostly static adjacency lists. Keep an immutable base, a small mutable change set and periodic rebuilding if scale requires it. Memory mapping does not resolve symbols or give fast arbitrary updates. SQLite adjacency tables are simpler for ordinary mutable work. |
| [GraphZero graph mining](https://arxiv.org/abs/1911.12877) | Uses symmetry breaking to avoid redundant subgraph matches. | Canonicalize interchangeable read-only search paths. Keep provenance. Workers with different evidence, permissions or independence requirements are never interchangeable solely because their task shapes match. |

## Choosing the next search

| Decision | First operation | If incomplete |
| --- | --- | --- |
| Find an exact error or config key | Scoped literal lookup with file, line and revision | Check generated files, translations or runtime configuration within authorized scope. |
| Understand a feature described in business language | Bounded lexical and semantic candidates, then inspect definitions | Follow one or two typed edges and a test. A related passage is a lead. |
| Rename or remove a public symbol | Resolve the full identity and collect callers, overrides and implementations | Ask the matching IDE or build index about ambiguous bindings. Require compatible-client checks. |
| Find another service | Query a published repository graph at named commits | Verify each boundary in source, schema or runtime evidence. Mark dynamic routing unknown where necessary. |
| Decide whether a prior answer still applies | Traverse changed inputs to supported claims and dependent tests | Recheck the cheapest premise that could change the decision. Keep an independent reviewer isolated. |

[Agent Retrieval Bench](https://arxiv.org/abs/2607.24882) used 427 samples across 25 repositories. Different methods won on ranking, recall and useful context at an 8K budget. Include tasks with no answer and wrong repositories. [A language-server pilot](https://arxiv.org/abs/2608.13568) found that reference precision could improve without token savings. [Deep Agentic Search](https://arxiv.org/abs/2608.01507) reports 65.2% versus 46.2% correct for semantic retrieval versus delegated exploration on its read-only SWE-QA setup. Handoff failures accounted for 41.8% of failed delegated runs in its analysis. This favors inexpensive retrieval for answerable lookups. It leaves open whether independent investigation helps a complex multi-repository repair.

### Keep the current view separate from the base

1. Use the approved base commit and language/build fingerprint. Record coverage for each provider. Overlay only an explicitly authorized working view. Invalidate the old path on deletes and both path bindings on renames. Hide stale base edges for every changed file, including files that fail to parse. A parse failure means unknown.
2. Store immutable parse fragments keyed by project isolation boundary, path or language mode, exact bytes, parser version and redaction policy. Recheck authorization before any lookup. Keep project-level symbol binding separate with the classpath, build options, generated sources and dependency versions. Current Apollo's run/job cache stays in place until the new isolation model can be demonstrated.
3. Keep both forward edges for explanation and reverse edges for impact. Distinguish textual mentions, syntax, compiler-resolved symbols, observed runtime paths and user instructions. On change, traverse affected reverse edges with a deque and visited set. Work grows with the visited vertices and edges. A high-fan-out change can affect the whole project. Mark incomplete traversals explicitly.
4. For exact questions, look up matching postings **before** the shared output cap. Then distribute remaining space among relevant files, reducing duplicate call names for an overview. Page exact occurrences separately. A byte or token budget still applies after selection. For semantic questions use the [existing ranking proposal](harness-design.md#select-compact-and-recover) after filtering visibility. Never convert a truncated list into “no remaining callers”.
5. Coalesce identical, deterministic reads in flight. Make each recipient pass a fresh scope check. Record the query, coverage, source versions and omissions. Rebuild only affected views when possible. A shared parse fragment cannot carry a previous worker's approval, conclusion, private prompt or review verdict.

## What the current call limit hides

**Local observation.** A read-only Python exercise called the existing map functions on eight Apollo source files at `aed5b41`. Seven supplied static information. One returned redacted-source status and stayed excluded. After the per-file limits there were 828 call records to choose from. The built map retained 256 and reported 1,144 omitted across both limiting stages. That figure includes omissions before the combined pool. No source files or runtime settings were changed.

| Selection from the same pool | Records | Files represented | Distinct file and callee pairs | Distinct callee strings | Names lost from current selection |
| --- | ---: | ---: | ---: | ---: | ---: |
| All available records after per-file limits | 828 | 7 | 358 | 249 | 0 |
| Current file order | 256 | 3 | 86 | 73 | 0 |
| One per file in rotation | 256 | 7 | 152 | 109 | 30 |
| Rotate, first occurrence per file and name | 256 | 7 | 256 | 177 | 13 |

Across all 5,040 orders of the seven nonempty lists, filling the budget one file at a time represented two files in 1,440 orders and three in 3,600. Rotation recovered `ast.parse` but dropped `scip.query`. More names do not guarantee the right name. Distinct names can also refer to unrelated functions.

**Proposed hybrid.** In turn, use each of the 249 known callee strings as the exact query. Reserve up to 32 matching occurrences from the pre-cap pool. Fill the remaining slots by rotating through distinct file and name pairs. All 249 queries retained a match and represented seven files. Only 246 retained every available match. The busiest name had 87 occurrences. A real caller needs a continuation or an explicit partial result. This is a constructed lookup over known names. It cannot measure semantic recall, runtime dispatch, natural user intent or coding success. The current runtime does not implement this selection.

**Cache finding.** Under synthetic scope identities the actual analyzer called its parser eight times for the first owner pass, zero for an identical second pass and eight each for two other job IDs. The isolation is intentional. A split cache might avoid repeated parsing of shareable bytes while rebuilding all permission-sensitive results. Measure CPU time and redaction behavior before extending reuse. Parser calls are not model tokens.

<details>
<summary>Reproduce the map experiment</summary>

Use the source tree at `aed5b41` with Python 3.12 from the repository root in a fresh interpreter. The study reads the named Git objects, uses synthetic job scopes and calls the map layer directly. The last two selections and exact-query loop run only in memory. These are counts of syntactic names, including common methods, with no claim that two spellings refer to the same symbol.

```python
from pathlib import Path
from collections import Counter
from itertools import permutations, zip_longest
from unittest.mock import Mock
import subprocess, sys
sys.path.insert(0, str(Path.cwd()))
from run_engine import foundation, repository_map as rm

def git(*args):
    return subprocess.check_output(["git", *args]).decode("utf-8")

base = "aed5b41"
names = "navigation intellij scip foundation repository_map retrieval memory native_mcp"
inputs = {}
for name in names.split():
    path = f"run_engine/{name}.py"
    ref = f"{base}:{path}"
    inputs[path] = (git("rev-parse", ref).strip(), git("show", ref))

def inspect_job(job):
    parser = Mock(wraps=foundation.symbols)
    scope = dict(run="study", job=job, manifest={p: b for p, (b, _) in inputs.items()})
    entries = []
    for p, (blob, text) in inputs.items():
        entry = dict(path=p, blob=blob)
        info = rm.analyze(scope, entry, text, parser)
        entries.append(dict(**entry, symbols=info))
    print(job, parser.call_count)
    return entries

files = inspect_job("owner")
for role in ["owner", "reader", "reviewer"]:
    assert inspect_job(role) == files
index = rm.build(files, base)
print(Counter(f["symbols"]["coverage"] for f in files), index["omitted_calls"])
pools = [f["symbols"].get("calls", []) for f in files]
flat = [(i, c) for i, pool in enumerate(pools) for c in pool]
rotated = [(i, c) for row in zip_longest(*pools)
           for i, c in enumerate(row) if c is not None]
assert [(c["source"], c["line"], c["callee"]) for c in index["calls"]] == [
    (files[i]["path"], c["line"], c["callee"]) for i, c in flat[:256]]
distinct = {}
for i, c in rotated:
    if c.get("callee"):
        distinct.setdefault((i, c["callee"]), (i, c))

def terms(rows):
    return {c["callee"] for i, c in rows if c.get("callee")}

for rows in [flat, flat[:256], rotated[:256], list(distinct.values())[:256]]:
    print(len(rows), len({i for i, c in rows}),
          len({(i, c["callee"]) for i, c in rows if c.get("callee")}),
          len(terms(rows)), len(terms(flat[:256]) - terms(rows)),
          "scip.query" in terms(rows), "ast.parse" in terms(rows))
sizes = [len(p) for p in pools if p]
print(Counter(next(n for n in range(1, len(order)+1) if sum(order[:n]) >= 256)
              for order in permutations(sizes)))
# Counterfactual only. Each known name becomes one exact lookup.
stats = Counter()
for term in terms(flat):
    relevant = [(i, c) for i, c in flat if c["callee"] == term]
    room = min(32, len(relevant))
    picked = relevant[:room]
    seen = {(i,c["callee"]) for i,c in picked}
    for key, row in distinct.items():
        if len(picked) == 256:
            break
        if key not in seen:
            picked.append(row)
    got = sum(c["callee"] == term for i,c in picked)
    stats["has_match"] += got > 0
    stats["saw_all"] += got == len(relevant)
    stats["seven_files"] += len({i for i,c in picked}) == len(sizes)
    stats["max_matches"] = max(stats["max_matches"],len(relevant))
    stats["fewest_names"] = min(stats.get("fewest_names",999),len(terms(picked)))
print(stats)
```

</details>

## What would justify shipping it?

Compare the current map with query-first selection, then add a changed-file overlay, pinned semantic navigation and a published graph one at a time. Use the [three-repository cases](scientific-research.md#shared-graph-discovery-with-spannercg) plus overloaded methods, deleted files, unseen dependencies, changed classpaths and unavailable indexes. Replay a correction before dispatch and during independent review.

Score verified callers found, wrong callers, false claims of completeness, old-client compatibility, unauthorized exposure and user corrections first. Report cold start, warm latency, peak memory, transferred source, provider spend and accepted changes separately. Reject any design that leaks data or treats a partial result as complete. A coverage improvement that slows common exact lookups is a reason to keep the broader policy for exploratory questions only.
