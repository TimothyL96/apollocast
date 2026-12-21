# Apollo Cast: scientific foundations and research atlas

**Research record · 2026-11-29 · Architecture synthesis, scientific mechanisms, reported evidence and original conceptual diagrams**

[Product and integration design](design-research.md) · [Collective-inference architecture](collective-inference.md) · [Implementation backlog](../TODO.md) · [Documentation index](README.md) · [Original diagram manifest](assets/research/README.md) · [Advanced collective-intelligence research](advanced-collective-research.md)

## How to use this record

This is the detailed scientific companion to Apollo's architecture, curated from the supplied *Apollo: A scientifically engineered AI harness* synthesis (29 November 2026), its original 25-SVG diagram package, and the preceding collective-intelligence research. It preserves the substantive research questions, methods, diagrams, comparisons, quantitative examples, source links, risks and rationale. The text is edited for a standalone engineering audience: interactive controls are represented by explicit values and formulas, duplicated interface labels are removed, and personal deployment examples are replaced by generic configuration concepts. The supplied SVGs are retained byte-for-byte under `assets/research/`; their original manifest identifies the source report sections. No external photographs or embedded interactive widgets are required to understand this record.

A new contributor with no conversation history should read:

1. This document for **why** the project exists, the scientific ideas, evidence, design constraints and experimental questions. Follow with [Advanced collective-intelligence research](advanced-collective-research.md) for the final information-theoretic, mathematical optimization, mechanism reliability and causal-evaluation research, including ten additional original SVGs and a roadmap crosswalk.
2. [Design research](design-research.md) for product behavior, native integration, configuration library, user experience, HQ and planned screen concepts.
3. [Collective inference](collective-inference.md) for **how** those ideas translate into runtime, data/authority contracts, roles, graphs, memory, evidence, verification and experiment architecture.
4. [TODO](../TODO.md) for the **authorized work**, dependency order, acceptance criteria and status. [Architecture](architecture.md), [run engine](run-engine.md), [qualification](harness-qualification.md) and recorded examples describe the actual implemented boundary; inspect the source and test receipts before changing it.

Do not treat a figure, research result, role prompt, aspiration or this document as an implementation receipt or authorization. TODO is the single backlog. When evidence or a proposed mechanism conflicts with an approved security constraint or work contract, the constraint wins; reconcile documents explicitly before expanding scope. Preserve stable acceptance IDs and historical evidence. The agreed end goal is a complete, customizable, qualified execution architecture. Basic built-in defaults and saved user configurations are sufficient initially; an optimal or learned selector is a later enhancement, not a dependency for delivering the mechanisms. No default or runtime decision binds a model brand, provider, account, deployment or hardware configuration. Named research systems and native integrations are references, not mandatory dependencies or default model choices.

