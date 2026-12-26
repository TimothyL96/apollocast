# When an agent calls Apollo for a team

**Research proposal · 26 December 2026** · [Current delegation](local-delegation.md) · [Collective execution](collective-execution.md) · [Context and quota](harness-control-and-performance.md) · [Research index](research-index.md)

A developer asks an agent to repair a data importer. The agent wants someone to reproduce a timeout, someone to check the format contract and an independent review of the fix. Let it ask Apollo for **one reviewed outcome**. It can suggest a team, ask Apollo to choose one or nominate a lead that can request more help within a bound. The developer stays in the original chat. One task remains accountable for every correction and result.

Worker creation, branching, memory and caching all have close precedents. A useful product distinction to demonstrate is what happens when the developer changes the brief halfway through a mixed team. Can the caller see which instructions landed, which results survived, why a decision reopened and how much work was avoided? No evidence here establishes market exclusivity.

## What an agent can ask for today

At `73c4211` the [local interface](local-delegation.md#request-approve-start-review) exposes a scoped saved target, proposal or review request, status and released result. A requester can use `apollo_list_team`, `apollo_propose_task` or `apollo_request_review`, then `apollo_get_status`. Only the designated recipient can read `apollo_get_result`. Evidence requests have separate release rules. An ordinary saved report or supported fixed check is a narrow assignment. The caller cannot freely compose a team, edit a repository, issue grants, approve itself or start arbitrary jobs.

The separate [managed v3 path](local-delegation.md#runtime-authored-questions-and-bounded-fan-out) accepts one to eight distinct requests against individually granted, pinned single-report templates. Collection follows review of the source. Admission and Start are distinct, including when collection also admits the child. Configured root limits cover depth, total children and parallel attempts. [Managed requests](../run_engine/managed_requests.py) and [integration tests](../tests/test_collective_integrated.py) are the starting points. This is stronger than a flat list of workers and narrower than general agent-directed creation.

## What to take from competing systems

| Precedent | Useful mechanism | Apollo choice |
| --- | --- | --- |
| [Claude Code teams](https://code.claude.com/docs/en/agent-teams) and [dynamic workflows](https://code.claude.com/docs/en/workflows) | Experimental teammates communicate and claim tasks. Workflows let an agent write reusable control flow, branch and launch workers. | Offer shared coordination for coupled work and isolated calls for independent opinions. Compile allowed steps into the existing graph. Keep generated control flow subject to admission. |
| [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) and [LangChain subagents](https://docs.langchain.com/oss/python/langchain/multi-agent/subagents) | A parent can delegate to specialized contexts through a small interface. | Ask for an outcome and acceptance conditions in a single call. Keep detailed work out of the parent's window until requested. |
| [ClawTeam](https://github.com/HKUDS/ClawTeam) and [Agno](https://docs.agno.com/teams/overview) | A lead can create workers, isolate worktrees or coordinate nested teams. | Support an approved lead that can request a subteam. All descendants consume the same root allowance. A nested lead receives no extra permissions. |
| [AgentOfficeHQ](https://github.com/enciyo/AgentOfficeHQ) and [Ruflo](https://github.com/ruvnet/ruflo) | MCP-accessible delegation, visible workers and swarm coordination already exist. | Keep a stable task handle and a compact result usable from another agent. Expose approvals to the responsible human even when the original client disconnects. |
| [pi-harness-delegate](https://github.com/yorch/pi-harness-delegate) | A single caller can fan out across coding tools and verify on the host. | Use heterogeneous workers where they help. Keep host checks independent of the worker's narrative and record unsupported operations. |

These are upstream descriptions and source designs. They establish prior art, without demonstrating reliability on Apollo's workload.

## Proposed call and return

1. **Ask.** Send a typed objective, success checks, base revision, allowed input references, proposed roles or saved team, deadline, budget, recipient and idempotency key. Bind the initiating actor and task from the authenticated session. A model can propose a shape such as two readers followed by a reviewer. It cannot manufacture the authority to use it.
2. **Plan.** Prefer one capable worker for a small job. Split when there are independent unknowns, cheap checks or genuinely different failure modes. Expose expected cost, shared quota, data crossings and the exact proposed writes. Reuse the existing approval and Start path. If the caller wants a new role, show its instructions, tools, scope and expiry for review.
3. **Run.** A lead may request further bounded work. Reserve descendants against the original budget before dispatch. Detect repeated ancestor objectives and enforce depth, total and parallel caps. Keep peer discussion optional. A protected reviewer sees the candidate and requirements without the author's persuasion or other votes. A native child that cannot be steered can finish in isolation, but stale output cannot be admitted.
4. **Steer.** Return a handle immediately. Bind revisions and cancellation requests to that handle, check authority again and report affected steps. Stop closes new admissions. Keep uncertain running effects visible until reconciled. A revoked grant alone cannot recall a write.
5. **Return.** Release a concise answer, criterion-by-criterion evidence, conflicts, remaining questions, proposed diff, checks and usage to the permitted recipient. Return pending review honestly. A caller may request a scoped excerpt instead of receiving every transcript. A disconnected caller can recover by handle without spawning a second team.

A local caller can request work under the application's rules. A team request does not transfer a provider login. In particular, [subscription-backed direct access](harness-control-and-performance.md#can-a-direct-loop-use-a-subscription) cannot become an API proxy for other tools.

## When the user changes the brief

Suppose a burst arrives during the importer fix. “Keep the CSV columns.” “Actually leave the database alone.” “Would streaming help?” “Also update the docs after this.” The next useful response is an acknowledgement of the blocked write and an answer about streaming, while the independent reproduction continues.

| Message | Immediate effect | Work retained or reopened |
| --- | --- | --- |
| Keep the CSV columns | Pin the format requirement and attach it to affected active and pending jobs. | Keep the original sample. Recheck proposed output columns against it. |
| Leave the database alone | Suspend potentially affected writes at receipt. If the scope of the restriction is unclear, avoid database access until resolved. | Invalidate the migration plan and descendants. Retain an isolated reproduction that reads only the sample. Reconcile any write already dispatched. |
| Would streaming help? | Branch a read-only hypothesis from the current revision and answer in the caller's chat. | Keep the main task running. Promote evidence only with its conditions. A question alone does not authorize a rewrite. |
| Update the docs after this | Keep a later turn linked to the final accepted contract. | Amend a matching waiting item in place if appropriate. Keep the original order and all source IDs. |

[Claude and Codex delivery](harness-comparison.md#why-a-burst-can-feel-reliable-or-disappear) motivates separate receipts for saved, delivered and satisfied. [Apollo's intake design](harness-design.md#consolidate-before-scheduling) saves before preprocessing and schedules after it. A retry of the same request ID returns its receipt. An intentional repeat gets another receipt. Similarity can suggest a relation, never erase an instruction. A single send can affect multiple pending jobs. A hundred sends can produce one runnable change.

## Five mechanisms and their nearest precedents

| Proposal | What already exists | What to build together |
| --- | --- | --- |
| Recompute affected work | [Rust incremental queries](https://rustc-dev-guide.rust-lang.org/queries/incremental-compilation-in-detail.html) propagate changes. [REVISE](https://arxiv.org/abs/2609.00643) recovers affected workflow regions after online revisions. | Connect message clauses to observable facts, tools, proposed effects and test results. Propagate to affected workers before the next irreversible step. Reuse evidence only with a current validity check. |
| Recall at the point of action | [Devin Knowledge](https://docs.devin.ai/product-guides/knowledge) and [proactive agent memory](https://arxiv.org/abs/2607.08716) use relevant circumstances to retrieve experience. | Index paths, symbols, tool names, error signatures and expiry. A schema edit brings back the schema rule before admission. A similar word in a chat does not wake the entire memory store. |
| Explore without changing the main plan | [Codex side threads and forks](https://learn.chatgpt.com/docs/developer-commands) and [Pi branches](https://github.com/earendil-works/pi/blob/v1.12.0/packages/coding-agent/docs/compaction.md) preserve divergent work. | Fork a small view with a base revision. Bring back a claim, counterexample or check. Reject promotion if the base, permission or supporting fact changed. |
| Adapt how messages arrive | [OpenClaw queue modes](https://docs.openclaw.ai/concepts/queue) and [Claude Code input](https://code.claude.com/docs/en/interactive-mode#queue-messages-while-claude-works) combine following up, collecting and steering. | Flush a single message immediately when idle. During a burst, combine related pending work up to a fixed oldest-message deadline. While the goal is changing, prefer reversible reads. Stop and restrictions bypass batching. |
| Select context for the next decision | [Cursor dynamic context](https://cursor.com/blog/dynamic-context-discovery) and [Aider repository maps](https://aider.chat/docs/repomap.html) narrow the working set. | A reproduction needs fixtures and errors. A patch needs symbol boundaries and constraints. A review needs independent checks and counterexamples. Render a different authorized view for each from one record. |

## Cache the evidence behind a decision

Consider two independent checks that can each establish the same narrow claim. Invalidating one should not force a second worker to redo both. Conversely, a patch that looks identical can become unacceptable after a new user restriction. A key based on prompt similarity or file contents alone fails both cases.

### Keep several ways to establish a fact

Borrow **alternative support sets** from [assumption-based truth maintenance](https://www.sciencedirect.com/science/article/pii/0004370286900809) and [incremental view maintenance](https://www.cs.umd.edu/projects/hermes/publications/abstracts/mvi.html). [Corollary](https://github.com/gabe-santana/corollary) already applies justification tracking to agent beliefs. [Dependency-aware context graphs](https://arxiv.org/abs/2611.19859) report that inferred dependencies can omit both evidence and repair context. [Rollback research](https://arxiv.org/abs/2608.10502) connects faulty memory to downstream actions. Track observable evidence rather than asking a model to reconstruct its private reasoning.

- Store a versioned fact and the exact claim it supports. Record each permitted proof as a small set of required inputs. Every member of one set must hold. Separate sets are alternatives only if they independently establish that exact claim under the same acceptance rule. Two required approvals are a conjunction. Two copies of one report are one source.
- Keep an inverted index from each input version to affected proof IDs, a missing-input counter per proof and the live proofs per claim. Changed evidence visits adjacent proofs once per version. Propagate a change when the claim loses its last valid proof or its value changes. A change of source can also alter visibility, review independence or required provenance even if the value stays fixed. Recheck those gates on every read and admission.
- Use a deque for propagation through an acyclic graph. Cost is linear in visited nodes and edges for a batched pass. Bound stored alternatives, retain minimal sufficient sets and avoid expanding every combination across the graph. If there is a cycle, an omitted input, a contradiction, a truncated proof or an untracked external dependency, invalidate the uncertain region and rederive from current sources. A cycle cannot support itself.
- Keep policy, authority, required current checks and action receipts outside the cache. Reuse a claim only for its permitted purpose. An old green test cannot certify a new tree. A surviving observation never authorizes a write, releases a restricted source or proves completion of a newly requested check.

### A small falsification test

An in-memory enumeration used six Boolean flags. `s` means the scope and claim are unchanged, `c` the code, `f` the fixture, `a` and `b` the validity of two accepted independent header checks, and `e` the timing environment. A flag is true when still current. For each of the 64 combinations, compute four reference answers. Juxtaposition means AND.

| Claim | Reference rule |
| --- | --- |
| Header matches | `s c f (a OR b)` |
| Timing observation still applies | `s c f e` |
| Fixture certified by A | `s f a` |
| Both header and timing supported | Header AND timing |

| Reuse rule over 256 decisions | Valid reuses | Invalid reuses | Unnecessary reruns |
| --- | ---: | ---: | ---: |
| Always restart | 0 | 0 | 21 |
| Use scope, code and fixture as the whole key | 17 | 15 | 4 |
| Require every listed alternative to survive | 15 | 0 | 6 |
| Record only the first sufficient alternative | 18 | 0 | 3 |
| Keep each complete alternative | 21 | 0 | 0 |
| Same algorithm with the fixture dependency accidentally omitted | 21 | 21 | 0 |

To reproduce, expand each reference rule into alternative conjunctions. Check each set against the true flags, then count hits and misses against the four reference answers. Dropping `f` doubles the number of hits while making half of them wrong. This tests the logic of a hand-specified example. It cannot establish that an extractor finds the right dependencies in real code. Start with explicit inputs and deterministic checks. Use uncertain matches to suggest a check.

### Remember why an option lost

[Selvedge](https://selvedge.sh/agent-memory/) records prior attempts, rejected alternatives and conditions for revisiting them. [Invalidation contracts](https://arxiv.org/abs/2609.00243) attach versions to recovery advice. Extend that idea to a rejected option's **cheapest decisive check**.

Suppose a team chose an in-process cache because no shared service was approved and the working set fit in memory. Record both reasons, the rejected shared cache, measurement, environment, owner, review date and relevant policy. Index the rejection under deployment policy and working-set size. When a shared service becomes available, check peak memory and eviction rate first. If a single process still meets the target, leave the design alone. If pressure or cross-process consistency now matters, present the changed fact and a bounded comparison. Approval for new infrastructure remains separate.

A reason can disappear without making the alternative better. Track effective time and recording time so late corrections do not rewrite what a worker knew. Reopen only when the changed premise can alter the decision. Apply expiry, deletion and visibility to derived suggestions too.

### Spend less on the next call

| Layer | Index or policy | Boundary |
| --- | --- | --- |
| Prompt prefix | Group matching, authorized serialized prefixes by endpoint, account scope, model, tools, schema and settings. A small hash map suffices for exact groups. A radix tree can estimate shared spans across many different lengths. | Hosted providers control actual cache hits and eviction. Record observed cached usage separately from estimates. Never share private inputs to create a longer match. |
| Tool observations | Key deterministic reads by normalized arguments, content, environment, tool revision, access scope and freshness. Coalesce concurrent identical reads behind one in-flight result. | Deny uncertain, mutable or privileged reuse. Recheck access for every waiter. Keep cancellations independent. Never deduplicate side effects by semantic similarity. |
| Claims and rejected options | Use the support graph above plus a trigger index for changed facts and expiry. Rank possible checks by expected avoided work less check cost and delay. | Revalidate before use. A cheap obsolete answer is still obsolete. |
| Plan templates | Reuse a parameterized procedure for a matched task, following [agentic plan caching](https://arxiv.org/abs/2506.14852). Bind fresh paths, inputs, limits and checks. | No saved grants or historical answers. [TVCACHE](https://arxiv.org/abs/2602.10986) studies repeatable post-training sequences. Identical commands in a changing checkout can produce different results. |

**When to wait for a warm prefix.** [Claude workflows](https://code.claude.com/docs/en/workflows) hold matching siblings until the first response begins, by default up to five seconds. [Claude's caching guide](https://claude.dev/blog/lessons-from-building-claude-code-prompt-caching-is-everything/) explains prefix stability. [Cursor](https://cursor.com/blog/improved-token-efficiency) reports 20% fewer cold misses after its changes. [TOPAS](https://arxiv.org/abs/2608.25523) studies scheduling at the serving layer. A client can influence launch order, without controlling GPU residency.

For each eligible sibling, estimate its **incremental** chance of a hit from waiting compared with launching now. Multiply by the eligible prefix length and the fresh-minus-cached unit price. Sum across siblings and subtract incremental write cost and the value of critical-path delay. For three siblings, 8,000 tokens each, a 0.5 increase in hit probability and a 0.75 saving per token in normalized units, the gross expected saving is 9,000 units. If writing and waiting cost 10,000 units, launch now. These are illustrative inputs. Under opaque plan accounting, prefer observed latency and quota evidence. Avoid speculative warming calls. A user correction, deadline or protected independent review outranks cache locality.

**When to discard stale context.** Distinguish inconvenient history from unsafe history. Remove forbidden, misleading or revoked material immediately. For harmless old output, [LazySweep](https://arxiv.org/abs/2612.28038) separates marking from removal. Repeated cached reads incur rent, while rebuilding a shorter prefix incurs a one-time cost. Accumulate avoidable read cost, compare with the current rebuild price and sweep at a natural boundary or earlier if context headroom runs low. Rebuild from authorized originals. A model change, schema change or lost cache may make rebuilding cheap.

## What would justify the extra machinery?

Start with explicit message links, deterministic read reuse and one owner. Compare full restart, conservative invalidation and alternative support sets on the same corrections. Inject missing edges, stale scopes and duplicate receipts. Measure invalid reuse first, then useful work retained, time until the user sees the effect, queue age, cost per accepted result and critical-path delay. Compare solo, fixed parallel and conditional help with the same budget. Disable speculative grouping where it delays the first useful result or adds spend. Treat design-only projects such as [AgentCacheX](https://github.com/Avish34/AgentCacheX) as adjacent proposals, without counting them as measured deployments.

The [research index](research-index.md#open-harness-questions) maps these questions to existing work. The [roadmap](../TODO.md) remains the implementation record.
