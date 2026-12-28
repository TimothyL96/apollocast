# Code intelligence for reports

Use this when a report needs evidence about JVM symbols across files. Ordinary reports work with navigation off. Apollo does not install an IDE, build an index, edit native settings or grant an agent access to an IDE server.

For a simple known string, start with a search of approved files. Use a semantic source when names collide or you need recorded relationships. A caller file suggests where to look. Verify the actual call site and test the relevant behavior before removing an interface.

[Current navigation contract](architecture.md#semantic-code-intelligence) · [External index options under study](orchestration-review.md#retrieval-and-memory-are-different-decisions) · [Manual verification](human-verification.md#code-intelligence)

## Choose a route

| Question | Source | What reaches the report |
| --- | --- | --- |
| Where is the symbol at this position defined or referenced? | SCIP index | Matching files and one-based lines within approved paths |
| Which symbols implement it? | SCIP index | Definitions for recorded implementation relationships |
| Where are symbols with this name? | IntelliJ MCP | Name candidates with file and line |
| Which files call this method? | IntelliJ MCP | File-only candidates from the incoming hierarchy. Requires separate project-wide inspection consent. |

**Setup → More options → Integrations → Code intelligence → Check local sources** reads local bindings for the selected commit. A launcher on PATH is a hint. A binding means the operator selected a source. Neither proves that an endpoint is reachable or its schema compatible. Server version and schema identity can only be observed during a consented query.

1. In **Plan tasks**, choose **Harness response** and set the committed read paths. Expand **Code intelligence**. Select a source on the task or select **Use** to inherit the member or team source. Member settings override team defaults. Explicit task choices take precedence. Defaults never attach queries to other tasks.
2. Choose an operation and a file within the read paths. Enter the one-based line and UTF-16 column. For IntelliJ, enter an identifier or a fully qualified method name. The position anchors the approved source. IntelliJ searches by the supplied name.
3. For IntelliJ, use **Review IntelliJ query**. Inspect the project revision and paths before confirming the single local request. Caller inspection searches the wider project. Decline if that access is inappropriate. Changing the query or paths requires a matching inspection.
4. Save and preview the plan. Review the source, query, coverage, locations and digest in Builder or Live Office. Approve the exact plan, then start it separately. Changes to the approved input require another preview and approval.
5. In Live Office, inspect the attempt's **Code intelligence** evidence. Managed delivery includes the locations in the report prompt. A tool-free Codex seat with native tool context can instead request one frozen result over stdio. Apollo requires matching local audit and Codex completion evidence. The agent never gets IDE credentials, a general query tool or a live IDE connection.

A task can request one operation over up to 64 files within the ordinary committed source budget. At most 24 locations are returned. Navigation requires source access and excludes source-blind review, edits, delegated jobs, targeted lexical queries, native skills, other MCP grants and specialized observer or decision inputs. On an unavailable route, choose **Off** explicitly and review the changed plan. Empty, partial or ambiguous results cannot establish absence, runtime behavior or acceptance.

## Bind a SCIP index

Use a trusted, independently generated [SCIP-Java index](https://github.com/scip-code/scip-java/blob/main/docs/getting-started.md) for the committed project. Index generation can run build logic and fetch dependencies. It is outside the report grant. Place the regular file at the project root as `index.scip` and keep it out of version control. Before launching Apollo, supply the following process environment from the build record.

| Variable | Value |
| --- | --- |
| `APOLLO_SCIP_COMMIT` | Full Git commit used by the indexer |
| `APOLLO_SCIP_SHA256` | Lowercase SHA-256 of the exact artifact |
| `APOLLO_SCIP_BUILD` | Stable, nonsecret build identity including generator version and a digest of build inputs, classpath and dependencies. Maximum 256 characters. |

Apollo compares the commit and artifact and binds a digest of the declared build identity. It cannot independently reconstruct the indexer's inputs. Supply updated pins after a rebuild. The bounded [SCIP reader](../run_engine/scip.py) accepts up to 32 MiB and 50,000 unique documents, with explicit UTF-16 positions for selected occurrences. It handles legacy ranges and typed ranges in the [SCIP schema](https://github.com/scip-code/scip/blob/main/scip.proto). Only the last immutable artifact is cached in process. Each query separately filters approved documents. Local symbols remain document-specific. Unsupported formats and stale pins block the query.

For a headless execution specification, add a selection to an ordinary report. Replace the illustrative seat, file and position with actual project values.

```json
{
  "navigation": {"team": "scip"},
  "jobs": [{
    "id": "usage-report",
    "seat": "worker-2",
    "kind": "harness",
    "instruction": "Check the approved call sites and explain any coverage gaps.",
    "paths": ["api/Order.java", "app/Handler.java"],
    "navigation": {
      "delivery": "managed",
      "request": {"operation": "references", "path": "api/Order.java", "line": 3, "column": 14}
    }
  }]
}
```

## Bind an IntelliJ project

Use a trusted local [IntelliJ MCP server](https://www.jetbrains.com/help/idea/mcp-server.html) with a dedicated saved checkout. Review the operator's licensing and configuration first. Supply these process environment settings when launching Apollo.

| Variable | Value |
| --- | --- |
| `APOLLO_INTELLIJ_ENDPOINT` | Selected Streamable HTTP MCP URL on numeric loopback with an explicit port |
| `APOLLO_INTELLIJ_PROJECT` | Absolute path to the selected project root |
| `APOLLO_INTELLIJ_COMMIT` | Full Git commit of the saved checkout |
| `APOLLO_INTELLIJ_SAVED_SNAPSHOT` | Set to `yes` only after confirming saved buffers, completed indexing and matching project state |

[The adapter](../run_engine/intellij.py) checks the checkout and selected file bytes before and after a query. Tracked changes and untracked files outside Apollo state block inspection. Use module-relative paths for symbol searches. A bare filename can trigger a recursive IDE match. The adapter requires compatible advertised schemas and bounded responses for `search_symbol` or `analyze_calls`. Unsupported compact output is refused. It retains only scoped locations and metadata, excluding raw IDE response text. Up to 256 inspection records are retained in the project database. An evicted selection needs another inspection to rebuild a plan.

A saved-snapshot assertion cannot prove IDE memory, index freshness, ignored files, external dependencies or endpoint trust. The IDE can inspect more than the agent receives. Never connect an untrusted server. Plan preview, approval and replay use the frozen evidence without another IDE call. Static hints require independent checks. [Human qualification](human-verification.md#code-intelligence) covers live installations.