**Evidence labels:** *Checked* means the linked abstract, source page or technical documentation was inspected in this or an earlier review; *reported* means a number or finding preserved from the supplied report without fresh independent confirmation of its exact experimental methodology; *hypothesis* means a proposed Apollo mechanism or scientific inference; *illustration* means synthetic/conceptual values or diagrams. None means reproduced by Apollo. Some primary sources were rechecked in this pass (AgentArch, parallel subagents, ProgramBench team allocation, MaAS, GEPA, CompactionBench, final MAST abstract, agent scaling and OpenTelemetry article). See the [research registry](collective-inference.md#12-research-and-implementation-references) for stable CI reference identifiers. This is not an exhaustive systematic review. All studies remain subject to task, model, harness, evaluator, cost, latency, sample and publication-version limits.

## 1. What Apollo is actually building

Apollo is a local-first, spec-driven, scientifically engineered AI harness. It began as a way to coordinate native coding agents. Its larger purpose is to organize the computation surrounding existing models: selectively activate agents and deterministic mechanisms, direct information, preserve knowledge, manage candidate search, verify work and improve future configuration choices through evidence. It competes at the end-to-end engineering workflow and outcome layer while reusing qualified native execution where that is sufficient. Apollo does not train, own or serve the foundation models. A model endpoint is not a complete agent harness; use a qualified native execution path or explicitly qualify a bounded adapter where a gap warrants it.

| Traditional deep learning | Apollo research space |
| --- | --- |
| ![Conceptual neural network](assets/research/01_traditional_deep_learning.svg) | ![Conceptual heterogeneous agent graph](assets/research/02_apollo_research_space.svg) |
| Weights, activations, layers, attention and training algorithms | Model/harness profiles, role, instruction, context, topology, reasoning controls, communication, memory and execution policies |

Both are optimization problems but at different levels. An LLM agent is not a neuron, and changing an information edge is not literally changing a differentiable neural-network weight. The analogy motivates varying the system's structure and information supply while studying the resulting distribution of outcomes. Execution is heterogeneous, stochastic, partially observable and constrained by authorization and available resources.

This research intersects inference-time scaling, multi-agent architecture search, collective intelligence, compound AI and classical cognitive architectures. There is no established universal solution for choosing the best heterogeneous agent organization across arbitrary tasks, native harnesses and constraints. This is not a claim that an entirely new scientific field has been discovered. [Google's scaling study](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/) evaluates 180 configurations and illustrates task-dependent benefit and degradation. The objective is to learn when and why a mechanism helps, not to maximize agent count.

Two mutually reinforcing product goals:

- A reliable engineering workbench that can run one qualified agent with little ceremony, or give power users full control over approved teams, roles, memory, communication, topology and adaptive execution.
- A local research environment that compares configurations using explicit hypotheses, observed state, protected evaluations, repeat trials and resource accounting. Research improves the product; it is not a prerequisite to configure or use the complete qualified architecture.

See [architecture identity and capability-first policy](collective-inference.md#12-full-capability-first-optimal-selection-later). An intelligent chooser should ultimately recommend from the same reusable library that users can configure manually. Static built-ins and user-owned versions are useful before any learned policy exists.

## 2. Decision systems and the control loop

There is no single AI decision model known to solve all of Apollo's decisions. Treat the control problem as several independently testable mechanisms, all operating on the same authoritative runtime state and protected specification.

![Observe, decide, act and evaluate conceptual control loop](assets/research/03_apollo_control_loop.svg)

**Figure interpretation:** a control cycle may act at worker, team or network level. The illustrated action arrow is conceptual, not unrestricted authority. Observe actual events and context, generate a proposal using rules/statistics/LLM judgment, validate admission, execute authorized work, then measure actual outcomes. No proposal may modify its own authority, mandatory criteria, protected evaluator or resource ceiling. Repeated cycles are represented by bounded new attempts and versioned amendments, not cycles in an already-approved dependency DAG.

| Decision problem | Candidate scientific/computational method | Apollo constraint |
| --- | --- | --- |
| Which harness is eligible? | Constraint satisfaction | Qualify native route, model, tool, policy, data destination and permission first. |
| Which model or role should investigate? | Capability ranking, contextual bandit | Manual profile selection and static presets first; learn only with evidence. |
| How to divide the work? | Task planning, graph partitioning | Preserve dependency correctness, ownership and cross-boundary integration. |
| Which hypothesis merits more work? | Search, Bayesian updating | Evidence lineage and calibrated assumptions; no invented probability from confidence text. |
| How many participants to activate? | Resource allocation | Honor exact/minimum/adaptive participation separately from concurrency and retries. |
| When to invoke an observer? | Event-triggered control | Observer advice, voting and authority are separate; deterministic safety control always applies. |
| Which candidate survives? | Executable evaluation, multi-objective ranking | Verify exact candidate and protected criteria; retain counterexamples. |
| When to stop? | Sequential decisions, optimal stopping | Mandatory obligations and budgets are binding; preserve best verified checkpoint. |
| Which organization performs best over time? | Architecture search, evolutionary optimization | Version and compare policies on held-out work before approved promotion. |

The first useful implementation is a bounded policy controller with straightforward rules, explicit waits, readiness checks and a deterministic admission/verification kernel. More complex optimizers are research options, not new foundational dependencies. A scheduler may allocate ready work; an LLM may reason about an ambiguous dependency, but neither can infer that an unobserved native capability is safe. See [the architecture's decision model](collective-inference.md#43-the-policy-engine-is-not-one-decision-llm).

### 2.1 AgentArch: evidence for model-architecture interactions

[AgentArch: A Benchmark for Evaluating Agent Architectures in Enterprise Workflows](https://aclanthology.org/2026.aacl-long.44/) by Tara Bogavelli, Hari Subramani and Roshnee Sharma (ServiceNow AI Research; AACL-IJCNLP, November 2026; [source code](https://github.com/ServiceNow/AgentArch)) evaluates **18 configurations** across four dimensions: orchestration, agent style (ReAct/function calling), memory and thinking tools. The evaluation covers two enterprise use cases of different difficulty. The reported best success rates were **70.8%** on the simpler task and **35.3%** on the more complex task. Checked against the ACL abstract.

These are different tasks, not an isolated causal estimate of task complexity. Preferred architectures varied with model and task. An appropriate configuration could allow smaller models to compete on simpler work. This supports treating the model-architecture interaction as an experimental variable rather than ranking generic intelligence scores and assuming a single best topology. The study does not establish which Apollo default to use, and neither of its best scores is an Apollo result. Retain exact study version, task type and evaluator when reusing the evidence ([CI-22](collective-inference.md#ci-22)).

## 3. Agentic computation beyond LLMs

Classical agentic AI predates language models: symbolic planning, reactive systems, multi-agent coordination and cognitive architectures have long addressed state, goals, commitments and actions. [Belief–Desire–Intention (BDI) agent architectures](https://ijcai.org/proceedings/2020/684) distinguish beliefs about the environment, objectives and committed intentions. Blackboard systems let specialists contribute to shared knowledge without one global conversational agent. ACT-R and Soar distinguish forms of working knowledge, long-term knowledge and goal-directed behavior. These are useful architectural references, not requirements to reproduce historical cognitive models literally.

| Computational responsibility | LLM needed? | Example |
| --- | --- | --- |
| Semantic reasoning | Often | Investigate a poorly specified architecture defect. |
| Reactive execution | No | Respond to a qualified context-pressure or lifecycle event. |
| Rule enforcement | No | Deny a tool call outside the approved scope. |
| Resource monitoring | No | Detect queue saturation, deadlines or known budget consumption. |
| Planning/scheduling | Not necessarily | Topological ordering, eligibility and ready-work dispatch. |
| Verification | Not necessarily | Run protected checks and inspect exact artifact receipts. |
| Optimization | No | Search a finite set of eligible configurations. |
| Learning | No | Estimate which policy works on a defined class of tasks. |
| Memory | Optional | Capture and restore durable state; optionally synthesize semantic summaries. |

A potential population of 100 logical participants need not mean 100 model sessions. Use lightweight deterministic operations for checks, scheduling, resource enforcement, evidence indexing and progress measurement. An independently scheduled non-LLM task may have its own identity and trace; ordinary functions need not become agents. Distinguish planned logical participants, real active sessions, attempts, tool calls and local computational units. Do not represent them all as identical inference costs or fictional employees. Actual admission and observed capability limits remain authoritative.

## 4. The foundation and effective configuration

Apollo's higher-level intelligence is only trustworthy when its local runtime and native integration are reliable. The architecture has six logical layers, not six mandatory processes or network services:

| Layer (bottom to top) | Responsibility |
| --- | --- |
| L1 Local system foundation | Storage, process control, workspace boundaries, security, permissions and telemetry. |
| L2 Harness integration | Native discovery and qualified adapters, provider/model connections, MCP, tools and skills. |
| L3 Execution runtime | Stable identities, task contracts, assignment/DAG, attempts, sessions and recovery. |
| L4 Cognitive infrastructure | Scoped context, memory, repository knowledge, claims/evidence and communication. |
| L5 Configurable orchestration | Role/population composition, observers, candidate search, bounded policies, later learning. |
| L6 HQ and Research Lab | Guided experience, graph and trace inspection, local experiments and analysis. |

![Runtime responsibility and execution boundaries](assets/design/collective-runtime.svg)

Do not require higher layers for simple work. A focused headless run uses the same safe execution kernel as a multi-team research experiment. Reuse the existing planner, scheduler, journal, recovery, review and delivery contracts; no competing scheduler, mandatory gateway, inference server, hosted telemetry service or separate research runtime. The first implementation gate is reliable native capability discovery and qualification, followed by cognitive state and configurable execution.

### 4.1 Identity and native harness discovery

| Entity | Meaning |
| --- | --- |
| Provider | Service/deployment boundary that supplies inference. |
| Model | Actual exposed model/deployment identity, not a presumed underlying family. |
| Connection/credential profile | Supported account or endpoint reference; distinct entitlements and data destinations. |
| Harness and adapter | Execution environment and qualified integration version. |
| Native session | One running/resumable conversation with route-specific state. |
| Logical agent | Stable identity across attempts and eligible session transitions. |
| Role | Responsibility, method, objective, context and requested capability; not a grant. |
| Team/population | Versioned group/organization, potentially private or replicated. |
| Workspace/candidate | Exact file/environment boundary and revision/checkpoint identity. |
| MCP server | Native configured provider of tools/resources. |
| Tool | Specific executable or resource capability with input, ownership and scope. |

The same underlying model accessed through different connections or harnesses may behave differently because of execution loops, instructions, tools and memory. Group model identity only where supported by evidence; never collapse distinct credential profiles, connection quotas, native behavior or grants. Compare effective configurations rather than a label alone. Exact version, setting, provenance and unknowns must survive into the experiment manifest. A custom role may request capabilities; its user-approved effective runtime profile resolves only against qualified available routes. No silent provider/model replacement or assumed effort-scale conversion.

### 4.2 Effective tools, skills and permissions

The following matrix is an illustration of different native configurations, not a supported-capability list:

| Configured capability | Harness A | Harness B |
| --- | --- | --- |
| File search | Present | Present |
| Terminal | Present | Present |
| Database MCP | Present | Not shown |
| Browser | Present | Not shown |
| Git MCP | Not shown | Present |

A capability registry needs to distinguish installed, configured, enabled, connected, model-visible, authorized, observed and unknown. A configured MCP server is not permission for every agent to invoke its tools. A route may not expose every stage of availability. Scope effective permissions to the intersection of the approved work contract, workspace, role, native enforcement and external provider/tool's own permissions. A reporting-only worker may receive read-only tools; an implementation worker may receive exact workspace writes. Similar tool names do not establish identical credentials, inputs or semantics. No blanket grant from role selection, automatic setup mutation or authorization based solely on a prompt.

Reuse [ACP initialization](https://agentclientprotocol.com/protocol/initialization) and [session setup](https://agentclientprotocol.com/protocol/session-setup) where qualified: version/capability negotiation, working directory, MCP configuration and optional lifecycle operations. Use richer supported native APIs/CLI where ACP does not expose required behavior; declare unsupported/unknown where neither can be qualified. MCP provides tools/resources, not interchangeable native-agent lifecycle control. See [native capability selection](design-research.md#capability-first-integration-and-fallback), [current tools](tools.md) and [qualification](harness-qualification.md).

### 4.3 Effective instruction and context manifests

| Source of instruction/information | Example |
| --- | --- |
| Provider policy | Model/service-level behavior not necessarily inspectable by Apollo. |
| Native harness guidance | Native system/default execution instructions. |
| User configuration | User-selected profile or native preference. |
| Project guidance | `AGENTS.md`, `CLAUDE.md` or equivalent applicable files. |
| Apollo policy | Approved work contract and runtime/reporting requirements. |
| Team guidance | Team strategy and authorized collaboration constraints. |
| Role guidance | Specialist objectives, methodology, output contract. |
| Assignment | Exact job, inputs, requirements and acceptance conditions. |
| Passed context | Authorized parent/team evidence or inherited contracts. |
| Retrieved context | Relevant memory, source or artifact supplied during execution. |

This is an information inventory, **not universal prompt precedence**. Preserve native and organization/project mandatory instructions; use supported append/selection/inheritance controls and record when effective state is unknown. Do not claim provider-private state or chain of thought is captured. A comparison inspector should show requested, supplied, effective/observed and unknown settings; applicable file scope, hashes and origin; tool visibility and grant receipts; actual context and disclosure history; versioned policy and native route. The supplied synthesis cites native project-instruction discovery and compaction behavior as examples of why two seemingly identical configurations can diverge. Inspect the route's actual documented and qualified behavior, not a brand-wide assumption. See [native instruction controls](design-research.md#native-instruction-controls-are-route-specific).

## 5. Separate the organization graph from work and information flow

The hierarchy, task dependencies, communication, candidate relationships and authority are independent dimensions. They must not be inferred from the same parent-child tree. All views are projections of a shared durable runtime; do not create separate databases just to draw each graph.

| Organization | Task dependency DAG | Communication |
| --- | --- | --- |
| ![Organization graph](assets/research/04_organization_graph.svg) | ![Task dependency graph](assets/research/05_task_dependency_dag.svg) | ![Communication graph](assets/research/06_communication_graph.svg) |
| Supervisory/ownership relationships | Prerequisite and readiness relationships | Authorized exchange and disclosure |
| **Evidence** | **Solution search** | **Authority** |
| ![Evidence graph](assets/research/07_evidence_graph.svg) | ![Solution search tree](assets/research/08_solution_search_tree.svg) | ![Authority graph](assets/research/09_authority_graph.svg) |
| Claim origins, support, challenge and reproduction | Alternative candidate lineage | Who may propose, intervene, admit or approve |

The original illustrations are schematic, not complete edge schemas or directed algorithm traces. Also expose context lineage, repository relationships and causal execution trace as separately typed views. Dependency edges must have valid direction, be acyclic in each approved plan and distinguish ordering from result-content dependency. Search may branch and converge through versioned candidates; communication may be bidirectional when authorized; authority remains explicit rather than transitive merely because two agents are connected.

### 5.1 Delegation, reporting and waiting

![Delegation hierarchy with separate evidence publication](assets/research/10_delegation_and_evidence_reporting.svg)

In the example, solid gray lines depict delegation; dashed teal lines represent direct evidence publication by selected workers. The shared registry is **scoped**, not a blanket broadcast. A worker can report assignment completion to its lead while publishing evidence to an authorized adjudicator or preserving an original report for later retrieval. This prevents lossy summaries at every management level. A lead should not reread every file by default; retrieve original evidence for important, surprising, conflicting, incomplete or high-risk claims and when verification requires it. Blind investigators must not receive others' findings until the approved disclosure phase.

| Communication/coordination policy | Behavior |
| --- | --- |
| Push | Publish a permitted discovery to a selected recipient when its policy allows. |
| Pull | Retrieve relevant evidence on demand, with scope and version checks. |
| Barrier | Wait for all explicitly required prerequisites. |
| Quorum | Proceed after an approved sufficient subset of eligible optional/alternative results. |
| Streaming | Publish permitted progressive results; record partial vs final state. |
| Selective escalation | Route significant minority evidence or a counterexample past an intermediate summary. |
| Event-driven | Propose new work when a qualified event satisfies a policy. |
| Work queue | Eligible workers claim jobs using durable leases/admission. |

A quorum cannot silently waive a required dependency or exact participation contract. A sub-orchestrator waiting on a worker should suspend its logical task or yield where supported, rather than poll a model to wait; preserve native session identity or use approved continuation when resuming. Unknown native liveness or unobservable child work must be represented honestly. Deduplicate artifacts without losing independent provenance. Record actual supplied content, recipients, phases, truncation, rejections and dependencies. Direct reporting does not grant new execution authority.

### 5.2 Replicated populations and role definitions

Replication can occur at the individual assignment, specialist method, overlapping investigation scope or entire-team level. These are different experimental dimensions. An illustrative hierarchy has one main orchestrator, five private populations, one lead per population, six worker roles per lead and two independent replicas per role. Thus `workers = 5 × 1 × 6 × 2 = 60`, `logical participants = 1 + 5 × 1 + 60 = 66`, excluding observers and infrastructure. This is a logical configuration, not a supported parallelism claim or a recommended starting count. A waiting participant, a retry, a replica and an active native session are distinct. Nested teams may use different responsibilities and result destinations. Track per-role, per-team and total activation budgets as well as concurrency and depth; maintain exact approved participation or explicitly report an infeasible/incomplete run.

![Independent population boundaries and delayed disclosure](assets/design/independent-populations.svg)

Role dimensions are responsibility, domain/scope, objective, perspective, investigation method, output contract, independence, permitted actions, native profile and context policy. Useful built-ins include lead/sub-lead, worker, reviewer, scout, integration investigator, independent challenger, consolidator, memory specialist, test designer, observer and adjudicator. User-defined roles can compose qualified behaviors rather than merely change a display name. A role's authority is resolved separately. The same role may use several model/harness profiles or distinct methods to encourage meaningful diversity. Vertical specialists can be paired with horizontal integration, end-to-end and generalist investigations; don't assume component-level correctness implies system-level correctness.

Reuse the existing Crew Portrait and profile library. User-defined/saved configurations appear before editable built-in starting points. Save versioned role, agent profile, team/topology and workflow/communication/decision presets independently, pin the effective versions to an approved plan, and allow per-run overrides. Generated names are presentation identity; `prepare` is local setup; tool definitions and live grants are separate. A custom role may request native capabilities but cannot grant them or invent unsupported execution behavior. See [role catalogue](collective-inference.md#role-catalogue-defaults-are-starting-points-not-limits), [typed coordination](collective-inference.md#54-coordination-and-reporting-are-distinct-from-the-reporting-tree) and [reusable configuration library](collective-inference.md#31-reusable-configuration-library).

## 6. Model placement, independent observers and resource allocation

There is no architectural requirement that the strongest model occupy the highest supervisory level. A high-capability implementation worker may add more value than a high-capability chief; a lower-cost lead can delegate critical judgment to an eligible specialist. Each role's required capability, task, authorized data destination, latency, effort controls and available resource allowance should inform allocation. Let users configure all qualified placements independently before trying to learn the best distribution.

| Top-heavy | Distributed expertise |
| --- | --- |
| ![High-capability chief](assets/research/11_model_allocation_top_heavy.svg) | ![High-capability specialist workers](assets/research/12_model_allocation_distributed_expertise.svg) |
| More capable chief; lower-cost eligible workers | More capable specialists at critical work |
| **High-capability team leads** | **Lower-cost collective** |
| ![High-capability local leads](assets/research/13_model_allocation_frontier_team_leads.svg) | ![Lower-cost team](assets/research/14_model_allocation_entirely_inexpensive.svg) |
| More local strategic judgment | Economical qualified profiles and protected verification |

Original color legend: purple represents the study concept of frontier inference, slate represents lower-cost inference. Neither color implies a fixed model class, free entitlement, superior correctness or a preferred brand. These are comparative arrangements, not mandatory tiers. Some workflows can use a single high-capability worker; others may use only lower-cost inference or deterministic operations. The user can pin a qualified model/connection and supported reasoning settings in a saved profile.

### 6.1 Coding-team allocation study

[Scaling Inference-Time Compute with Teams of Coding Agents](https://arxiv.org/abs/2610.17471) (Samway et al., October 12, 2026, ProgramBench; abstract checked in this pass) varies stage, model strength and population size to study reward-cost allocation. Reported observations:

| Comparison | Reported result |
| --- | --- |
| Teams vs solo agents | 3–7× the solo cost, with better reward in the evaluated setting. |
| Heterogeneous 17-agent vs strong homogeneous 5-agent team | 70% lower cost, 1.4 reward points behind. |
| Strong lead plus inexpensive planners | 47.5% of the all-strong team's additional reward for 13.9% of its additional cost. |
| Planning-only delegation vs delegation through all stages | Comparable reward at half the cost in the specified homogeneous setting. |
| Worker scaling | Planning continued to gain; implementation and verification plateaued beyond four workers in the evaluated setting. |

The 47.5% and 13.9% compare **incremental** gain and expenditure relative to the study baseline, not absolute task success or total cost. Inexpensive implementers reduced reward in that experiment. The authors' setup is not all engineering tasks, all native harnesses or all possible budgets. The result justifies testing cheap discovery/planning breadth, strong critical implementation and selective adjudication, not hardcoding a hierarchy or forcing a frontier chief. See [CI-03](collective-inference.md#ci-03).

### 6.2 Observers as an independent design dimension

An observer may be deterministic, LLM-based or hybrid; it may be local to a team, global, or one of several scoped observers. A global supervisory council may adjudicate disagreements between teams, while local observers challenge sub-leads, and the deterministic runtime monitors all authorized work for state/resource violations. Avoid supervisors continuously narrating other supervisors. Separate observe, advise, vote, propose, intervene, admit and approve; a more capable model does not gain broader authority.

| Observer responsibility | Useful behavior | Candidate implementation |
| --- | --- | --- |
| Resource | Concurrency, quota, cost, queue, deadline | Deterministic |
| Context | Pressure, omission, invalid restore | Hybrid |
| Quality | Weak evidence, false completion, assumption challenge | LLM/hybrid |
| Strategy | Competing approach or work decomposition | Qualified reasoner where justified |
| Diversity | Correlated or prematurely convergent investigations | Statistics/hybrid |
| Integration | Cross-team/interface conflicts | Hybrid |
| Security | Protected constraints and unauthorized actions | Deterministic enforcement plus specialist review |
| Meta-observer | Assess harm/benefit of other interventions | Experimental; bounded and evaluated |

Every observer has a defined scope, visibility, context, instructions, role, trigger, allowed action, budget and evidence output. Independent local observers need not see other teams' hypotheses. Cross-team interventions can break independence and must record disclosure lineage. A runtime safety violation may stop/hold work and notify an authorized reviewer; no LLM needs to authorize denial. Compare no semantic observer, final adjudicator, event-triggered advice, local observers and global/multiple observer arrangements. Count additional overhead and incorrect interventions. Limit nesting, retry and management budgets; monitor progress and preserve the best verified result. Do not let a continuous management loop dominate useful implementation. See [observer policy](collective-inference.md#53-observer-and-strategic-decisions) and [intelligence placement](collective-inference.md#55-intelligence-placement-and-multi-observer-configurations).

## 7. Context and memory as an optimization surface

Changing what is supplied to an agent, when, and in what order can change its investigation substantially. Context is not equivalent to an agent's private reasoning. The persistent memory archive and the information actually exposed to a session are separate. The role's default context, inheritance, phase-specific communication, memory restoration and report visibility must be configurable independently, subject to the same protected contract and scope.

| Context inheritance policy | Behavior |
| --- | --- |
| Full authorized inheritance | Supply the relevant authorized parent material broadly; never all unrelated history or secrets. |
| Minimal inheritance | Supply original assignment and mandatory requirements plus the minimum permitted inputs. |
| Targeted inheritance | Select necessary facts, contracts and supporting evidence. |
| Blind investigation | Share the protected baseline but withhold competing conclusions until initial reports are frozen. |

For example, use blind discovery of a defect and then targeted context sharing for the chosen implementation. Avoid unintentional anchoring: a correct new discovery can still distract another investigator from a separate issue. Verified common baseline facts differ from evolving team/agent findings, candidate-specific evidence, independent verification material and observer context. Explicit disclosure policies (collaborative, isolated, delayed, selective, adversarial) govern when recipients may access those records; phase changes and actual exposure are durable evidence. Permission filtering must cover native history/config/workspaces, retrieval, tools/skills, logs/UI and observer advice, not just omit a line from a prompt. If an opaque native route cannot establish the requested independence or tool boundary, the configuration is unsupported for that purpose.

### Semantic navigation experiment

**Candidate only, 2026-12-17.** Does semantic evidence reduce the total cost of a correct change, especially when several agents share an index? The [Netflix case study](https://blog.jetbrains.com/ai/2026/10/how-netflix-made-ai-coding-agents-more-efficient/) reports typical efficiency gains of 20–30% across two JVM codebases using a headless engine and a custom daemon. Its headline 65% concerned navigation in one configuration. A [Python and TypeScript pilot](https://arxiv.org/abs/2608.13568) found higher reference precision with similar recall and greater token use for that task. Neither study establishes an Apollo result or a universal backend ranking.

#### Shared graph discovery with SpannerCG

**Optional R03 study.** Can an engineer identify an affected service without cloning every repository? The [router](https://github.com/cloudspannerecosystem/spannercg/blob/b4f30132ff1c80596efc96154861bfd3c344b17d/src/mcp/repo-router.ts#L10-L54) selects a published repository and the [source provider](https://github.com/cloudspannerecosystem/spannercg/blob/b4f30132ff1c80596efc96154861bfd3c344b17d/src/mcp/source-provider.ts#L138-L170) can return stored source. This requires someone to index the repositories first. Querying several graphs does not prove a service-to-service link. [Google’s savings](https://cloud.google.com/blog/products/databases/cut-ai-coding-agent-token-costs-with-code-graphs-on-spanner) compare with file search. Apollo already has [pinned SCIP and reviewed IntelliJ lookups](code-intelligence.md).

The [Java resolver](https://github.com/cloudspannerecosystem/spannercg/blob/b4f30132ff1c80596efc96154861bfd3c344b17d/src/resolution/frameworks/java.ts) handles some Spring configuration references. The [event synthesizer](https://github.com/cloudspannerecosystem/spannercg/blob/b4f30132ff1c80596efc96154861bfd3c344b17d/src/resolution/callback-synthesizer.ts#L2895-L2999) connects recognizable Java publication sites and listeners by type name. Treat these as leads. Include two unrelated events with the same simple name, publication through a variable and a Kafka topic configured at runtime. Broker routing and active bean selection remain unverified.

For any future adapter, require an exact approved repository ID and independent access checks for listing, querying and returning source. The [example deployment](https://github.com/cloudspannerecosystem/spannercg/blob/b4f30132ff1c80596efc96154861bfd3c344b17d/terraform/README.md) grants instance-level reader access. Test that forbidden names and bodies stay hidden even on ambiguous requests. Record the indexed and requested commits per repository. A last-indexed main snapshot cannot establish a PR head or uncommitted edit. Keep stale or unknown results out of current-revision evidence.

Compare file search, SCIP, SCIP plus IntelliJ and SCIP plus the graph on three synthetic repositories. Score four questions each on Java references, Spring wiring, events, cross-repository use, ambiguous broker links and revision drift. Separate equal-source comparisons from checkout-free discovery. Score correct answers, unsupported confident claims, missed links and appropriate abstentions first. Reject any unauthorized disclosure. Then compare elapsed time, tokens, calls and amortized indexing cost.

#### Candidate sources and rights

| Source | What to evaluate | Availability and limits |
| --- | --- | --- |
| [Local IntelliJ MCP](https://www.jetbrains.com/help/idea/mcp-server.html) | Symbol information and call hierarchy in an open project | Check installed version, enabled tools, project identity and entitlements. Keep broader IDE actions outside the grant. |
| [Remote IDE backend](https://www.jetbrains.com/help/idea/remote-development-overview.html) | An optional connection to the indexed remote workspace | Verify endpoint access, path mapping and backend revision. [Reported editor-state differences](https://youtrack.jetbrains.com/issue/IJPL-262345) make client selection an unreliable input. |
| [JetBrains IDE CLI](https://blog.jetbrains.com/blog/2026/12/15/redefining-the-ide-intelligence-delivered-everywhere/) | Headless Java and Kotlin queries in CI | The announcement describes company testing and design partners. Public access, pricing and embedding rights remain unconfirmed. |
| [SCIP-Java](https://github.com/scip-code/scip-java) | Generate a revision-specific Java or Kotlin index and query it offline | Apache 2.0. Account for build execution, incomplete indexing and [redistribution obligations](https://www.apache.org/licenses/LICENSE-2.0). |
| [Eclipse JDT LS](https://github.com/eclipse-jdtls/eclipse.jdt.ls) | Interactive Java references, diagnostics and hierarchy | Validate the actual Gradle or Maven import. Review [EPL 2.0](https://github.com/eclipse-jdtls/eclipse.jdt.ls/blob/main/LICENSE) source availability and notice obligations when distributing the covered software. |

[Free IntelliJ features permit commercial development](https://sales.jetbrains.com/hc/en-gb/articles/360021922640-Can-I-use-free-versions-of-IntelliJ-IDEA-and-PyCharm-for-developing-commercial-proprietary-software). For internal use, check the applicable user, plugin and concurrency terms. Before sharing a backend, hosting it for customers or bundling binaries, verify the [organizational agreement](https://www.jetbrains.com/legal/docs/toolbox/license/) and obtain any additional rights required. Review [open-source components](https://github.com/JetBrains/intellij-community/blob/master/LICENSE.txt) separately from proprietary IDE features.

#### Paired comparison

1. Pin a [DGS Framework](https://netflix.github.io/dgs/) revision, JDK, build inputs and protected evaluation cases. Include overloaded calls, interface implementations, cross-module impact and one small edit. Prelabel exact reference sets and ambiguous runtime cases independently of the tested backend.
2. Compare approved lexical retrieval with the same retrieval plus Apollo-managed SCIP evidence. Use identical task scopes, model settings, instructions, team topology and total budgets. Pair repeats by task and randomize order. Separate cold index construction from warm queries. Compare single-agent and team runs in separate groups.
3. Measure protected test success, precision and recall, missed references, tokens, elapsed time, build and refresh costs and cost per successful task. Retain blocked imports, stale indexes and partial results. Test disclosure with an excluded file and a source-blind reviewer. Any unauthorized disclosure disqualifies the route.
4. Predeclare the minimum useful saving and acceptable correctness bounds before execution. Report paired differences and uncertainty. Add direct IntelliJ MCP only after qualification. To measure delivery mode separately, compare direct and managed queries against the same engine and snapshot.

Use [P11.1 and P11.2](../TODO.md#post-g11-closure-sequence) for manifest and measurement design. Existing Research Lab views could eventually compare results. Consider routing recommendations only after replicated evidence. [Batch 2E](../TODO.md#batch-2e-code-intelligence-and-semantic-mcp) includes the local IntelliJ MCP and SCIP-Java integrations. The comparison remains optional and has no recorded Apollo results.

### 7.1 Memory subsystem

| Responsibility | Purpose |
| --- | --- |
| Capture | Persist supported events, task state, artifact identity, checks and actual disclosures. |
| Archive | Retain authorized original reports, evidence and checkpoints with provenance/retention policy. |
| Consolidate | Optionally extract useful semantic state before context exhaustion. |
| Retrieve | Select scope-relevant records on demand, preserving original sources and omissions. |
| Assemble | Construct task-specific inputs, canonical protected contract and versioned manifest. |
| Validate | Check mandatory constraints, revision, event watermark, lineage, budget and authority. |
| Control access | Enforce project/team/agent/candidate/verifier/observer visibility. |
| Lifecycle | Resume, native compact, cold/structured/independent restart, fork or recover. |
| Learning memory | Retain authorized measured lessons and versioned policy outcomes. |

![Context lifecycle and validated continuation](assets/design/context-lifecycle.svg)

Preserve the original protected requirements independently of summaries. Capture deterministic state during execution, optionally prepare semantic summaries asynchronously, validate before restore and reconcile newer events. Use qualified native usage and lifecycle events; when context pressure cannot be observed, use explicit episode boundaries or approved manual restart. A native resume/compaction is not a new session with a reconstructed handoff; a fork creates an alternative candidate/session and does not reset logical work, authority, resource use or participation. Stale or leaking memory packages fail validation. Preserve evidence, coverage, rejected alternatives, unresolved risks, tests/checkpoints, next-step proposals and exposure lineage. Do not assume external memory recovers provider-private state, hidden reasoning or a larger attention window. Keep raw sensitive content out of unnecessary traces.

### 7.2 Reusable memory boundary

The logical memory interface should be clean enough to serve other qualified harnesses or become a standalone package eventually, providing lifecycle adaptation, searchable memory, context reconstruction, provenance and access control. Keep it within Apollo initially, using existing durable storage, until real integration and restoration constraints are understood and the interface is stable. Validate it through multiple qualified routes before extracting into a separate repository. A separate package is not a second state system or a reason to postpone P09.4. No mandatory model server, vector database or global knowledge pool. See [context engineering](collective-inference.md#6-context-engineering-as-an-independent-subsystem) and [memory boundary](collective-inference.md#context-assembly-and-reusable-memory-boundary).

### 7.3 CompactionBench: why preservation matters even for one agent

[Benchmarking Long-Horizon Agent Context Compaction with CompactionBench](https://www.microsoft.com/en-us/research/publication/benchmarking-long-horizon-agent-context-compaction-with-compactionbench/) (Liu et al., November 2026; primary abstract checked) analyzes a production coding-assistant workload:

| Study statistic | Reported value |
| --- | ---: |
| Agentic coding sessions | 13.5 million |
| Users | 3.2 million |
| LLM calls | 760 million |
| Sessions triggering compaction | 7.8% |
| Share of tokens attributable to those sessions | 44.2% |
| APEC evaluated total-cost reduction | Up to 25.4% |
| APEC evaluated execution-time reduction | 9.6% |

The study's APEC mechanism prepares fine-grained indexed summaries progressively off the critical path and preserves stable prefix reuse; the authors report improved evaluated task quality as well as resource reduction. This motivates proactive context preservation, not a guarantee of equivalent gains for Apollo's external handoffs. Separate cache effects, latency, summarization expenditure, semantic loss and actual continuation quality. [CI-14](collective-inference.md#ci-14) and [ACON](https://arxiv.org/abs/2510.00615) provide related memory/compression research; [MemGPT](https://arxiv.org/abs/2310.08560) and [ReCAP](https://www.microsoft.com/en-us/research/publication/persistent-context-graphs-for-efficient-memory-compaction-in-llm-agents/) motivate tiered memory and context relationships. Measure cold restart, native compaction, structured restore and proactive preparation separately. A simpler fresh session is a strong baseline, not a straw man.

### Contrastive harness refinement

**Research candidate for Batch 4.** When a task stalls, does changing the instructions or tool guidance help more than giving the original configuration another attempt? [Google Research’s Harness²](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/README.md) keeps model weights fixed. Its [parallel implementation](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/core/recursion.py#L354-L460) runs a reference, probes a general change and a domain-specific change on the same task, then runs a composed configuration. Even one parallel step normally takes four task executions plus improvement work. Sequential mode carries changes through successive rounds. [Reflection](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/core/selection.py#L402-L470) records lessons from the adopted result. Adoption alone cannot establish correctness.

The [paper, Tables 1–3](https://arxiv.org/pdf/2610.14224#page=8) reports maximum one-step gains of 11.5 WorkBuddy-Bench points, 4.5 JobBench points and 11.8 percentage points of LAB partial criterion pass rate. Removing the library or the general/domain split lowered scores in the reported ablation. The study used a separate editor and additional inference. These results do not establish better mergeable patches or lower total cost in Apollo. The [release guide](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/docs/EXPERIMENTS.md#web-access) reports a validation rollout retrieving a public grading rubric. Keep grading data outside every execution and improvement path.

#### Proposed engineering comparison

Use 30 disposable tasks balanced across repairs, refactors, multi-module edits, regression-sensitive changes and ambiguous requests. Split by project before collecting lessons. Compare a strong native agent, fixed Apollo guidance, retrieval only, one refinement round without history, and refinement with earlier development lessons. Include a repeat of the unchanged configuration under the same total budget. Match executor, inputs, tools and mandatory checks. Randomize paired order and isolate each arm’s state. Freeze the library before held-out evaluation.

| Packet | What to capture if this study is selected |
| --- | --- |
| P11.1a–c | Pin parent and child configuration versions, editor, task order, library snapshot, grants and total budget. Preserve failed probes and exact diffs for inspection. |
| P11.2b–d | Compare hidden-check success, regressions, incorrect confident approvals and reviewer effort before elapsed time and total cost. Count proposals, probes, selection and reflection. Remove retrieval, separate scopes and composition one at a time. |
| P11.3a–b | Preview the maximum work before approval. Show what changed, which behavior differed and whether the selected patch passed independent checks. |
| P11.4a, P11.4d–g | Allow staying with the simpler route. Bound edits to eligible versioned configuration fields. Keep general and domain lessons separate with counterexamples. Require held-out evidence, human promotion and rollback. |

For example, compare a general instruction to verify every affected caller with a Java-specific instruction to consult an already authorized index. A composed variant may reuse both. It cannot add a tool grant, change an evaluator, weaken a required check, install scripts or modify a live run. The existing [optimization engine](../run_engine/optimization.py) and [Research Lab](research-lab.md) are the starting points. No recursive editor is claimed as shipped.

## 8. Computer-science and optimization mechanisms

Use algorithms according to their mathematical properties. Do not reimplement well-tested infrastructure or add an optimizer just because a paper uses it. For example, SQLite already provides persistent indexes and Git provides content/revision identity; neither a B-tree nor a red-black tree determines whether an engineering hypothesis is correct.

### 8.1 Data structures and graph algorithms

| Technique | Potential Apollo use |
| --- | --- |
| B-tree / B+ tree | Persistent event, timestamp and record indexing. |
| Red-black tree | Ordered in-memory structures where a library implementation is appropriate. |
| Priority heap | Ready jobs and eligible resource priorities. |
| Trie | Repository paths, instruction scope and symbol lookup. |
| LRU/LFU | Bounded caching of frequently used authorized context. |
| Merkle tree/content hashes | Artifact identity and change verification; not proof of semantic truth. |
| Directed acyclic graph | Approved task prerequisites and execution ordering. |
| Topological sort | Ready/blocked jobs and valid ordering. |
| Critical path | Observed/estimated bottleneck and scheduling analysis; unknown times stay unknown. |
| Strongly connected components | Detect circular dependencies/related repository components. |
| Graph partitioning | Group coupled work and identify cross-boundary contracts. |
| Maximum/min-cost flow | Candidate bounded resource-allocation problems where assumptions fit. |
| Bloom filter | Probabilistic screening for repeated content; false positives require exact check before discarding work. |
| Inverted index | Search authorized reports and repository knowledge. |

Use deterministic file/module/build/test and symbol inventories before semantic mapping. Mark static, inferred, observed and unresolved relationships distinctly. Cache by exact revision/candidate, analyzer and scope, not a mutable path alone. Reuse existing parsers and storage where possible. For overlapping investigations read-only reuse is valuable; competing writes require candidate isolation or ordered ownership. Source-blind acceptance must not receive maps that disclose protected sources.

### 8.2 Search and planning

| Breadth-first | Depth-first |
| --- | --- |
| ![Breadth-first search concept](assets/research/15_search_breadth_first.svg) | ![Depth-first search concept](assets/research/16_search_depth_first.svg) |
| Examine alternatives by depth | Explore one promising hypothesis deeply |
| **Beam search** | **Monte Carlo tree search** |
| ![Beam search concept](assets/research/17_search_beam.svg) | ![Monte Carlo search concept](assets/research/18_search_monte_carlo_tree.svg) |
| Retain a bounded number of promising branches | Trade exploration against exploitation using repeated evaluations |

These original diagrams show concepts, not exact algorithm traces. A node might be an implementation candidate, hypothesis, workflow configuration or continuation from a checkpoint. Keep those search spaces distinct. Other methods include best-first search, A* only when a meaningful cost/heuristic exists, hierarchical task-network planning, behavior trees and constraint solvers. The first runtime must support manual/explicit bounded fork, compare, promote, prune, restart and escalation with checked lineage. Do not require MCTS or a learned ranking to expose those mechanisms. Never prune a required participant or counterexample to make a preferred branch look better. Preserve the best verified checkpoint and record why a candidate was retired. Reevaluate the exact selected/merged candidate rather than reuse stale checks.

### 8.3 Learning and multi-objective optimization

| Technique | Potential purpose and caveat |
| --- | --- |
| Bayesian optimization | Search expensive configuration evaluations; requires meaningful observations and uncertainty model. |
| Contextual bandits | Learn task-conditioned routing; manage exploration cost, selection bias and nonstationarity. |
| Hyperband/successive halving | Screen variants cheaply; early fidelity must predict useful later performance. |
| Genetic algorithms | Vary and select role, instruction and topology presets under constraints. |
| Quality-diversity search | Keep different promising solutions instead of collapsing to one homogeneous strategy. |
| Pareto optimization | Keep tradeoffs across verified quality, cost and latency instead of an arbitrary total score. |
| Reinforcement learning | Research sequential scheduling decisions only after trustworthy feedback and enough samples. |
| Mixed-integer optimization | Allocate limited slots/resources under eligibility and capacity constraints. |
| Statistical design of experiments | Screen factors, estimate interactions and uncertainty without exhaustive combinations. |

None requires training a new foundation model. A future experimenter may propose a different policy based on actual traces, validate it under the same approved conditions, and preserve the evidence. Promotion to a production default is separate, versioned, independently evaluated and approved. Keep user-pinned/manual fallback and rollback. Initial recommendations can be simple explainable defaults.

### 8.4 Research on improving agent architectures

[MaAS: Multi-agent Architecture Search via Agentic Supernet](https://proceedings.mlr.press/v267/zhang25bi.html) (Zhang et al., ICML 2025; abstract checked) selects query-dependent agent architectures from a distribution rather than one monolithic workflow. Across six benchmarks, the authors report 6–45% of compared inference expenditure and a reported performance advantage of 0.54–11.82%. Retain the paper's percentage notation; do not treat it as an Apollo score or a directly comparable absolute pass-rate increase. [CI-06](collective-inference.md#ci-06).

[GEPA: Reflective Prompt Evolution Can Outperform Reinforcement Learning](https://arxiv.org/abs/2507.19457) (Agrawal et al., ICLR 2026; [code](https://github.com/gepa-ai/gepa), revised abstract checked) uses trajectory feedback, reflective prompt changes and Pareto selection. Across six tasks the abstract reports 6% average advantage over GRPO, up to 20%, with up to 35× fewer rollouts. The supplied synthesis labeled the average as +6 percentage points; this record uses the primary abstract's wording, without imposing a different unit. Prompt optimization is not a demonstration of arbitrary topology optimization or provider-weight training in Apollo. Use permitted observable engineering evidence rather than assume hidden reasoning traces. [CI-29](collective-inference.md#ci-29).

Additional mechanisms to study: [AFlow](https://arxiv.org/abs/2410.10762) (workflow search), [AgentPrune](https://arxiv.org/abs/2410.02506) (communication pruning), [AgentDropout](https://arxiv.org/abs/2503.18891) (redundant agent/message reduction), [Adaptive Graph Pruning](https://arxiv.org/abs/2506.02951), [DyLAN](https://github.com/SALT-NLP/DyLAN), [SWE-Search](https://proceedings.iclr.cc/paper_files/paper/2025/hash/a1e6783e4d739196cad3336f12d402bf-Abstract-Conference.html) and [SE-Agent](https://github.com/wanghuacan/SE-Agent). These are study-specific methods, not adoption requirements. If removing communication reduces tokens but loses a mandatory constraint, the result is unacceptable regardless of efficiency. The architecture supports explicit configurable graphs first; optimization is evaluated later.

## 9. Biology, neuroscience and evolution

![Variation and selection across alternative branches](assets/research/19_evolution_variation_and_selection.svg)

Biological inspiration is a source of testable computational hypotheses, not a claim of human-like cognition, consciousness, guaranteed emergence or direct equivalence to a neural circuit. Organisms optimize different objectives under different constraints. Translate useful mechanisms into observable state and experiments.

**From swarm behavior to a task recommendation.**

One proposed [Batch 4](../TODO.md#post-g11-closure-sequence) experiment asks whether a second agent catches a plausible but incorrect fix. Start with a solo agent, then compare two independent proposals with and without a bounded challenge round. Keep tasks, model access, total resource limits and mandatory checks matched. Record which evidence each participant saw. A second agent repeating the same source is weak corroboration.

Measure correct selections, rejected good fixes, incorrect approvals, reviewer minutes and cost. Compare challenge against the two-proposal control to isolate its effect. The solo comparison measures the whole workflow. On held-out tasks, report uncertainty and where the extra round hurt. For example, shared mistakes may survive a unanimous vote. A recommendation should explain whether another check would resolve a specific disagreement. Any policy change still needs review and rollback support.

| Inspiration | Computational interpretation | Limitation and test |
| --- | --- | --- |
| Excitation / sparse activation / reflex | Activate useful specialists only when needed; deterministic fast path | Measure quality and overhead; never skip required approval/checks. |
| Inhibition / synaptic pruning | Reduce effort on invalid hypotheses or redundant communication | Preserve minority evidence and exploration; never prune on persuasive language alone. |
| Population coding and evidence accumulation | Independent candidates and supporting/contradicting observations | Distinguish repeated claims from independent reproductions. |
| Attention / working memory | Select relevant inputs and protect critical constraints | Test distraction, omission, order effects and anchoring. |
| Long-term memory / consolidation | Durable engineering state, indexed artifacts, validated continuation | Compare fresh sessions and actual retention; summaries may preserve errors. |
| Neuroplasticity | Learn versioned routing/context preferences | Use held-out evaluation and explicit promotion, not model-weight changes. |
| Homeostasis | Backpressure, resource limits, cancellation and sustainable scheduling | Unknown native capacity stays unknown; avoid unlimited inference. |
| Redundancy | Alternative execution and investigation paths | Measure marginal improvement and correlated failure. |
| Niche specialization | Distinct useful roles, methods and capability profiles | Ensure cross-component integration and independent verification. |
| Evolutionary variation, selection and inheritance | Competing preset variants, measured selection, versioned inheritance | Preserve diversity and best verified checkpoint; no automatic policy deployment. |
| Honeybee independent scouting/quorum/inhibition | Independent discovery then controlled evidence exchange and adjudication | Quorum is not truth or permission to waive mandatory work. |

Two important source analogies are [a neural mechanism for terminating perceptual decisions](https://pubmed.ncbi.nlm.nih.gov/37352857/) (2023; [DOI](https://doi.org/10.1016/j.neuron.2023.05.028)) and [stop signals/cross-inhibition in honeybee collective decisions](https://pubmed.ncbi.nlm.nih.gov/22157081/) (2012; [DOI](https://doi.org/10.1126/science.1210361)). They suggest bounded evidence accumulation and reducing effort on disproven alternatives; they are not coding-agent benchmarks. Global Workspace Theory, cognitive blackboards, Condorcet's jury theorem, information bottlenecks, mixture-of-experts routing and control theory also provide useful analogues. An LLM's agreement is not evidence that its error is independent. A verified counterexample can be decisive even when most agents prefer another answer.

**Three complementary biological research foundations.** The two earlier studies address selection and termination; a third addresses continuity of accumulated information between populations. Preserve their bibliographic details for research presentations and future implementation decisions:

| Primary study | Biological result or model | Apollo research hypothesis (not measured Apollo behavior) |
| --- | --- | --- |
| Seeley et al., *Stop signals provide cross inhibition in collective decision-making by honeybee swarms*, Science 335(6064), 108-111 (6 January 2012; first published online 8 December 2011). [DOI](https://doi.org/10.1126/science.1210361) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/22157081/) | Nest-site scouts use inhibitory signals directed toward competing groups. The paper's analytical model explains how cross-inhibition can resolve deadlock between equally attractive sites. | Compare independent exploration with bounded challenge, suppression and reopening policies. A majority or inhibition signal must never erase evidence or waive mandatory checks. |
| Stine et al., *A neural mechanism for terminating decisions*, Neuron 111(16), 2601-2613.e5 (16 August 2023). [DOI](https://doi.org/10.1016/j.neuron.2023.05.028) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37352857/) | Recordings and inactivation during macaque perceptual decisions support a causal role for the superior colliculus in decision termination after cortical evidence accumulation. | Evaluate risk-dependent stopping policies and protected acceptance; evidence of progress matters more than accumulated model confidence. |
| Brown et al., *Neural circuit models for evidence accumulation through choice-selective sequences*, Nature Communications 17, article 4055 (17 March 2026). [DOI](https://doi.org/10.1038/s41467-026-70267-9) · [Publisher](https://www.nature.com/articles/s41467-026-70267-9) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41844598/) · [Open full text](https://pmc.ncbi.nlm.nih.gov/articles/PMC13139583/) | Two proposed circuit mechanisms carry accumulated evidence through sequential activation: relative firing in competing neuronal chains, and the location of a gated activity pattern (bump). Analysis of recordings from four mouse brain regions finds distinct evidence-tuning patterns consistent with different candidate mechanisms. | Compare evidence-preserving handoffs and structured restarts with lossy summaries across layers. Retain original facts, contradictions and candidate identity. Test whether accumulated evidence survives transitions; do not equate agents with neurons or assume that the biological encoding applies to software. |

The third study is recorded as [CI-34](collective-inference.md#ci-34), recovering the explicit paper reference identified in the earlier supplied research. Its relevance is to the existing context/handoff and competing-population mechanisms, not a new TODO or a demonstrated performance benefit. Bibliographic identities, abstracts and selected published results were checked on 29 November 2026; no biological or Apollo experiments were reproduced.

## 10. Centralized, decentralized and hybrid coordination

| Centralized | Decentralized | Hybrid |
| --- | --- | --- |
| ![Central coordination](assets/research/20_topology_centralized.svg) | ![Peer coordination](assets/research/21_topology_decentralized.svg) | ![Hybrid coordination](assets/research/22_topology_hybrid.svg) |
| One coordinating hub | Authorized peer network | Local coordination, shared strategic control |

| Factor | Centralized | Decentralized |
| --- | --- | --- |
| Strategic consistency | Easier common planning | Requires explicit coordination/contract. |
| Management bottleneck | Potential central queue and lossy summary | Distributed decisions can reduce that bottleneck but add communication. |
| Independent discovery | Requires deliberate isolation | Can be natural, but peer exchange can still anchor findings. |
| Conflict resolution | Explicit central authority | Requires well-defined protocol and escalation. |
| Failure containment | Depends on central validation and admission | Depends on scope, peer validation and protected checks. |
| Large-population scaling | Hub may saturate | Potential parallel capacity; not automatic performance improvement. |

Useful distributed-systems ideas: queues, leases, gossip, quorum, causal ordering/vector clocks, replicated logs and failure recovery. Consensus on durable state is not a proof of the correctness of an LLM-generated hypothesis. A local transactional event store is usually simpler than blockchain; decentralized logical agent coordination does not require physically decentralized storage. Start with one authoritative journal and typed communication/admission semantics. Users should configure central, peer and hybrid relationships where qualified, including asynchronous workers that publish direct evidence without acquiring unapproved action rights. Agent autonomy cannot override the protected evaluator or the admission controller.

Research on decentralized execution such as [Agensh](https://github.com/microsoft/Agensh) is worth studying for coordination and large-scale resource management; its fixed-time scaling demonstrations are not equal-compute comparisons. [AgentTeams](https://github.com/agentscope-ai/AgentTeams), [Argonauts Code](https://github.com/sheng-tse/argonauts-code), [LongHorizon-Harness](https://github.com/AMAP-ML/LongHorizon-Harness) and [SoduWork](https://github.com/mdiri-ai/SoduWork) are relevant native lifecycle, candidate and policy references. Inspect code, license and execution behavior before reusing anything. See the [architecture shortlist](collective-inference.md#81-competitor-and-reuse-shortlist).

### NOCA and execution assurance

**Source inspection.** NOCA’s [native orchestrator](https://github.com/NVIDIA/NOCA/blob/532a0fc983640b6540d47e6d6e0007792c27620c/agent/src/noca_agent/orchestrator.py#L48-L102) checks requirement coverage, eligible observations and outstanding terminal operations. Its [host relay](https://github.com/NVIDIA/NOCA/blob/532a0fc983640b6540d47e6d6e0007792c27620c/internal/relay/dispatch.go#L8-L37) checks an authorized call, records dispatch, returns a saved outcome for a completed call and refuses to replay a call still dispatching or unknown. These are route-specific mechanisms. Apollo’s [planned reconciliation](architecture.md#planned-action-reconciliation) extends its existing journal without requiring another orchestrator.

**Paper claims and limits.** The [authors](https://arxiv.org/abs/2612.29645) report 83.0% mean partial credit and 44.4% full success on 108 OSWorld 2.1 tasks. [Section 11](https://arxiv.org/pdf/2612.29645#page=42) acknowledges that a valid citation may be irrelevant, desktop freshness protections vary across interfaces and target account permissions still matter. These computer-use results do not establish correctness for engineering patches or containment in Apollo.

**Optional R03 evaluation.** [Lite](https://github.com/NVIDIA/NOCA/blob/532a0fc983640b6540d47e6d6e0007792c27620c/agent/src/noca_agent/lite.py#L327-L364) forwards and records direct controller requests without a model. A timed-out mutation may have executed. Do not assume the native completion or approval loop applies. Assess Lite separately from the [OpenShell sandbox policy](https://github.com/NVIDIA/NOCA/blob/532a0fc983640b6540d47e6d6e0007792c27620c/internal/sandboxpkg/assets/policy.yaml). On a disposable target, start with scoped reads, then use a reversible fixture to check lost responses, stale state, duplicate effects and unauthorized access. Neither route has been run or qualified here. Neither is required for 2F or 3D.

## 11. Scientific experimentation: how to test Apollo's advantage

The Research Lab is a first-class product capability. Users can create, save, reproduce and compare qualified configurations, including ones that are not yet recommended by Apollo. The research question is not whether a swarm's output sounds better, but whether its verified outcomes, reliability and resource tradeoffs improve under a stated protocol. Initial static configurations can be used immediately as their mechanisms qualify. Comparative evidence is required for claims of superiority and promotion of learned defaults, not for making configurable features available.

### 11.1 Search space and experimental factors

| Illustrative factor | Number of choices |
| --- | ---: |
| Topology | 5 |
| Team size | 4 |
| Worker model/profile | 4 |
| Lead model/profile | 3 |
| Reasoning effort | 3 |
| Context strategy | 4 |
| Observer policy | 4 |
| Harness | 3 |
| Communication policy | 4 |
| Verification policy | 3 |
| Worker replication | 3 |
| Initial instructions | 3 |
| Scheduling policy | 3 |

The product `5 × 4 × 4 × 3 × 3 × 4 × 4 × 3 × 4 × 3 × 3 × 3 × 3` is **11,197,440** full-factorial combinations, before tasks, versions and stochastic repetitions. Counts are illustrative (recalculated in this review), not feature limits, recommended options or a feasible Cartesian product. Reject incompatible or unauthorized combinations before proposing a trial. A later planner can include role placement, observer scope, communication edges, cache policy and intervention trigger as additional factors. Do not run every combination.

### 11.2 Efficient experiments and statistically defensible comparison

Use sequentially more informative experiments: generate eligible variants; screen factors; compare promising contrasts and interactions; repeat; validate on fresh held-out tasks; then propose an approved recommendation. [NIST's engineering statistics handbook on fractional factorial design](https://www.itl.nist.gov/div898/handbook/pri/section3/pri3325.htm) is a relevant reference. Lower-resolution screens can confound main effects and interactions, so analyze important combinations with higher-resolution designs or targeted ablations. Successive halving requires a reliable low-fidelity signal; do not discard slow but correct long-horizon strategies because early metrics are poor. No automatic provider calls from an experiment definition or recommendation.

Example contrasts: continuous native run, fresh sessions, independent best-of-N, native built-in delegation, hierarchical specialists, duplicated roles, independent populations, delayed versus targeted context exchange, local/global observers, different model/effort placement, proactive memory, fixed versus explicitly adaptive topology and learned versus static selection. Hold the protected evaluator and relevant task/inputs constant. Test the effects of one change and selected interactions; avoid evaluating a cumulative chain and attributing all improvement to the last change. Strong baselines include an optimized native single agent, a fresh session and better self-check instructions. Equal wall time, known inference, monetary budget, premium allowance and maximum authorized quality are different comparisons. Use [the architecture experiment matrix](collective-inference.md#10-experiments-prove-advantage-rather-than-count-agents) for the operational protocol.

### 11.3 Stochastic execution, generation and reliability

Even nominally identical model, prompt and tool configuration can give different results. Fixed seed or temperature zero cannot guarantee identical backend behavior, tool output, environment or concurrency. Replay recorded events deterministically where possible; rerunning model inference is a new trial, not a replay. Separate logical retries/forks within a run from independent repeats of a frozen variant.

For independent, identical Bernoulli attempts with fixed success probability `p`, the probability of at least one correct candidate in `k` attempts is `1 - (1-p)^k`, while the probability all succeed is `p^k`. For the report's illustrative `p = 0.70`, `k = 5`:

| Quantity | Hypothetical value |
| --- | ---: |
| At least one success | 99.757% (99.76% rounded) |
| All five succeed | 16.807% (16.81% rounded) |

The first resembles oracle pass@k; the second illustrates the repeated consistency concept pass^k discussed in [tau-bench](https://arxiv.org/abs/2406.12045). Real attempts may be correlated, have different difficulty, be adapted using previous outcomes or be subject to shared failures; do not use this formula to predict Apollo's actual performance. Report empirical repeat groups and task-level uncertainty. Generation coverage does not establish delivery success: if one of five candidates is correct but the selector picks the wrong one, the selected run fails. Measure oracle candidate success, actual selected-candidate success and all-repeat reliability separately. A selector can improve only if the candidate pool contains a suitable result. Preserve unique counterexamples and protected checks.

### 11.4 Measurement framework

| Category | Measurements |
| --- | --- |
| Quality | Verified task success, semantic correctness, regressions and protected constraints. |
| Reliability | Repeat distribution, failures, worst cases and uncertainty. |
| Generation | Oracle coverage, distinct valid candidates and unique verified findings. |
| Selection | Selected outcome, selection gap, false approvals/denials and distinguishing-test adequacy. |
| Context | Retained requirements, handoff fidelity, restoration, actual exposure and leakage. |
| Coordination | Repeated work, causal waits, communication/management overhead. |
| Intervention | Helpful/harmful observer proposals and actual accepted actions. |
| Resources | Reported tokens/cache, quota, elapsed/queue time, CPU, memory and storage. |
| Economics | Actual charges, estimated charges, subscription/quota and known resource usage; unknowns explicit. |
| Scaling | Marginal quality/reliability benefit per added participant, communication or inference allowance. |

Use actual numerator/denominator, per-task paired deltas, task-cluster uncertainty and separate failure/infra/cancellation classes. Record missing telemetry and avoid comparing incompatible costs as equal. Repetition of one task does not create independent task samples. Predeclare outcome definitions, smallest meaningful effect, test fixtures, holdout, resources, repetitions, failure handling and selected-candidate evaluator. Use deterministic checks where possible, blinded human rubrics when needed, and validated judge agreement/error if a model grades subjective outputs. Keep all failures visible. A small pilot is exploratory, not statistically definitive. Use [Princeton's agent evaluation guidance](https://sage.cs.princeton.edu/trends/) and [CI-28](collective-inference.md#ci-28).

### 11.5 Reproduction manifest and evaluation domains

Freeze or record: repository revision, exact candidate/workspace, evaluator/check version, environment and build dependencies, task class/requirements, native harness and adapter version, provider/model deployment, supported effort/sampling/seed, effective instruction/context and disclosure manifests, tool permissions, selected policy, budget, cache conditions and real observed values/unknowns. Isolate trial memory and candidates; avoid cross-trial answer leakage. Balance or randomize execution order when feasible and account for provider drift, resource queueing and warm/cold caches. Record repeated runs, actual failures and cancellations; no post-hoc removal of difficult tasks or leaked holdout answers. Hold out representative tasks to test whether learned defaults generalize. Compare short and long-horizon work across backend, library/code, frontend, infrastructure, database, research and AI/retrieval tasks where authorized.

External evaluation references: [SWE-bench](https://www.swebench.com/), [ProgramBench](https://programbench.com/), [Terminal-Bench](https://www.tbench.ai/), [WorkflowArena](https://lab.einsia.ai/workflowarena/), [CompactionBench](https://www.microsoft.com/en-us/research/publication/benchmarking-long-horizon-agent-context-compaction-with-compactionbench/), [MAST](https://github.com/multi-agent-systems-failure-taxonomy/MAST) and [TestGRAD](https://www.jiayuanzhou.com/blog/testgrad/). They cover different types of work; no single benchmark covers all Apollo objectives. Record version, license, task availability, oracle/evaluator independence and resource comparability. Use no-paid synthetic fixtures to verify runtime mechanics first, then approved live comparisons. Preparing an experiment is not authorization to execute it.

### 11.6 Pareto tradeoffs rather than one intelligence score

![Synthetic quality versus compute expenditure](assets/research/23_quality_cost_pareto_frontier.svg)

This original chart is synthetic, not measured Apollo data. Green points A–D illustrate potentially efficient quality-resource tradeoffs; gray points illustrate inferior alternatives. The axes are conceptual with no reported numeric data. A configuration can have the best measured quality, another almost the same quality at lower resource use, and another shorter completion time. Each can be useful under different objectives. Evaluate only comparable observations and retain uncertainty; an apparently dominant point may be indistinguishable within sampling error. Safety or mandatory verification failures disqualify a candidate before tradeoff ranking. The user's manually selected configuration need not lie on a previously measured frontier; enforce eligibility and approved bounds, not a learned preference.

## 12. Apollo HQ, graphs, traces and replay

HQ should be the visualization and control surface for actual computation, not a decorative classroom of simulated employees. Organization, rooms, task flow, context inspector, evidence explorer, execution timeline and experiment comparisons are views of the same underlying run state. A user can execute headlessly or use the four-step goal/team/review/live experience; research controls remain optional to activate. Rooms can represent teams, approved workspaces or experimental populations, not necessarily processes or security boundaries. Actual isolation comes from runtime permissions and state projections, not room walls.

![Original HQ floor-plan concept](assets/research/24_apollo_hq_floor_plan.svg)

The original concept shows two discovery rooms, an integration lab and an observatory. The UI must show actual work, status and permitted evidence for the selected run. Keep natural layout, accessible list/trace alternative, role/profile and assignment inspection, and optional graph views; no fabricated movement, messages, tools or model usage. Cross-team/room visibility respects the same access/disclosure policy as headless execution.

![Original synthetic execution timeline](assets/research/25_execution_timeline.svg)

The timeline is an illustrative ten-minute sequence, not measured timings. It shows a lead's activity around waits, worker and team overlap, and selected observer activations. A real view should distinguish queued, waiting, active inference, tool work, intervention, completion and unknown/unobserved phases. Avoid attributing every gap to a known native wait. On selecting an agent, inspect logical identity, actual model/harness/effort, applicable instructions, tools/grants, workspace, session state, tasks, evidence, memory/exposure, decisions, trace and known expenditure. Event replay reconstructs recorded state and causal relationships; rerunning inference is not reproducible merely because events are replayable. UI and local CLI export should agree on versioned artifacts and events.

![Expanded HQ concept](assets/design/hq-observatory.svg)

![Expanded Research Lab concept](assets/design/research-lab.svg)

See [HQ and Research Lab interaction design](design-research.md#apollo-hq-graph-inspection-and-research-lab). The imported research figures complement, not replace, the repository's existing detailed design diagrams. All are proposals, not current UI screenshots or acceptance evidence.

## 13. Local observability, tracing and economics

Observability belongs in the foundation. Extend the existing journal/trace and receipts rather than invent separate telemetry state. Emit events for observable changes, with run/plan/team/job/attempt/session/candidate and causal/disclosure identities where applicable; record requested/observed/unknown native behavior distinctly. Telemetry is not permission to collect arbitrary sensitive information, credentials, hidden chain of thought or unrelated native history. Retain and export only authorized data, with redaction, retention and scoped access.

| Event category | Examples |
| --- | --- |
| Agent lifecycle | Created, activated, suspended, completed. |
| Native session lifecycle | Started, resumed, compacted, reset, or unknown. |
| Task lifecycle | Assigned, blocked, retried, verified. |
| Model invocation | Reported model, effort, duration, usage and measurement source. |
| Tools | Requested, authorized/denied, executed, actual result or unobservable. |
| Communication | Sent, delivered, disclosed, withheld; actual content scope and origin. |
| Evidence | Claim created, challenged, reproduced, verified, contradicted. |
| Decision | Proposal, vote, selected candidate, veto, escalation, approval. |
| Resources | Known budget, consumed usage, queue delay, cache, coverage/unknown. |
| Workspace | Revision/checkpoint, diff, candidate promotion/merge, verified recovery. |

Use [OpenTelemetry GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai) where appropriate and pin the applicable version. Add domain events for typed orchestration and evidence lineage. The supplied synthesis cites the [12 November 2026 OpenTelemetry engineering article on agent harness instrumentation](https://opentelemetry.io/blog/2026/agent-harness-genai-instrumentation/): the authors used a deterministic specification validation mechanism to catch instrumentation problems that semantic review did not reliably reject, and encountered native instrumentation boundaries. This illustrates why actual validation and visibility receipts matter; it does not imply every harness exposes the same events. The article is an engineering case study, not a generalized measured Apollo result.

### 13.1 Distinct resource and cost concepts

| Resource | Treatment |
| --- | --- |
| Local or externally administered inference endpoint | Track permitted requests, capacity and throughput where reported; no assumed tariff or unlimited capacity. |
| Subscription/entitlement | Exposed usage/quota, not an inferred per-token invoice. |
| Metered API | Actual provider-reported charge or explicitly labeled estimate with pricing source/date/coverage. |
| Cached input/output | Provider-reported usage by category; don't invent cache hits or savings. |
| External tools | Record separate known charges, permission, usage and unknowns. |
| Local execution | CPU, memory, storage, elapsed time and concurrency where observable. |
| Network | Errors, observed latency and queue/backpressure where available. |

Local-first software can avoid a mandatory hosted orchestration platform. That is not a promise about third-party inference, subscriptions, API fees, tool licenses, hosting capacity or local resource costs. Use supported credentials and keep secrets outside traces and portable preset data. A zero known monetary charge does not establish zero compute, capacity or latency. Show actual versus estimated versus unknown separately; don't mix subscriptions with metered cost to create a false equal-cost experiment. Do not claim hard enforcement of a token or cost ceiling that a native route cannot expose or enforce; hold or use a qualified conservative bound as appropriate. See [observability and accounting architecture](collective-inference.md#91-observability-is-already-a-foundation-not-a-greenfield-platform).

## 14. Evidence registry and cumulative research

We cannot run every architecture permutation or reproduce every paper. Prior research is a valuable source of hypotheses, method and failed ideas, not a substitute for applicability tests. Maintain structured records with provenance and preserve negative or superseded results. Use primary research and reproduction artifacts when available, with community reports labeled as anecdotal rather than merged into quantitative evidence.

| Research field | Record |
| --- | --- |
| Source | Authors, date, publication version, URL, code/data and license/reproduction status. |
| Hypothesis | Question, proposed mechanism and causal claim being tested. |
| Method | Actual configuration, comparator, evaluator, repeat and sampling design. |
| Models and harness | Exact study versions, native integration, reasoning/tool behavior and unknowns. |
| Tasks | Domain, difficulty, duration, number of tasks and repetitions. |
| Constraints | Time, monetary/compute resources, concurrency, cache, permissions and evaluation budget. |
| Outcomes | Absolute metrics, deltas, uncertainty, denominator and failure classes. |
| Limitations | Selection bias, confounding, version drift, evaluator weakness, transfer limits. |
| Applicability | Apollo mechanism, target domain and next proposed comparison. |
| Status | Reported/checked/reproduced/contradicted/superseded, checked date and evidence links. |

Research learning cycle: source and experiment evidence → extract claims/limits → form a bounded hypothesis → compare eligible variants → retain outcome and uncertainty → propose versioned recommendation → validate on held-out tasks → approve or retain existing default. Do not automatically ingest cross-project private data or modify normal execution policies. User-defined configurations remain available independent of the learned ranking. Maintain a human-readable registry and machine-readable manifest through the existing architecture; no separate internet polling service is required by this document.

### 14.1 Important empirical anchors from the synthesis and preceding research

These figures are retained because they shape decisions. Do not combine them into a leaderboard: domains, baselines, budget axes, study versions and evaluation metrics differ. Checked summary status refers to the cited source or prior review, not reproduction. Exact extra numbers from the preceding report are explicitly marked reported when not rechecked.

| Source and setting | Result to retain | Why it matters / caveat |
| --- | --- | --- |
| [Parallel Subagents, Nov 25 2026](https://arxiv.org/abs/2611.33893), NL2Repo and ProgramBench (checked abstract) | About 1–5 percentage points of hidden-test gain on random tasks, up to 3.8× cost. Improved reference-probing instructions and fresh sessions recovered useful gains; modularity was another observed mechanism. | Compare better single-agent instructions and fresh state, not only an unoptimized solo agent. Harder tasks can differ. |
| [Google agent scaling](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/) / [paper](https://arxiv.org/abs/2512.08296), 180 configurations (checked source summary in earlier pass) | Sequential PlanCraft degradation of 39–70% for evaluated multi-agent variants; strategy predictor selected best tested coordination for 87% of held-out configurations. Earlier report cites 17.2× vs 4.4× error amplification for independent vs centralized coordination. | Task decomposability, error propagation and tool intensity matter. Amplification figures are reported from that setup, not a prediction for scoped independent investigators plus validation. |
| [MAST, NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/b1041e52d3be19f0a9bc491657488e4a-Abstract-Datasets_and_Benchmarks_Track.html), [data](https://github.com/multi-agent-systems-failure-taxonomy/MAST) (checked final abstract) | 1,600+ annotated traces across seven frameworks; 14 failure modes, three categories: system design, inter-agent misalignment, verification. Supplied report gives 1,642; final abstract rounds to 1,600+, so retain precise count as report-derived. | Termination, specification, coordination and verification failures warrant deterministic controls. Do not transfer dataset shares to Apollo. |
| [WorkflowArena](https://arxiv.org/abs/2611.12856), [site](https://lab.einsia.ai/workflowarena/) (prior checked summary) | 145 tasks across eight domains; earlier report/prior review describes a 32-task four-executor transfer subset and average +6.41 continuous-score points for workflows from a stronger model. | Orchestration ability is distinct from execution; workflow transfer is conditional and not an absolute task pass-rate gain. |
| [Swarms do not yet raise the roof](https://www.paradigm3.org/research/swarms/) (prior checked summary) | One git-to-zig comparison at 32M weighted tokens: 97.0% for fresh sequential sessions vs 93.2% for eight collaborative agents; prior study also observed time advantages from swarms. | Fresh sessions are a serious long-task baseline. One reconstruction task is not general coding superiority. |
| [Anthropic multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system) (prior checked engineering report) | +90.2% relative to solo on the authors' internal research evaluation. | Breadth-first research under extra inference, not an equal-cost coding benchmark. |
| [Correlated error study](https://doi.org/10.1007/s44564-026-00040-z) (reported lead) | Earlier report gives 562 MMLU questions; correlation 0.85 for same-model sampling/personas, 0.38 across five model developers. | Short multiple-choice results do not quantify coding-agent independence; diversity of methods and exposure must be assessed. |
| [Multi-Agent Teams Hold Experts Back](https://arxiv.org/abs/2602.01011) (reported lead) | Earlier report cites losses up to 37.6% relative to strongest individual in evaluated scenarios. | Forced synthesis can dilute expertise. Preserve alternatives and verify rather than averaging incompatible proposals. |
| [TestGRAD](https://arxiv.org/abs/2610.10242), [project](https://www.jiayuanzhou.com/blog/testgrad/) (reported lead) | Earlier report cites SWE-bench Verified 500 issues, selected Pass@1: 79.2% best individual, 80.6% TRAE selector, 84.2% TestGRAD with particular candidate pool/test optimizer. | Distinguish generation, discrimination and protected acceptance. +5.0 pp vs best individual and +3.6 pp vs the cited selector are study-specific. |
| [ACON](https://arxiv.org/abs/2510.00615) (reported lead) | Earlier report cites 26–54% reduction in peak context tokens and smaller compressors retaining over 95% of teacher-compressor performance. | Evaluate compression utility and information loss, not only context size. |
| [LongHorizon-Harness](https://lh-harness.pages.dev/), [repository](https://github.com/AMAP-ML/LongHorizon-Harness) (reported author results) | Same evaluated backend: WeaveBench 51.8%→80.7%; Terminal-Bench 2.1 69.7%→77.2%; OSWorld 2.0 binary completion 2.8%→8.3%. | Study fresh-context execution and independent state auditing; absolute OSWorld success remains low. Not a qualified Apollo integration. |
| [AgentPrune](https://arxiv.org/abs/2410.02506), [AgentDropout](https://arxiv.org/abs/2503.18891) (prior checked summaries) | Reported 28.1–72.8% token reduction for tested AgentPrune integrations; AgentDropout 21.6% fewer prompt and 18.4% fewer completion tokens. | Communication edges are experimental variables; protected constraints and evidence cannot be pruned. |

For the correlation illustration, under equal pairwise correlation `rho` of identically distributed measurements, variance-equivalent sample size `N_eff = N / (1 + (N-1)rho)`. At `N=20`, `rho=0.38`, the formula gives approximately `2.43`, not 20 independent observations. This is a variance model, **not** the chance an LLM team solves a coding problem. Real errors and evidence lineage are heterogeneous, correlated and task-dependent. A replica, a copied claim and an independent reproduction are different. Preserve primary evidence, allow dissent and verify exact candidates. Do not infer the model's hidden reasoning from graph edges.

Additional source-specific results worth retaining with explicit verification status: the preceding report's [AFlow](https://arxiv.org/abs/2410.10762) workflow-search result of 5.7% average improvement is a reported lead, not a guaranteed benefit for any Apollo search policy. [Debate or Vote](https://github.com/deeplearning-wisc/debate-or-vote) motivates independent opinions before selective debate; its NLP benchmark results do not establish coding acceptance. [AgentMemory](https://github.com/rohitg00/agentmemory) and [its documentation](https://www.agent-memory.dev/docs) are references for session capture, retrieval and memory hooks, not an adoption decision. The detailed [CI reference register](collective-inference.md#12-research-and-implementation-references) preserves additional leads and links.

## 15. Coherence, dependencies and risks

The entire agreed end goal can be expressed using a small set of reusable primitives. Full configurability does not imply every run must use every capability or that every research algorithm must be implemented. It does imply that the agreed mechanism families, safe runtime behavior, controls and reusable presets are delivered without waiting for a learned recommender to win a benchmark.

| Domain | Intended capability | Authoritative backlog ownership |
| --- | --- | --- |
| Native integration | Providers, connections, models, harnesses, supported lifecycle, instruction/tool/skill/MCP inventory and effective grants | P01–P03, qualification P07 |
| Identities and reusable definitions | Work contract, role, agent/profile, team, preset and approved version | P09.1, P04.2, P10.1 |
| Context and memory | Default, inherited, targeted, private/shared context; capture, restore, lineage and qualified native transitions | P09.3–P09.4 |
| Repository intelligence | Revision-aware source, symbol/dependency maps and scoped retrieval | P09.5 |
| Teams and task/communication graphs | Arbitrary bounded role nesting, typed edges, replicated/competing teams, queues, barriers/quorum and direct evidence | P10.1–P10.3 |
| Observers and decisions | Local/global/multiple observers, explicit roles/authority, independent evidence and selection | P10.4–P10.5 |
| Candidate lifecycle and adaptation | Scoped candidates, manual and bounded rule-driven branch/restart/merge/stop, convergence and verified checkpoint | P10.2, P10.6 |
| Protected verification | Work contract, acceptance receipts, independent evidence, revision-specific checks and human review | Existing review gates, P09.6, P10.5 |
| Observability and economics | Local trace, resource coverage, evidence and permission projections, replay and sanitized export | P09.2, P05, P11.3 |
| Guided product/HQ | Accessible four-step workflow, reusable role/team library, actual run views and evidence inspection | P04–P05 |
| Local delegation | Authorized local MCP proposal/admission surface | P08 |
| Experiments and registry | Headless manifests, controlled trials, repeated comparisons, failure/uncertainty and UI/headless parity | P11.1–P11.3 |
| Intelligent picker/learning | Explainable recommendation, task-specific calibration, validated versioned promotion | P11.4 |

The original dependency ordering in [TODO](../TODO.md#working-order-implementation-batches) ran through G01/G02, G03 native foundation, G07 cognitive foundation and headless experiment contract, G04 guided UI, G05 controlled delegation, G06 baseline reconciliation, G08 configurable collective execution, G09 Research Lab, G10 intelligent picker and G11 integrated reconciliation. All eleven have implementation checkpoints, not full acceptance. The [post-G11 closure sequence](../TODO.md#post-g11-closure-sequence) now governs remaining implementation and qualification without changing the original requirements. G06/P07 documentation and qualification recur. The [ordered delivery packets and child acceptance units](../TODO.md#dependency-ordered-delivery-packets) formalize these dependencies without introducing a parallel research backlog. This preserves all agreed end-goal mechanisms, not merely an MVP. G08 includes manual and bounded explicitly configured adaptive behavior. G10 may later improve decisions using evidence; G08 does not wait for G09 comparative results to expose safe controls. Basic telemetry and repeatable no-paid fixtures start with the foundation. The HQ develops alongside qualified runtime support. Use [the actual TODO acceptance criteria](../TODO.md), not this explanatory table as a second backlog.

### 15.1 Stability, control theory and verification

Repeated model review can oscillate, contradict earlier decisions or waste computation on subjective redesign. Use feedback from reproducible checks, hysteresis against unnecessary strategy switching, damping/retry ceilings, event-triggered observer activation, circuit breakers and verified checkpoints. Preserve the best verified candidate; failed iterations must not overwrite it. Restore or promote only a specific valid checkpoint and recheck final changes. An ordinary runtime can hold a failed run even if a model wants to keep trying. Human/approved runtime authority controls escalation and cancellation. See [verified convergence](collective-inference.md#72-verified-convergence-rather-than-endless-review) and its [design illustration](assets/design/verified-convergence.svg).

| Risk | Design response |
| --- | --- |
| Overengineering routine tasks | Focused native execution or deterministic fast path with proportional review. |
| Management consumes useful computation | Wait without inference where supported; bound recursion and measure overhead. |
| Shared context creates groupthink | Scoped private memory, freeze initial findings, deliberate disclosure and exposure records. |
| Hierarchical summaries lose critical details | Immutable originals, evidence references and risk-based direct retrieval. |
| False completion and incorrect verification | Protected requirements, executable independent checks, exact candidate receipts and human gate. |
| Observer intervention harms work | Explicit scope, authority, event triggers, compare helpful/harmful interventions. |
| Learning rewards wrong behavior | Multiple objectives, held-out tasks, measured uncertainty, versioned promotion and rollback. |
| Combinatorial search explosion | Eligibility filter, screening, focused ablations and bounded resources. |
| Native capabilities unknown/unsupported | Versioned capability registry, actual observation, fail closed when mandatory controls are unqualified. |
| Experiment contamination | Isolated memory/workspaces, approved data destinations, freeze evaluator and policy, no default auto-promotion. |
| Overconfident consensus | Track evidence ancestry, distinguish independent reproduction from copied opinions, allow abstention and decisive counterexamples. |

MAST's three failure categories reinforce these design decisions. The final paper describes 14 distinct modes, including misalignment and insufficient verification. The preceding report lists selected dataset category shares: repeating steps 15.7%, reasoning/action mismatch 13.2%, unaware of termination conditions 12.4%, specification disobedience 11.8%, incorrect verification 9.1%, incomplete/absent verification 8.2% and task derailment 7.4%. These precise shares are **report-derived leads**, not rechecked against the final table in this pass; they are not Apollo probabilities and need source-version/denominator validation before numerical reuse. The design response is to enforce task state and protected checks, preserve evidence, bound loops and diagnose failure rather than rely on conversational coordination.

## 16. Product identity and research reading list

One runtime supports four complementary experiences, not four separate products that must be installed or activated:

| Experience | Purpose |
| --- | --- |
| Apollo Core | Local-first native-harness execution, headless capable. |
| Apollo Orchestration | Complete qualified, customizable collective computation and policies. |
| Apollo HQ | Live workspaces, teams, information flow, evidence, review and inspection. |
| Apollo Research Lab | User-defined experiments, repeatability, comparisons and scientific analysis. |

**Positioning:** Apollo is a scientifically engineered, local-first AI harness. *Run your models. Design your teams. Observe their execution. Measure what works.* This is a product direction and research program, not an assertion that Apollo currently outperforms native agents. Its differentiating thesis is that the organization of intelligence can itself be made configurable, observable, experimentally testable and improvable, while remaining practical for focused everyday work. No assumed personal deployment, employer, model/provider brand, pricing tier or hardware configuration is part of the architecture. Actual discovered/selected model identifiers and attributed native/research system names can be recorded for compatibility and reproduction; no named model is a built-in default.

### 16.1 Priority reading and applicability

| Source | Main contribution to the project |
| --- | --- |
| [AgentArch (November 2026)](https://aclanthology.org/2026.aacl-long.44/) · [code](https://github.com/ServiceNow/AgentArch) | Model × architecture interactions and task-specific preferences. |
| [Parallel Subagents (November 25, 2026)](https://arxiv.org/abs/2611.33893) | Compare delegation against stronger solo/fresh/self-check workflows. |
| [WorkflowArena (November 2026)](https://arxiv.org/abs/2611.12856) | Orchestration capability distinct from execution. |
| [CompactionBench (November 2026)](https://www.microsoft.com/en-us/research/publication/benchmarking-long-horizon-agent-context-compaction-with-compactionbench/) | Memory pressure, cache reuse, asynchronous preservation. |
| [Scaling Coding-Agent Teams (October 2026)](https://arxiv.org/abs/2610.17471) | Resource allocation across planning, implementation and verification. |
| [Google agent-scaling study](https://arxiv.org/abs/2512.08296) · [summary](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/) | Architecture-dependent improvement and degradation. |
| [MAST](https://arxiv.org/abs/2503.13657) · [final proceedings](https://proceedings.neurips.cc/paper_files/paper/2025/hash/b1041e52d3be19f0a9bc491657488e4a-Abstract-Datasets_and_Benchmarks_Track.html) | Taxonomy of multi-agent failure. |
| [MaAS](https://arxiv.org/abs/2502.04180) · [ICML proceedings](https://proceedings.mlr.press/v267/zhang25bi.html) | Adaptive architecture selection. |
| [GEPA](https://github.com/gepa-ai/gepa) · [paper](https://arxiv.org/abs/2507.19457) | Reflective, evolutionary prompt optimization. |
| [tau-bench](https://arxiv.org/abs/2406.12045) | Repeated execution reliability. |
| [BDI architectures](https://ijcai.org/proceedings/2020/684) | Non-LLM goal-directed agency. |
| [NIST experimental design](https://www.itl.nist.gov/div898/handbook/pri/section3/pri3325.htm) | Screening factors and experimental interactions. |
| [Princeton evaluation guidance](https://sage.cs.princeton.edu/trends/) | Repetition, validity and uncertainty. |
| [OpenTelemetry instrumentation case study](https://opentelemetry.io/blog/2026/agent-harness-genai-instrumentation/) | Deterministic validation, native observation limits. |
| [ACP initialization](https://agentclientprotocol.com/protocol/initialization) · [session setup](https://agentclientprotocol.com/protocol/session-setup) | Capability-aware native integration. |

For neuroscience, memory, evidence selection, graph optimization and competitor references, follow the inline source links above and the [maintained CI register](collective-inference.md#12-research-and-implementation-references). The scientific record and architecture should be updated together when a result materially changes a proposed mechanism; TODO changes only when implementation scope is explicitly reconciled. Never mark research, native qualification or implementation complete simply because the scientific report has been written.

**Final interpretation:** the exciting objective is not a permanent large swarm or a single AI decision model. It is an engineering system that lets developers compose qualified intelligence, manage information and authority, experiment with how computation is organized, and reliably deliver verified outcomes. Build the complete configurable mechanisms, keep simple work simple, use clear static/user-owned defaults, and improve the picker with measured evidence over time.

## Appendix A. Original diagram atlas and provenance

All 25 supplied SVGs are integrated at their corresponding subject in sections 1–12, using the original vector content and metadata. See the [original archive manifest](assets/research/README.md) for all filenames, report section numbers and descriptions. Original asset colors and shapes are preserved; surrounding captions specify the current architecture constraints and conceptual/synthetic nature. These small diagrams complement the larger design concepts and are not runtime UI screenshots. The source report's interactive topology and probability controls are preserved as explicit examples and formulas (sections 5 and 11), not represented as runnable UI. The original archive does not contain external photographs, non-SVG charts or live UI widgets, so no such assets are claimed to have been recovered. Use the supplied original shapes as an atlas rather than a new executable graph schema.

## Companion: advanced collective-intelligence research

The [final focused research companion](advanced-collective-research.md) preserves all 30 numbered sections and 14 parts of the later supplied report. It extends this atlas with HiddenBench's complementary-information failure, message sufficiency/selection/utilization, transactive and procedural memory, algorithm selection and value of computation, calibrated judges, resource reservations, trace-based harness reliability, paired/factorial/efficient benchmarking, and three central hypotheses (collective efficiency, managed information, learned selection). Its [evidence audit](advanced-collective-research.md#appendix-b-source-status-and-corrections) flags the withdrawn information-network preprint and separates checked results from supplied leads. The [ten original diagrams](assets/research-collective/README.md) complement the 25 original figures in this atlas. The [runtime architecture](collective-inference.md) and [TODO](../TODO.md) reconcile the actionable requirements. This research is not a second backlog or a gate on full customizable execution.
