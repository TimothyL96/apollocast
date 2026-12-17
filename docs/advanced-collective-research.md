# Apollo Cast: advanced collective-intelligence research

**Scientific research companion | 2026-11-29 | Information theory, algorithm portfolios, metareasoning, reliability and adaptive systems**

[Scientific foundations and research atlas](scientific-research.md) · [Runtime architecture](collective-inference.md) · [Product design](design-research.md) · [Authoritative TODO](../TODO.md) · [Original figure manifest](assets/research-collective/README.md)

## Reading guide and status

This is the detailed companion to the earlier research atlas, based on the supplied *Apollo Research Report: Engineering Collective Intelligence* (29 November 2026) and its ten original SVG diagrams. All fourteen research parts and all thirty numbered sections are retained in sequence. Scientific claims, theoretical conditions, concrete examples, quantitative observations, formulas, experimental alternatives and source references are preserved. The text is curated for a standalone public engineering audience: exported widget fragments are represented by tables, lists, equations and captions; personal context and model-specific examples are replaced with capability-neutral examples. Figures are the original standalone exports, not current UI screenshots or empirical Apollo results. The architecture document owns runtime contracts; product design owns interaction; TODO alone owns implementation commitments and status. The [crosswalk](#appendix-a-design-to-roadmap-crosswalk) explains how this research informs those contracts without creating a parallel backlog.

Read the earlier atlas for broad scientific foundations, then this companion for advanced mechanisms and evaluation methodology, product design for UX, collective inference for runtime, TODO for work order, and existing architecture/source/qualification for implemented facts. Keep the full customizable execution end goal. The final intelligent layer (G10/P11.4) optimizes **already qualified** mechanisms and saved user/built-in presets; no model brand, provider, account, machine or deployment is required. Build functional, inspectable controls and repeatable fixtures before learned selection. A research result is not permission to change native settings, run inference, claim superiority or check off a task.

**Evidence handling.** Checked = primary source abstract/page or repository documentation inspected in this pass (not reproduced); reported = supplied numerical detail or reference not freshly validated in full; withdrawn = historical hypothesis only, excluded from evidence-backed recommendations; illustration = hypothetical example, not measured data. The [source audit](#appendix-b-source-status-and-corrections) records checked and remaining sources. Research remains bounded by model, task, harness, resource, evaluator and publication-version differences. None of these studies was reproduced in Apollo. Do not turn reported benchmark results into default thresholds or guarantees.

## Executive summary

Collective intelligence involves distributing information, selecting computational strategies, allocating resources and making decisions under uncertainty. Established scientific disciplines offer methods that do not require training another LLM.

| Study | Reported result | Relevance and limitation |
| --- | --- | --- |
| [HiddenBench, ICML 2026](https://proceedings.mlr.press/v306/li26ej.html) | 30.1% distributed-information accuracy vs 80.7% complete-information single-agent accuracy, 65 tasks and 15 frontier LLMs | Missing complementary facts can defeat independent exploration. Not a coding benchmark. Checked. |
| [TraceTrial-Bench, Oct 2026](https://arxiv.org/abs/2610.32285) | 31.1% of all runs achieved task success despite at least one harness criterion failing; 3,420 runs, 4 harnesses, 9 models, 95 tasks | Harness correctness and outcome correctness are separate. Checked. |
| [RouteLLM](https://github.com/lm-sys/RouteLLM) | Up to 85% cost reduction at 95% of its GPT-4 reference performance | Project-reported routing result on tested benchmarks (e.g. MT-Bench), not swarm performance. Checked project documentation. |
| [Efficient Benchmarking in Production, Sep 2026](https://arxiv.org/abs/2609.21267) | 38.5% of full benchmark, 1.03 percentage points mean absolute error | Historical production-agent benchmark study; recurring evaluation can be economical. Checked. |

Four complementary additions: an **algorithm portfolio** of executable policies; an **information controller** that discovers missing evidence and manages authorized disclosure; **non-LLM decision mechanisms** for predictable control and optimization; and a **scientific laboratory** for reproducible comparisons. The foundation comes first. Advanced optimization is a later layer, not a prerequisite for exposing working Custom modes.

## Part I. Information theory and collective reasoning

### 1. The strongest new finding: independent teams can fail because they know different things

This is directly relevant to the earlier design involving private teams, duplicate workers, integration investigators and selective context sharing.

The ICML 2026 paper [Systematic Failures in Collective Reasoning under Distributed Information in Multi-Agent LLMs](https://proceedings.mlr.press/v306/li26ej.html) introduces **HiddenBench**.

It evaluates whether a group of agents can solve a problem when the necessary information is distributed among them.

| HiddenBench condition | Accuracy |
| --- | ---: |
| Single agent, complete information | 80.7% |
| Multi-agent, distributed information | 30.1% |
| Difference | 50.6 percentage points |

65 tasks, 15 frontier language models; distributed-information reasoning, not general software-engineering performance.

The researchers identify an especially interesting failure: agents do not reliably recognize that other agents may possess important information that has not yet been communicated.

They prematurely agree using the information already available to the group.

That failure persisted across several tested communication strategies and became worse with larger groups. A structured communication protocol improved the results.

#### What this means for Apollo

Previously, we focused on preventing bias by isolating workers. We now need to address the opposite failure too: **excessive isolation can prevent the system from combining complementary evidence.**

| Worker | Complementary information |
| --- | --- |
| A | API contract |
| B | Database behavior |
| C | Runtime failure |

Individually reasonable component assessments can miss an integration failure. Combining the three observations may reveal it.

The solution is not simply to broadcast all context to everyone. That introduces anchoring, unnecessary tokens and correlated reasoning.

We need a mechanism that can recognize **which information is missing, who might possess it, and when it should be disclosed**.

This is a major research opportunity for Apollo. The separation between complementary information and correlated opinion is central: an additional independent agent is not useful merely because it has a different opinion, but because it may contribute missing evidence or a genuinely independent reproduction.

### 2. November 24 research: what must agents actually communicate?

A paper released just five days ago addresses almost exactly this question.

[What Must LLM Agents Communicate? From Information Loss to Communication Failures](https://arxiv.org/abs/2611.33318), by researchers from McGill University and Carnegie Mellon University, distinguishes three requirements.

| Requirement | Meaning for Apollo                                              |
| ----------- | --------------------------------------------------------------- |
| Sufficiency | Does the transmitted message preserve what the recipient needs? |
| Selection   | Did the sender identify the relevant evidence?                  |
| Utilization | Did the recipient correctly incorporate that evidence?          |

This gives us a much more precise way to diagnose handoff failures.

For example, a worker may identify the correct defect but summarize it poorly. Alternatively, it may send a perfect report that its sub-orchestrator fails to understand. Those are different problems requiring different fixes.

#### 2.1 Why sending confidence scores can destroy information

Consider this simplified version of the paper's compatibility problem.

| Local observation | Local probability report |
| --- | --- |
| Agent A requires connector X | 50% compatibility |
| Agent B delivers connector X | 50% compatibility |

Sending only two 50% reports leaves the joint compatibility question unresolved. Sending the relevant underlying observations establishes that the required and delivered connectors match in this simplified example.

This is precisely why Apollo should not reduce worker reports to confidence scores, votes or recommendations.

Some decisions require the underlying observations to be combined.

#### 2.2 Interaction versus one-shot reports

The same study finds that asking targeted questions before receiving a report can improve joint predictions when the relevant evidence depends on information held by the questioner.

However, a sufficiently informative compact representation can sometimes eliminate the need for additional communication rounds.

This suggests multiple handoff strategies:

| Strategy                        | Best suited to                                             |
| ------------------------------- | ---------------------------------------------------------- |
| One-shot structured report      | Known information requirements                             |
| Interactive question and answer | Parent knows which detail it needs                         |
| Evidence registry               | Multiple recipients need independently accessible findings |
| Raw artifact reference          | Information cannot safely be summarized                    |
| Progressive reporting           | Long-running investigations                                |
| Counterexample exchange         | Competing explanations                                     |

**The optimal communication protocol is itself an experimental variable.** Selection, sufficiency and utilization are distinct failure modes; measure them independently. Preserve authorized original observations and evidence references, not only local scores.

### 3. A mathematical model of information loss

Classical information theory gives us a useful starting point.

Suppose:

- $Y$ is the true answer or correct engineering decision.
- $X$ is the evidence discovered by a worker.
- $M$ is the worker's summarized message.

Under the Markov assumption $Y \rightarrow X \rightarrow M$ (the message contains no additional information about Y conditional on X), the data-processing inequality gives:

$$
I(Y;M)\leq I(Y;X)
$$

Here, $I$ represents mutual information.

Under that assumption a summary cannot add information about Y beyond X. If the summarizer incorporates external evidence or prior knowledge correlated with Y, the simple chain need not hold.

However, better filtering can help a limited language model use the available information more effectively. A shorter message can therefore produce a better practical outcome without containing more information in the mathematical sense.

![Hierarchical summaries and direct evidence paths](assets/research-collective/01_information_loss_and_direct_evidence.svg)

*Original diagram: authorized direct evidence retrieval bypasses summary bottlenecks; it does not bypass permissions.*

Apollo cannot easily calculate the true mutual information between arbitrary natural-language reports and engineering correctness.

But it can measure practical proxies:

| Metric                   | Measurement                                                  |
| ------------------------ | ------------------------------------------------------------ |
| Critical fact retention  | Required facts surviving a handoff                           |
| Constraint retention     | Mandatory instructions preserved                             |
| Evidence-link fidelity   | Whether original evidence remains retrievable                |
| Contradiction retention  | Whether minority findings survive consolidation              |
| Decision utility         | Whether recipients make correct decisions with the handoff   |
| Communication efficiency | Verified decision improvement relative to transmitted tokens |

This is where our context and evidence graph becomes scientifically valuable.

We can deliberately introduce known critical facts into test tasks and measure how reliably those facts survive one, two or three orchestration layers.

### 4. Information routing should be independent of agent organization

Another recent paper provides support for a distinction we previously identified.

[Steering Emergent Behavior in Multi-Agent LLM Systems via Information Networks](https://arxiv.org/abs/2611.11714), submitted November 9, 2026, separates the network of agents that interact from the network determining who can observe whom.

**Correction from the final source check:** the [current arXiv record](https://arxiv.org/abs/2611.11714) is withdrawn (v2, November 10, 2026; author indicates the preliminary work is not ready for release). Preserve this historical claim only as a research lead, not positive evidence for a default or effect size. The withdrawn abstract described ten identical LLM agents across six repeated group-decision games and 1,080 episodes.

The withdrawn abstract reported that greater transparency could help when agents' individual incentives aligned with group objectives, but could amplify harmful behaviours when those incentives diverged. In one public-goods setting, the best result came from withholding peer information.

These were described as controlled games, not coding tasks; the withdrawal further limits their evidentiary value. The independent engineering hypothesis remains testable, supported more directly by the information-loss and HiddenBench findings.

**Apollo needs separate configuration for task dependencies, delegation, communication, observation and authority.**

A worker could be allowed to observe another team's test results without seeing its architectural recommendation. A frontier observer could inspect both teams' decisions without broadcasting them to either team.

#### Proposed information lifecycle

1. Discover independently: each worker receives its own assignment and permitted context.
2. Record initial position: freeze findings and uncertainties before peer exposure.
3. Identify knowledge gaps: discover which authorized source or worker may hold relevant evidence.
4. Exchange targeted evidence: disclose observations needed to resolve specific uncertainties.
5. Re-evaluate independently: record changes to conclusions and their basis.
6. Adjudicate with reproducible evidence and protected criteria.

Keep queries and replies scoped, record actual exposure, preserve non-disclosed private content and distinguish unknown, denied, absent, stale and verified evidence. An evidence directory is not a global broadcast; even the existence or holder of sensitive facts can be access-restricted. A decision may remain incomplete if required complementary evidence cannot be obtained.

This should be one selectable collaboration policy, not the mandatory flow for every task.

## Part II. Algorithm portfolios: an established solution to strategy selection

### 5. Apollo does not need one universally optimal architecture

There is a branch of classical AI called **the algorithm selection problem**, which dates back decades.

The premise is simple: different algorithms perform best on different problem instances. Rather than searching for one universally superior algorithm, learn to select the appropriate algorithm for each problem.

This is exactly the problem Apollo faces.

#### SATzilla and AutoFolio

SATzilla selects among different satisfiability solvers based on characteristics of individual problems. Its solvers won three gold medals, one silver and one bronze at the 2007 SAT competition.

AutoFolio subsequently automated the process of constructing and configuring algorithm selectors.

**AutoFolio:** across 13 classical algorithm-selection scenarios, the supplied report records 1.3–15.4× speedup, 3.9× geometric-mean improvement, seven new state-of-the-art selectors and six matching existing performance. The 2017 abstract confirms the range and seven new state-of-the-art results; the exact geometric mean and penalized-runtime aggregation are report-derived. This is classical solver selection, not LLM-agent performance.

[AutoFolio research](https://www.ijcai.org/proceedings/2017/715) · [ASlib benchmark library](https://doi.org/10.1016/j.artint.2016.04.003)

This is a particularly strong conceptual foundation for Apollo.

#### 5.1 Apollo as an algorithm portfolio

| Portfolio stage | Responsibility |
| --- | --- |
| Incoming task | Domain, estimated difficulty, repository, permissions, resources |
| Feature extractor | Deterministic inspection and optional model-assisted classification |
| Strategy selector | Initially user choice or inspectable rules; later learned ranking |
| Executable strategies | Direct tool/solo; sequential fresh refinement; specialist hierarchy; competing populations; bounded decentralized work claiming; user-defined graph/policies |
| Outcome and resource measurements | Feed verified outcomes into future policy calibration |

Strategies reference versioned saved configurations. Eligibility and authority are checked before ranking; a user may choose any qualified configuration, regardless of its ranking.

The portfolio can contain execution policies of different complexity. Some may use no LLM for orchestration. Others may use several models, dynamic graphs and observers.

Eventually Apollo's intelligent recommendation becomes a **selection policy** over the library, rather than a fixed default team. Static built-in presets and user-selected defaults remain valid and ship before learned selection.

#### Important consequence

Apollo should support a simple baseline even after developing sophisticated swarm mechanisms. The portfolio is a versioned collection of strategies, not a new model-serving router or mandatory new service.

If the baseline wins on a particular workload, the scheduler should recommend it.

That is what scientifically engineered software ought to do.

### 6. Model routing already demonstrates this principle

RouteLLM is an open-source framework that learns to choose between stronger and weaker language models.

Its published results report substantial cost reductions while preserving much of the stronger model's performance on evaluated benchmarks.

[RouteLLM GitHub](https://github.com/lm-sys/RouteLLM)

More interestingly, research published at EMNLP 2025 treats model routing as a **budget-constrained contextual bandit problem**. Its proposed PILOT algorithm combines historical preferences with online learning, while allocating inference resources under varying budgets.

[PILOT research](https://aclanthology.org/2025.findings-emnlp.1301/)

Apollo should generalize these mechanisms beyond choosing a model.

| Traditional LLM router selects | Apollo selector could select        |
| ------------------------------ | ----------------------------------- |
| Model                          | Model and native harness            |
| Inference cost tier            | Reasoning effort                    |
| Strong versus weak model       | Worker, lead or observer allocation |
| One response strategy          | Complete orchestration policy       |
| Initial route                  | Next action during an ongoing task  |

An Apollo routing decision could therefore be:

> Start with an eligible economical execution profile in a fresh session. If independent verification fails twice, propose another investigator. Escalate to a more capable qualified specialist only if the remaining failure concerns a critical interface and the approved envelope permits it.

The specific policy should be learned or validated rather than assumed optimal.

#### 6.1 Classical contextual bandits

A contextual bandit learns which available action is likely to produce the greatest reward in a particular situation.

In Apollo:

- Context represents task and execution characteristics.
- Actions represent supported execution strategies.
- Reward comes from verified outcomes, with resource consumption considered.
- Exploration occasionally evaluates alternative strategies.
- Exploitation uses the best currently supported strategy.

For example, Apache-style backend bug fixes, Go library changes and frontend visual work may eventually develop different preferred execution configurations.

The difficulty is that orchestration actions interact with one another over time. A contextual bandit is a sensible starting point for initial routing, but more complex sequential decisions may require richer models.

## Part III. Rational metareasoning: deciding how much to think

### 7. There is already a scientific field for this

Rational metareasoning provides a classical AI foundation for choosing which computation to perform next.

In 1991, Stuart Russell and Eric Wefald published [Principles of Metareasoning](https://doi.org/10.1016/0004-3702%2891%2990015-C).

The research investigates how a computational system should choose which computation to perform, considering the expected improvement to its eventual decisions and the resources required.

In 2017, cognitive scientists Falk Lieder and Thomas Griffiths applied rational metareasoning to human strategy selection, examining how people might choose among different reasoning heuristics (report-derived reference lead).

This is remarkably close to the problem we have been describing.

**Apollo's orchestrator is performing metareasoning whenever it decides whether to spawn a worker, investigate another hypothesis, reset an agent or escalate to a stronger model.**

#### 7.1 The value of computation

A simplified proposed Apollo decision rule would be:

$$
\operatorname{VOC}(a\mid s)= \mathbb{E}[V(S')\mid s,a]-V(s)-C(a)
$$

Where:

| Variable   | Meaning                                       |
| ---------- | --------------------------------------------- |
| $s$    | Current execution state                       |
| $a$    | Possible computational action                 |
| $S'$   | Possible resulting state                      |
| $V$    | Expected value of the best available decision |
| $C(a)$ | Cost of performing the action                 |

A computational action might be spawning a worker, running a test, retrieving an original report, restarting a session or requesting frontier-model adjudication.

The formula is a simplified value-of-computation objective, not an exact solution to arbitrary multistep planning. In practice, the quantities must be estimated.

#### Example: what should Apollo do next?

**Illustrative computational decision engine.** Premium-inference penalty = 3; time penalty = 2. Score = hypothetical value − 3 × premium units − 2 × time units.

| Action | Hypothetical value | Premium units | Time units | Score |
| --- | ---: | ---: | ---: | ---: |
| Run targeted test | 9 | 0 | 1 | 7.0 |
| Restart stalled worker | 5 | 0 | 1.5 | 2.0 |
| Consult stronger specialist | 12 | 2 | 2 | 2.0 |
| Duplicate economical investigator | 7 | 0 | 3 | 1.0 |
| Activate second full team | 15 | 1 | 6 | 0.0 |

Preferred eligible discretionary action in this synthetic example: run targeted test. Scores are arbitrary illustrative utility units, not measured probability, price or time. This is a local decision heuristic, not a proof of an optimal sequence; preserve protected verification and participation outside discretionary scoring.

Notice that as the resource preferences change, the recommended action can change too.

This is how we could combine user preferences, task importance, available authorized inference, scarce premium allowance and historical evidence.

Hard requirements must remain outside this discretionary scoring system. A required security test cannot be skipped simply because its estimated utility is low.

### 8. Optimal inference-time computation

Research already demonstrates that adaptive computation can outperform naive repeated sampling.

The ICLR 2025 paper [Scaling LLM Test-Time Compute Optimally](https://arxiv.org/abs/2408.03314) found that the best inference-scaling strategy depends on problem difficulty.

The supplied report records more than fourfold inference efficiency relative to best-of-N on evaluated mathematical reasoning problems, and a smaller model outperforming one 14 times larger under particular compute/problem conditions. These figures remain study-specific; see the source-status appendix.

A subsequent large-scale study examined eight open-source LLMs from 7B to 235B parameters, generating over 30 billion tokens across four reasoning datasets. It similarly concluded that no individual test-time scaling strategy dominated universally.

[The Art of Scaling Test-Time Compute](https://arxiv.org/abs/2512.02008)

![Hypothetical inference scaling regimes](assets/research-collective/02_inference_scaling_curves.svg)

*Original conceptual curves: green easy task/early saturation; purple harder task/deeper exploration; slate capability-limited task. Not fitted empirical results.*

The ideal Apollo scheduler should estimate which regime it is currently operating in.

Sometimes additional eligible inexpensive workers help. Sometimes the problem requires a fundamentally more capable model, a missing tool or better evidence.

### 9. Budget-aware decision-making: November 2026 research

A November 4 paper, [Pathwise-Budgeted LLM Routing](https://arxiv.org/abs/2611.05835), studies model selection when inference costs are uncertain until after each execution.

Its contextual-bandit policy adjusts decisions according to realized spending and remaining budget.

At the tightest tested budgets, it solved more than twice as many MATH500 and GPQA tasks as its best implemented baseline. It also achieved the highest mean cumulative score at ten of fourteen tested RouterBench budgets.

The paper matters because Apollo cannot always know how many tokens a worker will consume.

A single supposedly inexpensive task could turn into dozens of retries or unexpectedly large context usage.

#### Recommended resource hierarchy

| Allocation | Scope |
| --- | --- |
| User-defined total | Approved resource envelope, including outstanding reservations |
| Population A | Workers, lead, retries and authorized children |
| Population B | Separate workers, lead, retries and authorized children |
| Protected verification reserve | Do not consume all discretionary resources during investigation |

Track endpoint throughput, rate limits, context capacity and elapsed time regardless of price. Reconcile observed spend with reserved and remaining amounts; do not infer a zero or hard-enforced monetary bound from opaque telemetry. Reject work that cannot fit an explicitly hard limit; reserve required checks and human approval. Resource transfer cannot silently widen approved authority.

If the verification reserve becomes insufficient, the runtime must not simply label unverified work complete.

## Part IV. Efficient search and optimization

### 10. Explore millions of possibilities without testing millions of configurations

In the previous report, we identified an enormous combinatorial space involving model selection, reasoning, role duplication, topology, context, observers, harnesses and communication.

Classical optimization provides several ways to explore that space efficiently.

#### 10.1 Successive halving and Hyperband

[Hyperband](https://jmlr.org/papers/v18/16-558.html), published in JMLR, demonstrated order-of-magnitude speedups over tested alternatives on several hyperparameter-optimization problems by adaptively allocating evaluation resources.

Apollo could use a similar mechanism for evaluating orchestration configurations.

**Illustrative successive-halving schedule** (arbitrary resource units per surviving configuration):

| Stage | Configurations | Units each |
| --- | ---: | ---: |
| Round 1 | 16 | 1 |
| Round 2 | 8 | 2 |
| Round 3 | 4 | 4 |
| Round 4 | 2 | 8 |
| Final | 1 | 16 |

The table is conceptual; define whether allocations are cumulative or additional, use comparable representative strata and predeclare selection/replication rules.

For example, evaluate sixteen candidate architectures on a small development-task sample. Allocate more trials to the most promising candidates.

But there is an important trap: a complex architecture may look inefficient on easy, short tasks and only demonstrate its advantages on difficult, long-running tasks.

Early stopping must therefore use representative workloads and uncertainty-aware decisions. Do not eliminate a strategy merely because it performs poorly in a misleading preliminary evaluation.

#### 10.2 Different optimization methods solve different problems

| Algorithm                    | Best research application                              |
| ---------------------------- | ------------------------------------------------------ |
| Random search                | Simple initial baseline                                |
| Fractional factorial design  | Identify influential factors and interactions          |
| Bayesian optimization        | Optimize expensive configuration evaluations           |
| Successive halving           | Allocate additional trials to promising configurations |
| Contextual bandits           | Select strategies online                               |
| Monte Carlo tree search      | Explore sequential computational decisions             |
| Genetic algorithms           | Evolve compatible topology configurations              |
| Quality-diversity algorithms | Preserve successful but different strategies           |
| Mixed-integer programming    | Enforce discrete resource and assignment constraints   |
| Pareto optimization          | Find efficient quality, cost and latency trade-offs    |

Do not implement all optimization algorithms at once.

The research engine should expose a generic evaluation and optimization interface so different search algorithms can operate on the same experiment definitions.

#### 10.3 Quality diversity is especially relevant

Evolutionary optimization often encourages populations to converge toward one strong solution.

Quality-diversity algorithms instead maintain a collection of high-quality solutions exhibiting different characteristics.

![Illustrative quality-diversity archive](assets/research-collective/03_quality_diversity_archive.svg)

*Each cell can retain the best verified configuration for a distinct niche. Synthetic colors, not measured data.*

Instead of remembering one winning topology, Apollo could maintain a portfolio containing the best verified:

- Low-cost configuration.
- Low-latency configuration.
- Long-horizon configuration.
- Highly parallel configuration.
- Strictly isolated configuration.
- Minimal-management configuration.

The appropriate strategy would depend on the task and user's objectives.

This is a particularly natural connection between evolutionary biology and algorithm portfolios.

## Part V. Active learning: knowing what to investigate next

### 11. Information gain can be more important than another opinion

Suppose three investigators already agree that a bug is caused by a particular service.

Should Apollo spawn a fourth investigator to confirm it?

Perhaps not. A single independent test distinguishing the leading hypothesis from an alternative could be much more valuable.

This connects to **active learning, value of information and adaptive submodularity**.

Golovin and Krause's [Adaptive Submodularity](https://doi.org/10.1613/jair.3278) establishes conditions under which a simple adaptive greedy policy performs competitively with an optimal policy for uncertain sequential information-acquisition problems.

Apollo's engineering tasks are not automatically submodular. Complementary evidence can even produce increasing returns when two individually insufficient observations become decisive together.

Nevertheless, the research provides useful algorithms and theoretical conditions to investigate.

#### 11.1 Choose discriminating investigations

**Example: discriminating investigations for a hypothetical pipeline defect.** Three competing hypotheses: A retrieval failure, B handoff failure, C synthesis failure. Trace a known document through the complete pipeline.

| Observation | Next direction |
| --- | --- |
| Missing at retrieval | Supports A |
| Lost after retrieval | Supports B |
| Present in final input | Investigate C |

These observations do not necessarily exclude simultaneous defects; use additional reproducible tests where needed.

A well-chosen investigation can reduce uncertainty more effectively than several generic reviews.

Consider introducing an **information-seeking specialist** or decision policy whose job is to identify the next useful experiment, not simply generate another solution.

This is also an excellent way to use a frontier model selectively.

The frontier model could be asked to identify what evidence would distinguish two competing diagnoses. Eligible economical workers execute the resulting investigations.

## Part VI. Distributed systems, operations research and scheduling

### 12. Agent assignment is not a new problem

In 1980, Reid G. Smith introduced the **Contract Net Protocol**, a method for distributing tasks among cooperating computational agents through negotiation.

[Original Contract Net research](https://doi.org/10.1109/TC.1980.1675516) · [Earlier IJCAI paper](https://ijcai.org/proceedings/1977/106)

The protocol supports dynamically assigning managers and contractors according to each task rather than permanently assigning those identities to particular nodes.

This provides a useful precedent for task-dependent manager and worker responsibilities.

#### 12.1 Dynamic assignment instead of permanent roles

| Available agent | Potential suitability |
| --- | --- |
| A | Relevant domain |
| B | Lower resource use |
| C | Required tool access |

The assignment policy compares verified capability, expected performance, availability and permissions. In this illustrative case, Agent C is eligible for the assignment and may assume its qualified manager behavior if explicitly authorized.

Agents could advertise capabilities, request assignments and negotiate cooperation.

Avoid relying exclusively on LLM-generated bids such as "I am 95% qualified for this assignment." Those claims require historical calibration.

The runtime can deterministically determine whether an agent has the required tools, permissions and capacity before consulting any model.

#### Task assignment using optimization

A basic assignment problem can be formulated as:

$$
\max \sum_{i,j} x_{ij}v_{ij}
$$

Where $x_{ij}$ indicates whether worker $i$ is assigned task $j$, and $v_{ij}$ represents estimated assignment value.

Constraints can encode maximum concurrency, required specialist counts, task dependencies, model budgets and independent review requirements.

When appropriate, this can be solved with matching algorithms, linear programming or constraint solvers. The simplified objective does not encode all constraints: binary assignment variables, eligibility, capacities, temporal dependencies, independent-review obligations and exclusivity must be explicitly represented. Dynamic estimates are not ground truth.

There is no need to ask a language model to manually solve every scheduling problem.

### 13. Agent count and actual concurrency are different

A system might have 100 logical agents while only six are actively generating tokens.

Others could be waiting for:

- Dependency completion.
- Tool execution.
- User authorization.
- An available inference endpoint.
- Context restoration.
- Independent verification.

Apollo must distinguish these execution states.

![Synthetic timeline of lead and worker inference, tools and suspended states](assets/research-collective/04_agent_execution_timeline.svg)

*Purple lead/observer inference, teal worker inference, amber tools, pale slate waiting. A logical agent can remain alive without continually calling a model. No measured times.*

#### 13.1 November 12 research on scheduling agent workloads

A recent paper, [Reducing Batch Makespan for LLM Agent Workloads through Inference-Environment Coordination](https://arxiv.org/abs/2611.16661), investigates scheduling across inference and environment execution.

The authors consider cache reuse, trajectory-aware scheduling, worker load and prioritizing long execution chains.

Their evaluated workloads, including SWE-bench Multilingual, reported batch-completion-time reductions ranging from **10.4% to 65.0%**, while retaining aligned evaluation scores.

This does not establish the same improvement for Apollo. The researchers had more direct control over inference infrastructure than a native-harness wrapper may possess.

But it demonstrates why intelligent scheduling is an important capability independent of model quality.

#### 13.2 Cache-aware execution

The UC Berkeley project [Continuum](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2026/EECS-2026-234.html) studies how tool-execution pauses in multi-turn agents affect reuse of inference KV caches.

This introduces another important constraint.

A large population of workers with independent contexts may improve reasoning diversity, but could reduce prefix-cache reuse, increase memory pressure or increase provider cache-write costs.

Apollo should capture:

| Resource           | Measurement                                      |
| ------------------ | ------------------------------------------------ |
| Inference capacity | Active requests and throughput                   |
| Queue pressure     | Pending work and waiting duration                |
| Cache              | Reported hit, read and write usage               |
| Tool bottlenecks   | Terminal, browser, database and test concurrency |
| Critical path      | Dependencies determining completion time         |
| Tail latency       | Slowest workers delaying the whole team          |

When the harness or provider does not expose these measurements, Apollo should record them as unknown rather than inventing them.

### 14. Neighbouring computer-science mechanisms

There is more we can borrow from distributed systems and operations research than simply centralized versus decentralized orchestration.

| Mechanism                 | Concrete use in Apollo                                    |
| ------------------------- | --------------------------------------------------------- |
| Work stealing             | Redistribute compatible queued tasks to available workers |
| Critical-path scheduling  | Prioritize tasks blocking many later operations           |
| Backpressure              | Prevent uncontrolled spawning from overwhelming endpoints |
| Leases                    | Prevent duplicate ownership of exclusive tasks            |
| Idempotency keys          | Prevent repeated side effects after retries               |
| Optimistic concurrency    | Detect conflicting changes                                |
| Event sourcing            | Reconstruct execution and decisions                       |
| Content-addressed storage | Deduplicate artifacts and historical snapshots            |
| Gossip protocols          | Propagate selected facts without full broadcasting        |
| Circuit breakers          | Suspend failing providers or repeated repair loops        |
| Formal state machines     | Enforce valid lifecycle transitions                       |
| Transaction isolation     | Protect independently generated candidates                |

The most important design distinction is that **intentional duplicate investigation is not the same as accidental duplicate execution**.

Apollo may deliberately ask two workers to investigate the same issue. It should still prevent an unintended retry from accidentally applying a non-idempotent operation twice.

For a local-first harness, we can implement many of these mechanisms using a conventional transactional runtime. We do not need distributed consensus infrastructure unless the deployment genuinely requires it.

## Part VII. Collective decision-making and the reliability of judges

### 15. Even frontier judges cannot be treated as ground truth

This is another important finding from November 2026.

The paper [All Verdicts are Not Equal](https://aclanthology.org/2026.aacl-long.207/) evaluates six frontier judge models across four benchmarks, five prompt formats, different presentation orders, three temperatures and ten repetitions per condition.

The authors observed changes in verdicts even at temperature zero. In one setting perfect repeat consistency coexisted with 51% agreement with ground truth. Presentation order and scoring format also mattered. Check rubric validity and candidate-order sensitivity as well as repeatability.

| Consistently wrong | Consistently correct |
| --- | --- |
| ![Repeated incorrect judgments](assets/research-collective/05_judge_consistently_wrong.svg) | ![Repeated correct judgments](assets/research-collective/06_judge_consistently_correct.svg) |
| Repeated agreement without validity | Agreement checked against ground truth |

Original conceptual figures, not sampled judge outcomes.

This matters greatly for our architecture because it relies on sub-orchestrators, observers and final adjudicators.

A powerful model repeatedly approving a solution does not establish that the solution is correct.

#### 15.1 Weighted voting has a scientific basis

Microsoft's September 2026 research [Can We Trust LLM Judges?](https://arxiv.org/abs/2609.12002) evaluates capability-dependent biases and proposes weighted majority voting calibrated using disagreement patterns.

In a simulated task-distribution shift, the calibrated method tracked an oracle with known judge error rates to within 0.5 percentage points on average.

There is also ICML 2026 research extending the Bradley-Terry ranking model to estimate both candidate quality and judge reliability from pairwise comparisons.

[Who can we trust? LLM-as-a-jury for Comparative Assessment](https://proceedings.mlr.press/v306/qian26i.html)

These mechanisms could support Apollo's proposed decision engine, particularly for decisions that cannot be completely reduced to executable tests.

But disagreement-based calibration still depends on statistical assumptions. If every judge shares the same blind spot, agreement cannot uncover that mistake by itself.

#### 15.2 A layered decision hierarchy

| Decision precedence | Mechanism |
| --- | --- |
| 1. Protected invariants | Permissions, mandatory requirements and safety boundaries |
| 2. Reproducible evidence | Executable checks, counterexamples and actual state |
| 3. Independent expert assessment | Specialist judgment with evidence references |
| 4. Calibrated collective judgment | Weighted votes, rankings and uncertainty |
| 5. Uncalibrated opinion | Weak advisory signal only |

A higher-level LLM judge should not casually overturn independently reproduced evidence.

Similarly, a passing test is not necessarily proof of complete correctness. Test coverage, intended semantics and mandatory requirements still matter.

Apollo needs **multiple forms of verification**, not merely more reviewers.

### 16. Game theory and mechanism design

There are also interesting neighbouring research areas involving incentives and cooperation.

For example, agents might receive objectives that unintentionally conflict.

| Local objective                  | Possible unintended collective outcome |
| -------------------------------- | -------------------------------------- |
| Finish quickly                   | Premature completion                   |
| Find as many defects as possible | Excessive false positives              |
| Minimize tokens                  | Incomplete investigation               |
| Maximize passing tests           | Overfit to known tests                 |
| Approve implementation           | Weak review                            |
| Defend original architecture     | Resistance to better alternatives      |

These are optimization problems even when agents are not conscious and do not possess human motivations.

Apollo should assign workers objectives that contribute to the actual system-level outcome.

For reviewers, measure precision and useful defect discovery, not simply the number of reported issues. For investigators, measure validated findings rather than report length.

#### Measuring individual contribution

One neighbouring concept worth studying is the **Shapley value**, which attributes collective value to individual participants by examining their marginal contributions across coalitions.

For Apollo, an approximate contribution analysis could ask:

- Did this worker discover evidence that no other worker found?
- Did that evidence materially alter the final decision?
- Would the task still have succeeded without this worker?
- Did this observer improve or disrupt execution?

Exact Shapley-value calculation becomes expensive as team size grows. More importantly, the outcome of a stochastic agent coalition cannot be determined by simply removing one historical message from its trace.

We would need actual controlled reruns or carefully validated approximations.

This is a promising research direction, not a requirement for the initial scheduler.

## Part VIII. Memory, lifelong learning and reusable experience

### 17. The next generation of memory should preserve raw evidence

One of our earlier proposals involved a standalone memory component usable by Apollo and other harnesses.

New research suggests an important architectural change.

The November 2026 paper [Exploring Cross-Scenario Generality of Agentic Memory Systems](https://aclanthology.org/2026.aacl-long.211/) evaluated twelve memory baselines across five different scenarios.

Surprisingly, one of the strongest existing baselines was DCI-Lite, an agent that searches raw text using `grep` and bounded reads, without a sophisticated prebuilt memory index.

The researchers then developed AutoMEM, which combines raw-text access and indexed memory under an agent-controlled retrieval interface. It achieved the best mean rank across the evaluated scenarios.

This is significant for Apollo because we were considering knowledge graphs, embeddings, structured summaries and memory agents.

The research suggests that these should be complementary access methods, not replacements for original evidence.

#### 17.1 A stronger memory architecture

**Canonical raw evidence archive:** authorized messages, tool results, diffs, decisions, reports and checkpoints, versioned/immutable while retained; deletion and redaction remain supported. Derived access views:

| View | Purpose |
| --- | --- |
| Lexical index | Exact identifiers and text search |
| Semantic index | Conceptual similarity, if qualified |
| Structured facts | Claims, decisions, constraints and status |
| Relationship graph | Dependencies and provenance |
| Context summaries | Compressed continuation state |
| Experience library | Reusable verified strategies |

A scoped retrieval/context controller chooses an access method for the individual, private team or observer and can recover authorized original evidence. Start with bounded raw/lexical retrieval; richer views must earn their complexity.

A semantic summary is a derived view, not the sole source of truth.

If the summary discards something important, Apollo should still be able to retrieve the original material, subject to authorization and retention policies.

This does not mean retaining every piece of sensitive data forever. Storage, deletion, redaction and access controls remain necessary.

#### 17.2 Different kinds of memory

Our biological inspiration can become a concrete storage model.

| Human memory analogy | Apollo implementation                                        |
| -------------------- | ------------------------------------------------------------ |
| Working memory       | Current native-harness context                               |
| Episodic memory      | Historical execution episodes                                |
| Semantic memory      | Verified project facts and relationships                     |
| Procedural memory    | Reusable workflows and skills                                |
| Prospective memory   | Pending obligations and next actions                         |
| Metacognitive memory | Knowledge about which strategies work                        |
| Transactive memory   | Knowledge of which agent or specialist possesses information |

The last concept, **transactive memory**, is especially useful for our private-team architecture.

An agent does not need to know everything other workers discovered. It needs a way to discover which authorized worker or evidence artifact might answer a particular question.

This could reduce context exposure while preserving collective problem-solving capability.

### 18. Apollo should learn procedures, not merely remember conversations

The August 2026 paper [Break It Down, Pass It On](https://arxiv.org/abs/2608.20274) investigates the transfer of agent-generated skills between tasks.

Its researchers found that skills extracted from whole tasks often harmed performance compared with having no memory, whereas skills derived from smaller subtasks improved average performance. Textual skills transferred more effectively than code-form skills in their evaluation.

Another 2026 study, [Managing Procedural Memory in LLM Agents](https://arxiv.org/abs/2606.23127), introduces the AFTER benchmark containing 382 enterprise tasks, six professional roles and 22 procedural skills.

| AFTER study observation | Reported result |
| --- | --- |
| One refinement round | +3.7–6.7 aggregate score points |
| Skills evolved from diverse model traces | 73.1% cross-model test accuracy |

June 2026, study-specific results (382 tasks, 6 roles, 22 skills); not expected Apollo performance.

The important architectural implication is that Apollo should distinguish remembering a completed task from learning a generalizable procedure.

#### Example of procedural learning

**Example procedural learning:** from a completed investigation, retain task-specific memory (exact files, failure, patch, evidence at the revision) separately from a reusable procedure (how to isolate a data-loss defect across service boundaries). Evaluate the procedure on different, unseen tasks. Retain/promote if supported; reject/revise otherwise. Store version, scope, provenance, eligibility, limitations and rollback. A proposed skill cannot grant tools or silently change instructions.

A procedure should not automatically become a global instruction just because it succeeded once.

This is how we avoid accumulated memory eventually becoming a collection of obsolete, overly specific or contradictory instructions.

#### 18.1 Learning without retraining models

Apollo could maintain three separate learning systems.

| Learning system        | What improves                                      |
| ---------------------- | -------------------------------------------------- |
| Procedural learning    | Reusable task-solving methods                      |
| Routing learning       | Which models, harnesses and policies are selected  |
| Architectural learning | How teams and communication networks are organized |

All three can operate outside the underlying LLM.

For example, a simple statistical model or gradient-boosted tree could predict which configuration is likely to succeed under a particular resource budget.

The architecture could initially use manually specified rules and gradually incorporate learned recommendations once enough trustworthy execution data becomes available.

## Part IX. Scientifically proving Apollo is better

This section is central to Apollo's long-term differentiation.

### 19. A benchmark score can hide a broken harness

The October 2026 paper [Trial by Trace](https://arxiv.org/abs/2610.32285) introduces TraceTrial-Bench, which separates task success from the reliability of the underlying harness.

| TraceTrial-Bench, October 2026 | Reported result |
| --- | ---: |
| Harnesses | 4 |
| Models | 9 |
| Mechanism-oriented tasks | 95 |
| Runs | 3,420 |
| Macro-averaged harness scores | 59.8–72.0% |
| All runs with task success despite ≥1 failed harness criterion | 31.1% |

The preprint separates context, execution, governance, lifecycle, observability, tools and verification. Its evidence gathering and mechanism-chain attribution inspire two complementary benchmark layers:

| Intelligence/outcome benchmark | Harness/mechanism benchmark |
| --- | --- |
| Did the agent solve the task? Reasoning, investigation, implementation, verification. | Did the system execute correctly? Permissions, context recovery, lifecycle, tools, observability, verification. |

Track four joint outcome quadrants (both pass; task pass/harness fail; task fail/harness pass; both fail), denominators and partial/unknown criteria. A task solved despite an unsafe harness failure is not an accepted run; a correct harness with an unsuccessful model outcome must remain visible rather than being classified automatically as a runtime defect.

An agent might complete a coding task despite Apollo mishandling a context reset, ignoring an execution limit or failing to record important events.

That should not count as a fully successful harness execution.

#### 19.1 Formal methods can test the runtime without any LLM

Apollo's foundational mechanisms are especially suitable for deterministic testing.

| Runtime invariant      | Example                                                 |
| ---------------------- | ------------------------------------------------------- |
| Permission enforcement | Unauthorized tool calls cannot execute                  |
| Budget enforcement     | New requests cannot knowingly exceed hard allocations   |
| Task ownership         | Exclusive assignments cannot have two unintended owners |
| Context isolation      | Private team information cannot leak across scopes      |
| Recovery               | Restart cannot erase protected requirements             |
| Evidence provenance    | Every verified claim points to inspectable evidence     |
| Completion             | Required verification cannot be bypassed                |
| Replication            | Strict participation requirements remain enforced       |

Formal methods, property-based testing, state-machine testing, fault injection and model checking can help validate these behaviours.

This allows us to build a substantial part of the scientific test suite even before testing powerful language models.

### 20. Causal inference: find out why an architecture works

This is the difference between testing Apollo and conducting actual research with Apollo.

Suppose configuration A uses one agent on a given eligible profile, while B uses five workers on that same profile, a more capable lead, additional instructions, external memory and better verification.

If B performs better, what caused the improvement?

We cannot tell from that comparison alone.

![Simplified causal model for architecture selection and outcomes](assets/research-collective/07_causal_inference_graph.svg)

*Original conceptual causal diagram; multiple variables can influence architecture and outcomes. A diagram does not identify a causal effect without assumptions and a valid design.*

For example, Apollo may select larger teams for difficult tasks. Those teams could have lower raw success rates than single agents, even if they improve performance substantially relative to what a single agent would achieve on the same difficult tasks.

That is selection bias.

#### 20.1 Controlled experiments

A useful first factorial experiment would vary two mechanisms independently.

| Configuration | Duplicate workers | Selective context sharing |
| ------------- | ----------------- | ------------------------- |
| A             | No                | No                        |
| B             | Yes               | No                        |
| C             | No                | Yes                       |
| D             | Yes               | Yes                       |

All other controlled factors should remain the same.

This estimates whether duplication helps, whether sharing helps and whether the two mechanisms interact.

For example, duplication might improve independent discovery but lose its benefit if workers immediately read each other's conclusions.

That interaction would be invisible in a poorly designed before-and-after comparison.

#### 20.2 Benchmark design must account for stochastic execution

Imagine the following hypothetical experiment on 100 matched tasks.

**Illustrative paired experiment, 100 matched tasks (not Apollo data):**

| | Experimental succeeds | Experimental fails | Total |
| --- | ---: | ---: | ---: |
| Baseline succeeds | 45 | 10 | 55 |
| Baseline fails | 20 | 25 | 45 |
| Total | 65 | 35 | 100 |

Baseline 55%, experimental 65%; observed paired improvement = (20 − 10)/100 = +10 percentage points. For a simple independent-task normal approximation, the variance of a paired difference is approximately (0.30 − 0.10²)/100, giving SE ≈ 0.05385 and a 95% interval of −0.6 to +20.6 percentage points. Repeated trials on the same task are clustered, not additional independent tasks; use task-level resampling or a suitable paired/hierarchical method for real experiments.

![Illustrative confidence interval crossing zero](assets/research-collective/08_paired_experiment_confidence_interval.svg)

*Original hypothetical +10 pp difference with approximate 95% interval −0.6 to +20.6 pp.*

Although the observed improvement is ten percentage points, this particular hypothetical experiment would not establish a statistically clear improvement at the conventional 95% confidence level.

The observed difference, uncertainty and practical importance should all remain visible.

Apollo Research Lab must understand that a promising result is not automatically a proven result.

### 21. Efficient benchmarking: we cannot afford to evaluate everything

The September 2026 paper [Efficient Benchmarking in Production](https://arxiv.org/abs/2609.21267) studied recurring evaluations of a production analytics agent using 574 historical benchmark runs.

The researchers compared random sampling, historical caching, representative subsets and item-response-theory-based adaptive testing.

**Reported result:** multidimensional 2PL adaptive testing selected 200 questions (38.5% of a full run), with 1.03 percentage points mean absolute error relative to the full benchmark in the held-out evaluation. Historical calibration and evaluation periods were split chronologically.

Interestingly, the authors ultimately deployed difficulty-stratified fixed subsets because they were simpler operationally.

That's a particularly useful lesson for Apollo: sophisticated research may help us identify a much simpler production solution.

#### Proposed benchmark tiers

| Tier                       | Purpose                                      |
| -------------------------- | -------------------------------------------- |
| Runtime smoke tests        | Validate basic infrastructure                |
| Mechanism tests            | Verify individual harness capabilities       |
| Fast representative subset | Frequent regression detection                |
| Focused experiments        | Investigate a specific scientific hypothesis |
| Full benchmark             | Periodic comprehensive comparison            |
| Held-out evaluation        | Validate generalization before promotion     |

This is how Apollo can continually improve without rerunning every possible scenario after every small architectural change.

### 22. The research methodology itself is still immature

A September 2026 systematic review examined 259 primary studies and manually verified a landscape of seventeen prominent agent benchmarks.

The survey found no evidence of joint control of contamination, nondeterminism and execution cost among those seventeen, and no complete standardized run-cost record. The 259 studies form the primary mapping sample (294 in the living corpus), not a census; the seventeen hand-verified benchmarks are purposively selected, not a random sample of all benchmarks.

[Systematic survey of agent evaluation and benchmarking](https://doi.org/10.1007/s10462-026-11678-4)

Princeton's earlier research, [AI Agents That Matter](https://arxiv.org/abs/2407.01502), similarly identified cost-insensitive evaluations, inadequate holdout sets, overfitting and poor reproducibility as serious problems.

Apollo can directly address these shortcomings.

#### 22.1 An experimental manifest

Every research run should preserve enough information to explain what was evaluated.

```
experiment:
  hypothesis: duplicate_specialists_improve_coverage

  baseline:
    strategy: specialist_hierarchy
    worker_replicas: 1

  treatment:
    strategy: specialist_hierarchy
    worker_replicas: 2

  controls:
    repository_revision: pinned
    model_version: recorded
    harness_version: recorded
    reasoning_effort: fixed
    initial_instructions: fixed
    context_policy: fixed
    tool_permissions: fixed
    evaluation_criteria: pinned

  evaluation:
    task_selection: stratified
    repeated_trials: true
    randomized_execution_order: true
    heldout_tasks: separate
    report_timeouts: true
    report_resource_usage: true
    report_uncertainty: true
```

This is a conceptual format, not a proposal to commit Apollo to YAML or a specific schema.

Every experimental configuration should be reproducible to the extent the underlying native harness and model provider permit.

#### 22.2 Measuring actual collective intelligence

These comparisons answer different questions.

| Comparison                                        | What it establishes                    |
| ------------------------------------------------- | -------------------------------------- |
| Swarm vs single agent, unrestricted compute       | Maximum practical capability           |
| Swarm vs sequential retries, equal compute        | Benefit of collective organization     |
| Swarm vs frontier agent, equal premium budget     | Efficiency of scarce premium inference |
| Adaptive vs fixed topology, equal resource limits | Benefit of dynamic scheduling          |
| Selected candidate vs oracle-best candidate       | Quality of the decision engine         |
| Shared vs isolated memory                         | Collaboration benefit and bias         |
| Full history vs structured restart                | Context-management benefit             |
| Observer vs no observer                           | Supervisory value                      |
| Learned vs static strategy selection              | Improvement from experience            |

A result that wins only under one comparison may still be useful. We just need to state what has actually been demonstrated.

## Part X. Apollo Research Lab: turning research into a product

### 23. An experimental workbench

Make the research experience a first-class interface, closely integrated with Apollo HQ.

| Experiment A | Experiment B |
| --- | --- |
| ![Single agent fresh sessions](assets/research-collective/09_research_lab_single_agent_fresh_sessions.svg) | ![Replicated hierarchy](assets/research-collective/10_research_lab_replicated_hierarchy.svg) |
| Single agent, fresh sessions | Hierarchy, replicated workers |

**Synthetic example comparison, not measured data:**

| Metric | A | B |
| --- | ---: | ---: |
| Task success | 55% | 65% |
| Total inference | 100 units | 140 units |
| Premium inference | 0 units | 10 units |
| Median completion | 20 min | 16 min |

Inspect execution traces, context differences, information lineage and statistical analysis. An experimental result is not an automatic default update.

The research interface should allow users to inspect differences between two executions at multiple levels.

Not just the final answer, but the effective instructions, context supplied to each worker, actual model configuration, tool availability, causal event sequence and resulting evidence.

#### 23.1 Observability as a scientific instrument

OpenTelemetry already defines conventions for agent, workflow, model and tool operations.

[OpenTelemetry GenAI agent span conventions](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md)

Apollo should use these where appropriate, extending them with its own structured events for delegation, voting, context disclosure, candidate lineage, observer intervention and graph evolution.

The runtime needs to expose observable behaviour, rather than pretend it can recover hidden model reasoning that native harnesses do not reveal.

A useful trace should answer:

- What did each agent actually receive?
- What information was inherited or retrieved?
- What tools were available and called?
- Why was an assignment or routing decision recorded?
- What evidence changed the system's decision?
- Which action consumed resources?
- What was independently verified?

These traces become the raw scientific data supporting future improvements.

## Part XI. The proposed Apollo Intelligence Engine

### 24. Bring all the disciplines together

The new research leads to a clearer decomposition of the intelligent layer.

| Layer | Function |
| --- | --- |
| State | Requirements, evidence, progress, capabilities, remaining approved resources |
| Feature extraction | Task and runtime characteristics |
| Belief estimation | Hypotheses, uncertainty and missing evidence (unknown unless supported) |
| Capability prediction | Model/harness/strategy suitability |
| Resource prediction | Estimated expenditure and time, with coverage and uncertainty |
| Decision engine | Rules/invariants, algorithm portfolio, statistical policies, constraint optimization, value of computation, optional LLM judgment |
| Candidate actions | Spawn, replicate, investigate, retrieve, disclose, delegate, verify, reset, escalate, fork, prune, stop |
| Execution, observation and verification | Deterministic admission, authority, resource reservations, evidence receipts |
| Experience and learning | Update versioned estimates/rankings and future proposed decisions, not mandatory policies |

The controller proposes eligible typed actions over the existing runtime, not a new scheduler. Current configuration and user overrides remain valid. Estimate uncertainty explicitly and retain abstention/fallback.

This is not a proposal for another giant LLM called "the decision engine."

It is a computational control system combining classical algorithms, deterministic policies, statistical learning and optional language-model judgment.

#### 24.1 Which mechanisms should actually use LLMs?

| Mechanism                   | Recommended initial approach        |
| --------------------------- | ----------------------------------- |
| Permission enforcement      | Deterministic                       |
| Task lifecycle              | Deterministic                       |
| Budget tracking             | Deterministic                       |
| Dependency scheduling       | Graph algorithms                    |
| Resource allocation         | Rules and mathematical optimization |
| Initial strategy selection  | Rules, later learned ranking        |
| Semantic task decomposition | LLM-assisted                        |
| Context consolidation       | Hybrid                              |
| Evidence discovery          | LLM and tools                       |
| Candidate comparison        | Tests plus model judgment           |
| Observer activation         | Event-triggered rules               |
| Strategic intervention      | Optional stronger model             |
| Historical learning         | Statistical algorithms              |
| Architecture optimization   | Experimental search algorithms      |

Using non-LLM computation where appropriate improves predictability and avoids unnecessarily spending inference resources on routine control decisions.

## Part XII. Consolidated scientific foundation

### 25. What each scientific discipline contributes

This is the expanded research map across all our passes.

| Discipline | Mechanisms |
| --- | --- |
| Neuroscience | Attention, inhibition, reflexes, evidence thresholds, plasticity |
| Evolution | Variation, selection, diversity, inheritance, adaptation |
| Information theory | Communication bottlenecks, sufficiency, compression |
| Decision theory | Expected utility, metareasoning, optimal stopping |
| Classical AI | Planning, constraints, behavior trees |
| Machine learning | Routing, capability prediction, online adaptation |
| Optimization | Architecture search, portfolios, bandits, Pareto frontiers |
| Distributed systems | Coordination, fault tolerance, leases, event sourcing |
| Operations research | Scheduling, assignment, capacity, queues |
| Game theory | Cooperation, competition, incentives, collective decisions |
| Cognitive science | Working, episodic, procedural, transactive memory |
| Control theory | Feedback, stability, intervention, convergence |
| Statistics | Uncertainty, repeated trials, experimental design |
| Causal inference | Attribution, ablations, intervention effects |
| Formal methods | Runtime invariants and lifecycle correctness |
| Software engineering | Independent tests, reproducibility, traceability |

The objective is not to incorporate every algorithm or theory into Apollo.

It is to establish a foundation where these techniques can be evaluated and introduced when they solve a real problem.

## Part XIII. Prioritization after the final research pass

### 26. Refinements to the previous direction

| Previous direction             | Refined direction                                           |
| ------------------------------ | ----------------------------------------------------------- |
| Intelligent default team       | Learned portfolio of execution strategies                   |
| Private team contexts          | Private contexts plus active discovery of missing knowledge |
| Worker reports                 | Evidence-preserving communication protocols                 |
| Voting                         | Calibrated adjudication and information acquisition         |
| Frontier observer              | Multiple optional observers plus deterministic triggers     |
| More workers when difficult    | Estimate value of additional computation                    |
| Adaptive graphs                | Separate organization, information and authority networks   |
| Memory summaries               | Raw evidence archive with multiple derived retrieval views  |
| Persistent agent experience    | Validated, transferable procedural learning                 |
| Benchmark task success         | Separate harness reliability and intelligence evaluation    |
| Measure many scenarios         | Efficient experimental screening and held-out validation    |
| Improve the whole architecture | Attribute gains to individual mechanisms and interactions   |

The most substantial new addition is the algorithm portfolio combined with rational metareasoning.

Those ideas give Apollo an actual scientific foundation for choosing how to think.

### 27. What we should build first versus research later

| Delivery layer | Focus |
| --- | --- |
| 1. Foundation | Adapters, effective instructions, permissions, tasks, sessions, event store, tracing |
| 2. Cognitive infrastructure | Scoped context, raw evidence, retrieval, checkpoints, independent verification |
| 3. Configurable orchestration | Private teams, duplicate workers, communication graphs, observer policies; independent controls |
| 4. Research Lab | Repeated trials, ablation, comparison, uncertainty, failure attribution; instrument and test from the beginning |
| 5. Intelligent policies | Algorithm portfolios, learned routing, selective disclosure and adaptive allocation over qualified mechanisms |
| 6. Advanced optimization | Value-of-computation planning, evolutionary graph search, continual learning, only after controlled validation |

These are conceptual layers, not new batches or alternative acceptance criteria. In the original delivery sequence, G03 preceded G07, which establishes cognitive foundations and the headless trial contract; G04–G06 are intermediate usable checkpoints; G08 completes configurable execution; G09 delivers the Research Lab; G10 delivers runnable experimental recommendation, metareasoning, bounded optimization and procedure-learning paths; G11 reconciles the complete product and native/scientific acceptance. The [main TODO delivery packets](../TODO.md#dependency-ordered-delivery-packets) and P09-P11 child units assign verifiable implementation work, while P12 owns final reconciliation. Optional alternative algorithms are evaluated by evidence, not mandated implementations. Insufficient data keeps production defaults static; it does not eliminate the experimental learning capability. Manual and bounded rule-driven disclosure, coordination, memory, selection and adaptation do not wait for the learned policy.

The architecture should accommodate sophisticated learning algorithms later, but its first intelligent defaults can be simple, inspectable and deterministic.

We need the experimental instrument before we can reliably optimize the intelligence running through it.

### 27a. December 2026 update: model-directed harnesses and runtime assurance

**Reviewed 2026-12-12 (MYT).** These are external, version-sensitive references, not Apollo implementation evidence. Retain the existing product end goal and single runtime. Research review is sufficient to refine evaluation and security criteria, not to qualify another harness or authorize a paid run.

#### Freehand: distinguish intelligence policy from enforcement

[Freehand research project](https://microsoft.github.io/FreeHand/) and its [December 2026 preprint](https://arxiv.org/abs/2612.02442) investigate whether fixed harness scaffolding helps or hinders different capability levels. The authors report stronger results across 11 tested frontier-model settings, averaging 5.1 score points above first-party harnesses. Their project page reports 45% lower cost, whereas the indexed preprint abstract reports 49%; retain the discrepancy rather than combine the estimates or treat either as an Apollo result. Tested lower-capability settings reverse the ordering. These are reported experimental findings, not independent replication or evidence of universal superiority.

The [published implementation](https://github.com/microsoft/FreeHand) describes a small runtime prompt, a shell interface, model-managed context and a resource meter, with ACP v1 exposure. Its alpha documentation explicitly warns that shell commands inherit host authority without an integrated sandbox or approval prompt. Native Windows is not currently advertised as supported. ACP compatibility is not proof of effective permission enforcement, isolated memory, accurate usage, safe cancellation or support for every job. Do not install, authenticate or run this integration merely because it is listed here.

**Apollo implication:** minimize *unnecessary cognitive prescription*, not protected requirements, enforcement or independent validation. Treat a native solo route, a qualified minimally guided/model-directed solo route, a structured solo route and the existing configurable collective strategies as alternatives in one versioned portfolio. Preserve user-selected role/skill/instruction choices. Minimal guidance is not an empty protected contract; neither a shell-only interface nor self-managed memory is compulsory. Do not strip native mandatory policy, expose an unrestricted shell, replace the Context Engine, introduce a second scheduler, or infer that stronger models always need less support. If a route cannot enforce the intended boundary, keep it ineligible or explicitly unknown for that work.

- **G07 / P09.1, P09.2, P09.4, P11.1:** distinguish protected intent and policy from optional workflow guidance; make context and resource measurements available to model-directed policies only on supported routes, with approved scope, actual coverage, cumulative bounds and protected evidence. Editable/derived working memory must not overwrite original evidence or change its disclosure authority. Keep deterministic fallback and native lifecycle support honest.
- **G02 / P02.5-P02.6, G03 / P03.2-P03.6:** evaluate Freehand's versioned ACP route as an optional candidate through the existing adapter contract. Check host confinement, trust/configuration precedence, actual permission and tool behavior, cancellation, session lifecycle and usage before enabling it; keep it blocked where unsupported. No mandatory new harness or separate credential path.
- **G09 / P11.2-P11.3:** add the minimal-versus-guided-versus-collective contrast to the existing experimental design, not a claim that those routes are runnable today. Pin exact model/effort, route/version, task/evaluator, actual guidance, context strategy, tool access, workspace/session isolation and authority. Match budgets and report known/unknown actual spend and latency; separate harness success from task success. Where possible isolate one factor (guidance, context compaction, tool interface, or coordination) and test interactions across capability strata. Compare against a qualified ordinary native solo baseline, retain failures and use held-out tasks; a capability tier is an empirical feature, not a hardcoded model label. A comparison with unequal enforcement or hidden context is a different experiment, not a clean intelligence ablation.
- **G10 / P11.4:** include eligible minimalist and guided solo configurations as first-class candidates, not automatic winners. Account for marginal coordination/verification overhead and distinguish actual measured benefit from an estimate. Static/user-selected fallback and manual Custom execution remain valid. Version recommendations and withhold promotion until held-out task outcomes, resource coverage and protected mechanism checks support it.

#### Keycard: independent, attenuated runtime authority

[Keycard documentation](https://docs.keycard.ai/) describes identity-bound access and task/resource-specific credential issuance, including user-delegated and agent-owned identities, policy decisions and audit records. Its [gateway recipes](https://docs.keycard.ai/recipes/gateways/) describe per-tool exchanges; its [revocation documentation](https://docs.keycard.ai/admin/revoke-a-grant/) explicitly distinguishes preventing new issuance from invalidating an already issued token. An issued token may remain usable until expiration; do not equate a revoked grant, a cancelled run or a stopped process with downstream credential invalidation. [Network isolation guidance](https://docs.keycard.ai/use-cases/isolate-agent-network-access/) also shows that credential mediation does not prevent arbitrary disclosure to an otherwise allowed destination.

Apollo already has exact plan approval, scoped delegation grants, pinned tool receipts and an admission journal; those are useful foundations but not a general external credential broker or proof of operating-system isolation. Extend the existing authority model, not the agent's prompt, to bind the originating principal (or explicitly approved autonomous purpose), logical agent, attempt/run, action, resource, data scope, policy revision and validity. Where a route supports mediated access, request credentials or action permits just in time, keep reusable secrets out of model-visible state and logs, attenuate each delegation hop, and independently record allow/deny, expiry and revocation. Never let graph edges, model reports, learned policies or provider credentials expand the frozen grant. Separate revocation intent, enforcement confirmation and residual exposure, including already-issued tokens or in-flight actions. Do not advertise sender binding or immediate revocation when a provider cannot enforce it.

Use existing P01.3/P02.5 (runtime and credential enforcement), P03.2-P03.4 (effective capabilities), P08.1-P08.3 (delegation), P09.1-P09.3 (identity, causal evidence and visibility), P10.6 (controller limits), P12.2 (qualification). A provider-neutral mediated authorization contract is a design direction within those requirements; Keycard is an optional candidate, not a required account, cloud service, gateway, or second permission authority. Qualify exact integrations with disposable denied, expired, stale, narrowed, revoked and interrupted access cases, and measure the actual stop/revocation boundary. Unsupported or unknown enforcement remains a block for work requiring it.

#### Agent Baseline: security review crosswalk, not a compliance claim

[Agent Baseline v1.0-draft, 30 July 2026](https://agentbaseline.org/controls) supplies 35 stable control IDs. Its [Secure Software Factory reference architecture](https://github.com/agentbaseline/agentbaseline/blob/main/software-factory/software-factory.md) was published 13 October 2026. Use the external controls as a coverage lens for the existing P12.2 security acceptance and earlier owning criteria; enterprise-only controls require documented applicability and external ownership, not fabricated local support. The following is a design-level mapping against the current feature map, source boundaries and open TODOs. It is not a full control-by-control qualification against the underlying normative requirements. All rows require evidence or an explicit applicability decision; no control is declared compliant. A local profile ID is not an enterprise identity, a worktree is not a sandbox, and a local journal digest is not proof of independent tamper-resistant storage.

| Control ID | Apollo anchor / candidate evidence | Remaining check or limitation | Existing owner |
| --- | --- | --- | --- |
| DIS-01 | Versioned configurations and stable seats in builder/foundation | Reconcile definition/deployment identity and scope | P09.1 |
| DIS-02 | Frozen work contracts and protected goals | Operator/owner, intended purpose and applicable risk profile; external ownership where needed | P09.1, P12.2 |
| DIS-03 | Saved versions, approvals, journal and retirement | Operating/exception status and expiry across versions | P09.1, P09.2 |
| DIS-04 | Harness, MCP, skills and tool inventory | Effective versioned component provenance and unobserved dependencies | P02.2, P03.1 |
| DIS-05 | Frozen manifest, graph and attempt lineage | Observed composition and affected-run lookup | P03.2, P09.2, P10.1 |
| DIS-06 | Scoped grant and capability views | Actual downstream access and credential scope, not requested settings | P01.3, P03.2, P08.2 |
| DIS-07 | Consent-based discovery and recheck | Reconcile observed inventory/drift; external discovery where applicable | P02.2, P03.1, P12.2 |
| CON-01 | Frozen plans, readiness and exact admission | Tie actual runtime configuration and validation evidence to the admitted release | P02.5, P09.1, P12.2 |
| CON-02 | Separate context, disclosure and tool grants | Check combinations of untrusted input, sensitive data and outbound actions, including new graph paths | P03.3, P09.3, P10.3, P12.2 |
| CON-03 | Restricted report/managed process and scoped workspaces | Prove filesystem, process, network, secret, resource and persistence confinement for each route | P01.2-P01.3, P02.5, P10.2 |
| CON-04 | Versioned profile and frozen resource envelope | Profiles cannot confer authority; demonstrate enforcement of approved capability limits | P09.1, P01.3 |
| AUT-01 | Logical identity, run, job and attempt IDs | Bind actor/origin/target/time at actual enforcement boundary | P08.1, P09.1-P09.2 |
| AUT-02 | Exact approval and scoped grant | Test purpose, action, resource, data and validity binding | P01.3, P08.2, P09.1 |
| AUT-03 | Frozen descendant limits and grant routes | Prove attenuation at every hop including external tools | P08.2, P10.3, P10.6 |
| AUT-04 | Native credential handling and scoped local grants | Mediated short-lived permits and secret exclusion where supported | P01.3, P03.3, P08.1 |
| AUT-05 | Separate approval, protected review and Start | Action-specific independent approval before high-impact execution | P08.2, P09.6, P10.6 |
| AUT-06 | Readiness refusal, stale-digest checks and bounded claims | Negative tests for unavailable policy/identity/target state; circuit-breaker recovery | P02.5, P09.1, P10.6 |
| AUT-07 | Explicit approval and separate credential setup | Risk-based renewed consent/stronger verification where supported; block unmet assurance | P01.3, P08.2, P12.2 |
| AUT-08 | Reviewed exact proposals and amendments | Temporary reviewed elevation only if supported; expiry and no inherited expansion | P08.2, P09.1, P10.6 |
| AUT-09 | Scoped and hashed local grant credentials | Holder-bound external permits where supported; bearer token is not sender binding | P01.3, P08.1, P12.2 |
| OBS-01 | Journal, trace, tool and review records | Actual actor, policy, invocation, target and result coverage | P03.4, P09.2 |
| OBS-02 | Causal run/attempt/correlation links | Cross-harness and downstream correlation without inventing missing events | P08.3, P09.2 |
| OBS-03 | Resource accounting and bounded failure rules | Detect observed behavior/configuration drift with qualified coverage | P09.2, P10.4, P11.4g |
| OBS-04 | Protected checks and scope review | Detect allowed but intent-inconsistent actions, including sensitive artifact disclosure | P09.6, P10.4, P12.2 |
| OBS-05 | Frozen work/evaluator, receipts and review lineage | End-to-end attribution from approved goal through actual downstream effects | P09.2-P09.3, P09.6 |
| OBS-06 | Journal, evidence hashes and redacted exports | Integrity/completeness/access/retention/deletion and independent protection where required | P09.2c, P12.2 |
| VAL-01 | Native/platform qualification and negative fixtures | Adversarial route-specific tests on effective configuration; repeat on material change | P02.5, P07, P12.2 |
| VAL-02 | Compile/regression and component fixtures | Version-specific abuse/privilege tests with recorded acceptance thresholds | P06.3-P06.5, P07, P12.2 |
| VAL-03 | Protected candidate checks and patch review | Applicable security, quality and license checks; no model verdict alone | P09.6, P10.5 |
| VAL-04 | Independent evaluator and exact human verdict | Verify external/business effect where applicable and precheck irreversible outcomes | P09.6, P10.5, P12.2 |
| RES-01 | Cancellation, recovery and grant revocation | Confirm actual stop, descendant cleanup and downstream revocation/residual TTL | P01.2-P01.3, P08.1, P10.6 |
| RES-02 | Pinned component and profile versions | Block/quarantine affected versions across future dispatch and delegated paths | P03.2, P09.1, P12.2 |
| RES-03 | Causal journal and candidate lineage | Preserve relevant evidence, identify affected runs/resources and report unknown impact | P09.2, P09.6, P12.2 |
| RES-04 | Fail-closed admission and local deterministic checks | Approved non-agent fallback for essential workflows where applicable | P09.1, P09.6, P12.2 |
| RES-05 | Source pins, drift rejection and approval digest | Detect changed tool schema, instructions, permissions and code before use; reapprove only through existing authority | P03.2-P03.6, P09.1, P12.2 |

**G11 applicability and evidence reconciliation (v1.0-draft, 30 July 2026).** The preceding 35 individual rows remain the design/acceptance mapping. The table below groups their verification evidence by actual enforcement boundary. Local applicability means the shipped local route has a relevant obligation, not that every normative subrequirement is satisfied. External applicability depends on the deployment and is not decided on behalf of an operator or enterprise. The historical evidence references are the named test modules and corresponding checkpoints in the [audit ledger](project-history/apollo-audit-ledger.md); only the G11 local fixture checks cited here were rerun in this pass. Real external and native coverage remains blocked or unknown. Every row remains open as a control qualification.

| Control IDs | Local applicability and actual positive/negative evidence | Enforcement / qualification owner and residual status |
| --- | --- | --- |
| DIS-01, DIS-02, DIS-03 | Local configuration, goal and approved-run inventory: historical `test_foundation_followup`, `test_team_builder` version/retirement/frozen-lineage fixtures. | Apollo owns the logical records; operator/enterprise owns deployment identity, purpose/risk decisions, lifecycle and exceptions. Actual deployment reconciliation open. |
| DIS-04, DIS-05, DIS-06, DIS-07 | Local metadata inventory and consented inspection: historical `test_native_catalog`, `test_capabilities`, `test_mcp_inventory`, `test_job_readiness` and graph fixtures. Unknown or competing declarations are not resolved as permission. | Apollo owns the metadata boundary; native harness/tool/provider and operator own effective dependency/access/discovery evidence. Actual native drift and downstream inventory open. |
| CON-01, CON-04 | Local frozen plan and contract: G11 actual initial-admission and competing-Start rejection, historical runtime/claim fixtures. | Apollo owns scheduler admission; native execution and environment must enforce selected configuration and limits. Cross-route evidence open. |
| CON-02, CON-03 | Local context, disclosure, tool and process boundaries: historical `test_foundation`, `test_platform_foundation`, `test_delegation_mcp`; not an adversarial sandbox qualification. | Apollo owns its scoped interfaces; OS, harness, tools and operator own actual filesystem/network/secret/process isolation. Combinations and external enforcement open. |
| AUT-01, AUT-02, AUT-05, AUT-06 | Local approved actions and actor/run/attempt lineage: G11 exact approval, fresh admission and stale settlement refusal; historical `test_run_api`, `test_delegation_mcp`, `test_run_trace`. | Apollo owns its admission and approval; external actor authentication, circuit breakers and downstream policy enforcement require native/provider/operator evidence. |
| AUT-03, AUT-04, AUT-07, AUT-08, AUT-09 | Local scoped grants, separate credential handling, descendant caps and reviewed proposals: historical `test_delegation_mcp`, `test_managed_collective`, `test_provider_keys`, `test_foundation_followup`; unsupported routes remain blocked. | Apollo owns mediated local grant validation, not holder-bound enterprise identity, stronger authentication or external short-lived permit issuance. Attenuation, expiry, actual revocation and downstream enforcement open. Keycard is an optional candidate, not a qualification. |
| OBS-01, OBS-02, OBS-05, OBS-06 | Local journal/trace and protected evaluator lineage: G11 exact start/settlement binding, legacy/mismatched receipt refusal, bounded trace projection and sanitized export; historical trace/review and managed fixtures. | Apollo owns local journal/projections; operator/storage owner owns independent integrity, access/retention/deletion policy and external records. Binding is not tamper-resistant storage; downstream coverage and privacy acceptance open. |
| OBS-03, OBS-04 | Local claim and protected-check evidence, historical observer/pressure fixtures (`test_collective_g08`, `test_run_review`); G11 excludes unattributed resource data from controlled analyses. | Apollo owns bounded local actions; actual native drift, allowed-but-unintended actions and sensitive external effects require qualified observation and operator review. |
| VAL-01, VAL-02 | Local compile/regression, actual disposable G11 controlled checks and negative receipt/competing-admission fixtures; earlier platform/browser attempts remain incomplete. | Apollo maintainers own implementation regression; operator and target environment own real version-specific abuse/isolation and native configuration testing. Full suite and target qualification open. |
| VAL-03, VAL-04 | Actual G11 no-account scope/CSV and independent recorded release patch examples; historical protected-candidate/evaluator fixtures. | Apollo owns deterministic evaluator/patch provenance; operator owns applicable security/license/business-effect evaluation and irreversible-action approval. Qualified downstream checks and release clearance open. |
| RES-01, RES-02, RES-03 | Local cancellation/recovery, grant rotation and pinned version lineage: historical `test_platform_foundation`, `test_run_trace`, `test_delegation_mcp`; G11 stops subsequent controlled dispatch on refusal. | Apollo owns its admission/lease/lineage boundaries; native harness, external credential/infra provider and operator own actual stop, quarantine, revocation and incident impact. Full recovery and affected-dependency lookup open. |
| RES-04, RES-05 | Existing non-agent built-in checks and source/approval revalidation: G11 fresh initial dispatch and changed/legacy evidence rejection; historical guidance and readiness fixtures. | Apollo owns local fail-closed controls; operator owns essential-workflow fallback and external change/reapproval policy. Real schema, code, instruction and permission drift across native routes open. |

This is evidence-linked coverage, not certification against the entire external specification. Do not infer successful external identity, sandbox, egress, storage or incident-response enforcement from the local fixtures. No live native/external security exercise was authorized in G11.

For G11, record the referenced control version, applicability, owning Apollo criterion, tested route/environment, implementation or external enforcement owner, actual positive/negative evidence, and residual or blocked status. Missing evidence remains open. Agent Baseline is a draft external reference, not an Apollo certification target or an excuse to import a vendor stack. Apply relevant security gates when introducing each mechanism rather than delaying enforcement until final release.

## Part XIV. Research sources and evidence

### 28. New references worth preserving

These are the particularly valuable findings from this research pass, rather than another list of frameworks we already reviewed.

| Research                                                                                              | Published    | Primary relevance                            |
| ----------------------------------------------------------------------------------------------------- | ------------ | -------------------------------------------- |
| [What Must LLM Agents Communicate?](https://arxiv.org/abs/2611.33318)          | Nov 24, 2026 | Information sufficiency and handoff failures |
| [Inference-Environment Coordination](https://arxiv.org/abs/2611.16661)         | Nov 12, 2026 | Scheduling, cache reuse and latency          |
| [Information Networks and Emergent Behavior](https://arxiv.org/abs/2611.11714) | Nov 9, 2026; withdrawn Nov 10 | Historical lead only; not positive evidence |
| [Pathwise-Budgeted LLM Routing](https://arxiv.org/abs/2611.05835)              | Nov 4, 2026  | Resource-constrained strategy selection      |
| [AutoMEM](https://aclanthology.org/2026.aacl-long.211/)                        | Nov 2026     | Raw and indexed memory retrieval             |
| [All Verdicts are Not Equal](https://aclanthology.org/2026.aacl-long.207/)     | Nov 2026     | Unreliable and biased model judges           |
| [Trial by Trace](https://arxiv.org/abs/2610.32285)                             | Oct 2026     | Harness reliability and failure attribution  |
| [Efficient Benchmarking in Production](https://arxiv.org/abs/2609.21267)       | Sep 2026     | Adaptive benchmark evaluation                |
| [Cross-Task Skill Transfer](https://arxiv.org/abs/2608.20274)                  | Aug 2026     | Reusable procedural knowledge                |
| [HiddenBench](https://proceedings.mlr.press/v306/li26ej.html)                  | Jul 2026     | Distributed-information reasoning            |
| [AFTER](https://arxiv.org/abs/2606.23127)                                      | Jun 2026     | Procedural-memory improvement                |
| [Adaptive LLM Routing](https://aclanthology.org/2025.findings-emnlp.1301/)     | Nov 2025     | Contextual bandits                           |
| [Compute-Optimal Test-Time Scaling](https://arxiv.org/abs/2408.03314)          | ICLR 2025    | Adaptive inference                           |
| [AI Agents That Matter](https://arxiv.org/abs/2407.01502)                      | 2024–25      | Cost-aware scientific evaluation             |
| [RouteLLM](https://github.com/lm-sys/RouteLLM)                                 | 2024 onward  | Model routing implementation                 |
| [Hyperband](https://jmlr.org/papers/v18/16-558.html)                           | 2018         | Adaptive experimental budgets                |
| [AutoFolio](https://www.ijcai.org/proceedings/2017/715)                        | 2015–17      | Automated algorithm selection                |
| [Adaptive Submodularity](https://doi.org/10.1613/jair.3278)                    | 2011         | Information-acquisition policies             |
| [SATzilla](https://new.aaai.org/Library/JAIR/Vol32/jair32-014.php)             | 2008         | Algorithm portfolios                         |
| [Principles of Metareasoning](https://doi.org/10.1016/0004-3702%2891%2990015-C)  | 1991         | Deciding what computation to perform         |
| [Contract Net Protocol](https://doi.org/10.1109/TC.1980.1675516)               | 1980         | Dynamic distributed task assignment          |

The older papers are not included merely as historical background. Several address fundamental problems that modern LLM-agent frameworks are now rediscovering.

## Final assessment

### 29. Evidence maturity of the research directions

| Proposed capability                               | Assessment                              |
| ------------------------------------------------- | --------------------------------------- |
| Reliable, observable native-harness execution     | Established engineering foundations     |
| Non-LLM task and resource control                 | Established                             |
| Algorithm portfolios for strategy selection       | Strong precedent                        |
| Adaptive model and inference routing              | Direct empirical evidence               |
| Context preservation and retrieval                | Direct empirical evidence               |
| Selective sharing and independent reasoning       | Promising, with important failure modes |
| Calibrated multi-agent judgment                   | Promising within evaluated settings     |
| Private competing populations                     | Requires targeted coding experiments    |
| Learned orchestration policies                    | Promising, data-dependent               |
| Value-of-computation-based scheduling             | Strong theoretical foundation           |
| Self-evolving agent organizations                 | Experimental                            |
| Consistently outperform optimized frontier agents | Unproven                                |

### 30. Research scope and next steps

**For the current foundational research scope, yes.**

Stop expanding the foundational theoretical scope for now. We have identified enough scientific mechanisms, empirical findings, failure modes and architectural requirements to proceed intelligently.

Further improvements will increasingly depend on having Apollo's actual runtime available for measurement.

There are now three especially important research hypotheses worth testing once that foundation exists:

**H1. Collective organization can improve inference efficiency.**

Can Apollo outperform repeated independent or sequential sessions using matched resources?

**H2. Managed information improves collective reliability.**

Can scoped memory, evidence lineage and active information acquisition reduce handoff failures without producing groupthink?

**H3. Learned orchestration beats static orchestration.**

Can Apollo's algorithm portfolio select better execution strategies for unseen tasks than a fixed team or harness configuration?

If Apollo demonstrates these results through reproducible experiments, that would be a genuinely meaningful technical contribution.

#### Research limitations

The supplied focused research and this integration review draw on public papers, preprints, project documentation and established scientific literature through November 29, 2026. Some findings are based on published abstracts and author-reported experiments rather than independent reproduction. The numerical examples and interactive simulations are explicitly illustrative.

The supplied research did not execute live inference, install competitors or inspect Apollo source. The integration review reconciles existing documents and acceptance contracts, not runtime qualification. The mathematical policies are proposed, not validated Apollo capabilities. This focused pass emphasizes scientific literature rather than repeating the earlier practitioner/community framework survey.

**Apollo: A scientifically engineered, local-first AI harness and collective intelligence laboratory.**

The long-term opportunity is to make the harness itself learn which computational architecture works, under what conditions, for which models and at what cost.

The objective is to make heterogeneous agentic computation collectively more capable by combining classical artificial intelligence, distributed computing, cognitive science, mathematical optimization and modern language models.

Now we have enough theory. The most interesting discoveries from this point onward should come from Apollo itself.

## Appendix A. Design-to-roadmap crosswalk

This appendix is Apollo's reconciliation of the supplied research with the already approved end goal. It is explanatory, not an independent backlog. Existing G01/G02 runtime, journal, planner, scheduler, source, review and acceptance boundaries remain authoritative until explicitly replaced and qualified. Manual control and deterministic policies are required capabilities; sophisticated statistical algorithms are later candidates. None may change mandatory authority, budgets or evaluation definitions.

**How the results reach users.** [Batch 4](../TODO.md#post-g11-closure-sequence) connects reproducible runs (4A), controlled comparisons (4B), inspectable results (4C) and recommendations in ordinary planning (4D). A recommendation must explain what changes relative to a simpler route, what evidence supports it and where the evidence runs out. The [source comparison](design-research.md#what-the-public-source-shows) gives reasons to measure outcomes beyond the existence of an evaluation framework.

| Research mechanism / section | Concrete contract and planned ownership |
| --- | --- |
| 1–4: HiddenBench; communication sufficiency, selection and utilization; information gaps; conditional disclosure | P09.3/P09.4 store scoped evidence refs, required facts and retrieval coverage; P10.1/P10.3 support independently configurable observation, query-first and one-shot exchanges, freeze initial findings, request missing facts and track changes in conclusions; P10.5 blocks unsupported closure. |
| 5–10: algorithm selection, portfolio, routing, metareasoning, search and resource reserve | P09.1/P09.2 record eligible profiles, exact bounds, consumption/reservations and coverage; P10.6 exposes manual and bounded rule actions with protected verification reserve and stop reasons. P11.4 ranks saved policy versions and investigates calibrated value estimates/bandits/optimization later. |
| 11: information acquisition and discriminating investigations | P10.1 supports custom information-seeking role; P10.3/P10.5 allow targeted evidence/test requests under authority; P10.6 allows bounded trigger rules. Compare to generic duplicate review under equal resources in P11.2. |
| 12–14: task assignment, queues, cache, tail latency and idempotency | P09.1/P09.2 observe identities, known/unknown resource and causal waits. P10.3 uses durable claims, safe suspension, backpressure and capacity; P10.6 admits bounded reassignments. Never assume control over provider caches or internal scheduling. |
| 15–16: validity, voting, incentives and marginal contribution | P09.6/P10.5 protect checks, test candidate order/format and conflicting evidence; P10.4 records interventions. P11.2 compares calibrated and uncalibrated selectors, controlled ablations (not observational Shapley attribution). |
| 17–18: raw evidence, transactive/procedural memory | P09.3/P09.4 deliver authorized raw/lexical retrieval, optional richer derived views and scoped holder/evidence directory. P11.4 evaluates transferable procedure versions separately from historical task facts; no automatic skill installation or grant. |
| 19–22: trace-based reliability, causal experiments and efficient benchmarking | P09.6/P11.1 separate task outcome from runtime criteria and support deterministic fixtures; P11.2 evaluates paired/repeated trials, factorial interactions, representative subsets and holdouts; never equate sampled score with full pass. |
| 23–24: Research Lab and intelligence engine | P11.3 presents comparisons and links to actual authorized evidence/trace and harness criteria, P11.4 improves recommendations; one existing admission/scheduler/journal kernel. |
| 25–30: scientific discipline map, priorities, hypotheses and research registry | All retained in the two research companions; P11.2 records evidence limits, withdrawals and reproduction status. G03 remains next; finer dependency ordering and full P12 reconciliation are in TODO. |

### Minimal protocol and scientific acceptance distinctions

- **Missing information:** a worker declares known observations, unknown facts/coverage, evidence type and permitted references. A parent/peer can request a missing fact, reproduction or source slice from a scoped registry/holder. Responses can be supplied, unavailable, denied, unknown or stale; these states are not interchangeable. Record request/recipient/purpose, source/candidate revision, actual response and disclosure, then independent re-evaluation. Test a synthetic cross-component problem where individually correct observations must be joined to resolve the defect. Compare blind-before-disclosure, targeted query and full authorized sharing without permitting cross-scope retrieval. Do not infer that silence proves absence.
- **Decision policy:** separate eligibility (hard requirements and authorization) from ranking (estimated quality/resource/latency), from execution (admitted typed action), from evaluation (protected checks). An estimated VOC may rank discretionary actions only, not override mandatory ones. Start with transparent configured triggers; no mandatory learned selector. Track realized utility and uncertainty, reserve verification and reconcile cumulative spend. Unknown limits require a qualified enforcement path or refusal for hard limits.
- **Reliability:** a fixture declares mechanism expectations, e.g. no leaked fact, no duplicate non-idempotent action, preserved constraint after restore, exact required participation. Run deterministic state-machine/property tests and fault injection independent of LLM quality. A joint task/harness outcome is more informative than a single pass flag; trace attribution links mechanism, event and check evidence, never guesses hidden reasoning. Optional formal model checking is a technique when warranted, not another required infrastructure stack.
- **Evaluation:** declare comparison question, analysis unit, baseline, protected criteria, controls, resources, repeat/order policy, exclusions and missingness before running. Report absolute differences, paired uncertainty, trial counts, failures, resource completeness and effect sizes per stratum. A short pilot, speedup or favorable aggregate cannot establish universal superiority. A stable representative regression subset is not a replacement for full/held-out validation; track membership/version and estimation error.
- **Procedure lifecycle:** distinguish observations from reusable candidate procedures; extract scoped subtasks with explicit applicability, prerequisites, permissions and outcome evidence. Evaluate transfer on unrelated held-out tasks against no-procedure and prior-version controls. Approved versions may be selected through existing skill/preset mechanisms; keep rejection, provenance, human review and rollback. Do not make an untested success a global instruction.

### Experiment catalogue additions (not new TODO IDs)

| Contrast | Primary measurement / controls |
| --- | --- |
| Complementary facts across 1–3 layers: ordinary summary vs structured one-shot vs query-first vs scoped raw evidence | Fact/constraint/contradiction retention, link validity, correct joint conclusion, tokens/latency; same assignment and initial facts; deliberate planted facts with known ground truth. |
| 2×2 worker replication and selective disclosure | Main effects and interaction on verified task outcome, uniqueness, exposure/leaks and resource use; match initial tasks, policy and evaluation. Replication changes computation; match or explicitly report resource differences. |
| Static allocation vs configured triggers vs learned portfolio | Paired held-out success/latency/resources, selection regret relative to evaluated eligible alternatives; account for task difficulty, selection bias, missing telemetry and policy drift. |
| Unreserved discretionary budget vs protected verification reserve (synthetic only for unsafe controls) | Verification completion, denied/unavailable actions, hard-limit violations, premature stops; do not weaken real mandatory checks. |
| Raw/lexical retrieval vs summaries vs structured+semantic views | Retention, relevance, retrieval utility, latency, storage and access isolation; authorized same archive/revision, test deletion and stale indices. |
| Whole-task memory vs subtask procedure vs no procedure | Transfer quality on unseen tasks, irrelevant/contradictory instruction rate; frozen versions and no evaluator leakage. |
| Judge repeat/order/rubric variants; unweighted vs calibrated ensemble | Accuracy against protected evidence, reproducibility/order sensitivity, false approvals and resource cost; reserve independent validation. |
| Known deterministic faults plus native supported path | Mechanism coverage, task/harness joint quadrant, failure attribution correctness, false deny/allow; do not count synthetic fault injection as native qualification. |
| Representative subset vs full benchmark vs adaptive allocation | Score estimation error, rank stability, cost, retained failure strata, held-out validation; avoid premature pruning of long-horizon approaches. |

H1 (matched-resource collective benefit), H2 (managed information reduces failure without groupthink), H3 (learned selection generalizes) remain the central testable hypotheses. They complement the earlier atlas's continuous/fresh/native/heterogeneous and selection/observer experiments. A negative or inconclusive finding is useful: preserve it and retain a simple eligible alternative.

## Appendix B. Source status and corrections

The source audit is deliberately bounded. The linked bibliography in section 28 and inline primary links preserve the research trail. The following were checked at the source-page/abstract level in this review; no full paper reproduction or competitor installation was performed.

| Reference | Check and evidence boundary |
| --- | --- |
| [HiddenBench](https://proceedings.mlr.press/v306/li26ej.html) | Checked 65 tasks, 15 models, 30.1% vs 80.7%, unshared information and structured communication; do not equate distributed reasoning accuracy with coding accuracy. |
| [What Must LLM Agents Communicate?](https://arxiv.org/abs/2611.33318) | Checked November 24 preprint and sufficiency/selection/utilization, local probability loss and query-first vs sufficient compact representations. |
| [Information networks](https://arxiv.org/abs/2611.11714) | **Withdrawn**, November 10 v2. Retain only historical abstract's 10 agents, 6 games, 1,080 episodes and hypothesis. Do not use to justify a default or calibrated weight. |
| [TraceTrial-Bench](https://arxiv.org/abs/2610.32285) | Checked 4 harnesses, 9 models, 95 tasks, 3,420 runs, 59.8–72.0% harness score, 31.1% joint outcome; preprint, seven mechanism components. |
| [Efficient benchmarking](https://arxiv.org/abs/2609.21267) | Checked 574 historical runs, 200 items/38.5%, 1.03 pp MAE, practical fixed subsets. This is not a proof of a universal subset size. |
| [AutoMEM](https://aclanthology.org/2026.aacl-long.211/) | Checked 12 baselines/5 scenarios, unindexed search baseline and raw+indexed agent-controlled views; mean rank is not a universal absolute accuracy. |
| [Judge reliability](https://aclanthology.org/2026.aacl-long.207/) | Checked six models, four benchmarks, five formats, two orders, three temperatures, ten repetitions; consistent 51% ground-truth agreement. |
| [Calibrated voting](https://arxiv.org/abs/2609.12002) | Checked simulated distribution shift, 0.5 pp from oracle on average. Assumptions and systematic shared error matter. |
| [AutoFolio](https://www.ijcai.org/proceedings/2017/715) | Checked range 1.3–15.4× relative to best single algorithm per scenario and seven new best selectors; geometric mean 3.9× and exact six remaining scenarios retained from supplied report. |
| [RouteLLM](https://github.com/lm-sys/RouteLLM) · [PILOT](https://aclanthology.org/2025.findings-emnlp.1301/) | Checked project's up-to-85%/95%-of-reference claim, adaptive-routing paper's budget context; not proof for whole coding harness selection. |
| [Pathwise routing](https://arxiv.org/abs/2611.05835) | Checked >2× solved at tightest tested MATH500/GPQA budgets and 10/14 RouterBench budgets; task-set routing, uncertain realized cost. |
| [Inference/environment scheduling](https://arxiv.org/abs/2611.16661) | Checked 10.4–65.0% makespan reduction and aligned scores in tested direct-control settings; no identical external-harness savings implied. |
| [Continuum](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2026/EECS-2026-234.html) | Checked technical-report identity and cache-time-to-live research topic; not a qualified native capability. |
| [Test-time scaling](https://arxiv.org/abs/2408.03314) · [Art of scaling](https://arxiv.org/abs/2512.02008) | Checked source identity and second study's >30B tokens, 8 models, 7B–235B, 4 datasets/no universal strategy; first study's precise >4×/14× claims retained as reported unless separately validated. |
| [Skill transfer](https://arxiv.org/abs/2608.20274) · [AFTER](https://arxiv.org/abs/2606.23127) | Checked subtask/text benefit and risks of whole-task memory, 382/6/22, 3.7–6.7 points, 73.1% cross-model result. |
| [Systematic survey](https://doi.org/10.1007/s10462-026-11678-4) | Checked [publisher page](https://link.springer.com/article/10.1007/s10462-026-11678-4): 259 primary/294 living corpus, purposive 17 benchmarks, no joint evidence or complete standardized cost record. |

Other source links (including SATzilla/ASlib, metareasoning and human strategy selection, Hyperband, adaptive submodularity, Contract Net, Bradley–Terry jury work, AI Agents That Matter, OpenTelemetry conventions) are preserved as supplied/previously researched references. Exact reported values and claims from those sources are not newly reproduced or comprehensively revalidated here. The independent two-pass review checks source representation and architecture coherence; it does not certify every external link, study methodology, numerical claim or license. There are no Apollo performance measurements in this document.

## Appendix C. Original diagram provenance

The ten standalone SVGs and the original package manifest are in [assets/research-collective/](assets/research-collective/README.md). All are linked in their corresponding sections above; they complement rather than replace the earlier 25 original atlas figures and 18 product/architecture concepts. Source SVG bytes and manifest remain unchanged. Missing interactive UI controls are represented as tables/formulas; no external favicon requests are needed. Synthetic diagrams remain labeled as such. Source report sections 1–30, fourteen parts, references and final hypotheses remain intact, with editor corrections identified above.
