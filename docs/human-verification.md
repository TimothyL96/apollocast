# Human verification guide

Record the revision, environment, result and limitations for each manual test or release decision. Missing evidence stays unknown. Add a change to [open work](../TODO.md) only when a specific implementation gap is identified.

Automated regression tests stay with the change they cover. Runtime approval, scope, protected checks and human delivery decisions still apply. See the [verification recipe](verification/SKILL.md) and [native route limits](harness-qualification.md).

## Record a route outcome

Use one row per operation, platform and revision in the [audit ledger](project-history/apollo-audit-ledger.md). Record the stable requirement ID and link the result from the [qualification matrix](harness-qualification.md) when support changes. Use fictional data and omit personal paths, credentials and account identifiers.

| Field | What belongs here |
| --- | --- |
| Scope | Source revision, operating system, runtime release, operation, model if observed, credential type and spending authorization. |
| Expected behavior | Exact task, allowed inputs, forbidden actions, stop condition, protected check and intended reviewer. |
| Observation | Actual attempt, recipient, relevant event or receipt, candidate revision and terminal state. Distinguish local, simulated, live and human evidence. |
| Failure and recovery | Denied action, lost acknowledgement or late update, held resources, reconciliation evidence and what could safely continue. |
| Verdict | Supported for this operation, failed, blocked or untested. Record unknown costs and unverified boundaries. A readable trace alone cannot qualify an operation. |

For a direct trial, start with a separately authorized bounded report. For an edit, require a distinct candidate check, human review and verified export. For an installed session, separate the lifecycle operations. Observe whether an update arrived before the next action and whether any earlier action remains uncertain. Keep one-shot support separate from interactive controls.

Use [the measurement definitions](product.md#how-we-would-know) for comparative work. Retain a negative result even if another route later succeeds.

## Everyday work after 2F and 3D

Follow the [parser correction and restart](harness-design.md#one-task-through-a-burst-and-a-restart) on the applicable direct and wrapped routes. Compare visible receipts with the original messages, the actual candidate and its checks. Record whether Stop, queued input, a cold cache, missing usage and an unavailable native operation are explained accurately. Treat each route’s evidence separately.

Use a disposable message to test a lost confirmation. Refresh the tab, inspect delivery history and [retry the original request](user-guide.md#follow-up-during-a-run). Check for a single saved receipt, retention of a separate draft, and continued access to Stop. Distinguish a [pending check](readiness.md#read-the-preview-status) from a permission hold.

Follow a recurring task from its next due time through a paused owner, a reviewed handoff and an approval decision. Check that the visible owner, budget period, missing cost and reason for waiting agree with the records. Try the same decision by keyboard in the list and from the room. Record any lost draft, ambiguous status, duplicate work or inaccessible warning. Distinguish a queued occurrence from a started attempt.

For 2F.0 and 2F.8, record the [reviewed release and operation](harness-qualification.md#compatibility-across-upgrades) for live steer, interrupt and resume. For 2F.2, lose the reply after a send. Only a receipt tied to that attempt can settle an [unconfirmed effect](architecture.md#planned-action-reconciliation). Check that an unknown result stays held across restart.

For 3D.1–3, compare the [everyday workflow](swarm-ux.md) with the proposed flow using matched fictional tasks. Alternate which version people try first. Separate newcomers from repeat users.

1. Without coaching, start a draft, recover a missing prerequisite and explain what would run, who pays and which files it can change. Check that switching project and returning restores the right draft.
2. Try a solo task, eight helpers waiting on a shared answer and a searchable 500-seat roster. Mix in an independent grant, a similarly named task, one stale target and a wait owned by another worker. Find the blocker and answer once. Check who received it, which work continued and what still needs permission.
3. Return after an interruption. Distinguish a finished attempt from an accepted result. Request changes on a diff, then identify which evidence needs refreshing. Repeat by keyboard and screen reader, in reduced motion, on desktop and at 390 and 320 CSS px. Check focus and the composer with a phone keyboard open.

Record unassisted completion, time to the first correct action, wrong turns, prompts, interruptions, repeated instructions, missed warnings and wrong recipients. Compare against the known decisions in each trace. Reject any version that hides a material risk, loses a request or lets a stale or wrong-scope action through, even if it is faster. Keep simulated counts separate from human results.

## Everyday recommendations after Batch 4

Try a small change and a change with conflicting evidence. From the task plan, identify the suggested route, extra cost, unknowns and available alternatives. Edit or decline the suggestion and check that no work starts until explicit approval. Inspect a blocker and the deciding evidence on both wide and narrow screens. Record any hidden warning, clipped action or lost draft. Keep experimental strategy results distinct from acceptance of a particular patch.

## Code intelligence

For [2E](code-intelligence.md), record the actual generator, input build, IDE, MCP protocol and harness versions. Use a permitted disposable project with labeled references and excluded files. Check an unsaved buffer, a changed commit, stale index, server schema mismatch and member isolation. Confirm that the operator's saved-state assertion is justified before any query. Inspect caller authorization separately from agent disclosure. Compare the frozen locations, prompt or MCP receipt and final report. Obtain separate authorization for builds, native calls or paid activity. Synthetic fixtures cannot qualify a live route.

## Scenarios by original requirement

### Native routes after Batch 2

Use the [platform matrix](platform-support.md), [native evidence guide](harness-qualification.md) and [delegation procedure](local-delegation.md). Record host, exact executable version, account type, permission profile, observed outcome and evidence reference. Keep credentials private. Review macOS lifecycle and interrupted recovery, live inference and denied permissions per route, two-harness guidance delivery, native precedence, harmless MCP and skill use, and external delegation through cross-harness review and revocation. No registration preview, metadata scan or synthetic test establishes these outcomes.

### P01.5

**Platform verification.** Exercise report, scoped edit, project check, cancellation, interruption/recovery and reviewed patch export on all three hosts. Include child-process cleanup, PID reuse/unknown ownership, failed launch, concurrent runs, credentials, Unicode paths and read/write scope regressions. Expand Chromium/browser verification beyond Windows. Qualify macOS first; label any untested route honestly.

### P05.4

**Verify practical scenarios.** Compare one simple local check and one real small software-delivery workflow from start to finish. Capture the goal, team, preview, Office progress and final result. Verify two separately approved sessions, correct workspace/project/run slot accounting, accessible switching without affecting execution, dependency-view consistency, and large roster/overflow/reduced-motion behavior using existing fixtures before authorized native work. Prioritize fixes that remove genuine user confusion or repeated work rather than accumulating visual effects.

### P07.1

**First-run and integrations verification.** Cover supported/missing/incompatible harnesses, credential states, no-account local check, connection failures, native extension inventory and tool listing, shared setup/source conflicts and drift, blocked grants, native setup guidance and any qualified optional writes, navigation/back/resume and accessible browser states. Use isolated fixtures, no secret values and no unexpected external calls. Establish a reusable, repository-local runtime verification skill with exact launch/doctor/readiness, real browser and CLI entry points, stable selectors or commands, feature-map links, observable assertions, evidence capture and teardown. Exercise the actual user journey, not only internal setters or isolated unit tests; confirm side effects and cleanup, preserve evidence, and label blocked/untested routes. Run a narrow verification after relevant changes and a full feature-map sweep before release. Maintain the skill alongside the UI and tests; do not require a specific commercial harness, auto-install third-party skills or issue paid/live requests without approval. Verify the verification recipe itself on a clean isolated workspace and after changes to startup, navigation or capability contracts.

### P07.2

**Delivery invariants.** Verify exact approval and stale-plan rejection, scheduler concurrency, cancellation/recovery, file and tool scope, independent checks, rework, review, patch export and independent application to the intended Git baseline. Verify equivalent browser and CLI behavior. Keep platform-specific tests and evidence explicit.

### P07.3

**#9: Verify live cross-harness concurrency.** Run two useful jobs on distinct qualified CLI harnesses under one approved plan. Record overlapping execution within the shared limit, each job's scoped access and receipt, and the reviewer's handoff. Include OS, harness versions, access routes, observed usage and limits of billing evidence. Run on macOS first once the routes are ready; retain and qualify Windows/Linux routes as available. Live provider requests require deliberate authorization. [Qualification procedure and evidence](harness-qualification.md)

### P07.4

**Structured integration and security regression.** Across qualified routes, test native policy/extension scope, protocol lifecycle, user-selected instruction files, unauthorized resources, cancellation/descendants, config drift, provider identity, redaction and receipt integrity. Qualify an inert local fixture before explicitly approved live MCP or model calls. Test local Apollo MCP authority and delegation boundaries when P08 is available. Exercise custom instruction add/replace, qualified native inheritance, skill authoring/import/selection and actual use with both allowed and denied capabilities; a skill text preview alone is not evidence that the harness used it. Verify team-guidance inheritance does not authorize commit/push, arbitrary interpreter/shell or unselected tools; test native spawn restrictions and nested/indirect actions, frozen scope and uncertain observation. ACP child silence is not proof of no spawning. Keep native delegation observation optional. Record untested platforms, accounts, versions and surfaces as such. Test same gateway with different native connections, virtual-key/account scopes, protocol/model aliases, provider drift and unknown entitlement/quota; group display only, no credential reads/copy or implicit fallback, no duplicate usage accounting without request correlation. For instruction controls use disposable distinct-marker fixtures and effective native metadata where available, preserve auth/project context/managed policy, and never make personal-only exclusion mandatory. Verify ACP capability negotiation and append/unsupported/failed modes against a fixture, native fallback selection, effective delivery level, approved input identity, selected settings, native auth/project-policy preservation and reapproval on drift. Upstream adapter versions and capability advertisements are not live qualification of the installed harness. Do not infer successful skill use or permission enforcement from injected text. For P09-P11 changes, exercise cross-scope context/trace/restore leakage, candidate isolation, authority and policy version drift, duplicate/late events, resource/unknown coverage, exact/minimum participation and observer intervention bounds; retain protected evaluation, clean trial separation and independent patch verification. Use no-paid fixtures before any separately authorized native trials.

### P10.2a

**Qualified candidate workspace isolation.** Depends on P10.1a; P09.6a. Establish isolated bounded candidate workspace/checkpoint lineage from exact source; protect concurrent write ownership, no worktree-as-sandbox claim. Qualify route-specific edit/read limits; test path collisions, stale base, unauthorized writes, cleanup and recovery.

### P10.2c

**Reviewed merge and delivery.** Depends on P10.2b. Allow only compatible admitted merges or selected candidate export with independent protected checks, human approval and exact-baseline patch application. Test incompatible architectures, conflicts, regressions and failed receipt; no automatic compromise or silent widening.

### P10.6d

**Collective vertical slices.** Depends on P10.6c. Demonstrate independent multi-team discovery, hierarchical dependency delivery with direct evidence, competing candidates and bounded rule-triggered refinement/observer path; preserve simple solo/manual fallback and compare fixtures for authority/recovery. Record native support and failures; no performance-win gate. Demonstrate UI/headless creation and execution of solo/rootless, manager/worker with correlated reply, asymmetric peers, independent populations with delayed sharing, nested teams with cross-branch results, and optional local/global/multiple observers. Verify custom roles, edge edits and save/reopen, no-drag/narrow-screen access, denied reverse/cross-team traffic, stale revisions, independence, protected checks and bounded cycles; capture actual traces, not simulated motion or a picture of configured edges.

### P12.1

[Release criteria and original scope](project-history/apollo-audit-ledger.md#p12--full-end-goal-integration-and-release-acceptance-g11)

**Integrated capability and user-journey matrix.** Reconcile the research index, four design/research documents and feature map to concrete parent/child acceptance evidence. Demonstrate clean setup, native capability preflight, headless solo/fresh and Quick/Recommended/Custom; reusable user-defined roles/presets, exact/minimum/adaptive participation, independent multi-team and nested organization, context/knowledge isolation plus active sharing, observer variants, candidate workflow and manual/rule adaptive actions; HQ graph/trace/replay and review/export; Research Lab variant/repeat/compare/save and G10 recommendation/override/rollback. Include a deterministic no-LLM scenario and qualified native paths, same frozen approval, persistence/reopen, failure and cancellation. Check all supported advanced controls are functional, accessible and composable, not merely labels; no forced advanced mode for ordinary users. Record evidence by ID with actual route and unsupported/unknown limits. A missing required capability is not waived by an intermediate release. Include the full [Custom architecture builder](design-research.md#custom-architecture-builder) and [channel contract](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels) round trips, accessible editing and actual scoped message/observer evidence in the final matrix.

### P12.2

**Full native, platform, security and recovery qualification.** Repeat applicable P01.5, P05.4, P07.1-P07.4 and P08.3 for expanded paths, including cross-harness concurrency, tool/skill/instruction precedence, session lifecycle and visibility, candidate isolation, delegated actions, traces/resource limits, profile migration, recovery and exact review/export. Exercise real macOS, Linux and Windows and target qualified native integrations as applicable, with the supported capability matrix and actual evidence. Verify fail-closed unsupported controls, data/secret handling, denied reads/writes, cross-run/trial leakage, budget/reserve, stale approvals, retries/leases, deletion and rollback. No implied sandbox, account or network availability. Blocked required native coverage remains open until verified or explicitly revised by the user; do not mark a route qualified from fixtures or an absent environment.

### P12.3

**Scientific and intelligent-layer reconciliation.** Reproduce the headless/Research Lab controlled protocol against frozen mechanism criteria and task evaluators; retain local manifests/traces, repeat grouping, joint outcomes, paired uncertainty, failure/coverage, costs and resource unknowns, native solo/fresh controls and held-out validation. Demonstrate actual portfolio/estimator, experimental selection, value-of-computation, bounded optimizer and procedure/policy promotion/rollback through representative controlled fixtures and authorized native comparisons where feasible. Map H1 matched-resource collective benefit, H2 information-management reliability and H3 held-out learned selection to declared experiments, report outcomes and explicitly identify blocked or inconclusive hypotheses. Negative/inconclusive results are valid; inadequate evidence blocks superior-performance claims and learned-default promotion, not qualified Custom or static modes. Track unresolved experiments and missing coverage separately; no compulsory premium inference, exhaustive search, universal-win threshold or fabricated empirical result.

### P12.4

**Final release evidence and handover.** Repeat P06/P07 feature-map sweep, regenerate only sanitized current screenshots/examples and installation/upgrade guidance for qualified routes; verify public provider/model/deployment neutrality, local-first optional UI, CLI/headless parity, accessibility, supported/blocked states, privacy and license/attribution for reused material. Verify clean-checkout installation and applicable local tests, exact commits and independently applicable cumulative/incremental delivery patches with intended baseline, private trackers kept outside Git and reproducible verification recipe. Review all mandatory P01-P12 units and explicitly resolve or disclose open blockers; no unsupported claims or automatic check-offs. Obtain user acceptance before final consolidated delivery and separate authorization for any public release, tagging or push; keep prior explicit `all done final` convention.
